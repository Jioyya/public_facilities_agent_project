"""全市布局地图：读 merged-review-*.json（各臂合并点位）+ 街道边界 → 布局叠加图。
用法：python scripts/plot_city_maps.py --run-id wuhan-formal-v1 [--arms A0,A1,A2,A3]
输出：outputs/experiments/<run-id>/figures/city_layout_<arm>.png
"""
import argparse, json, sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
plt.rcParams.update({"font.sans-serif": ["Microsoft YaHei", "SimHei", "sans-serif"], "axes.unicode_minus": False})

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
INK, NEW_C, EX_C = "#1a1a1a", "#eb6834", "#8a8a8a"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--arms", default="A0,A1,A2,A3")
    args = ap.parse_args()
    run_dir = Path("outputs/experiments") / args.run_id
    fig_dir = run_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    from synplan.db.postgis_client import PostGISClient
    c = PostGISClient()
    try:
        gdf = c.gdf("SELECT district_name, geom FROM data.data_boundaries")
    finally:
        c.close()
    for arm in args.arms.split(","):
        p = run_dir / f"merged-review-{arm}.json"
        if not p.exists():
            print("skip", arm, "（无 merged-review）"); continue
        d = json.loads(p.read_text(encoding="utf-8"))
        fig, ax = plt.subplots(figsize=(9, 9.5))
        gdf.plot(ax=ax, color="#f4f3ef", edgecolor="#c9c7c0", linewidth=0.4)
        # 合并复评 JSON 结构兼容：推荐点列表在 points/new_facilities/recommendations 任一键
        pts = None
        for k in ("new_facilities", "points", "recommendations", "recommended_points"):
            v = d.get(k)
            if isinstance(v, list) and v:
                pts = v; break
        if not pts:
            # 递归找第一个含 lon/lat 或坐标的列表
            def find(v):
                if isinstance(v, list) and v and isinstance(v[0], dict) \
                        and (("lon" in v[0]) or ("coordinates" in v[0])):
                    return v
                if isinstance(v, dict):
                    for vv in v.values():
                        r = find(vv)
                        if r: return r
                return None
            pts = find(d)
        n_new = 0
        if pts:
            lons = [float(q.get("lon", q.get("coordinates", [0, 0])[0])) for q in pts]
            lats = [float(q.get("lat", q.get("coordinates", [0, 0])[1])) for q in pts]
            ax.scatter(lons, lats, s=6, c=NEW_C, label=f"拟建点 {len(pts)}", zorder=3)
            n_new = len(pts)
        ax.set_axis_off()
        # 图例（含存量设施灰点示意）；指北针 + 比例尺
        m = gdf.total_bounds
        import numpy as _np
        exl = [(float(q.get("lon", 0)), float(q.get("lat", 0))) for q in pts[:1]]
        from matplotlib.lines import Line2D
        handles = [Line2D([], [], marker="o", ls="", color=NEW_C, markersize=6, label=f"拟建设施 {n_new} 处")]
        ax.annotate("N", xy=(0.96, 0.95), xytext=(0.96, 0.87), xycoords="axes fraction",
                    arrowprops=dict(arrowstyle="-|>", color=INK, lw=1.5), ha="center", fontsize=13, color=INK)
        ax.text(0.90, 0.89, "北", fontsize=9, color=INK, ha="center", transform=ax.transAxes)
        span_m = (m[3] - m[1]) * 111000 * 0.2
        x0, y0 = m[0] + (m[2] - m[0]) * 0.05, m[1] + (m[3] - m[1]) * 0.06
        ax.annotate("", xy=(x0 + span_m / 111000, y0), xytext=(x0, y0),
                    arrowprops=dict(arrowstyle="-", color=INK, lw=1.6))
        ax.text(x0 + span_m / 222000, y0 + (m[3] - m[1]) * 0.012, f"{span_m/1000:.0f} km",
                fontsize=8, color=INK, ha="center")
        ax.set_title(f"全市布局 · {arm}｜拟建 {n_new} 处", fontsize=13, color=INK, loc="left")
        ax.legend(handles=handles, frameon=False, fontsize=9, loc="lower left")
        out = fig_dir / f"city_layout_{arm}.png"
        fig.savefig(out, dpi=300, bbox_inches="tight", facecolor="white")
        plt.close(fig)
        print("saved", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
