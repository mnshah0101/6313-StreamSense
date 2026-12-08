"""Game-level train/val/test split with a locked test set. Tuning happens on val only."""

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from streamsense.utils.io import write_json

SPLITS = ("train", "val", "test")
COVERAGE_PENALTY = 1.0


class SplitLockError(RuntimeError):
    """The locked test set does not match the current data; refuse to continue."""


@dataclass(frozen=True)
class Split:
    games: dict[str, tuple[str, ...]]
    manifest_sha256: str
    seed: int

    def assign(self, manifest: pd.DataFrame) -> pd.Series:
        lookup = {g: name for name, games in self.games.items() for g in games}
        return manifest["game_id"].map(lookup)


def game_components(manifest: pd.DataFrame) -> list[tuple[str, ...]]:
    """Union games that share an identical image file so a duplicate never crosses splits."""
    parent = {g: g for g in manifest["game_id"].unique()}

    def find(g: str) -> str:
        while parent[g] != g:
            parent[g] = parent[parent[g]]
            g = parent[g]
        return g

    for games in manifest.groupby("image_sha256")["game_id"].unique():
        for other in games[1:]:
            parent[find(other)] = find(games[0])
    groups: dict[str, list[str]] = defaultdict(list)
    for g in parent:
        groups[find(g)].append(g)
    return sorted(tuple(sorted(v)) for v in groups.values())


def cross_game_duplicates(manifest: pd.DataFrame) -> list[tuple[str, ...]]:
    """Image hashes shared by more than one game, as sorted key tuples."""
    return [
        tuple(sorted(group["key"]))
        for _, group in manifest.groupby("image_sha256")
        if group["game_id"].nunique() > 1
    ]


def _profile(manifest: pd.DataFrame, classes: list[str]) -> pd.DataFrame:
    """Per-game image, positive, and crew-class counts used to balance the split."""
    rows = []
    for game, group in manifest.groupby("game_id"):
        row = {"game_id": game, "n": len(group), "pos": int(group["quality_issue"].sum())}
        for c in classes:
            row[c] = int(group["crew_classes"].map(lambda cs, c=c: c in cs).sum())
        rows.append(row)
    return pd.DataFrame(rows).set_index("game_id")


def _score(assign: dict[str, list[int]], stats: np.ndarray, ratios: dict[str, float]) -> float:
    """Squared deviation of each split's share of images, positives, and classes from target,
    plus a coverage penalty for every class that is absent from a split (rare classes would
    otherwise be pushed entirely into train, leaving val/test with zero support).
    """
    totals = stats.sum(axis=0)
    safe = np.where(totals > 0, totals, 1)
    loss = 0.0
    for name, idx in assign.items():
        counts = stats[idx].sum(axis=0)
        share = counts / safe
        weights = np.ones_like(share)
        weights[:2] = 4.0  # image count and positive count matter most
        loss += float((weights * (share - ratios[name]) ** 2).sum())
        loss += COVERAGE_PENALTY * float(((counts[2:] == 0) & (totals[2:] > 0)).sum())
    return loss


def make_split(
    manifest: pd.DataFrame,
    ratios: dict[str, float],
    seed: int,
    n_trials: int,
    classes: list[str],
    manifest_sha256: str,
    locked_test: tuple[str, ...] | None = None,
) -> Split:
    """Seeded random search over game orderings; best balanced assignment wins.

    Games linked by identical images move as one unit. If a test set is locked, its games
    stay in test and only train/val are searched.
    """
    profile = _profile(manifest, classes)
    components = game_components(manifest)
    if locked_test is not None:
        locked = set(locked_test)
        components = [c for c in components if not set(c) & locked]
    stats_game = profile[["n", "pos", *classes]].to_numpy(dtype=float)
    index = {g: i for i, g in enumerate(profile.index)}
    comp_idx = [[index[g] for g in comp] for comp in components]
    comp_n = np.array([stats_game[i, 0].sum() for i in comp_idx])
    total = stats_game[:, 0].sum()
    order_names = ("test", "val", "train") if locked_test is None else ("val", "train")
    fixed = [index[g] for g in locked_test] if locked_test is not None else []
    rng = np.random.default_rng(seed)
    best: tuple[float, dict[str, list[int]]] | None = None
    for _ in range(n_trials):
        assign: dict[str, list[int]] = {name: [] for name in SPLITS}
        assign["test"] = list(fixed)
        filled = {name: 0.0 for name in SPLITS}
        filled["test"] = stats_game[fixed, 0].sum() if fixed else 0.0
        target_idx = 0
        for c in rng.permutation(len(components)):
            while (
                order_names[target_idx] != "train"
                and filled[order_names[target_idx]] + comp_n[c] / 2
                > ratios[order_names[target_idx]] * total
            ):
                target_idx += 1
            name = order_names[target_idx]
            assign[name].extend(comp_idx[c])
            filled[name] += comp_n[c]
        if any(not assign[name] for name in SPLITS):
            continue
        score = _score(assign, stats_game, ratios)
        if best is None or score < best[0]:
            best = (score, assign)
    if best is None:
        raise ValueError("Too few games to form non-empty train, val and test splits")
    games = {name: tuple(sorted(profile.index[i] for i in idx)) for name, idx in best[1].items()}
    return Split(games=games, manifest_sha256=manifest_sha256, seed=seed)


def split_counts(manifest: pd.DataFrame, split: Split) -> dict[str, Any]:
    """Per-split counts by decision, source, crew class and missing severity."""
    part = split.assign(manifest)
    out: dict[str, Any] = {}
    for name in SPLITS:
        df = manifest[part == name]
        out[name] = {
            "games": len(split.games[name]),
            "images": len(df),
            "positives": int(df["quality_issue"].sum()),
            "positive_rate": round(float(df["quality_issue"].mean()), 4) if len(df) else None,
            "decision": df["decision"].value_counts().sort_index().to_dict(),
            "source": df["source"].value_counts().sort_index().to_dict(),
            "source_by_decision": {
                d: g["source"].value_counts().sort_index().to_dict()
                for d, g in df.groupby("decision")
            },
            "crew_classes": df["crew_classes"].explode().dropna().value_counts()
            .sort_index().to_dict(),
            "severity_missing_positives": int(
                (df["quality_issue"] & df["severity"].isna()).sum()
            ),
        }  # fmt: skip
    return out


def keys_hash(keys: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(keys)).encode()).hexdigest()


def write_split(path: Path, split: Split, counts: dict[str, Any]) -> None:
    write_json(path, {
        "seed": split.seed,
        "manifest_sha256": split.manifest_sha256,
        "games": {k: list(v) for k, v in split.games.items()},
        "counts": counts,
    })  # fmt: skip


def read_split(path: Path) -> Split:
    raw = json.loads(path.read_text())
    games = {k: tuple(v) for k, v in raw["games"].items()}
    return Split(games=games, manifest_sha256=raw["manifest_sha256"], seed=raw["seed"])


def read_json_games(lock_path: Path) -> list[str]:
    return list(json.loads(lock_path.read_text())["test_games"])


def write_lock(path: Path, split: Split, manifest: pd.DataFrame, split_file: Path) -> None:
    if path.exists():
        raise SplitLockError(f"Refusing to overwrite the locked test set: {path}")
    keys = sorted(manifest.loc[split.assign(manifest) == "test", "key"])
    write_json(path, {
        "test_games": list(split.games["test"]),
        "test_keys": keys,
        "test_keys_sha256": keys_hash(keys),
        "manifest_sha256": split.manifest_sha256,
        "seed": split.seed,
        "split_file": str(split_file),
        "created_at": datetime.now(UTC).isoformat(),
    })  # fmt: skip


def verify_lock(path: Path, split: Split, manifest: pd.DataFrame) -> dict[str, Any]:
    """Assert the split and current manifest reproduce the locked test set exactly."""
    lock = json.loads(path.read_text())
    if tuple(sorted(lock["test_games"])) != tuple(sorted(split.games["test"])):
        raise SplitLockError("Split test games differ from LOCKED_TEST.json")
    keys = sorted(manifest.loc[manifest["game_id"].isin(lock["test_games"]), "key"])
    if keys_hash(keys) != lock["test_keys_sha256"]:
        raise SplitLockError(
            "Test images in the current manifest differ from LOCKED_TEST.json "
            "(labels or files changed). Investigate before evaluating."
        )
    return lock


def check_no_leakage(manifest: pd.DataFrame, split: Split) -> None:
    """Every game is in exactly one split and no identical image crosses splits."""
    seen: dict[str, str] = {}
    for name, games in split.games.items():
        for g in games:
            if g in seen:
                raise SplitLockError(f"Game {g} is in both {seen[g]} and {name}")
            seen[g] = name
    missing = set(manifest["game_id"]) - set(seen)
    if missing:
        raise SplitLockError(f"{len(missing)} manifest games are not assigned to a split")
    part = split.assign(manifest)
    crossing = manifest.assign(part=part).groupby("image_sha256")["part"].nunique()
    if (crossing > 1).any():
        raise SplitLockError(f"{int((crossing > 1).sum())} identical images cross splits")
