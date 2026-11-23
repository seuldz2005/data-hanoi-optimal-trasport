import runpy
from pathlib import Path

import geopandas as gpd
from shapely.geometry import box


def test_case2_overlay_uses_ccdv_cells(tmp_path):
    build_overlay = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/make_map.py"))["case2_grid_overlay"]
    density = tmp_path / "density.csv"
    density.write_text("commune_id,children_5_14\ncommune,120\n", encoding="utf-8")
    boundaries = gpd.GeoDataFrame(
        {"commune_id": ["commune"]}, geometry=[box(580000, 2320000, 580500, 2320500)], crs=32648,
    )

    overlay = build_overlay(boundaries, density)
    features = overlay.data["features"]
    assert overlay.layer_name == "MAP-2: Ô lưới CCDV · 250 m"
    assert not overlay.show
    assert {f["properties"]["cell"] for f in features} == {f"commune_g{x}_{y}" for x in (0, 1) for y in (0, 1)}
    assert [f["properties"]["children"] for f in features] == [30.0] * 4
    assert all(100 < f["geometry"]["coordinates"][0][0][0] < 110 for f in features)
