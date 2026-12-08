"""Read-only label inspection. Image decoding, normalization and splits follow in stage 2."""

import csv
import hashlib
import io
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import PurePosixPath
from typing import Any
from zipfile import ZipFile

from omegaconf import DictConfig, OmegaConf

from streamsense.config import LabelConfig, UnknownFields, project_path
from streamsense.utils.io import load_strict_json, sha256_file, write_json, write_text
from streamsense.utils.run_record import RunContext

OPEN_QUESTIONS = (
    'Does decision="not" mean no quality issue? The default remains an unconfirmed inference.',
    "Confirm all term aliases and crew mappings, especially low contrast and oversaturation.",
    "Can the client provide per-defect severity? V1 severity describes the entire image.",
    "Confirm prefill label quality; retain source provenance and user-only evaluation.",
    "Review missing-severity masking. Any future imputation statistics must use train only.",
)


class LabelSchemaError(ValueError):
    """The input differs from the declared label semantics; do not train on it."""


@dataclass(frozen=True)
class LabelInput:
    payload: Any
    image_keys: frozenset[str]
    origin: str
    labels_sha256: str
    archive_sha256: str | None


@dataclass(frozen=True)
class Finding:
    check: str
    key: str
    fatal: bool
    detail: str


@dataclass
class Inspection:
    summary: dict[str, Any]
    findings: list[Finding]

    @property
    def fatal_count(self) -> int:
        return sum(f.fatal for f in self.findings)


def _relative(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "\\" in value:
        raise LabelSchemaError("Dataset paths must be relative and remain within the dataset root")
    return "" if str(path) == "." else str(path)


def _select_labels(candidates: list[str], explicit: str | None) -> str:
    if explicit is not None:
        selected = _relative(explicit)
        if not selected or not selected.lower().endswith(".json"):
            raise LabelSchemaError("data.labels_file must name a JSON file inside the dataset root")
        return selected
    if len(candidates) != 1:
        raise LabelSchemaError(
            f"Expected exactly one top-level labels JSON, found {len(candidates)}. "
            "Check data.root_subdir or set data.labels_file explicitly."
        )
    return candidates[0]


def read_label_input(cfg: DictConfig) -> LabelInput:
    """Read labels from a configured zip or extracted root, without extracting files."""
    subdir = _relative(cfg.data.root_subdir)
    limit = cfg.data.max_labels_bytes
    extensions = set(cfg.data.image_extensions)
    archive_sha = None
    if cfg.data.input_mode == "zip":
        archive = project_path(cfg, cfg.data.zip_path)
        prefix = f"{subdir}/" if subdir else ""
        with ZipFile(archive) as zip_file:
            files = [i for i in zip_file.infolist() if not i.is_dir()]
            if len({i.filename for i in files}) != len(files):
                raise LabelSchemaError("Archive contains repeated member names")
            relative = {
                i.filename[len(prefix) :]: i for i in files if i.filename.startswith(prefix)
            }
            for key in relative:
                _relative(key)
            candidates = sorted(
                key for key in relative if "/" not in key and key.lower().endswith(".json")
            )
            selected = _select_labels(candidates, cfg.data.labels_file)
            if selected not in relative:
                raise LabelSchemaError(f"Configured labels file does not exist: {selected}")
            info = relative[selected]
            if info.file_size > limit:
                raise LabelSchemaError("Labels file exceeds data.max_labels_bytes")
            raw = zip_file.read(info)
            images = frozenset(k for k in relative if PurePosixPath(k).suffix.lower() in extensions)
            origin = f"{archive.resolve()}!/{prefix}{selected}"
        archive_sha = sha256_file(archive)
    else:
        root = project_path(cfg, cfg.data.extract_dir) / subdir
        if not root.is_dir():
            raise LabelSchemaError(f"Extracted dataset root does not exist: {root}")
        candidates = sorted(
            p.name for p in root.iterdir() if p.is_file() and p.suffix.lower() == ".json"
        )
        selected = _select_labels(candidates, cfg.data.labels_file)
        label_path = root / selected
        if not label_path.resolve().is_relative_to(root.resolve()):
            raise LabelSchemaError("Labels symlink escapes the dataset root")
        if label_path.stat().st_size > limit:
            raise LabelSchemaError("Labels file exceeds data.max_labels_bytes")
        raw = label_path.read_bytes()
        images = frozenset(
            p.relative_to(root).as_posix()
            for p in root.rglob("*")
            if p.is_file() and p.suffix.lower() in extensions
        )
        origin = str(label_path.resolve())
    if len(raw) > limit:
        raise LabelSchemaError("Labels file exceeds data.max_labels_bytes")
    try:
        payload = load_strict_json(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeError) as exc:
        raise LabelSchemaError(f"Cannot read labels JSON: {exc}") from exc
    return LabelInput(payload, images, origin, hashlib.sha256(raw).hexdigest(), archive_sha)


def _bucket(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True)


def inspect_labels(
    payload: Any, policy: LabelConfig, image_keys: frozenset[str] | None = None
) -> Inspection:
    """Validate label structure and count values without fitting a vocabulary or changing rows."""
    if not isinstance(payload, dict) or not payload:
        raise LabelSchemaError("Labels must be a nonempty JSON object keyed by image path")
    findings: list[Finding] = []
    counts: dict[str, Counter[str]] = {
        name: Counter()
        for name in (
            "decision",
            "source",
            "term_string",
            "term",
            "positive_term",
            "severity",
            "fields",
        )
    }
    games: set[str] = set()
    nonduplicate_games: set[str] = set()
    required = set(policy.required_fields)
    allowed = required | set(policy.optional_fields)
    source_by_decision: dict[str, Counter[str]] = {}

    def flag(check: str, key: str, detail: str, *, fatal: bool = False) -> None:
        findings.append(Finding(check, key, fatal, detail))

    for key, row in payload.items():
        key_ok = isinstance(key, str) and re.fullmatch(policy.key_pattern, key) is not None
        key_ok = key_ok and key.split("/")[0] not in {".", ".."}
        if not key_ok:
            flag("invalid_key", str(key), "Expected <game_id>/frame_NN.jpg", fatal=True)
        else:
            games.add(key.split("/")[0])
        if not isinstance(row, dict):
            flag("invalid_row", str(key), "Label value must be an object", fatal=True)
            continue
        missing = required - set(row)
        if missing:
            flag("missing_fields", key, ", ".join(sorted(missing)), fatal=True)
        extra = set(row) - allowed
        if extra:
            flag(
                "extra_fields",
                key,
                ", ".join(sorted(extra)),
                fatal=policy.unknown_fields == UnknownFields.fatal,
            )
        counts["fields"].update(row.keys())
        decision = row.get("decision")
        source = row.get("source")
        counts["decision"][_bucket(decision)] += 1
        counts["source"][_bucket(source)] += 1
        source_by_decision.setdefault(_bucket(decision), Counter())[_bucket(source)] += 1
        if not isinstance(decision, str) or decision not in policy.decision_map:
            flag("unknown_decision", key, "Unknown decision value", fatal=True)
        if not isinstance(source, str) or source not in policy.source_weight:
            flag("unknown_source", key, "Unknown label source", fatal=True)
        for name in ("description", "updated_at"):
            if name in row and not isinstance(row[name], str):
                flag(f"invalid_{name}", key, f"{name} must be a string", fatal=True)
        term = row.get("term")
        terms: set[str] = set()
        if not isinstance(term, str):
            flag("invalid_term", key, "term must be a comma-separated string", fatal=True)
        else:
            counts["term_string"][term or "(empty)"] += 1
            terms = {t.strip().lower() for t in term.split(",") if t.strip()}
            counts["term"].update(terms)
        has_severity = "severity" in row
        severity = row.get("severity")
        counts["severity"][_bucket(severity) if has_severity else "(missing)"] += 1
        if has_severity and (
            type(severity) is not int or not policy.severity_min <= severity <= policy.severity_max
        ):
            flag(
                "invalid_severity",
                key,
                "severity must be an integer in the configured range",
                fatal=True,
            )
        if decision == "valid":
            counts["positive_term"].update(terms)
            if not terms:
                flag(
                    "valid_empty_term",
                    key,
                    "Issue row has no defect term",
                    fatal=policy.valid_empty_term_fatal,
                )
            if not has_severity:
                flag(
                    "valid_missing_severity",
                    key,
                    "Retain for inspection; apply policy at ingestion",
                )
        if decision == "not" and (terms or has_severity):
            flag(
                "negative_with_annotation",
                key,
                "Negative row has terms or severity",
                fatal=policy.negative_annotation_fatal,
            )
        if decision == "duplicate":
            if terms:
                flag("duplicate_with_term", key, "Audit only; never train on this row")
            if image_keys is not None:
                if key in image_keys:
                    flag("duplicate_image_present", key, "Unexpected retained duplicate image")
                else:
                    flag("duplicate_image_absent", key, "Expected missing duplicate image")
        elif isinstance(decision, str) and decision in policy.decision_map:
            if key_ok:
                nonduplicate_games.add(key.split("/")[0])
            if image_keys is not None and key not in image_keys:
                flag("nonduplicate_missing_image", key, "Drop at ingestion; do not relabel")
    if image_keys is not None:
        for key in sorted(image_keys - payload.keys()):
            flag("image_without_label", key, "Do not use an unlabeled image")
    findings.sort(key=lambda f: (f.check, f.key))
    summary = {
        "rows": len(payload),
        "image_files": len(image_keys) if image_keys is not None else None,
        "games_in_labels": len(games),
        "games_with_nonduplicate_labels": len(nonduplicate_games),
        "counts": {name: dict(sorted(counter.items())) for name, counter in counts.items()},
        "source_by_decision": {k: dict(sorted(v.items())) for k, v in source_by_decision.items()},
        "checks": dict(sorted(Counter(f.check for f in findings).items())),
        "fatal_findings": sum(f.fatal for f in findings),
        "full_image_audit_completed": False,
    }
    return Inspection(summary, findings)


def schema_markdown(result: Inspection, cfg: DictConfig) -> str:
    """Render aggregate findings only; never embed client descriptions or image keys."""
    s = result.summary
    lines = [
        "# Dataset V1 label schema (local, generated)",
        "",
        "This report contains client-derived counts and is excluded from version control.",
        "",
        "Labels were inspected without extracting, decoding, or modifying images. "
        "Corruption and perceptual-duplicate checks have not run; usable training counts "
        "are determined by the stage 2 audit.",
        "",
        f"Label rows: **{s['rows']}**. Image files in inventory: **{s['image_files']}**. "
        f"Games in labels: **{s['games_in_labels']}**.",
        "",
        f"Fatal findings: **{s['fatal_findings']}**. Missing severity policy: "
        f"`{cfg.labels.severity_missing.value}`. "
        f"Source filter: `{cfg.labels.source_filter.value}`.",
        "These policies are recorded here; inspection does not apply training filters.",
        "",
    ]
    for name, counter in {**s["counts"], "checks": s["checks"]}.items():
        lines.extend([f"## {name}", "", "| Value | Rows |", "| --- | ---: |"])
        for value, count in counter.items():
            escaped = str(value).replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {escaped} | {count} |")
        lines.append("")
    lines.extend(["## Open questions", "", *[f"- {q}" for q in OPEN_QUESTIONS], ""])
    lines.extend(
        [
            "## Implementation decisions",
            "",
            "- Extra fields are fatal by default. `labels.unknown_fields=preserve` explicitly "
            "allows them; stage 2 will retain them in the manifest's extra column.",
            "- Duplicate rows remain in this audit, including their terms. They are excluded "
            "from future training and evaluation regardless of file presence.",
            "- Raw term support here uses all labels or positive labels as indicated; "
            "the learned vocabulary will be fitted on train only.",
            "",
        ]
    )
    return "\n".join(lines)


def inspect_dataset(cfg: DictConfig, run: RunContext) -> Inspection:
    """Write the schema report, private machine-readable counts and offending-row references."""
    source = read_label_input(cfg)
    run.record.update(
        {
            "labels_origin": source.origin,
            "labels_sha256": source.labels_sha256,
            "archive_sha256": source.archive_sha256,
        }
    )
    result = inspect_labels(source.payload, OmegaConf.to_object(cfg.labels), source.image_keys)
    report = schema_markdown(result, cfg)
    write_json(run.output_dir / "label_summary.json", result.summary)
    write_text(run.output_dir / "DATA_SCHEMA.md", report)
    write_text(project_path(cfg, cfg.data.schema_report), report)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=["check", "key", "fatal", "detail"])
    writer.writeheader()
    writer.writerows(asdict(finding) for finding in result.findings)
    write_text(run.output_dir / "label_findings.csv", buffer.getvalue())
    print(json.dumps(result.summary, indent=2, sort_keys=True))
    print(f"Schema report: {project_path(cfg, cfg.data.schema_report).resolve()}")
    print(f"Run artifacts: {run.output_dir.resolve()}")
    if result.fatal_count:
        raise LabelSchemaError(
            f"Found {result.fatal_count} fatal label discrepancies. "
            "Review the local schema report before ingestion; no labels were changed."
        )
    return result
