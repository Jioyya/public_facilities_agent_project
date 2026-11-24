"""案例轨迹图：读 PassA/results.jsonl → R0/R1/R2 点位与终选叠加图。
用法：python scripts/plot_case_trajectories.py --run-id <id> [--street 蔡店街道 --facility_type 中学]
输出：outputs/experiments/<run-id>/figures/case_<街道>_<类型>_trajectory.png
"""
import argparse, json, sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pyproj import Transformer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from synplan.reporting.cartography import (MAP_CRS, INK, BOUNDARY, LAND,
    add_north_arrow, add_scale_bar, cn_font, map_extent, set_map_fonts)
ROUND_C = {"R0": "#8e9699", "R1": "#2a78d6", "R2": "#1baf7a", "final": "#d66b47"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--street", required=True)
    ap.add_argument("--facility_type", required=True)
    args = ap.parse_args()
    run_dir = Path("outputs/experiments") / args.run_id
    fig_dir = run_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    recs = []
    result_file = run_dir / "PassA" / "results.jsonl"
    src = result_file if result_file.exists() else run_dir / "results.jsonl"
    for line in src.open(encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("street_name") == args.street and r.get("facility_type") == args.facility_type:
            recs.append(r)
    if not recs:
        print("no audit records for", args.street, args.facility_type); return 1
    from synplan.db.postgis_client import PostGISClient
    c = PostGISClient()
    try:
        gdf = c.gdf("SELECT geom FROM data.data_boundaries WHERE district_name=%s", [args.street])
    finally:
        c.close()
    set_map_fonts()
    fig = plt.figure(figsize=(6.8, 8.1))
    ax = fig.add_axes([.04,.06,.92,.86])
    legend_ax = fig.add_axes([.70,.13,.28,.18])
    legend_ax.set_axis_off()
    transformer = Transformer.from_crs("EPSG:4326", MAP_CRS, always_xy=True)
    if not gdf.empty:
        gdf = gdf.to_crs(MAP_CRS)
        gdf.plot(ax=ax, color=LAND, edgecolor=BOUNDARY, linewidth=.9)
    rounds = [r for r in recs if r.get("status") == "ok"]
    def keyed(row):
        return {q.get("cand_id") or (q.get("lon"),q.get("lat")): q
                for q in row.get("selected") or [] if isinstance(q,dict)}
    def draw(pts, *, marker, color, size, label, zorder, face=True):
        if not pts:
            return
        px,py = transformer.transform([float(q["lon"]) for q in pts],
                                      [float(q["lat"]) for q in pts])
        ax.scatter(px,py,s=size,marker=marker,
                   facecolors=color if face else "none",edgecolors=color,
                   linewidths=1.2,label=label,zorder=zorder)
    if rounds:
        initial = keyed(rounds[0])
        draw(list(initial.values()),marker="o",color=ROUND_C["R0"],size=52,
             label=f"{rounds[0].get('round_id','R0')} 初始（{len(initial)} 点）",zorder=3,face=False)
        previous = initial
        for rd in rounds[1:-1]:
            current = keyed(rd)
            added = [current[k] for k in current.keys()-previous.keys()]
            draw(added,marker="^",color=ROUND_C["R1"],size=62,
                 label=f"{rd.get('round_id','R1')} 新增（{len(added)} 点）",zorder=4)
            previous = current
        final_row = next((r for r in reversed(rounds) if r.get("final_selection")),rounds[-1])
        final = keyed(final_row)
        added = [final[k] for k in final.keys()-previous.keys()]
        kept = [final[k] for k in final.keys()&previous.keys()]
        draw(kept,marker="o",color=ROUND_C["R2"],size=48,
             label=f"终选保留（{len(kept)} 点）",zorder=5)
        draw(added,marker="*",color=ROUND_C["final"],size=145,
             label=f"终选新增（{len(added)} 点）",zorder=6)
    if gdf.empty:
        raise ValueError(f"街道边界不存在：{args.street}")
    map_extent(ax, gdf.total_bounds, bottom_pad=.08)
    fig.text(.05,.96,f"{args.street} · {args.facility_type}点位轨迹（A3）",
             fontproperties=cn_font(15,True),color=INK)
    add_north_arrow(ax,x=.90,y=.88,size=.09)
    legend_ax.text(.03,.96,"图例",fontproperties=cn_font(11,True),
                   color=INK,transform=legend_ax.transAxes)
    handles, labels = ax.get_legend_handles_labels()
    if handles:
        legend_ax.legend(handles,labels,frameon=False,prop=cn_font(9),
                         loc="upper left",bbox_to_anchor=(.02,.82),borderaxespad=0)
    add_scale_bar(ax,x=.05,y=.03,target_fraction=.22)
    out = fig_dir / f"case_{args.street}_{args.facility_type}_trajectory.png"
    fig.savefig(out, dpi=300, facecolor="white")
    fig.savefig(out.with_suffix(".pdf"), facecolor="white")
    plt.close(fig)
    print("saved", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
