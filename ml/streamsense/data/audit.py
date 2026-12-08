"""E-01 audit: manifest, counts, unmapped terms, split, and the locked test set."""

import csv
from pathlib import Path
from typing import Any

import pandas as pd
from omegaconf import DictConfig
from PIL import Image

from streamsense.config import project_path
from streamsense.data import split as sp
from streamsense.data.prepare import PreparedData, prepare
from streamsense.utils.io import write_json, write_text
from streamsense.utils.run_record import RunContext


def image_headers(root: Path, manifest: pd.DataFrame) -> dict[str, int]:
    """Size/mode distribution from headers only; pixels are not decoded."""
    counts: dict[str, int] = {}
    for path in manifest["image_path"]:
        with Image.open(root / path) as im:
            label = f"{im.width}x{im.height} {im.mode}"
        counts[label] = counts.get(label, 0) + 1
    return counts


def _table(title: str, counts: dict[Any, Any]) -> list[str]:
    lines = [f"## {title}", "", "| Value | Count |", "| --- | ---: |"]
    lines += [f"| {k} | {v} |" for k, v in counts.items()]
    return [*lines, ""]


def audit_markdown(data: PreparedData, extra: dict[str, Any]) -> str:
    m, ing = data.manifest, data.ingestion
    summary = ing.inspection.summary
    split_counts = sp.split_counts(m, data.split)
    lines = [
        "# E-01 dataset audit (local, generated; contains client-derived counts)", "",
        f"Label rows: {summary['rows']}. Usable images: {len(m)} in {m['game_id'].nunique()} "
        f"games. Positives: {int(m['quality_issue'].sum())}, negatives: "
        f"{int((~m['quality_issue']).sum())}.", "",
        f"Manifest SHA-256: `{ing.manifest_sha256}`.",
        f"Locked test keys SHA-256: `{data.lock['test_keys_sha256'] if data.lock else None}`.",
        "", "Pixel-level corruption and perceptual-hash checks were not run (skipped by "
        "decision on 2026-09-23); identical files are detected by SHA-256.", "",
    ]  # fmt: skip
    lines += _table("Rows per decision", summary["counts"]["decision"])
    lines += _table("Dropped from the usable set", ing.dropped)
    lines += _table("Validation findings", summary["checks"])
    lines += _table("Source", m["source"].value_counts().to_dict())
    lines += _table("Level-1 terms (usable rows)", m["terms"].explode().value_counts().to_dict())
    lines += _table("Crew classes (usable rows)",
                    m["crew_classes"].explode().value_counts().to_dict())  # fmt: skip
    lines += _table("Unmapped terms (-> other)", dict(ing.unmapped.most_common()))
    lines += _table("Severity (positives)",
                    m.loc[m["quality_issue"], "severity"].value_counts(dropna=False)
                    .sort_index().to_dict())  # fmt: skip
    lines += _table("Frames per game", m.groupby("game_id").size().value_counts()
                    .sort_index().to_dict())  # fmt: skip
    lines += _table("Image size / mode", extra["image_headers"])
    lines += [
        f"Description fill rate: {m['description'].notna().mean():.3f}.",
        "",
        f"Cross-game identical images: {len(extra['cross_game_duplicates'])} groups.",
        "",
    ]
    lines += ["## Split (by game)", "", "| Split | Games | Images | Positive rate | User rows |",
              "| --- | ---: | ---: | ---: | ---: |"]  # fmt: skip
    for name, c in split_counts.items():
        lines.append(f"| {name} | {c['games']} | {c['images']} | {c['positive_rate']} | "
                     f"{c['source'].get('user', 0)} |")  # fmt: skip
    lines += ["", "### Crew-class support per split", "",
              "| Class | " + " | ".join(split_counts) + " |",
              "| --- |" + " ---: |" * len(split_counts)]  # fmt: skip
    classes = sorted({c for s in split_counts.values() for c in s["crew_classes"]})
    for c in classes:
        lines.append(f"| {c} | " + " | ".join(str(s["crew_classes"].get(c, 0))
                                              for s in split_counts.values()) + " |")  # fmt: skip
    return "\n".join(lines) + "\n"


def run_audit(cfg: DictConfig, run: RunContext) -> PreparedData:
    data = prepare(cfg)
    m = data.manifest
    extra = {
        "image_headers": image_headers(data.ingestion.root, m),
        "cross_game_duplicates": sp.cross_game_duplicates(m),
    }
    out = run.output_dir
    manifest_path = project_path(cfg, cfg.data.manifest_path)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    m.to_parquet(manifest_path, index=False)
    m.to_parquet(out / "data_manifest.parquet", index=False)
    with (out / "unmapped_terms.csv").open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["term", "count"])
        writer.writerows(data.ingestion.unmapped.most_common())
    write_text(out / "audit_report.md", audit_markdown(data, extra))
    write_json(out / "audit_summary.json", {
        "inspection": data.ingestion.inspection.summary,
        "dropped": data.ingestion.dropped,
        "split_counts": sp.split_counts(m, data.split),
        "cross_game_duplicates": extra["cross_game_duplicates"],
        "image_headers": extra["image_headers"],
        "manifest_sha256": data.ingestion.manifest_sha256,
    })  # fmt: skip
    run.record.update({
        "manifest_sha256": data.ingestion.manifest_sha256,
        "locked_test_sha256": data.lock["test_keys_sha256"] if data.lock else None,
    })  # fmt: skip
    print((out / "audit_report.md").read_text())
    return data
