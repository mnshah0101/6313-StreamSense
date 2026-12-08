import numpy as np

from app.video import sample

from .conftest import mp4


def test_parallel_decode_matches_sequential(tmp_path):
    """Several decoders must yield the same frames, in the same order, as one (incl. resume)."""
    path = mp4(tmp_path / "v.mp4", seconds=12, fps=5)
    for start in (0, 3):
        seq = list(sample(path, 1.0, start))
        par = list(sample(path, 1.0, start, workers=4))
        assert [(i, t) for i, t, _ in par] == [(i, t) for i, t, _ in seq]
        assert len(seq) == 12 - start
        for (_, _, a), (_, _, b) in zip(seq, par, strict=True):
            assert np.array_equal(np.asarray(a), np.asarray(b))


def test_parallel_decode_closes_cleanly_when_abandoned(tmp_path):
    path = mp4(tmp_path / "v.mp4", seconds=12, fps=5)
    it = sample(path, 1.0, 0, workers=4)
    assert next(it)[0] == 0
    it.close()  # a paused/yielding job stops reading mid-video
