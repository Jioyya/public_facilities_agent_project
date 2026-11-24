"""Publication-style Wuhan layout maps from merged-review-<arm>.json.

Run from project/: python scripts/plot_city_maps.py --run-id wuhan-formal-v1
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
from matplotlib.patches import Patch
from pyproj import Transformer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from synplan.reporting.cartography import (MAP_CRS, INK, BOUNDARY, INNER, LAND,
    add_north_arrow, add_scale_bar, cn_font, map_extent, set_map_fonts)

POINT_COLOR = "#d66b47"

def _new_points(review: dict) -> list[tuple[float,float]]:
    points = []
    for result in review.get("results", []):
        for q in result.get("new_points") or []:
            coordinates = q.get("coordinates") or [None,None]
            lon,lat = q.get("lon",coordinates[0]),q.get("lat",coordinates[1])
            if lon is not None and lat is not None:
                points.append((float(lon),float(lat)))
    return points

def draw_city_map(boundaries, review: dict, arm: str, out: Path) -> None:
    set_map_fonts()
    projected = boundaries.to_crs(MAP_CRS)
    points = _new_points(review)
    transformer = Transformer.from_crs("EPSG:4326",MAP_CRS,always_xy=True)
    xs,ys = zip(*(transformer.transform(x,y) for x,y in points)) if points else ([],[])
    fig = plt.figure(figsize=(8.0,8.5))
    ax = fig.add_axes([.02,.035,.96,.91])
    legend_ax = fig.add_axes([.76,.12,.22,.15])
    legend_ax.set_axis_off()
    projected.plot(ax=ax,color=LAND,edgecolor=INNER,linewidth=.25,zorder=1)
    projected.dissolve().boundary.plot(ax=ax,color=BOUNDARY,linewidth=.85,zorder=2)
    if points:
        ax.scatter(xs,ys,s=5.2,c=POINT_COLOR,linewidths=0,alpha=.83,
                   rasterized=True,zorder=3)
    map_extent(ax,projected.total_bounds,side_pad=.025,bottom_pad=.08,top_pad=.02)
    fig.text(.045,.965,f"武汉市公共服务设施拟建点位分布（{arm}）",
             fontproperties=cn_font(15,True),color=INK)
    add_north_arrow(ax,x=.90,y=.88,size=.09)
    legend_ax.text(.02,.95,"图例",fontproperties=cn_font(11,True),
                   color=INK,transform=legend_ax.transAxes)
    handles = [
        Line2D([],[],marker="o",linestyle="",markerfacecolor=POINT_COLOR,
               markeredgecolor="none",markersize=5.5,label=f"拟建设施（{len(points):,} 处）"),
        Patch(facecolor=LAND,edgecolor=BOUNDARY,linewidth=.7,label="市域边界"),
        Line2D([],[],color=INNER,lw=.8,label="街道边界"),
    ]
    legend_ax.legend(handles=handles,loc="upper left",bbox_to_anchor=(.02,.82),
                     frameon=False,prop=cn_font(8.5),handlelength=1.4,
                     borderaxespad=0,labelspacing=.8)
    add_scale_bar(ax,x=.05,y=.025,target_fraction=.20)
    out.parent.mkdir(parents=True,exist_ok=True)
    fig.savefig(out,dpi=300,facecolor="white")
    fig.savefig(out.with_suffix(".pdf"),facecolor="white")
    plt.close(fig)

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id",required=True)
    ap.add_argument("--arms",default="A0,A1,A2,A3")
    args = ap.parse_args()
    run_dir = Path("outputs/experiments") / args.run_id
    from synplan.db.postgis_client import PostGISClient
    with PostGISClient() as client:
        boundaries = client.gdf("SELECT district_name, geom FROM data.data_boundaries")
    for arm in args.arms.split(","):
        source = run_dir / f"merged-review-{arm}.json"
        if not source.exists():
            print("skip",arm,"(no merged review)")
            continue
        review = json.loads(source.read_text(encoding="utf-8"))
        out = run_dir / "figures" / f"city_layout_{arm}.png"
        draw_city_map(boundaries,review,arm,out)
        print("saved",out)
    return 0

if __name__ == "__main__":
    sys.exit(main())
