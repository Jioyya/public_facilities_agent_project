"""四臂消融图表：读 results.jsonl → C/G/V/T/Uᴿ 配对差分布、分类型对照图。
用法：python scripts/pipeline/plot_ablation_charts.py --run-id wuhan-formal-v1 [--arms A0,A1,A2,A3]
输出：outputs/experiments/<run-id>/figures/*.png（报告样式：300dpi 中文、无障碍配色）
"""
import argparse, csv, json, sys
from collections import defaultdict
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
plt.rcParams.update({"font.sans-serif": ["Microsoft YaHei", "SimHei", "sans-serif"], "axes.unicode_minus": False})

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
METRICS = [("coverage", "C 覆盖率"), ("gini", "G 可达基尼"), ("vulnerable", "V 重点覆盖"),
           ("travel", "T 出行(min)"), ("unmet_radius", "Uᴿ 半径外占比")]
INK, MUTED, GRID = "#1a1a1a", "#6b6b6b", "#e5e3dd"
CAT = {"A0": "#c3c2b7", "A1": "#898781", "A2": "#2a78d6", "A3": "#eb6834"}


def load_rows(run_dir, arms):
    rows = []
    p = None
    for cand in [run_dir / "results.jsonl", run_dir / "results.csv",
                 run_dir / "PassB" / "results.jsonl", run_dir / "PassB" / "results.csv",
                 run_dir / "PassA" / "results.jsonl", run_dir / "PassA" / "results.csv"]:
        if cand.exists():
            p = cand; break
    if p is None:
        return rows
    for line in p.open(encoding="utf-8"):
        try:
            r = json.loads(line) if line.strip().startswith("{") else None
        except Exception:
            r = None
        if r is None:
            continue
        if r.get("arm") in arms or r.get("method") in arms:
            rows.append(r)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--arms", default="A0,A1,A2,A3")
    args = ap.parse_args()
    run_dir = Path("outputs/experiments") / args.run_id
    fig_dir = run_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    arms = args.arms.split(",")
    rows = load_rows(run_dir, arms)
    if not rows:
        print("no data rows found"); return 1
    # 兼容字段名：arm/method + 指标键（coverage/gini/vulnerable/travel/unmet_radius 或带前缀）
    def get(r, m):
        for k in (m, f"after_{m}", f"{r.get('arm','').lower()}_{m}"):
            if k in r and isinstance(r[k], (int, float)):
                return float(r[k])
        return None
    by = defaultdict(list)
    for r in rows:
        a = r.get("arm") or r.get("method")
        if a not in arms:
            continue
        by[a].append(r)
    # 图1：各臂均值对照（每指标一子图）
    avail = [m for m in METRICS if any(get(r, m[0]) is not None for rs in by.values() for r in rs)]
    fig, axes = plt.subplots(1, len(avail), figsize=(3.2 * len(avail), 4.2))
    axes = np.atleast_1d(axes)
    for ax, (m, label) in zip(axes, avail):
        means, errs, names = [], [], []
        for a in arms:
            vals = [get(r, m[0]) for r in by.get(a, [])]
            vals = [v for v in vals if v is not None and np.isfinite(v)]
            if vals:
                means.append(np.mean(vals)); errs.append(np.std(vals) / max(len(vals), 1) ** 0.5)
                names.append(a)
        ax.bar(names, means, yerr=errs, color=[CAT[a] for a in names],
               edgecolor="white", linewidth=0.8, capsize=3)
        ax.set_title(label, fontsize=11, color=INK, loc="left")
        ax.spines[["top", "right"]].set_visible(False)
        ax.yaxis.grid(True, color=GRID, lw=0.7); ax.set_axisbelow(True)
        ax.tick_params(labelsize=9, colors=MUTED)
    fig.suptitle(f"{args.run_id} 四臂指标对照（均值±SE，n={len(rows)}）", fontsize=13, color=INK)
    fig.tight_layout()
    out1 = fig_dir / "ablation_arms_compare.png"
    fig.savefig(out1, dpi=300, bbox_inches="tight", facecolor="white"); plt.close(fig)
    print("saved", out1)
    # 图2：分类型 × 臂 C 覆盖率对照
    by_type = defaultdict(lambda: defaultdict(list))
    for r in rows:
        a = r.get("arm") or r.get("method")
        v = get(r, "coverage")
        if v is not None:
            by_type[r.get("facility_type", "?")][a].append(v)
    types = sorted(by_type)
    if types:
        fig, ax = plt.subplots(figsize=(8, 4.5))
        x = np.arange(len(types)); w = 0.8 / len(arms)
        for i, a in enumerate(arms):
            vals = [np.mean(by_type[t].get(a, [0])) for t in types]
            ax.bar(x + i * w, vals, w, label=a, color=CAT[a], edgecolor="white", lw=0.6)
        ax.set_xticks(x + w * (len(arms) - 1) / 2); ax.set_xticklabels(types, fontsize=10)
        ax.set_ylabel("C 覆盖率", fontsize=10); ax.set_ylim(0, 1)
        ax.legend(frameon=False, fontsize=9, ncol=len(arms))
        ax.spines[["top", "right"]].set_visible(False)
        ax.yaxis.grid(True, color=GRID, lw=0.7); ax.set_axisbelow(True)
        ax.set_title("分类型覆盖率对照（均值）", fontsize=12, color=INK, loc="left")
        fig.tight_layout()
        out2 = fig_dir / "ablation_by_type.png"
        fig.savefig(out2, dpi=300, bbox_inches="tight", facecolor="white"); plt.close(fig)
        print("saved", out2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
