"""Heat-map region descriptors (app/regions.py) and the per-match distribution endpoint."""

import numpy as np
import pytest

from app.regions import ZONES, describe, summarize, zone_shares

from .conftest import analyze, mp4
from .test_api import run_all


def grid_with(rows=4, cols=6, hot=(), base=0.0):
    g = np.full((rows, cols), base)
    for r, c in hot:
        g[r, c] = 1.0
    return g.tolist()


def test_single_hot_tile_is_localized_in_its_zone():
    d = describe(grid_with(hot=[(0, 0)]))  # top-left tile of a 4 x 6 grid
    assert d["zone"] == "top-left" and d["zone_label"] == "top left"
    assert d["extent"] == "localized" and d["coverage"] == pytest.approx(1 / 24, abs=1e-3)
    assert d["zone_share"] == 1.0  # the tile lies entirely inside the top-left third
    assert d["centroid"]["x"] < 0.15 and d["centroid"]["y"] < 0.15


def test_bottom_right_and_center_names():
    assert describe(grid_with(hot=[(3, 5)]))["zone"] == "bottom-right"
    d = describe(grid_with(rows=3, cols=3, hot=[(1, 1)]))
    assert d["zone"] == "middle-center" and d["zone_label"] == "center"


def test_uniform_signal_is_widespread_and_names_no_zone():
    d = describe(grid_with(base=1.0))
    assert d["extent"] == "widespread" and d["coverage"] == 1.0
    assert d["zone"] is None and d["zone_label"] == "no single zone"  # not a tie-break winner
    assert np.allclose(d["zone_shares"], 1 / 9, atol=1e-3)
    assert d["centroid"] == {"x": 0.5, "y": 0.5}


def test_tiles_straddling_zones_are_split_by_area():
    # 4 rows -> 3 bands: tile row 1 spans 0.25..0.5, i.e. 1/3 in the top band, 2/3 in the middle.
    shares = np.array(zone_shares(grid_with(hot=[(1, 0)])))
    assert shares.sum() == pytest.approx(1.0)
    assert shares[0, 0] == pytest.approx(1 / 3, abs=1e-3)
    assert shares[1, 0] == pytest.approx(2 / 3, abs=1e-3)


def test_negative_occlusion_drops_carry_no_location():
    g = grid_with(base=-0.5)
    assert describe(g) is None and zone_shares(g) is None  # no positive signal at all
    g[2][4] = 0.8
    assert describe(g)["extent"] == "localized"  # negatives clipped, not counted as hot


@pytest.mark.parametrize("bad", [None, [], [[]], "x", [[1, float("nan")]], [1, 2, 3]])
def test_bad_grids_are_ignored(bad):
    assert describe(bad) is None


def test_summary_counts_dominant_zones_per_defect():
    items = [
        ("Blur", grid_with(hot=[(0, 0)])),
        ("Blur", grid_with(hot=[(0, 1)])),
        ("Stitching", grid_with(hot=[(3, 5)])),
        ("Blur", grid_with(base=-1.0)),  # no signal: not counted anywhere
        ("Blur", grid_with(base=1.0)),  # even signal: counted, but in no zone
    ]
    s = summarize(items)
    assert s["frames"] == 4 and s["no_zone"] == 1
    assert np.array(s["zone_counts"]).sum() == 3
    assert s["zone_counts"][0][0] == 2 and s["zone_counts"][2][2] == 1
    assert s["by_defect"]["Blur"]["frames"] == 3 and s["by_defect"]["Stitching"]["frames"] == 1
    assert s["by_defect"]["Blur"]["no_zone"] == 1
    assert s["extents"]["localized"] == 3 and s["extents"]["widespread"] == 1
    assert np.array(s["mean_shares"]).sum() == pytest.approx(1.0, abs=1e-3)
    assert summarize([])["frames"] == 0


# ---- API -----------------------------------------------------------------------------------


def test_frames_alerts_and_match_regions_agree(client, worker, tmp_path):
    r = analyze(client, mp4(tmp_path / "m.mp4", seconds=20, size=(640, 360), black_sec=4))
    gid = r.json()["game"]["id"]
    run_all(worker)
    frames = client.get(f"/games/{gid}/frames").json()
    flagged = [f for f in frames if f["qualityIssue"]]
    with_map = [f for f in flagged if f["heatmap"]["status"] == "available"]
    assert with_map, "the dummy backend localizes blurry frames"
    for f in with_map:
        reg = f["heatmap"]["regions"]
        assert (reg["zone"] is None or reg["zone"] in ZONES) and reg["extent"] in (
            "localized",
            "partial",
            "widespread",
        )
        assert np.array(reg["zoneShares"]).sum() == pytest.approx(1.0, abs=1e-3)
    for f in frames:
        if f["heatmap"]["status"] != "available":
            assert f["heatmap"]["regions"] is None  # no heat map, no descriptor

    s = client.get(f"/games/{gid}/regions").json()
    assert s["flaggedFrames"] == len(flagged)
    assert sum(s["heatmapStatus"].values()) == len(flagged)
    assert s["heatmapStatus"]["available"] == len(with_map) == s["frames"]
    assert np.array(s["zoneCounts"]).sum() + s["noZone"] == len(with_map)
    assert s["methods"] == ["dummy_low_detail"]
    by_zone = {}
    for f in with_map:
        if f["heatmap"]["regions"]["zone"] is None:
            continue
        z = ZONES.index(f["heatmap"]["regions"]["zone"])
        by_zone[z] = by_zone.get(z, 0) + 1
    for z, n in by_zone.items():
        assert s["zoneCounts"][z // 3][z % 3] == n

    # Each alert carries its frame's zone (or none if that frame has no heat map).
    zone_at = {f["index"]: (f["heatmap"]["regions"] or {}).get("zone") for f in frames}
    alerts = client.get("/alerts", params={"game_id": gid}).json()
    assert alerts
    for a in alerts:
        assert a["zone"] == zone_at[a["frameIndex"]]
        assert client.get(f"/alerts/{a['id']}").json()["zone"] == a["zone"]


def test_regions_unknown_game_and_empty_game(client):
    r = client.get("/games/nope/regions")
    assert r.status_code == 404 and r.json()["error"]["code"] == "game_not_found"
    g = client.post("/games", json={"home": "A", "away": "B", "sport": "S", "date": "2026-11-15"})
    s = client.get(f"/games/{g.json()['id']}/regions").json()
    assert s["flaggedFrames"] == 0 and s["frames"] == 0 and s["byDefect"] == {}
