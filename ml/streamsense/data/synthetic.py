"""Deterministic synthetic fixtures shared by tests and the stage 1 scaffold check."""

import random
from pathlib import Path
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from omegaconf import DictConfig, OmegaConf
from PIL import Image

from streamsense.utils.io import write_json


def synthetic_labels() -> dict[str, dict[str, Any]]:
    """Return a tiny hand-authored dataset covering each V1 decision and source."""
    stamp = "2026-01-01T00:00:00.000Z"
    return {
        "synthetic_game_a/frame_01.jpg": {
            "decision": "valid",
            "term": "blur, overexposure",
            "severity": 3,
            "source": "user",
            "description": "Synthetic test frame.",
            "updated_at": stamp,
        },
        "synthetic_game_a/frame_02.jpg": {
            "decision": "not",
            "term": "",
            "source": "prefill",
            "updated_at": stamp,
        },
        "synthetic_game_b/frame_01.jpg": {
            "decision": "valid",
            "term": "fog",
            "source": "prefill",
            "updated_at": stamp,
        },
        "synthetic_game_b/frame_02.jpg": {
            "decision": "duplicate",
            "term": "blur",
            "source": "user",
            "updated_at": stamp,
        },
        "synthetic_game_c/frame_01.jpg": {
            "decision": "not",
            "term": "",
            "source": "user",
            "updated_at": stamp,
        },
    }


def write_synthetic_dataset(root: Path, seed: int) -> Path:
    """Generate tiny artificial images in an empty directory; never touch client files."""
    if root.exists() and any(root.iterdir()):
        raise FileExistsError(f"Synthetic fixture destination must be empty: {root}")
    root.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    labels = synthetic_labels()
    for key, row in labels.items():
        if row["decision"] == "duplicate":
            continue
        path = root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        pixels = bytes(rng.randrange(256) for _ in range(32 * 24 * 3))
        Image.frombytes("RGB", (32, 24), pixels).save(path)
    write_json(root / "labels.json", labels)
    return root


def write_synthetic_archive(root: Path, archive: Path, subdir: str = "partition_1") -> Path:
    """Package generated fixtures with the same wrapper layout as the client archive."""
    archive.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as output:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                relative = path.relative_to(root).as_posix()
                output.write(path, f"{subdir}/{relative}" if subdir else relative)
    return archive


def synthetic_study_labels(n_games: int, frames_per_game: int, seed: int) -> dict[str, Any]:
    """A larger synthetic label set for the end-to-end smoke run (never client data)."""
    rng = random.Random(seed)
    stamp = "2026-01-01T00:00:00.000Z"
    terms = ["blur", "overexposure", "fog", "stitching artifacts", "bad lighting"]
    labels: dict[str, Any] = {}
    for g in range(n_games):
        for f in range(1, frames_per_game + 1):
            key = f"synthetic_game_{g:02d}/frame_{f:02d}.jpg"
            source = rng.choice(["prefill", "user"])
            if f == frames_per_game and g % 3 == 0:
                labels[key] = {"decision": "duplicate", "term": "", "source": source,
                               "updated_at": stamp}  # fmt: skip
            elif rng.random() < 0.5:
                row = {"decision": "valid", "source": source, "updated_at": stamp,
                       "term": ", ".join(rng.sample(terms, rng.randint(1, 2)))}  # fmt: skip
                if rng.random() < 0.9:
                    row["severity"] = rng.randint(1, 5)
                labels[key] = row
            else:
                labels[key] = {"decision": "not", "term": "", "source": source,
                               "updated_at": stamp}  # fmt: skip
    return labels


def write_synthetic_study(root: Path, seed: int, n_games: int = 12, frames: int = 6) -> Path:
    """Images whose pixels depend on the label (bright/flat vs. textured) so a model can learn."""
    if root.exists() and any(root.iterdir()):
        raise FileExistsError(f"Synthetic fixture destination must be empty: {root}")
    rng = random.Random(seed)
    labels = synthetic_study_labels(n_games, frames, seed)
    for key, row in labels.items():
        if row["decision"] == "duplicate":
            continue
        path = root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        if row["decision"] == "valid":
            base = rng.randrange(180, 256)
            pixels = bytes(min(255, base + rng.randrange(8)) for _ in range(64 * 36 * 3))
        else:
            pixels = bytes(rng.randrange(256) for _ in range(64 * 36 * 3))
        Image.frombytes("RGB", (64, 36), pixels).save(path)
    write_json(root / "labels.json", labels)
    return root


def synthetic_config(cfg: DictConfig, run_dir: Path) -> DictConfig:
    """With data.synthetic_fixture, generate data and keep splits inside the run directory."""
    if not cfg.data.synthetic_fixture:
        return cfg
    root = write_synthetic_study(run_dir / "synthetic_fixture", cfg.seed)
    return OmegaConf.merge(cfg, {
        "data": {"input_mode": "extracted", "zip_path": None, "extract_dir": str(root),
                 "root_subdir": "", "labels_file": "labels.json",
                 "manifest_path": str(run_dir / "data_manifest.parquet")},
        "split": {"manifest_path": str(run_dir / "splits" / "split.json"),
                  "locked_test_path": str(run_dir / "splits" / "LOCKED_TEST.json")},
    })  # fmt: skip
