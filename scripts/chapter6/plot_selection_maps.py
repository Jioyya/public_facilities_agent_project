"""市级整理空间分布图：入选点（面积=边际人口）与落选点（按原因着色）。

用法：python scripts/chapter6/plot_selection_maps.py --run-id quota-citywide-20261126 --arms A2,A3
输出：outputs/experiments/<run_id>/figures/selection_map_<arm>_<type>.png/.pdf
配色沿用第六章低饱和学术色系（入选=陶土 #be582f 渐变；落选=灰蓝/灰）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.font_manager import FontProperties
from pyproj import Transformer
from synplan.reporting.cartography import (MAP_CRS, add_north_arrow, add_scale_bar,
                                           map_extent, plot_outer_exteriors)

OUTLIDE = "#343b45"
FACE = "#eef0ef"
EDGE = "#c1c5c5"
SEL_EDGE = "#8a4a22"
REJ_COLORS = {"zero_marginal": "#7d94a8", "min_separation": "#a89a7d", "other": "#b9b9b9"}


def reason_bucket(reason: str) -> str:
    if "zero_marginal" in reason:
        return "zero_marginal"
    if "separation" in reason:
        return "min_separation"
    return "other"


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--arms", default="A2,A3")
    args = ap.parse_args()
    run_dir = Path("outputs/experiments") / args.run_id
    fig_dir = run_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)

    plt.rcParams.update({"font.family": ["SimSun"], "axes.unicode_minus": False,
                         "pdf.fonttype": 42})
    from synplan.db.postgis_client import PostGISClient

    with PostGISClient() as client:
        boundaries = client.gdf("SELECT district_name, geom FROM data.data_boundaries").to_crs(MAP_CRS)
    transform = Transformer.from_crs('EPSG:4326', MAP_CRS, always_xy=True)
    for arm in args.arms.split(","):
        for sel_path in sorted(run_dir.glob(f"citywide-selection-{arm}-*.json")):
            ftype = sel_path.stem.replace(f"citywide-selection-{arm}-", "")
            doc = json.loads(sel_path.read_text(encoding="utf-8"))
            fig, ax = plt.subplots(figsize=(7.2, 8.4))
            boundaries.plot(ax=ax, facecolor=FACE, edgecolor=EDGE, linewidth=.3)
            plot_outer_exteriors(ax, boundaries.geometry.union_all(), color=OUTLIDE, linewidth=.8)
            map_extent(ax, boundaries.total_bounds, side_pad=.04, bottom_pad=.08, top_pad=.04)
            ax.figure.patch.set_facecolor("white")
            max_pop = max((p.get("marginal_pop") or 0) for p in doc["selected"]) or 1.0
            for p in doc["selected"]:
                size = 18 + 140 * (p.get("marginal_pop") or 0) / max_pop
                x, y = transform.transform(p["lon"], p["lat"])
                ax.scatter(x, y, s=size, facecolor="#d98d5f",
                           edgecolor=SEL_EDGE, linewidth=.7, zorder=5)
            for rj in doc.get("rejected", []):
                x, y = transform.transform(rj["lon"], rj["lat"])
                ax.scatter(x, y, s=16, facecolor="white",
                           edgecolor=REJ_COLORS[reason_bucket(rj.get("reason", ""))],
                           linewidth=1.2, zorder=6)
            handles = [
                Line2D([], [], marker="o", linestyle="", markersize=6,
                       markerfacecolor="#d98d5f", markeredgecolor=SEL_EDGE,
                       label="入选点位（面积随边际人口增加）"),
                Line2D([], [], marker="o", linestyle="", markersize=5,
                       markerfacecolor="white", markeredgecolor=REJ_COLORS["zero_marginal"],
                       label="落选·零边际覆盖收益"),
                Line2D([], [], marker="o", linestyle="", markersize=5,
                       markerfacecolor="white", markeredgecolor=REJ_COLORS["min_separation"],
                       label="落选·间距冲突"),
            ]
            ax.legend(handles=handles, loc="lower right", frameon=False,
                      prop=FontProperties(family='SimSun', size=9),
                      borderaxespad=.4, labelspacing=.65)
            ax.set_title(f"武汉市{ftype}新增点位市级整理结果",
                         fontproperties=FontProperties(family='SimSun', size=14, weight='bold'), pad=12)
            add_scale_bar(ax, x=.07, y=.055, target_fraction=.22)
            add_north_arrow(ax, x=.92, y=.90, size=.09)
            ax.figure.tight_layout()
            out = fig_dir / f"selection_map_{arm}_{ftype}"
            fig.savefig(out.with_suffix(".png"), dpi=300, facecolor="white")
            fig.savefig(out.with_suffix(".pdf"), facecolor="white")
            plt.close(fig)
            print("saved", out.with_suffix(".png"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
