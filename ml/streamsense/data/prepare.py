"""One entry point that every script uses to get the manifest and the locked split."""

from dataclasses import dataclass

import pandas as pd
from omegaconf import DictConfig

from streamsense.config import project_path
from streamsense.data import split as sp
from streamsense.data.ingest import Ingestion, ingest


@dataclass
class PreparedData:
    ingestion: Ingestion
    split: sp.Split
    manifest: pd.DataFrame  # usable rows with a "split" column
    lock: dict | None


def load_or_create_split(cfg: DictConfig, ing: Ingestion) -> tuple[sp.Split, dict | None]:
    """Reuse a split whose manifest hash matches; never regenerate a locked test set."""
    split_path = project_path(cfg, cfg.split.manifest_path)
    lock_path = project_path(cfg, cfg.split.locked_test_path)
    manifest = ing.manifest
    if split_path.exists():
        split = sp.read_split(split_path)
        if split.manifest_sha256 != ing.manifest_sha256:
            raise sp.SplitLockError(
                f"Manifest changed since {split_path} was written. Review the label change; "
                "to re-split train/val, delete that split file (the locked test set stays)."
            )
    else:
        locked = None
        if lock_path.exists():
            locked = tuple(sp.read_json_games(lock_path))
        split = sp.make_split(
            manifest,
            ratios=dict(cfg.split.ratios),
            seed=cfg.split.seed,
            n_trials=cfg.split.n_trials,
            classes=list(cfg.taxonomy.crew_classes),
            manifest_sha256=ing.manifest_sha256,
            locked_test=locked,
        )
        sp.check_no_leakage(manifest, split)
        sp.write_split(split_path, split, sp.split_counts(manifest, split))
        if cfg.split.lock_test and not lock_path.exists():
            sp.write_lock(lock_path, split, manifest, split_path)
    sp.check_no_leakage(manifest, split)
    lock = sp.verify_lock(lock_path, split, manifest) if lock_path.exists() else None
    return split, lock


def prepare(cfg: DictConfig) -> PreparedData:
    ing = ingest(cfg)
    split, lock = load_or_create_split(cfg, ing)
    manifest = ing.manifest.assign(split=split.assign(ing.manifest))
    return PreparedData(ingestion=ing, split=split, manifest=manifest, lock=lock)
