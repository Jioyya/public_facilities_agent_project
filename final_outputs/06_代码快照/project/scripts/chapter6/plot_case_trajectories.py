"""案例轨迹图：读 PassA/results.jsonl → R0/R1/R2 点位与终选叠加图。
用法：python scripts/chapter6/plot_case_trajectories.py --run-id <id> --street 蔡店街道 --facility_type 中学 [--basemap tianditu]
输出：outputs/experiments/<run-id>/figures/case_<街道>_<类型>_trajectory.png
"""
import argparse, json, sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pyproj import Transformer

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from synplan.reporting.cartography import (MAP_CRS, INK, BOUNDARY, LAND,
    add_north_arrow, add_scale_bar, cn_font, label_named_points, map_extent,
    set_map_fonts)
ROUND_C = {"R0": "#8e9699", "R1": "#2a78d6", "R2": "#1baf7a", "final": "#d66b47"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--street", required=True)
    ap.add_argument("--facility_type", required=True)
    ap.add_argument("--basemap", choices=("none", "tianditu"), default="none")
    ap.add_argument("--population-heatmap", action="store_true")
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
    from synplan import config
    from synplan.dataio import loaders
    from synplan.db.postgis_client import PostGISClient
    c = PostGISClient()
    try:
        gdf = c.gdf("SELECT geom FROM data.data_boundaries WHERE district_name=%s", [args.street])
        supply = loaders.load_supply(c, args.street, args.facility_type, buffer_m=1250) \
            if args.basemap == "tianditu" else []
        cells = loaders.load_street_cells(c, args.street, use_cache=True) \
            if args.population_heatmap else None
    finally:
        c.close()
    set_map_fonts()
    # 画布比例随街道形态自适应（狭长街道避免大片空白）
    _b = gdf.total_bounds
    _w = max(_b[2] - _b[0], 1.0)
    _h = max(_b[3] - _b[1], 1.0)
    if _w >= _h:
        fig = plt.figure(figsize=(9.6, max(4.6, min(7.0, 9.6 * _h / _w))))
    else:
        fig = plt.figure(figsize=(max(4.6, min(7.0, 9.6 * _w / _h * 1.2)), 8.2))
    ax = fig.add_axes([.05,.07,.90,.84])
    legend_ax = fig.add_axes([.70,.14,.28,.22])
    legend_ax.set_axis_off()
    transformer = Transformer.from_crs("EPSG:4326", MAP_CRS, always_xy=True)
    if gdf.empty:
        raise ValueError(f"街道边界不存在：{args.street}")
    gdf = gdf.to_crs(MAP_CRS)
    area_km2 = float(gdf.geometry.area.sum()) / 1e6
    marker_factor = min(1.5, max(1.0, (area_km2 / 50) ** .2))
    map_extent(ax, gdf.total_bounds, bottom_pad=.08)
    if args.basemap == "tianditu":
        from synplan.reporting.tianditu_basemap import fill_axes_extent, street_basemap
        bounds = fill_axes_extent(ax)
        raster, zoom = street_basemap(bounds, key=config.TIANDITU_SERVER_KEY,
                                       cache_dir=config.CACHE_DIR / "tianditu")
        ax.imshow(raster, extent=(bounds[0], bounds[2], bounds[1], bounds[3]),
                  origin="upper", zorder=0)
        gdf.plot(ax=ax, facecolor=(1, 1, 1, .12), edgecolor=BOUNDARY,
                 linewidth=1.15, zorder=1)
        print(f"Tianditu basemap zoom {zoom}")
    else:
        gdf.plot(ax=ax, color=LAND, edgecolor=BOUNDARY, linewidth=.9, zorder=1)
    if args.population_heatmap:
        from synplan.reporting.population_heatmap import add_population_heatmap
        demand_col = config.demand_col_for(args.facility_type)
        heat_drawn = add_population_heatmap(ax, cells, gdf.geometry.union_all(),
                                            demand_col=demand_col)
    else:
        demand_col, heat_drawn = None, False
    supply_labels = []
    if supply:
        sx, sy = transformer.transform([float(f["lon"]) for f in supply],
                                       [float(f["lat"]) for f in supply])
        ax.scatter(sx, sy, s=38 * marker_factor, marker="s", c="#30343a",
                   edgecolors="white", linewidths=.9, zorder=2.5,
                   label=f"现状设施（{len(supply)} 处）")
        supply_labels = list(zip(sx, sy, [f.get("name") for f in supply]))
    rounds = [r for r in recs if r.get("status") == "ok"]
    # A2 静态规则组对照点位（协商换点的可视化对照）
    a2_pts = []
    b_file = run_dir / "PassB" / "results.jsonl"
    if b_file.exists():
        for line in b_file.open(encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:
                continue
            if (r.get("street_name") == args.street and r.get("facility_type") == args.facility_type
                    and r.get("arm") == "A2" and r.get("status") == "ok"):
                sel = r.get("selected")
                if not isinstance(sel, list):
                    try:
                        sel = json.loads(r.get("selected_json") or "[]")
                    except Exception:
                        sel = []
                a2_pts = sel or []
                break
    if a2_pts:
        ax_, ay_ = transformer.transform([float(q["lon"]) for q in a2_pts],
                                         [float(q["lat"]) for q in a2_pts])
        ax.scatter(ax_, ay_, marker="D", s=64 * marker_factor, facecolors="none",
                   edgecolors="#7a5230", linewidths=1.6, zorder=3.6,
                   label=f"A2 静态规则组点位（{len(a2_pts)} 处）")

    def keyed(row):
        return {q.get("cand_id") or (q.get("lon"),q.get("lat")): q
                for q in row.get("selected") or [] if isinstance(q,dict)}
    def draw(pts, *, marker, color, size, label, zorder, face=True):
        if not pts:
            return
        px,py = transformer.transform([float(q["lon"]) for q in pts],
                                      [float(q["lat"]) for q in pts])
        ax.scatter(px,py,s=size*marker_factor,marker=marker,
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
            removed = [previous[k] for k in previous.keys()-current.keys()]
            draw(added,marker="^",color=ROUND_C["R1"],size=62,
                 label=f"{rd.get('round_id','R1')} 新增（{len(added)} 点）",zorder=4)
            if removed:
                rx,ry = transformer.transform([float(q["lon"]) for q in removed],
                                              [float(q["lat"]) for q in removed])
                ax.scatter(rx,ry,marker="x",s=95*marker_factor,c="#c25b4e",
                           linewidths=2.0,zorder=4.5,
                           label=f"{rd.get('round_id','R1')} 取消（{len(removed)} 点）")
            previous = current
        final_row = next((r for r in reversed(rounds) if r.get("final_selection")),rounds[-1])
        final = keyed(final_row)
        added = [final[k] for k in final.keys()-previous.keys()]
        removed = [previous[k] for k in previous.keys()-final.keys()]
        kept = [final[k] for k in final.keys()&previous.keys()]
        draw(kept,marker="o",color=ROUND_C["R2"],size=48,
             label=f"终选保留（{len(kept)} 点）",zorder=5)
        draw(added,marker="*",color=ROUND_C["final"],size=145,
             label=f"终选新增（{len(added)} 点）",zorder=6)
        if removed:
            rx,ry = transformer.transform([float(q["lon"]) for q in removed],
                                          [float(q["lat"]) for q in removed])
            ax.scatter(rx,ry,marker="x",s=110*marker_factor,c="#c25b4e",
                       linewidths=2.2,zorder=6.5,
                       label=f"终选取消（{len(removed)} 点）")
    if args.basemap == "none":
        map_extent(ax, gdf.total_bounds, bottom_pad=.08)
    else:
        ax.set_xlim(bounds[0], bounds[2])
        ax.set_ylim(bounds[1], bounds[3])
    if supply_labels:
        label_named_points(ax, supply_labels, fontsize=8.2)
    fig.text(.5,.96,f"{args.street} · {args.facility_type}点位轨迹（A3）",
             ha="center",fontproperties=cn_font(15,True),color=INK)
    add_north_arrow(ax,x=.89,y=.90,size=.12)
    handles, labels = ax.get_legend_handles_labels()
    if heat_drawn:
        from matplotlib.patches import Patch
        heat_label = "人口热度" if demand_col == "pop" else "适龄人口热度"
        handles.insert(0, Patch(facecolor="#ed8a38", alpha=.5))
        labels.insert(0, f"{heat_label}（相对）")
    if handles:
        legend = legend_ax.legend(handles,labels,frameon=False,prop=cn_font(10.5),
                                  loc="upper left",bbox_to_anchor=(0,1),
                                  borderaxespad=0,labelspacing=.7,handlelength=1.6)
        from matplotlib import patheffects
        for label in legend.get_texts():
            label.set_path_effects([patheffects.withStroke(linewidth=2.5,
                                                            foreground="white")])
    if args.basemap == "tianditu":
        source = legend_ax.text(0,.02,"底图：天地图",fontproperties=cn_font(8),
                                color=INK,transform=legend_ax.transAxes)
        source.set_path_effects([patheffects.withStroke(linewidth=2.5,
                                                        foreground="white")])
    add_scale_bar(ax,x=.09,y=.055,target_fraction=.24)
    suffix = "_tdt" if args.basemap == "tianditu" else ""
    if args.population_heatmap:
        suffix += "_pop"
    out = fig_dir / f"case_{args.street}_{args.facility_type}_trajectory{suffix}.png"
    fig.savefig(out, dpi=300, facecolor="white")
    fig.savefig(out.with_suffix(".pdf"), facecolor="white")
    plt.close(fig)
    print("saved", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
