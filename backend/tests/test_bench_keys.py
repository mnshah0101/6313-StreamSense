"""scripts/bench.py picks validation frames, never test frames (synthetic files only)."""

import importlib.util
import json
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "bench", Path(__file__).resolve().parents[1] / "scripts" / "bench.py"
)
bench = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench)


def make_run(tmp: Path, with_scores: bool = False) -> tuple[Path, Path, Path]:
    repo, run, images = tmp / "ml", tmp / "run", tmp / "ml" / "data" / "extracted" / "p1"
    split = {"games": {"train": ["gtrain"], "val": ["gval2", "gval1"], "test": ["gtest"]}}
    (repo / "splits").mkdir(parents=True)
    (repo / "splits" / "split.json").write_text(json.dumps(split))
    run.mkdir()
    (run / "run_record.json").write_text(json.dumps({"split_file": "splits/split.json"}))
    for g in ("gtrain", "gval1", "gval2", "gtest"):
        (images / g).mkdir(parents=True)
        for i in (2, 1):
            (images / g / f"frame_{i:02d}.jpg").write_bytes(b"x")
    if with_scores:
        (run / "scores").mkdir()
        (run / "scores" / "val.jsonl").write_text(
            "\n".join(json.dumps({"key": k}) for k in ("a/frame_01.jpg", "b/frame_09.jpg"))
        )
    return run, repo, images


def test_keys_come_from_val_games_of_the_split_in_order(tmp_path):
    run, repo, images = make_run(tmp_path)
    keys = bench.bench_keys(run, repo, images, n=10)
    assert keys == ["gval2/frame_01.jpg", "gval2/frame_02.jpg", "gval1/frame_01.jpg",
                    "gval1/frame_02.jpg"]  # fmt: skip
    assert not any(k.startswith(("gtest", "gtrain")) for k in keys)
    assert bench.bench_keys(run, repo, images, n=3) == keys[:3]


def test_scores_file_wins_when_the_run_has_one(tmp_path):
    run, repo, images = make_run(tmp_path, with_scores=True)
    assert bench.bench_keys(run, repo, images, n=10) == ["a/frame_01.jpg", "b/frame_09.jpg"]


def test_no_frames_is_an_error(tmp_path):
    run, repo, images = make_run(tmp_path)
    with pytest.raises(SystemExit, match="no validation frames"):
        bench.bench_keys(run, repo, tmp_path / "empty", n=10)
