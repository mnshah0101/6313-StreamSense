from types import SimpleNamespace

from app.inference.base import Backend, FrameResult
from app.worker import Worker

from .conftest import make_settings, mp4


class Recorder(Backend):
    """Flags frame i when flag(i); records prepare() calls and describe() batch sizes."""

    name = "recorder"
    batch_size = 4

    def __init__(self, flag) -> None:  # noqa: ANN001
        self.flag, self.n, self.described, self.prepared = flag, 0, [], 0

    @property
    def model_version(self) -> str:
        return "rec"

    def predict(self, images):  # noqa: ANN001, ANN201
        raise AssertionError("worker should call score() then describe()")

    def prepare(self, images):  # noqa: ANN001, ANN201
        self.prepared += 1
        return len(images)

    def score(self, images, prepared=None):  # noqa: ANN001, ANN201
        assert prepared == len(images)
        out = [0.9 if self.flag(self.n + k) else 0.1 for k in range(len(images))]
        self.n += len(images)
        return out

    def describe(self, images, scores=None):  # noqa: ANN001, ANN201
        assert scores is not None and all(s >= 0.5 for s in scores)
        self.described.append(len(images))
        return [FrameResult(score=0.0, explanation="x") for _ in images]


def run(tmp_path, flag, describe_batch):  # noqa: ANN001, ANN201
    s = make_settings(tmp_path, describe_batch=describe_batch, decode_workers=2)
    b = Recorder(flag)
    w = Worker(s, b, store=None)
    th = SimpleNamespace(issue_score_cutoff=0.5)
    batches = list(w._media_batches(mp4(tmp_path / "v.mp4", seconds=20), 1.0, 0, th))
    return b, [r for batch in batches for r in batch], batches


def test_flagged_frames_are_described_in_large_batches_in_order(tmp_path):
    b, rows, _ = run(tmp_path, flag=lambda i: True, describe_batch=12)
    assert [i for i, *_ in rows] == list(range(20))  # every frame once, in order
    assert b.described == [12, 8]  # 3 scoring batches per generate() call, then the rest
    assert all(r.explanation == "x" and r.score == 0.9 for *_, r in rows)  # score kept
    assert b.prepared == 5


def test_unflagged_batches_are_not_held_back(tmp_path):
    b, rows, batches = run(tmp_path, flag=lambda i: False, describe_batch=12)
    assert b.described == [] and len(batches) == 5 and len(rows) == 20


def test_rare_flags_do_not_hold_back_many_frames(tmp_path):
    """One flagged frame among many clean ones: scored frames are handed out every few batches
    (so they are saved and the timeline fills in), not held until a full describe batch."""
    s = make_settings(tmp_path, describe_batch=8, decode_workers=2)
    b = Recorder(lambda i: i == 0)
    w = Worker(s, b, store=None)
    th = SimpleNamespace(issue_score_cutoff=0.5)
    released = worst = 0
    for batch in w._media_batches(mp4(tmp_path / "v.mp4", seconds=40), 1.0, 0, th):
        worst = max(worst, b.n - released)  # scored but not yet handed out
        released += len(batch)
    assert released == 40 and b.described == [1]
    assert worst <= 8 + b.batch_size  # describe_batch frames, plus the batch being scored


def test_mixed_flags_keep_scores_and_order(tmp_path):
    b, rows, _ = run(tmp_path, flag=lambda i: i % 3 == 0, describe_batch=3)
    assert [i for i, *_ in rows] == list(range(20))
    assert sum(b.described) == 7  # frames 0, 3, ..., 18
    assert [r.explanation is not None for *_, r in rows] == [i % 3 == 0 for i in range(20)]
