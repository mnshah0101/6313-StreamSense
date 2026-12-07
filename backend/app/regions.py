"""Where in the frame a heat map puts the defect signal, in words and numbers.

Computed from the stored heat-map grid (rows x cols tiles, higher = stronger defect signal), so
every existing heat map gets descriptors without re-running the model. The frame is split into
a 3 x 3 grid of named zones (top left ... bottom right); each tile's signal is shared out to the
zones it overlaps, by area, so the 4 x 6 occlusion grid and the dummy grid both map cleanly.

These describe the model's signal, not a validated defect location: heat maps have not been
checked against labeled regions yet. Negative occlusion values (hiding the tile made the frame
look *worse*) carry no location signal and are clipped to zero.
"""

from typing import Any

import numpy as np

ROWS = ("top", "middle", "bottom")
COLS = ("left", "center", "right")
ZONES = tuple(f"{r}-{c}" for r in ROWS for c in COLS)

# Share of the frame covered by "hot" tiles (>= half the peak): at most LOCALIZED is a small,
# local defect; above WIDESPREAD most of the frame carries the signal.
HOT = 0.5
LOCALIZED = 0.15
WIDESPREAD = 0.4
# A zone is named only if it holds at least this share of the signal (an even spread gives each
# zone 1/9 = 0.11). Below it the signal has no single zone: naming one would be a tie-break.
MIN_ZONE_SHARE = 0.2


def zone_label(zone: str) -> str:
    return "center" if zone == "middle-center" else zone.replace("-", " ")


def _clean(grid: Any) -> np.ndarray | None:
    try:
        g = np.asarray(grid, dtype=np.float64)
    except (TypeError, ValueError):
        return None
    if g.ndim != 2 or g.size == 0 or not np.all(np.isfinite(g)):
        return None
    g = np.clip(g, 0, None)
    return g if g.max() > 0 else None


def _overlap(i: int, n: int, k: int) -> np.ndarray:
    """Fraction of tile i (of n) that falls in each of k equal bands."""
    lo, hi = i / n, (i + 1) / n
    return np.array([max(0.0, min(hi, (j + 1) / k) - max(lo, j / k)) * n for j in range(k)])


def zone_shares(grid: Any) -> list[list[float]] | None:
    """3 x 3 share of the total signal per zone (sums to 1), or None if there is no signal."""
    g = _clean(grid)
    if g is None:
        return None
    rows, cols = g.shape
    out = np.zeros((3, 3))
    for r in range(rows):
        fy = _overlap(r, rows, 3)
        for c in range(cols):
            out += g[r, c] * np.outer(fy, _overlap(c, cols, 3))
    out /= out.sum()
    return np.round(out, 4).tolist()


def describe(grid: Any) -> dict[str, Any] | None:
    """Descriptors for one heat map: dominant zone (None if no zone stands out), its share,
    hot-area coverage, centroid, and an extent word (localized / partial / widespread).
    None when the grid has no signal."""
    g = _clean(grid)
    if g is None:
        return None
    shares = np.array(zone_shares(g))
    zi = int(shares.argmax())
    rows, cols = g.shape
    ys = (np.arange(rows) + 0.5) / rows
    xs = (np.arange(cols) + 0.5) / cols
    w = g / g.sum()
    coverage = float((g >= HOT * g.max()).mean())
    extent = (
        "localized"
        if coverage <= LOCALIZED
        else "widespread"
        if coverage > WIDESPREAD
        else "partial"
    )
    share = float(shares.flat[zi])
    zone = ZONES[zi] if share >= MIN_ZONE_SHARE else None
    return {
        "zone": zone,
        "zone_label": zone_label(zone) if zone else "no single zone",
        "zone_share": round(share, 4),
        "coverage": round(coverage, 4),
        "extent": extent,
        "centroid": {
            "x": round(float((w.sum(axis=0) * xs).sum()), 4),
            "y": round(float((w.sum(axis=1) * ys).sum()), 4),
        },
        "zone_shares": shares.round(4).tolist(),
    }


def summarize(items: list[tuple[str | None, Any]]) -> dict[str, Any]:
    """Per-match distribution from (defect_type, grid) pairs of available heat maps: how many
    frames have their dominant zone in each zone (no_zone: none stands out), the mean signal
    share per zone, and extents; overall and per defect type."""

    def block(grids: list[Any]) -> dict[str, Any]:
        ds = [d for d in (describe(x) for x in grids) if d is not None]
        counts = np.zeros((3, 3), dtype=int)
        for d in ds:
            if d["zone"] is not None:
                i = ZONES.index(d["zone"])
                counts[i // 3, i % 3] += 1
        mean = np.mean([d["zone_shares"] for d in ds], axis=0) if ds else np.zeros((3, 3))
        extents = {
            k: sum(d["extent"] == k for d in ds) for k in ("localized", "partial", "widespread")
        }
        return {
            "frames": len(ds),
            "zone_counts": counts.tolist(),
            "no_zone": sum(d["zone"] is None for d in ds),
            "mean_shares": np.round(mean, 4).tolist(),
            "extents": extents,
        }

    by_defect: dict[str, list[Any]] = {}
    for defect, grid in items:
        by_defect.setdefault(defect or "Unknown", []).append(grid)
    return {
        **block([g for _, g in items]),
        "by_defect": {k: block(v) for k, v in sorted(by_defect.items())},
    }
