"""Publication-style Wuhan layout maps from merged-review-<arm>.json（按设施类型分图）。

Run from project/: python scripts/chapter6/plot_city_maps.py --run-id quota-citywide-20261126
Exports PNG and PDF to outputs/experiments/<run-id>/figures/.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Patch
from pyproj import Transformer

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from synplan.reporting.cartography import (MAP_CRS, INK, BOUNDARY, INNER, LAND,
    add_north_arrow, add_scale_bar, cn_font, map_extent, plot_outer_exteriors,
    set_map_fonts)

TYPE_STYLE = {"小学": {"color": "#d66b47", "label": "小学"},
              "基层医疗卫生机构": {"color": "#3b7a8c", "label": "基层医疗卫生机构"},
              "幼儿园": {"color": "#7a9a5e", "label": "幼儿园"},
              "初中": {"color": "#8a6fb0", "label": "初中"},
              "高中": {"color": "#b55d7e", "label": "高中"}}


def _new_points(result: dict) -> list[tuple[float, float]]:
    points = []
    for q in result.get("new_points") or []:
        coordinates = q.get("coordinates") or [None, None]
        lon, lat = q.get("lon", coordinates[0]), q.get("lat", coordinates[1])
        if lon is not None and lat is not None:
            points.append((float(lon), float(lat)))
    return points


def draw_type_map(boundaries, result: dict, arm: str, out: Path) -> None:
    ftype = result["facility_type"]
    style = TYPE_STYLE.get(ftype, {"color": "#d66b47", "label": ftype})
    color, type_label = style["color"], style["label"]
    points = _new_points(result)
    set_map_fonts()
    projected = boundaries.to_crs(MAP_CRS)
    transformer = Transformer.from_crs("EPSG:4326", MAP_CRS, always_xy=True)
    xs, ys = zip(*(transformer.transform(x, y) for x, y in points)) if points else ([], [])
    fig = plt.figure(figsize=(8.6, 8.9))
    ax = fig.add_axes([.02, .045, .96, .90])
    legend_ax = fig.add_axes([.66, .12, .32, .16])
    legend_ax.set_axis_off()
    projected.plot(ax=ax, color=LAND, edgecolor=INNER, linewidth=.25, zorder=1)
    plot_outer_exteriors(ax, projected.geometry.union_all(),
                         color=BOUNDARY, linewidth=1.05, zorder=2)
    if points:
        ax.scatter(xs, ys, s=26, c=color, edgecolors="white",
                   linewidths=.55, alpha=.92, zorder=3)
    map_extent(ax, projected.total_bounds, side_pad=.025, bottom_pad=.08, top_pad=.02)
    fig.text(.5, .968, f"武汉市{type_label}{arm}组拟建点位分布",
             ha="center", fontproperties=FontProperties(family='SimSun', size=15.5, weight='bold'), color=INK)
    add_north_arrow(ax, x=.90, y=.90, size=.12)
    handles = [
        Line2D([], [], marker="o", linestyle="", markerfacecolor=color,
               markeredgecolor="white", markeredgewidth=.6, markersize=9.5,
               label=f"拟建点位（{len(points)} 处）"),
        Patch(facecolor=LAND, edgecolor=BOUNDARY, linewidth=1.0, label="市域边界"),
        Line2D([], [], color=INNER, lw=1.0, label="街道边界"),
    ]
    legend_ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(0, 1.0),
                     frameon=False, prop=FontProperties(family='SimSun', size=11), handlelength=1.5,
                     borderaxespad=0, labelspacing=.9)
    add_scale_bar(ax, x=.09, y=.055, target_fraction=.23)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=300, facecolor="white")
    fig.savefig(out.with_suffix(".pdf"), facecolor="white")
    plt.close(fig)


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--arms", default="A0,A1,A2,A3")
    args = ap.parse_args()
    run_dir = Path("outputs/experiments") / args.run_id
    from synplan.db.postgis_client import PostGISClient
    with PostGISClient() as client:
        boundaries = client.gdf("SELECT district_name, geom FROM data.data_boundaries")
    for arm in args.arms.split(","):
        source = run_dir / f"merged-review-{arm}.json"
        if not source.exists():
            print("skip", arm, "(no merged review)")
            continue
        review = json.loads(source.read_text(encoding="utf-8"))
        for result in review.get("results", []):
            ftype = result["facility_type"]
            out = run_dir / "figures" / f"city_layout_{arm}_{ftype}.png"
            draw_type_map(boundaries, result, arm, out)
            print("saved", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
