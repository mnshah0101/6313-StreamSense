"""Unzip, validate, and turn the labels JSON into one manifest row per usable image."""

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from zipfile import ZipFile

import pandas as pd
from omegaconf import DictConfig, OmegaConf

from streamsense.config import project_path
from streamsense.data import taxonomy as tx
from streamsense.data.inspection import (
    Inspection,
    LabelSchemaError,
    inspect_labels,
    read_label_input,
)
from streamsense.utils.io import sha256_file, write_json

MARKER = ".streamsense_extracted.json"
MANIFEST_COLUMNS = [
    "key", "game_id", "frame_idx", "decision", "quality_issue", "terms", "crew_classes",
    "weather_related", "severity", "source", "description", "updated_at", "image_path",
    "image_sha256", "extra",
]  # fmt: skip


@dataclass
class Ingestion:
    manifest: pd.DataFrame  # usable rows only
    inspection: Inspection
    root: Path
    dropped: dict[str, int]
    unmapped: Counter[str]
    manifest_sha256: str
    labels_sha256: str
    archive_sha256: str | None


def extract_archive(cfg: DictConfig) -> str | None:
    """Extract data.zip_path once; a marker with the zip SHA-256 makes reruns a no-op."""
    if cfg.data.input_mode != "zip":
        return None
    archive = project_path(cfg, cfg.data.zip_path)
    target = project_path(cfg, cfg.data.extract_dir)
    digest = sha256_file(archive)
    marker = target / MARKER
    if marker.exists() and json.loads(marker.read_text()).get("zip_sha256") == digest:
        return digest
    target.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive) as zf:
        for info in zf.infolist():
            path = PurePosixPath(info.filename)
            if path.is_absolute() or ".." in path.parts:
                raise LabelSchemaError(f"Unsafe archive member: {info.filename}")
        zf.extractall(target)
    write_json(marker, {"zip_sha256": digest, "zip_path": str(archive)})
    return digest


def dataset_root(cfg: DictConfig) -> Path:
    return project_path(cfg, cfg.data.extract_dir) / cfg.data.root_subdir


def manifest_hash(manifest: pd.DataFrame) -> str:
    """Hash label content (not file paths), so the split can detect relabeling."""
    cols = ["key", "quality_issue", "terms", "severity", "source", "image_sha256"]
    rows = manifest.sort_values("key")[cols].to_dict("records")
    for row in rows:
        row["terms"] = list(row["terms"])
        row["severity"] = None if pd.isna(row["severity"]) else int(row["severity"])
        row["quality_issue"] = bool(row["quality_issue"])
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


def build_rows(
    payload: dict[str, dict[str, Any]],
    tax: tx.Taxonomy,
    decision_map: dict[str, str],
    known_fields: set[str],
    image_keys: frozenset[str],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Pure row builder: drop duplicates and rows without an image, keep everything else."""
    rows, dropped = [], Counter()
    for key, value in sorted(payload.items()):
        label = decision_map[value["decision"]]
        if label == "drop":
            dropped["duplicate"] += 1
            continue
        if key not in image_keys:
            dropped["missing_image"] += 1
            continue
        game_id, frame = key.split("/")
        terms = tx.split_terms(value.get("term"), tax)
        rows.append({
            "key": key,
            "game_id": game_id,
            "frame_idx": int(frame.removeprefix("frame_").split(".")[0]),
            "decision": value["decision"],
            "quality_issue": label == "positive",
            "terms": list(terms),
            "crew_classes": list(tx.crew_classes(terms, tax)),
            "weather_related": tx.weather_related(terms, tax),
            "severity": value.get("severity"),
            "source": value["source"],
            "description": value.get("description"),
            "updated_at": value["updated_at"],
            "image_path": key,
            "extra": json.dumps({k: v for k, v in value.items() if k not in known_fields}),
        })  # fmt: skip
    return rows, dict(dropped)


def training_rows(train: pd.DataFrame, labels: DictConfig) -> tuple[pd.DataFrame, dict[str, int]]:
    """Apply label policies to training rows only; evaluation always uses every usable row.

    mask keeps positives without severity (severity loss/metrics skip them); drop_row
    removes them. source_filter=user_only keeps human-annotated rows.
    """
    counts: dict[str, int] = {}
    missing = train["quality_issue"] & train["severity"].isna()
    counts[f"severity_missing_{labels.severity_missing.value}"] = int(missing.sum())
    if labels.severity_missing.value == "drop_row":
        train = train[~missing]
    if labels.source_filter.value == "user_only":
        counts["source_filter_dropped"] = int((train["source"] != "user").sum())
        train = train[train["source"] == "user"]
    return train.reset_index(drop=True), counts


def ingest(cfg: DictConfig) -> Ingestion:
    """Extract, validate with the stage 1 inspector, and build the usable-image manifest."""
    archive_sha = extract_archive(cfg)
    local = OmegaConf.merge(cfg, {"data": {"input_mode": "extracted"}})
    source = read_label_input(local)
    policy = OmegaConf.to_object(cfg.labels)
    inspection = inspect_labels(source.payload, policy, source.image_keys)
    if inspection.fatal_count:
        raise LabelSchemaError(
            f"{inspection.fatal_count} fatal label findings; run scripts/inspect_labels.py"
        )
    tax = tx.Taxonomy.from_config(cfg.taxonomy)
    known = set(policy.required_fields) | set(policy.optional_fields)
    rows, dropped = build_rows(
        source.payload, tax, dict(cfg.labels.decision_map), known, source.image_keys
    )
    root = dataset_root(cfg)
    for row in rows:
        row["image_sha256"] = sha256_file(root / row["image_path"])
    manifest = pd.DataFrame(rows, columns=MANIFEST_COLUMNS)
    manifest["severity"] = manifest["severity"].astype("Int64")
    return Ingestion(
        manifest=manifest,
        inspection=inspection,
        root=root,
        dropped=dropped,
        unmapped=tx.unmapped_terms(manifest["terms"], tax),
        manifest_sha256=manifest_hash(manifest),
        labels_sha256=source.labels_sha256,
        archive_sha256=archive_sha,
    )
