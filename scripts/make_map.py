"""DEMO: allocation simulation + interactive HTML map.

Runs a greedy capacity-constrained assignment (children -> facilities)
using SYNTHETIC capacities (clearly labeled), then renders an interactive
folium map: commune choropleth (under-5 population), candidate-site
markers (health facilities + school candidates, sized by synthetic
capacity, colored per type/class), and assignment lines.

This is a data-usability DEMO, not the research OT solver.
Never present the synthetic capacities or this demo's allocation as real.
No site (health facility or school) is a verified vaccination location.

Usage:
    python scripts/make_map.py  # requires local OSRM, car profile
    python scripts/make_map.py --haversine
Output:
    data/processed/case1/allocation_demo.csv
    data/processed/case1/allocation_map.html
"""

from __future__ import annotations

import argparse
import json
import sys
from html import escape
from pathlib import Path

import folium
from folium.utilities import JsCode
import geopandas as gpd
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hanoi_ot.capacity import load_site_capacities  # noqa: E402
from hanoi_ot.ccdv_cui2021 import build_grid_units  # noqa: E402
from hanoi_ot.config import REPO_ROOT, get_logger, output_path  # noqa: E402
from hanoi_ot.map_style import capacity_radius, facility_color, FACILITY_TYPE_COLORS  # noqa: E402

log = get_logger("demo_map")

PROCESSED = REPO_ROOT / "data" / "processed"


def case2_grid_overlay(boundaries: gpd.GeoDataFrame, density_path: Path) -> folium.GeoJson:
    density = pd.read_csv(density_path).set_index("commune_id")["children_5_14"]
    communes = boundaries.to_crs(32648).join(density, on="commune_id", validate="one_to_one")
    if communes["children_5_14"].isna().any():
        raise ValueError("Case 2 population estimates are missing for some communes")
    cells = build_grid_units(communes, cell_size_m=500.0)
    grid = gpd.GeoDataFrame(
        {"cell": [c.unit_id for c in cells], "children": [round(c.population, 1) for c in cells]},
        geometry=[c.geometry for c in cells], crs=communes.crs,
    ).to_crs(4326)
    return folium.GeoJson(
        grid.to_json(drop_id=True), name="MAP-2: Ô lưới CCDV · 500 m", show=False,
        renderer=JsCode("L.canvas()"),
        style_function=lambda _: {"color": "#0369a1", "weight": 1, "fillOpacity": 0.07},
        tooltip=folium.GeoJsonTooltip(fields=["cell", "children"], aliases=["Mã ô:", "Trẻ 5–14 tuổi (ước tính):"]),
    )


def greedy_assignment(
    x: pd.Series, D: pd.DataFrame, y: pd.Series
) -> pd.DataFrame:
    """Greedy capacity-constrained assignment (mass-splitting allowed).

    Processes all (commune, facility) pairs by ascending distance; assigns
    min(remaining children, remaining capacity) to each pair. A simple
    heuristic demo of the structure the OT solver will formalize.

    Args:
        x: children per commune (index = commune_id).
        D: distance matrix (km).
        y: capacity per facility (index = facility_id).

    Returns:
        DataFrame: commune_id, facility_id, children_assigned, distance_km.
    """
    rem_x = x.astype(float).copy()
    rem_y = y.astype(float).copy()
    pairs = (
        D.stack()
        .rename("distance_km")
        .reset_index()
        .rename(columns={"level_0": "commune_id", "level_1": "facility_id"})
        .sort_values("distance_km")
    )
    out = []
    for r in pairs.itertuples(index=False):
        take = min(rem_x[r.commune_id], rem_y[r.facility_id])
        if take > 0:
            rem_x[r.commune_id] -= take
            rem_y[r.facility_id] -= take
            out.append((r.commune_id, r.facility_id, take, r.distance_km))
    alloc = pd.DataFrame(
        out, columns=["commune_id", "facility_id", "children_assigned", "distance_km"]
    )
    log.info(
        "Greedy demo: %d assignment pairs, unassigned children = %.0f",
        len(alloc), rem_x.sum(),
    )
    return alloc


def main(osrm_url: str | None = "http://127.0.0.1:5000") -> int:
    """Run the demo: assignment + map. Returns exit code."""
    pop = pd.read_csv(PROCESSED / "case1" / "population.csv")
    fac = pd.read_csv(PROCESSED / "case1" / "facilities.csv")
    fac["facility_name"] = fac["facility_name"].fillna("Unnamed facility").map(lambda v: escape(str(v)))
    # School candidates (Case 2 education export) render as ONE
    # distinguishable class: a single cyan "school candidate" layer and
    # color, granular OSM type (school/kindergarten/...) kept in tooltips.
    school_mask = (
        fac["site_class"].eq("school")
        if "site_class" in fac.columns
        else pd.Series(False, index=fac.index)
    )
    fac["layer_key"] = np.where(
        school_mask, "school", fac["facility_type"].fillna("Unknown")
    )
    n_school = int(school_mask.sum())
    D = pd.read_csv(PROCESSED / "case1" / "distance_matrix.csv", index_col="commune_id") if osrm_url is None else None
    boundaries = gpd.read_file(PROCESSED / "hanoi_boundaries.geojson")
    road = osrm_url is not None
    if road:
        from hanoi_ot.road_routes import build_road_distance_matrix, route_coordinates
        D = build_road_distance_matrix(pop, fac, osrm_url)
    distance_label = "OSRM road distance (car profile; not validated for motorcycles)" if road else "straight-line distance"

    x = pop.set_index("commune_id")["children_under_5"]
    # Whole children in, whole children out: the demo refuses fractional
    # demand (regenerate + integerize via the export script).
    if not (x % 1 == 0).all():
        raise ValueError(
            "population.csv has fractional children_under_5 — run "
            "scripts/export_integer_population.py before building the map"
        )
    # Capacities come from sites_capacity.csv: integer, synthetic, labeled.
    # Single source of truth — the export script owns the values, not this map.
    fac["facility_id"] = fac["facility_id"].astype(str)
    y = load_site_capacities(PROCESSED / "case1" / "sites_capacity.csv")
    fac["capacity"] = fac["facility_id"].map(y)
    if fac["capacity"].isna().any():
        raise ValueError(
            "sites_capacity.csv is missing capacity for facilities present in facilities.csv"
        )

    alloc = greedy_assignment(x, D, y)
    # Integer demand + integer capacity => the greedy takes whole floats.
    # Keep them whole in the CSV (no "1836.0" churn); stay float if a
    # fractional input ever slips through.
    if not (alloc["children_assigned"] % 1 == 0).all():
        raise ValueError(
            "greedy assignment produced fractional children_assigned; "
            "demand and capacity must both be whole children"
        )
    alloc["children_assigned"] = alloc["children_assigned"].astype("int64")
    # Fetch every allocated route before replacing any existing output.
    routes = {}
    if road:
        origins = pop.set_index("commune_id")
        destinations = fac.assign(facility_id=fac.facility_id.astype(str)).set_index("facility_id")
        for r in alloc.itertuples(index=False):
            c, f = origins.loc[r.commune_id], destinations.loc[r.facility_id]
            routes[r.commune_id, r.facility_id] = route_coordinates(
                c.centroid_lat, c.centroid_lon, f.latitude, f.longitude, osrm_url
            )

    # Per-facility load + per-commune primary facility (largest share).
    load = alloc.groupby("facility_id")["children_assigned"].sum()
    primary = (
        alloc.sort_values("children_assigned", ascending=False)
        .drop_duplicates("commune_id")
        .set_index("commune_id")["facility_id"]
    )
    fac["assigned_load"] = fac["facility_id"].map(load).fillna(0.0)
    pop["primary_facility"] = pop["commune_id"].map(primary)

    fac_gdf = gpd.GeoDataFrame(
        fac, geometry=gpd.points_from_xy(fac.longitude, fac.latitude), crs="EPSG:4326"
    )
    bnd = boundaries.merge(pop[["commune_id", "children_under_5", "primary_facility"]], on="commune_id")
    # Browser map needs display geometry, not survey-level vertex density.
    bnd["geometry"] = bnd.geometry.simplify(0.0003, preserve_topology=True)

    # Fit the actual Hanoi boundary instead of using a guessed centre/zoom.
    min_lon, min_lat, max_lon, max_lat = bnd.total_bounds
    hanoi_bounds = [[min_lat, min_lon], [max_lat, max_lon]]
    # Public OpenStreetMap tiles require no API key.
    m = folium.Map(
        tiles=None,
        control_scale=True,
        max_bounds=True,
        min_zoom=8,
    )
    folium.TileLayer(
        tiles="https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        attr='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
        name="OpenStreetMap base map",
        max_zoom=19,
    ).add_to(m)
    m.fit_bounds(hanoi_bounds, padding=(12, 12))
    m.options["maxBounds"] = hanoi_bounds
    m.options["maxBoundsViscosity"] = 1.0

    # Independent overlays let users filter each information class.
    # Use prefixes to group visually in the layer control
    population_layer = folium.FeatureGroup(
        name="MAP-1: Population under age 5 (2020)", show=True
    ).add_to(m)
    centroid_layer = folium.FeatureGroup(
        name="MAP-1: Commune centroids", show=False
    ).add_to(m)

    # Choropleth: under-5 population per commune.
    ch = folium.Choropleth(
        geo_data=bnd.to_json(),
        data=pop,
        columns=["commune_id", "children_under_5"],
        key_on="feature.properties.commune_id",
        fill_color="YlOrRd",
        fill_opacity=0.6,
        line_opacity=0.3,
        legend_name="Children under 5 (Meta HRSL 2020, estimated)",
    )
    ch.geojson.add_to(population_layer)
    ch.color_scale.add_to(m)
    ch.geojson.add_child(
        folium.GeoJsonTooltip(
            ["commune_name", "children_under_5", "primary_facility"],
            aliases=["Commune", "Estimated children under 5", "Primary facility (simulation)"],
            localize=True,
            sticky=False,
        )
    )

    # Independent outlines survive when the population choropleth is hidden.
    folium.GeoJson(
        bnd[["commune_id", "commune_name", "geometry"]].to_json(),
        name="Ranh giới xã/phường (GADM 4.1)",
        show=True,
        style_function=lambda _: {
            "color": "#334155", "weight": 1.2, "opacity": 0.85,
            "fill": False, "fillOpacity": 0,
        },
        tooltip=folium.GeoJsonTooltip(
            ["commune_name"], aliases=["Xã/phường (ranh lịch sử GADM 4.1)"],
            sticky=False,
        ),
    ).add_to(m)

    # Commune centroids are optional because 584 labels would clutter the map.
    for r in pop.itertuples(index=False):
        folium.CircleMarker(
            [r.centroid_lat, r.centroid_lon], radius=2, weight=1,
            color="#555", fill=True, fill_opacity=0.7,
            tooltip=f"{r.commune_name}: {r.children_under_5:,.0f} children under 5",
        ).add_to(centroid_layer)

    route_layers = {}
    for is_primary in (True, False):
        for band in ("Under 5 km", "5 to under 10 km", "10 km or more"):
            label = "primary" if is_primary else "secondary"
            route_layers[is_primary, band] = folium.FeatureGroup(
                name=f"MAP-1: Route {label} · {band} ({distance_label})", show=False
            ).add_to(m)

    # Assignment lines: commune centroid -> facility.
    pts = pop.set_index("commune_id")[["centroid_lat", "centroid_lon"]]
    fac_xy = fac_gdf.set_index("facility_id")[["latitude", "longitude"]]
    for r in alloc.itertuples(index=False):
        is_primary = primary.get(r.commune_id) == r.facility_id
        band = "Under 5 km" if r.distance_km < 5 else "5 to under 10 km" if r.distance_km < 10 else "10 km or more"
        c = pts.loc[r.commune_id]
        f = fac_xy.loc[r.facility_id]
        folium.PolyLine(
            routes[r.commune_id, r.facility_id] if road else [[c.centroid_lat, c.centroid_lon], [f.latitude, f.longitude]],
            weight=1.5, color="#3182bd" if is_primary else "#ac5316", opacity=0.6,
            tooltip=f"{r.commune_id} → {r.facility_id}: {r.children_assigned:,.0f} children; {r.distance_km:.1f} km ({distance_label})",
        ).add_to(route_layers[is_primary, band])

    # One switch per health facility type plus one for school candidates.
    facility_layers = {}
    for layer_key in sorted(fac_gdf["layer_key"].unique()):
        label = "school candidate (unverified)" if layer_key == "school" else layer_key
        facility_layers[layer_key] = folium.FeatureGroup(
            name=f"MAP-1: Facility — {label}", show=True
        ).add_to(m)

    # Facility markers: sized by synthetic capacity, colored by type/class.
    for r in fac_gdf.itertuples(index=False):
        facility_type = r.facility_type if pd.notna(r.facility_type) else "Unknown"
        school_line = (
            "<br>Trường học — ứng viên tiêm chủng (chưa thẩm định)"
            if r.layer_key == "school" else ""
        )
        folium.CircleMarker(
            [r.latitude, r.longitude],
            # Area proportional to synthetic capacity (radius ~ sqrt); floor 3px.
            radius=capacity_radius(r.capacity, fac_gdf["capacity"].max()),
            color=facility_color(r.layer_key),
            fill=True, fill_color=facility_color(r.layer_key), fill_opacity=0.8,
            popup=folium.Popup(
                f"<b>{r.facility_name}</b><br>Loại: {facility_type}"
                f"<br>Mã OSM: {r.facility_id}"
                f"<br>Vaccination site status: candidate (unverified){school_line}"
                f"<br>Simulated capacity: {r.capacity:,.0f}"
                f"<br>Simulated assigned load: {r.assigned_load:,.0f} trẻ"
                "<br><i>Công suất giả lập — không phải số liệu thực tế</i>"
            ),
            tooltip=f"{r.facility_name} ({facility_type})",
        ).add_to(facility_layers[r.layer_key])

    # --- Map 2 (Case 2): CCDV grid, sampled children and schools. ---
    case2_grid_overlay(boundaries, PROCESSED / "case2" / "scenario2_commune_density.csv").add_to(m)
    children_layer = folium.FeatureGroup(
        name="MAP-2: Children aged 5–14 (10,000-point sample, WorldPop 2020)", show=False
    ).add_to(m)
    school_layer = folium.FeatureGroup(
        name=f"MAP-2: Schools ({n_school}, OSM)", show=False
    ).add_to(m)
    children_path = PROCESSED / "case2" / "scenario2_sampled_children.geojson"
    schools_path = PROCESSED / "case2" / "scenario2_education_facilities.csv"
    if children_path.exists():
        folium.GeoJson(
            json.dumps(json.load(open(children_path, encoding="utf-8"))),
            marker=folium.CircleMarker(radius=1.5, color="#7a0177", fill=True, fill_opacity=0.6, weight=0.5),
            tooltip="Sampled child location (Monte Carlo estimate, not an observed child)",
        ).add_to(children_layer)
    if schools_path.exists():
        schools = pd.read_csv(schools_path)
        for r in schools.itertuples(index=False):
            folium.CircleMarker(
                [r.latitude, r.longitude], radius=3, color="#238b45",
                fill=True, fill_opacity=0.8, weight=1,
                tooltip=f"{r.facility_name or 'Unnamed school'} ({r.facility_type})",
            ).add_to(school_layer)

    folium.LayerControl(collapsed=False, position="topright").add_to(m)
    title = (
        "HÀ NỘI — Map 1: phân bổ children under 5 đến "
        f"{len(fac) - n_school} cơ sở y tế và {n_school} trường học ứng viên tiêm chủng "
        f"(candidate, chưa thẩm định); Map 2: điểm trẻ 5–14 tuổi và trường học. "
        f"Population: Meta HRSL/WorldPop 2020; boundaries: GADM 2022; facilities: OpenStreetMap; distance: {distance_label}. "
        "The greedy allocation and equal capacities are synthetic, not official OT results. Vaccination services have not been verified."
    )
    m.get_root().html.add_child(
        folium.Element(
            f"<h4 style='position:fixed;top:10px;left:50px;right:340px;z-index:9999;"
            f"margin:0;background:rgba(255,255,255,.94);padding:8px 12px;"
            f"border-radius:4px;font:600 13px/1.35 sans-serif;box-shadow:0 1px 5px #888'>"
            f"{title}</h4>"
        )
    )

    guide = """
    <div style="position:fixed;left:10px;bottom:25px;z-index:9999;width:285px;
      background:rgba(255,255,255,.95);padding:10px 12px;border-radius:5px;
      box-shadow:0 1px 6px #777;font:12px/1.45 sans-serif">
      <b>How to filter layers</b><br>
      1. Use the layer panel in the top-right corner.<br>
      2. <b>Map 1</b> (vaccination): enable population, filter routes by distance, and toggle facility types.<br>
      3. <b>Map 2</b> (schools): enable <b>Ô lưới CCDV · 500 m</b>, sampled children or schools.<br>
      4. Enable commune centroids to inspect route origins.<br>
      Hover for details; click a facility to view its simulated load.
    </div>
    """
    m.get_root().html.add_child(folium.Element(guide))

    # On-map legend: health facility types + school candidates, live counts.
    type_counts = fac_gdf["layer_key"].value_counts()
    legend_rows = "".join(
        f"<div style='margin:3px 0'><span style='display:inline-block;width:11px;height:11px;"
        f"border-radius:6px;background:{FACILITY_TYPE_COLORS[t]};vertical-align:-1px'></span> "
        f"{'school candidate' if t == 'school' else t}: {int(type_counts.get(t, 0))}</div>"
        for t in sorted(FACILITY_TYPE_COLORS)
    )
    legend = f"""
    <div class="facility-legend" style="position:fixed;right:10px;bottom:60px;z-index:9999;width:205px;
      background:rgba(255,255,255,.95);padding:10px 12px;border-radius:5px;
      box-shadow:0 1px 6px #777;font:12px/1.45 sans-serif">
      <b>Ứng viên tiêm chủng theo loại</b><br>
      {legend_rows}
      <div style="margin-top:6px;color:#555;font-size:11px">Loại theo OSM; trường học là
      ứng viên tiêm chủng, chưa thẩm định chức năng tiêm chủng.</div>
    </div>
    """
    m.get_root().html.add_child(folium.Element(legend))

    m.get_root().header.add_child(folium.Element("""<title>Hanoi — Allocation simulation</title><style>
    .leaflet-control-layers {max-height:65vh;overflow:auto;max-width:310px}
    .leaflet-control-layers label {padding:3px 0}
    :focus-visible {outline:3px solid #b75e14}
    @media(max-width:700px){.facility-legend{display:none}}
    @media(max-width:700px) {h4 {left:10px!important;right:10px!important;font-size:11px!important} .leaflet-top {top:145px} .leaflet-control-layers {max-height:40vh;max-width:250px} body>div[style*="bottom:25px"] {display:none}}
    </style>"""))
    out_html = PROCESSED / "case1" / "allocation_map.html"
    # Render fully in memory: never truncate the visible map if rendering fails.
    html = m.get_root().render().replace("<html>", '<html lang="en">')
    if len(html) < 100_000 or "</html>" not in html:
        raise RuntimeError("Generated map HTML is incomplete")
    group_script = (Path(__file__).parent / "assets" / "map_layer_groups.js").read_text(encoding="utf-8")
    html = html.replace("</html>", "<script>\n" + group_script + "\n</script>\n</html>")
    tmp_html = out_html.with_suffix(".html.tmp")
    tmp_html.write_text(html, encoding="utf-8")
    tmp_html.replace(out_html)
    alloc.to_csv(PROCESSED / "case1" / "allocation_demo.csv", index=False)
    if road:
        D.to_csv(PROCESSED / "case1" / "road_distance_matrix.csv", index_label="commune_id")
    log.info("Map -> %s", out_html)
    log.info("Assignment -> %s", PROCESSED / "case1" / "allocation_demo.csv")
    print(f"OPEN: {out_html}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Allocation using local OSRM car road distances")
    parser.add_argument("--osrm-url", default="http://127.0.0.1:5000")
    parser.add_argument("--haversine", action="store_true", help="Explicit geographic baseline, not road routes")
    args = parser.parse_args()
    sys.exit(main(None if args.haversine else args.osrm_url))
