"""案例轨迹图：读 audit.jsonl（A3 逐轮/终选记录）→ R0/R1/R2 点位轨迹 + 轮次指标图。
用法：python scripts/plot_case_trajectories.py --run-id <id> [--street 蔡店街道 --facility_type 中学]
输出：outputs/experiments/<run-id>/figures/case_<街道>_<类型>_trajectory.png
"""
import argparse, json, sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
plt.rcParams.update({"font.sans-serif": ["Microsoft YaHei", "SimHei", "sans-serif"], "axes.unicode_minus": False})

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
ROUND_C = {"R0": "#c3c2b7", "R1": "#2a78d6", "R2": "#1baf7a", "final": "#eb6834"}
INK = "#1a1a1a"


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
    audit = run_dir / "PassA" / "audit.jsonl"
    src = audit if audit.exists() else run_dir / "audit.jsonl"
    for line in src.open(encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("street_name") == args.street and r.get("facility_type") == args.facility_type:
            recs.append(r)
    if not recs:
        print("no audit records for", args.street, args.facility_type); return 1
    rec = recs[-1]
    from synplan.db.postgis_client import PostGISClient
    c = PostGISClient()
    try:
        gdf = c.gdf("SELECT geom FROM data.data_boundaries WHERE district_name=%s", [args.street])
    finally:
        c.close()
    fig, ax = plt.subplots(figsize=(8, 8))
    if not gdf.empty:
        gdf.plot(ax=ax, color="#f4f3ef", edgecolor="#c9c7c0", linewidth=0.8)
    rounds = rec.get("rounds") or rec.get("round_results") or []
    for rd in rounds:
        rid = rd.get("round_id") or rd.get("round") or "?"
        pts = rd.get("selected") or rd.get("points") or rd.get("sites") or []
        xy = [(float(q.get("lon", q.get("coordinates", [0, 0])[0])),
               float(q.get("lat", q.get("coordinates", [0, 0])[1]))) for q in pts] \
            if pts and isinstance(pts[0], dict) else pts
        if xy:
            xs, ys = zip(*[(float(a), float(b)) for a, b in xy])
            ax.scatter(xs, ys, s=42, c=ROUND_C.get(str(rid), "#999"),
                       marker="o", label=f"{rid}（{len(xy)} 点）", zorder=3,
                       edgecolors="white", linewidths=0.8)
    fs = rec.get("final_selection") or rec.get("final")
    if fs:
        pts = fs.get("selected") or fs.get("points") or []
        if pts and isinstance(pts[0], dict):
            ax.scatter([float(q.get("lon", 0)) for q in pts], [float(q.get("lat", 0)) for q in pts],
                       s=90, c=ROUND_C["final"], marker="*", label=f"终选 {len(pts)} 点", zorder=4)
    ax.set_axis_off()
    ax.set_title(f"{args.street} × {args.facility_type}｜A3 分轮点位轨迹", fontsize=13,
                 color=INK, loc="left")
    ax.legend(frameon=False, fontsize=9, loc="upper right")
    # 地图要素：指北针 + 比例尺 + 图例（无点位时也显示说明）
    ax.annotate("N", xy=(0.96, 0.94), xytext=(0.96, 0.86), xycoords="axes fraction",
                arrowprops=dict(arrowstyle="-|>", color=INK, lw=1.4), ha="center", fontsize=12, color=INK)
    ax.text(0.90, 0.88, "北", fontsize=9, color=INK, ha="center", transform=ax.transAxes)
    m = gdf.total_bounds if not gdf.empty else [0, 0, 1, 1]
    span_m = (m[3] - m[1]) * 111000 * 0.25
    import numpy as _np
    x0, y0 = m[0] + (m[2] - m[0]) * 0.05, m[1] + (m[3] - m[1]) * 0.05
    ax.annotate("", xy=(x0 + span_m / 111000, y0), xytext=(x0, y0),
                arrowprops=dict(arrowstyle="-", color=INK, lw=1.6))
    ax.text(x0 + span_m / 222000, y0 + (m[3] - m[1]) * 0.012, f"{span_m/1000:.1f} km",
            fontsize=8, color=INK, ha="center")
    if not ax.get_legend_handles_labels()[0]:
        ax.text(0.02, 0.04, "（审计记录未含点位坐标，轨迹待补）", fontsize=9,
                color="#6b6b6b", transform=ax.transAxes)
    ax.legend(frameon=False, fontsize=9, loc="upper right")
    out = fig_dir / f"case_{args.street}_{args.facility_type}_trajectory.png"
    fig.savefig(out, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("saved", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
