"""第六章补充统计图：任务状态条形/饼图、四臂对照条形、K_s 分布、点位流转桑基、落选原因饼图。

用法：python scripts/chapter6/plot_summary_charts.py --run-id quota-citywide-20261126
输出：outputs/experiments/<run_id>/figures/summary_*.png/.pdf
配色与字体沿用第六章低饱和学术规范（中文宋体、西文 Times New Roman）。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from collections import Counter

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch, Rectangle
from matplotlib.path import Path as MPath

import matplotlib.patheffects as pe

C_OK, C_NOBUILD, C_EMPTY, C_OTHER = "#397795", "#8aa891", "#ded6bd", "#ccc"
C_BAR = ["#7d94a8", "#d98d5f", "#8aa891", "#a58cae"]
INK = "#30343a"
ARM_LABEL = {"A0": "A0 贪心覆盖对照", "A1": "A1 无规则多目标", "A2": "A2 静态规则多目标",
             "A3": "A3 协商与反馈闭环"}
TYPE_SHORT = {"小学": "小学", "基层医疗卫生机构": "基层医疗"}


def setup():
    plt.rcParams.update({
        "font.family": ["Times New Roman", "SimSun"],
        "axes.unicode_minus": False,
        "figure.facecolor": "white",
    })


def status_counts(run_dir: Path) -> dict:
    out = {}
    for line in (run_dir / "PassB" / "status.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        t = r["facility_type"]
        st = r["stage_status"].get("arms", {}).get("A0")
        out.setdefault(t, Counter())[st] += 1
    return out


def chart_status(run_dir: Path, fig_dir: Path):
    counts = status_counts(run_dir)
    labels = [("ok", "有效方案"), ("pool_out", "规模达标·本期不建"), ("empty", "空方案")]
    colors = [C_OK, C_NOBUILD, C_EMPTY]
    types = [t for t in ("小学", "基层医疗卫生机构") if t in counts]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.2, 5.6),
                                   gridspec_kw={"width_ratios": [1.3, 1]})
    x = range(len(types))
    for (key, lab), color in zip(labels, colors):
        vals = [counts[t].get(key, 0) for t in types]
        ax1.bar([i - 0.18 for i in x], vals, width=0.34, color=color, label=lab,
                edgecolor="white", linewidth=.7)
        for i, v in enumerate(vals):
            if v:
                ax1.text(i - 0.18, v + 2.5, str(v), ha="center", fontsize=11.5, color=INK)
    ax1.set_xticks(list(x), [TYPE_SHORT[t] for t in types], fontsize=12.5)
    ax1.set_ylabel("街道数（个）", fontsize=12)
    ax1.set_ylim(0, 200)
    ax1.tick_params(axis="y", labelsize=11)
    ax1.set_title("（a）街道任务状态三分类", fontsize=13)
    ax1.spines[["top", "right"]].set_visible(False)
    for i, t in enumerate(types):
        vals = [counts[t].get(k, 0) for k, _ in labels]
        ax2.pie(vals, colors=colors, startangle=90, counterclock=False,
                wedgeprops=dict(edgecolor="white", linewidth=1.4, width=0.42 if i == 0 else None),
                autopct=lambda p: f"{p:.0f}%" if p > 4 else "",
                pctdistance=0.78 if i == 1 else 0.80,
                textprops=dict(fontsize=11, color=INK),
                radius=0.68 if i == 0 else 1.0,
                center=(0, 0))
    ax2.set_xlim(-1.15, 1.15)
    ax2.set_ylim(-1.15, 1.15)
    ax2.set_title("（b）小学（内圈）与基层医疗（外圈）构成", fontsize=13)
    handles = [Patch(facecolor=c, edgecolor="white", label=lab) for (k, lab), c in zip(labels, colors)]
    fig.legend(handles=handles, frameon=False, fontsize=11.5, ncol=3,
               loc="lower center", bbox_to_anchor=(0.5, 0.005))
    fig.suptitle("街道任务状态构成（A0 臂口径）", fontsize=14.5)
    fig.tight_layout(rect=(0, 0.055, 1, 0.93))
    for ext in ("png", "pdf"):
        fig.savefig(fig_dir / f"summary_status.{ext}", dpi=300, facecolor="white")
    plt.close(fig)


def chart_arms(run_dir: Path, fig_dir: Path):
    reviews = {}
    for arm in ("A0", "A1", "A2", "A3"):
        p = run_dir / f"merged-review-{arm}.json"
        if p.exists():
            for r in json.loads(p.read_text(encoding="utf-8"))["results"]:
                reviews[(arm, r["facility_type"])] = r
    types = [t for t in ("小学", "基层医疗卫生机构") if any((a, t) in reviews for a in ARM_LABEL)]
    fig, axes = plt.subplots(len(types), 1, figsize=(8.6, 8.8))
    axes = axes if len(types) > 1 else [axes]
    short = {"A0": "A0 贪心覆盖", "A1": "A1 无规则多目标", "A2": "A2 静态规则多目标", "A3": "A3 协商与反馈"}
    for ax, t in zip(axes, types):
        arms = [a for a in ARM_LABEL if (a, t) in reviews]
        n = [reviews[(a, t)]["new_facilities"] for a in arms]
        base = reviews[(arms[0], t)]["before"]["coverage"] * 100
        dc = [reviews[(a, t)]["after"]["coverage"] * 100 - base for a in arms]
        x = range(len(arms))
        ax.bar(x, n, width=0.52,
               color=[C_BAR[i % len(C_BAR)] for i in range(len(arms))],
               edgecolor="white", linewidth=.7)
        for i, (v, d) in enumerate(zip(n, dc)):
            ax.text(i, v + max(n) * 0.02, f"{v} 处", ha="center", fontsize=11.5, color=INK)
            ax.text(i, v + max(n) * 0.10, f"ΔC +{d:.1f}pp", ha="center", fontsize=10.5,
                    color="#7a5230")
        ax.set_xticks(list(x), [short[a] for a in arms], fontsize=11.5)
        ax.set_ylabel("市级拟建（处）", fontsize=12)
        ax.set_ylim(0, max(n) * 1.30)
        ax.tick_params(axis="y", labelsize=11)
        ax.set_title(f"（{chr(97 + types.index(t))}）{TYPE_SHORT[t]}：拟建数与覆盖率提升",
                     fontsize=13)
    fig.suptitle("四组市级拟建数量与市域覆盖率增量（各组实际投入）", fontsize=14.5)
    fig.tight_layout(rect=(0, 0, 1, 0.92))
    for ext in ("png", "pdf"):
        fig.savefig(fig_dir / f"summary_arms.{ext}", dpi=300, facecolor="white")
    plt.close(fig)


def chart_ks(run_dir: Path, fig_dir: Path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from synplan.db.postgis_client import PostGISClient

    c = PostGISClient()
    rows = c.query(
        "SELECT street_name, total_pop, facility_count FROM diagnostic.street_diagnostics_v2 "
        "WHERE facility_type=%s", ("小学",))
    c.close()
    ks_counter = Counter()
    for r in rows:
        p, n = float(r["total_pop"] or 0), int(r["facility_count"] or 0)
        deficit = p * 65.0 / 1000.0 - n * 1080
        ks = min(3, max(0, math.ceil(deficit / 1080)))
        ks_counter[ks] += 1
    fig, ax = plt.subplots(figsize=(7.6, 4.8))
    xs = [0, 1, 2, 3]
    labels = ["0（本期不建）", "1", "2", "3（封顶）"]
    vals = [ks_counter.get(k, 0) for k in xs]
    cols = [C_NOBUILD, "#7d94a8", "#9db4c8", "#d98d5f"]
    ax.bar(xs, vals, width=0.55, color=cols, edgecolor="white", linewidth=.7)
    for i, v in enumerate(vals):
        ax.text(i, v + 3, f"{v}", ha="center", fontsize=12, color=INK)
    ax.set_xticks(xs, labels, fontsize=12)
    ax.set_xlabel("街道自身新增上限 K_s（千人指标缺口折算，处）", fontsize=12)
    ax.set_ylabel("街道数（个）", fontsize=12)
    ax.tick_params(axis="y", labelsize=11)
    ax.set_title("小学各街道新增上限 K_s 分布（172 街道，核算总量 Σ K_s = %d 处）"
                 % sum(k * v for k, v in zip(xs, vals)), fontsize=13)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(fig_dir / f"summary_ks.{ext}", dpi=300, facecolor="white")
    plt.close(fig)


def round_flows(run_dir: Path, ftype: str):
    rows = [json.loads(x) for x
            in (run_dir / "PassA" / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    def keyed(r):
        return {q.get("cand_id") or (round(q["lon"], 6), round(q["lat"], 6))
                for q in r.get("selected") or [] if isinstance(q, dict)}
    by = {}
    for r in rows:
        if (r.get("facility_type") == ftype and r.get("status") == "ok"
                and str(r.get("arm", "")).startswith("A3_") and r.get("method") != "scale_sufficient_no_build"):
            by[(r["street_name"], r["round_id"])] = keyed(r)
    streets = {s for s, _ in by}
    flows = {"保留": 0, "新增": 0, "取消": 0}
    for pair in (("R0", "R1"), ("R1", "R2")):
        ret = add = rem = 0
        for s in streets:
            a = by.get((s, pair[0]))
            b = by.get((s, pair[1]))
            if a is None or b is None:
                continue
            ret += len(a & b)
            add += len(b - a)
            rem += len(a - b)
        flows[(pair, "保留")] = ret
        flows[(pair, "新增")] = add
        flows[(pair, "取消")] = rem
    node_total = {"R0": sum(len(v) for (s, r), v in by.items() if r == "R0"),
                  "R1": sum(len(v) for (s, r), v in by.items() if r == "R1"),
                  "R2": sum(len(v) for (s, r), v in by.items() if r == "R2")}
    return flows, node_total


def chart_sankey(run_dir: Path, fig_dir: Path, ftype: str = "基层医疗卫生机构"):
    flows, node_total = round_flows(run_dir, ftype)
    fig, ax = plt.subplots(figsize=(9.6, 5.6))
    xs = {"R0": 0.12, "R1": 0.50, "R2": 0.88}
    node_w = 0.030
    tot = max(max(node_total.values(), default=0), 1)
    scale = 0.66 / tot
    node_y = {}
    for node, x in xs.items():
        h = node_total[node] * scale
        y0 = (1 - h) / 2
        node_y[node] = [y0, h]
        ax.add_patch(Rectangle((x - node_w / 2, y0), node_w, h, facecolor="#397795",
                               edgecolor="white", linewidth=.8))
        ax.text(x, y0 + h + 0.03, f"{node}\n{node_total[node]} 点", ha="center",
                fontsize=10.5, color=INK)

    def band(x0, y0a, x1, y1a, h, color, alpha, label=None, label_dy=0.012):
        from matplotlib.patches import PathPatch

        verts = [(x0, y0a), ((x0 + x1) / 2, y0a), ((x0 + x1) / 2, y1a), (x1, y1a),
                 (x1, y1a + h), ((x0 + x1) / 2, y0a + h), ((x0 + x1) / 2, y0a + h),
                 (x0, y0a + h), (x0, y0a)]
        codes = [MPath.MOVETO, MPath.CURVE4, MPath.CURVE4, MPath.CURVE4,
                 MPath.CURVE4, MPath.CURVE4, MPath.CURVE4, MPath.CURVE4, MPath.CLOSEPOLY]
        ax.add_patch(PathPatch(MPath(verts, codes), facecolor=color, alpha=alpha,
                               edgecolor="none"))
        if label:
            ax.text((x0 + x1) / 2, max(y0a, y1a) + h / 2 + label_dy, label,
                    ha="center", fontsize=9.5, color=INK)

    style = {"保留": ("#9db4c8", 0.62), "新增": ("#d98d5f", 0.80), "取消": ("#c25b4e", 0.66)}
    for pair in (("R0", "R1"), ("R1", "R2")):
        ret = flows[(pair, "保留")] * scale
        add = flows[(pair, "新增")] * scale
        rem = flows[(pair, "取消")] * scale
        x0 = xs[pair[0]] + node_w / 2
        x1 = xs[pair[1]] - node_w / 2
        yL = node_y[pair[0]][0]
        yR = node_y[pair[1]][0]
        hR = node_y[pair[1]][1]
        if ret:
            band(x0, yL, x1, yR, ret, *style["保留"], label=f"保留 {flows[(pair, '保留')]}")
        mid = (x0 + x1) / 2
        stub_l = x0 + (x1 - x0) * 0.25
        stub_r = x0 + (x1 - x0) * 0.75
        if rem:
            # 从左节点底部（保留带下方）向下引出至"取消"汇集点
            band(x0, yL + ret, stub_l, 0.16, rem * 0.5, *style["取消"])
            ax.scatter([stub_l], [0.13], marker="x", s=70, c="#c25b4e", linewidths=2)
            ax.text(stub_l, 0.075, f"{pair[0]}→{pair[1]}\n取消 {flows[(pair, '取消')]} 处",
                    ha="center", fontsize=9, color="#8a4438")
        if add:
            # 从下方"新增"来源汇入右节点底部
            band(stub_r, 0.16, x1, yR + hR - add, add * 0.5 if add > 0.12 else add,
                 *style["新增"])
            ax.scatter([stub_r], [0.13], marker="*", s=90, c="#d98d5f", linewidths=0)
            ax.text(stub_r, 0.075, f"{pair[0]}→{pair[1]}\n新增 {flows[(pair, '新增')]} 处",
                    ha="center", fontsize=9, color="#7a5230")
        node_y[pair[1]][0] = node_y[pair[1]][0]   # 新增带汇入节点底部，不改变节点框
    ax.set_xlim(0.02, 0.98)
    ax.set_ylim(0.05, 0.95)
    ax.set_axis_off()
    ax.set_title(f"{TYPE_SHORT.get(ftype, ftype)}A3 臂点位流转（R0→R1→R2 跨街道合计；"
                 "换点制下数量守恒）", fontsize=12.5)
    handles = [Patch(facecolor=v[0], alpha=v[1], label=k) for k, v in style.items()]
    ax.legend(handles=handles, frameon=False, fontsize=9, loc="upper right")
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(fig_dir / f"summary_sankey_{ftype}.{ext}", dpi=300, facecolor="white")
    plt.close(fig)


def chart_reject(run_dir: Path, fig_dir: Path, arm: str = "A3"):
    for sel_path in sorted(run_dir.glob(f"citywide-selection-{arm}-*.json")):
        ftype = sel_path.stem.replace(f"citywide-selection-{arm}-", "")
        doc = json.loads(sel_path.read_text(encoding="utf-8"))
        seen, counter = set(), Counter()
        for rj in doc.get("rejected", []):
            key = (rj.get("street_name"), rj.get("cand_id"))
            if key in seen:
                continue
            seen.add(key)
            reason = rj.get("reason", "")
            if "separation" in reason:
                counter["间距冲突"] += 1
            elif "zero_marginal" in reason:
                counter["零边际（格网去重）"] += 1
            else:
                counter["其他"] += 1
        if not counter:
            continue
        fig, ax = plt.subplots(figsize=(5.6, 4.4))
        cols = {"间距冲突": "#a89a7d", "零边际（格网去重）": "#7d94a8", "其他": "#b9b9b9"}
        ax.pie(list(counter.values()), labels=list(counter.keys()),
               colors=[cols.get(k, "#b9b9b9") for k in counter],
               autopct=lambda p: f"{p:.0f}%", startangle=90,
               wedgeprops=dict(edgecolor="white", linewidth=1.2),
               textprops=dict(fontsize=10, color=INK))
        ax.set_title(f"{TYPE_SHORT.get(ftype, ftype)}{arm} 臂市级落选原因构成"
                     f"（共 {sum(counter.values())} 处）", fontsize=11.5)
        fig.tight_layout()
        for ext in ("png", "pdf"):
            fig.savefig(fig_dir / f"summary_reject_{arm}_{ftype}.{ext}", dpi=300,
                        facecolor="white")
        plt.close(fig)


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    args = ap.parse_args()
    run_dir = Path("outputs/experiments") / args.run_id
    fig_dir = run_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    setup()
    chart_status(run_dir, fig_dir)
    print("saved", fig_dir / "summary_status.png")
    chart_arms(run_dir, fig_dir)
    print("saved", fig_dir / "summary_arms.png")
    chart_ks(run_dir, fig_dir)
    print("saved", fig_dir / "summary_ks.png")
    for t in ("基层医疗卫生机构", "小学"):
        chart_sankey(run_dir, fig_dir, t)
        print("saved", fig_dir / f"summary_sankey_{t}.png")
    chart_reject(run_dir, fig_dir, "A3")
    print("saved reject pies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
