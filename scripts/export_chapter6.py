"""Produce the evidence tables and figures for Chapter 6 from saved runs."""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.cm import ScalarMappable
from matplotlib.colors import Normalize
from matplotlib.font_manager import FontProperties
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.text import Text
from matplotlib.transforms import Bbox
from pyproj import Transformer

from review_merged_panel import read_rows
from synplan import config
from synplan.dataio import loaders
from synplan.db.postgis_client import PostGISClient
from synplan.diagnosis.engine import diagnose_all
from synplan.diagnosis.standards import load_standards
from synplan.optimization.rule_constraints import RuleConstraints
from synplan.reporting.cartography import (
    MAP_CRS, add_north_arrow, add_scale_bar, label_named_points,
    map_extent, plot_outer_exteriors, set_map_fonts,
)

ARMS = {
    "A0": "贪心覆盖对照", "A1": "无规则多目标优化",
    "A2": "静态规则多目标优化", "A3": "完整协商与反馈方案",
}
ROUNDS = {"R0": "协商后初始优化", "R1": "主体仿真修正", "R2": "反馈后再优化或沿用"}
METRICS = [
    ("C", "覆盖率", "coverage", "after_coverage", "coverage", 100, 1,
     "步行阈值内适龄人口／适龄人口"),
    ("G", "可达性基尼系数", "accessibility_gini", "after_gini", "gini", 1, -1,
     "适龄人口加权的两步移动搜索可达性基尼"),
    ("V", "重点人群覆盖率", "vulnerable_coverage", "after_vulnerable",
     "vulnerable_coverage", 100, 1, "基线步行未覆盖的适龄人口中获得覆盖的比例"),
    ("T", "出行时间", "travel_min", "after_travel", "average_served_travel_min", 1, -1,
     "已覆盖适龄人口加权的最近设施步行时间（分钟）"),
    ("UR", "规则服务半径外占比", "unmet_radius", "after_unmet_radius", "radius_unmet",
     100, -1, "最近设施路网距离超过规则半径的适龄人口／适龄人口"),
    ("EC", "有效覆盖率", "effective_coverage", None, "effective_coverage", 100, 1,
     "容量折减后的实际获得服务人口／适龄人口"),
    ("OF", "容量溢出率", "overflow_ratio", None, "overflow_ratio", 100, -1,
     "各设施超容量分配人数之和／适龄人口"),
    ("N", "拟建点数", "n_new", "n_new", None, 1, -1, "方案点位数量（处）"),
    ("Q", "共同规则违反量", "common_rule_violation", "common_rule_violation", None, 1,
     -1, "共同静态阈值超限差之和（综合量）"),
    ("F", "共同规则达标", None, None, None, 100, 1, "共同静态阈值无超限记为达标"),
    ("M", "强制服务指标违反量", "mandatory_rule_violation", None, None, 1, -1,
     "适用强制服务指标超限差之和（综合量）"),
    ("K", "千人配置合规", None, None, None, 100, 1, "达标街道／有适用条款和容量证据街道"),
]
DIMENSIONS = {"bottomline": "底线管控", "scale": "规模总量", "access": "支撑能力",
              "quality": "空间品质"}
COLORS = {"A0": "#666f78", "A1": "#2a78b6", "A2": "#79639a", "A3": "#be582f"}
PAIRS = [("A0", "A1"), ("A1", "A2"), ("A2", "A3"), ("R0", "R1"), ("R1", "R2")]
CAPTIONS = {
    "6-1": "武汉市小学现状供给与适龄需求",
    "6-2": "武汉市小学街道方案状态",
    "6-3": "武汉市小学四维诊断",
    "6-4": "武汉市小学拟建点位及街道覆盖变化",
    "6-4b": "武汉市小学四臂市域拟建点位对照",
    "6-5": "小学街道消融实验配对差",
    "6-6": "A3 完整协商与反馈方案内部轮次变化",
    "6-7": "安山街道小学方案与点位演变",
    "6-8": "政策规则进入诊断与优化的执行机制",
    "6-9": "A3 多智能体协商与反馈优化机制",
}

def facility_terms(facility):
    if facility == "小学":
        return {"short": "小学", "demand": "适龄人口", "demand_unit": "适龄人口（人）",
                "heat": "适龄人口相对热度", "child": "小学适龄人口"}
    return {"short": "基层医疗", "demand": "常住人口", "demand_unit": "常住人口（人）",
            "heat": "常住人口相对热度", "child": "常住人口"}

def figure_captions(facility):
    t = facility_terms(facility)
    return {"6-1": f"武汉市{facility}现状供给与{t['demand']}需求", "6-2": f"武汉市{facility}街道方案状态",
            "6-3": f"武汉市{facility}四维诊断", "6-4": f"武汉市{facility}拟建点位及街道覆盖变化",
            "6-4b": f"武汉市{facility}四臂市域拟建点位对照", "6-5": f"{facility}街道消融实验配对差",
            "6-6": "A3 完整协商与反馈方案内部轮次变化", "6-7": f"安山街道{facility}方案与点位演变",
            "6-8": CAPTIONS["6-8"], "6-9": CAPTIONS["6-9"]}


def unpack(value):
    return json.loads(value) if isinstance(value, str) and value else value


def index(rows, key, source):
    result = {}
    for row in rows:
        k = key(row)
        if k in result:
            raise ValueError(f"{source} 存在重复键 {k}")
        result[k] = row
    return result


def named(code):
    return f"{code} {ARMS[code]}" if code in ARMS else f"A3·{code} {ROUNDS[code]}"


def points(row):
    items = row.get("selected") or unpack(row.get("selected_json")) or []
    return {(round(float(p["lon"]), 6), round(float(p["lat"]), 6)): p for p in items}


def write_table(out, number, rows):
    if not rows:
        return
    fields = list(dict.fromkeys(k for row in rows for k in row))
    with (out / f"table_{number}.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fields)
        writer.writeheader()
        writer.writerows({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list))
                          else v for k, v in row.items()} for row in rows)


def load_panel(pass_a, pass_b, facility):
    sources = {"A": pass_a, "B": pass_b}
    manifests = {k: unpack((p / "manifest.json").read_text(encoding="utf-8"))
                 for k, p in sources.items()}
    for member in ("seed", "accessibility_mode", "nsga2_population", "nsga2_generations",
                   "smoke_parameters"):
        if manifests["A"][member] != manifests["B"][member]:
            raise ValueError(f"批次配置不一致 {member}")
    statuses = {}
    for phase, path in sources.items():
        # Resumes can append a new status for a previously unfinished task.
        statuses[phase] = {r["street_name"]: r for r in read_rows(path / "status.jsonl")
                           if r["facility_type"] == facility}
    if not statuses["A"] or statuses["A"].keys() != statuses["B"].keys():
        raise ValueError("Pass A、Pass B 的街道全集不一致")
    a = [r for r in read_rows(pass_a / "results.jsonl") if r["facility_type"] == facility]
    b = [r for r in read_rows(pass_b / "results.jsonl") if r["facility_type"] == facility]
    rounds = index(a, lambda r: (r["street_name"], r["round_id"]), "Pass A 轮次")
    # policy 口径："规模达标·本期不建" 的 stub 行不是真终选，单列 no_build 集合
    no_build = {r["street_name"] for r in a
                if r.get("final_selection") and r.get("method") == "scale_sufficient_no_build"}
    final = index([r for r in a if r["final_selection"]
                   and r.get("method") != "scale_sufficient_no_build"],
                  lambda r: r["street_name"], "A3 终选")
    methods = index(b, lambda r: (r["street_name"], r["arm"]), "Pass B 方案")
    audits = index([r for r in read_rows(pass_a / "audit.jsonl")
                     if r.get("facility_type") == facility and "audit" in r],
                   lambda r: r["street_name"], "Pass A 审计")
    for street in statuses["A"]:
        loop = statuses["A"][street]["stage_status"].get("loop")
        if (loop == "ok") != (street in final or street in no_build):
            raise ValueError(f"{street} 的 A3 状态和终选记录不一致")
        for arm in ("A0", "A1", "A2"):
            state = statuses["B"][street]["stage_status"].get("arms", {}).get(arm)
            expected = {"ok": "ok", "empty": "empty", "pool_out": "pool_out_no_new"}.get(state)
            if expected and methods.get((street, arm), {}).get("status") != expected:
                raise ValueError(f"{street} 的 {arm} 状态和结果不一致")
    return manifests, statuses, rounds, final, methods, audits, no_build


def metric_values(row, phase, common=None):
    result = {code: row.get(a if phase == "A" else b)
              for code, _, a, b, *_ in METRICS}
    if result["T"] is not None and result["T"] >= 999:
        result["T"] = None
    result["Q"] = result["F"] = None
    if common and all(result[k] is not None for k in ("C", "G", "V", "UR")):
        accepted = ("min_coverage", "max_gini", "min_vulnerable", "max_unmet_radius",
                    "max_avg_travel_time", "travel_time_hard")
        bounds = RuleConstraints(**{k: common[k] for k in accepted if k in common})
        if not bounds.travel_time_hard or result["T"] is not None:
            result["Q"] = bounds.violation(result["C"], result["G"], result["V"],
                                           result["UR"], result["T"])
            # Pass B stores C/G/V/UR to four decimals, T to two decimals.
            tolerance = .00005 * (3 + (bounds.max_unmet_radius is not None))
            tolerance += .005 if bounds.travel_time_hard else 0.0
            result["F"] = 0 if result["Q"] > tolerance else (
                1 if result["Q"] <= 1e-9 else None)
    return result


def cn_font(size, bold=False):
    return FontProperties(family="SimSun", size=size, weight="bold" if bold else "normal")


def style_text(fig):
    for label in fig.findobj(match=Text):
        label.set_fontfamily("SimSun")
        label.set_path_effects([])
        # SimSun lacks the Unicode minus and modifier-letter R.
        label.set_text(label.get_text().replace("−", "-").replace("Uᴿ", r"$\mathrm{U}^{\mathrm{R}}$"))


def save(fig, out, number, slices=()):
    style_text(fig)
    fig.savefig(out / f"fig_{number}.png", dpi=300, facecolor="white")
    fig.savefig(out / f"fig_{number}.pdf", facecolor="white")
    for name, box in slices:
        for extension in ("png", "pdf"):
            fig.savefig(out / f"map_{name}.{extension}", dpi=300, facecolor="white",
                        bbox_inches=box)
    plt.close(fig)


def map_panels(columns, rows):
    """Lay out an exact 4.7 x 5.55 inch tile with a fixed map frame."""
    width, height = 4.7, 5.55
    fw, fh = columns * width, rows * height + .48
    fig = plt.figure(figsize=(fw, fh))
    axes, boxes = [], []
    for i in range(rows):
        for j in range(columns):
            x, y = j * width, (rows - 1 - i) * height
            axes.append(fig.add_axes([(x + .13) / fw, (y + .24) / fh,
                                      (width - .26) / fw, (height - .68) / fh]))
            boxes.append(Bbox.from_bounds(x, y, width, height))
    return fig, axes, boxes


def map_legend(ax, handles, **kwargs):
    ax.legend(handles=handles, frameon=False, loc="lower right", prop=cn_font(8),
              borderaxespad=.35, handlelength=1.6, **kwargs)


def marker(color, label, symbol="o"):
    return Line2D([], [], color=color, label=label, marker=symbol, linestyle="", markersize=4.5)


def geo(ax, boundaries, data=None, cmap="viridis", limits=None):
    if data is None:
        boundaries.plot(ax=ax, facecolor="#eef0ef", edgecolor="#c1c5c5", linewidth=.24)
    else:
        frame = boundaries.assign(value=boundaries["street_name"].map(data))
        finite = frame.value.dropna()
        if limits is None and not finite.empty and finite.nunique() == 1:
            value = float(finite.iloc[0])
            label = f"{value:g}"
            colors = frame.value.map(lambda v: "#ffedb7" if pd.notna(v) else "#dfdfdf")
            frame.plot(ax=ax, color=colors, edgecolor="#c1c5c5", linewidth=.24)
            map_legend(ax, [marker("#ffedb7", label, "s")])
        else:
            opts = dict(vmin=limits[0], vmax=limits[1]) if limits else {}
            frame.plot(ax=ax, column="value", cmap=cmap, edgecolor="#c1c5c5", linewidth=.24,
                       missing_kwds={"color": "#dfdfdf"}, **opts)
            if not finite.empty:
                lo, hi = limits or (finite.min(), finite.max())
                cb_ax = ax.inset_axes([.64, .060, .33, .018])
                ax.figure.colorbar(ScalarMappable(norm=Normalize(lo, hi), cmap=cmap),
                                   cax=cb_ax, orientation="horizontal")
                cb_ax.tick_params(labelsize=7, length=1.7, pad=2)
                cb_ax.locator_params(axis="x", nbins=3)
            if frame.value.isna().any():
                ax.text(.965, .103, "■ 缺测或无方案", ha="right", color="#666",
                        transform=ax.transAxes, fontproperties=cn_font(7))
    plot_outer_exteriors(ax, boundaries.geometry.union_all(), color="#343b45", linewidth=.85)
    map_extent(ax, boundaries.total_bounds)
    add_north_arrow(ax, x=.92, y=.91, size=.066)
    add_scale_bar(ax, x=.08, y=.055, target_fraction=.22)


def city_figures(out, boundaries, diagnosis, final, tasks, methods, reviews, supply, facility):
    captions = figure_captions(facility)
    terms = facility_terms(facility)
    xy = Transformer.from_crs("EPSG:4326", MAP_CRS, always_xy=True)
    fig, axes, boxes = map_panels(2, 1)
    geo(axes[0], boundaries)
    axes[0].scatter(*xy.transform([p["lon"] for p in supply], [p["lat"] for p in supply]),
                    s=5, c="#315e85", zorder=4, linewidths=0)
    axes[0].set_title(f"现状{facility}供给", fontproperties=cn_font(12, True))
    map_legend(axes[0], [marker("#315e85", f"现状{facility}供给")])
    geo(axes[1], boundaries, {s: d.get("demand_pop") for s, d in diagnosis.items()}, "YlOrRd")
    axes[1].set_title(f"街道{terms['demand_unit']}", fontproperties=cn_font(12, True))
    fig.suptitle(captions["6-1"], fontproperties=cn_font(15, True))
    save(fig, out, "6-1", zip(("city_existing", "city_demand"), boxes))
    fig, (ax,), boxes = map_panels(1, 1)
    boundaries.plot(ax=ax, color=boundaries.street_name.map({
            row["street_name"]: {"ok": "#397795", "no_build": "#8aa891",
                                 "empty": "#ded6bd"}.get(row["A3"], "#ccc")
            for row in tasks}), edgecolor="white", linewidth=.25)
    plot_outer_exteriors(ax, boundaries.geometry.union_all(), color="#343b45", linewidth=.85)
    map_extent(ax, boundaries.total_bounds)
    add_north_arrow(ax, x=.92, y=.91, size=.066)
    add_scale_bar(ax, x=.08, y=.055, target_fraction=.22)
    map_legend(ax, [marker(color, label, "s")
                       for label, color in [("终选有效", "#397795"),
                                            ("规模达标·本期不建", "#8aa891"),
                                            ("完成诊断，方案为空", "#ded6bd"),
                                            ("其他状态", "#ccc")]])
    ax.set_title("A3 完整协商与反馈方案 · 街道任务状态", fontproperties=cn_font(11, True))
    save(fig, out, "6-2", zip(("city_status",), boxes))
    fig, axes, boxes = map_panels(2, 2)
    for ax, (dim, title) in zip(axes, DIMENSIONS.items()):
        key = {"quality": "equity_gap", "bottomline": "bottomline_actual"}.get(dim, dim + "_gap")
        geo(ax, boundaries, {s: d.get(key) for s, d in diagnosis.items()}, "YlOrRd")
        subtitle = {"quality": "可达性均衡缺口", "bottomline": "已识别问题数（项）"}.get(dim, "诊断缺口")
        ax.set_title(f"{title} · {subtitle}", fontproperties=cn_font(11, True))
    fig.suptitle(captions["6-3"] + "（灰色为缺测或缺证）", fontproperties=cn_font(15, True))
    save(fig, out, "6-3", zip((f"city_{dim}" for dim in DIMENSIONS), boxes))
    fig, axes, boxes = map_panels(2, 1)
    geo(axes[0], boundaries)
    recommended = reviews.get("A3", {}).get("new_points")
    scope = "市域复评纳入"
    if recommended is None:
        recommended = [{"lon": x, "lat": y} for x, y in
                       sorted({xy for r in final.values() for xy in points(r)})]
        scope = "街道终选点坐标去重"
    axes[0].scatter(*xy.transform([p["lon"] for p in recommended],
                                 [p["lat"] for p in recommended]),
                    s=7, c=COLORS["A3"], zorder=4, linewidths=0)
    axes[0].set_title(f"{scope}拟建点（{len(recommended)} 处）", fontproperties=cn_font(11, True))
    map_legend(axes[0], [marker(COLORS["A3"], f"A3 拟建{facility}点位")])
    delta = {s: (r["coverage"] - methods[s, "A2"]["before_coverage"]) * 100
             for s, r in final.items() if methods.get((s, "A2"), {}).get("before_coverage") is not None}
    scale = max((abs(v) for v in delta.values()), default=1) or 1
    geo(axes[1], boundaries, delta, "RdBu", (-scale, scale))
    axes[1].set_title("相对同街道现状的 C 覆盖率变化（百分点）", fontproperties=cn_font(11, True))
    fig.suptitle(named("A3") + f" · {facility}空间优化", fontproperties=cn_font(15, True))
    save(fig, out, "6-4", zip(("city_A3_layout", "city_coverage_change"), boxes))
    if len(reviews) == 4:
        fig, axes, boxes = map_panels(2, 2)
        for ax, arm in zip(axes, ARMS):
            geo(ax, boundaries)
            rows = reviews[arm]["new_points"]
            ax.scatter(*xy.transform([p["lon"] for p in rows], [p["lat"] for p in rows]),
                       s=7, c=COLORS[arm], zorder=4, linewidths=0)
            ax.set_title(f"{named(arm)}（{len(rows)} 处）", fontproperties=cn_font(11, True))
            map_legend(ax, [marker(COLORS[arm], f"{arm} 拟建{facility}点位")])
        fig.suptitle(f"武汉市{facility}各方案市域复评纳入的拟建点位", fontproperties=cn_font(15, True))
        save(fig, out, "6-4b", zip((f"city_{arm}" for arm in ARMS), boxes))


def paired_tables(out, values, diagnosis):
    detail, summary = [], []
    for left, right in PAIRS:
        for code, label, _, _, _, factor, direction, _ in METRICS:
            deltas, high = [], []
            for street, methods in values.items():
                a, b = (methods.get(m, {}).get(code) for m in (left, right))
                if a is None or b is None:
                    continue
                delta = (b-a) * factor
                deltas.append(delta)
                if diagnosis[street].get("severity_overall") in {"high", "critical"}:
                    high.append(delta)
                detail.append(dict(street_name=street, comparison=f"{right}−{left}",
                                   previous=named(left), next=named(right), metric=code,
                                   before=a, after=b, delta=delta))
            q = np.percentile(deltas, [25, 50, 75]) if deltas else [None, None, None]
            improved_n = sum(k*direction > 1e-8 for k in deltas)
            worsened_n = sum(k*direction < -1e-8 for k in deltas)
            n_side = improved_n + worsened_n
            if n_side:
                k_max = max(improved_n, worsened_n)
                p_sign = min(1.0, 2 * sum(math.comb(n_side, i) for i in range(k_max, n_side + 1))
                             / 2 ** n_side)
            else:
                p_sign = None
            p_wilcoxon = None
            if n_side >= 5:
                try:
                    from scipy.stats import wilcoxon

                    stat = wilcoxon(deltas, zero_method="wilcox", alternative="two-sided")
                    p_wilcoxon = float(stat.pvalue)
                except Exception:
                    p_wilcoxon = None
            summary.append(dict(comparison=f"{right}−{left}", previous=named(left),
                                next=named(right), metric=code, label=label, n=len(deltas),
                                q25=q[0], median=q[1], q75=q[2],
                                improved=improved_n,
                                tied=sum(abs(k) <= 1e-8 for k in deltas),
                                worsened=worsened_n,
                                p_sign=p_sign, p_wilcoxon=p_wilcoxon,
                                high_n=len(high), high_improved=sum(k*direction > 1e-8 for k in high)))
    write_table(out, "6-9", summary)
    write_table(out, "paired_detail", detail)
    for number, pairs in (("6-5", PAIRS[:3]), ("6-6", PAIRS[3:])):
        fig, axes = plt.subplots(2, 3, figsize=(13, 7))
        for ax, code in zip(axes.flat, ("C", "G", "V", "T", "UR", "N")):
            rows = [r for r in summary if r["metric"] == code and
                    r["comparison"] in {f"{b}−{a}" for a, b in pairs}]
            for i, row in enumerate(rows):
                if row["n"]:
                    ax.hlines(i, row["q25"], row["q75"], color="#4a7896", lw=3)
                    ax.plot(row["median"], i, "o", color="#ad5938")
            ax.axvline(0, color="#999", lw=.7)
            ax.set_yticks(range(len(rows)),
                          [f"{r['comparison'].replace('−', '-')}（{r['n']}）" for r in rows])
            axis_unit = "百分点" if code in {"C", "V", "UR"} else {"G": "无量纲", "T": "分钟", "N": "处"}[code]
            symbol = r"$\mathrm{U}^{\mathrm{R}}$" if code == "UR" else code
            ax.set_title(f"{symbol} {rows[0]['label']}（{axis_unit}）")
        fig.suptitle(figure_captions(next(iter(diagnosis.values())).get("facility_type", "小学"))[number] + " · 后者减前者 · 点为中位差，线为四分位区间",
                     fontproperties=cn_font(15, True))
        fig.text(.5, .018, "；".join(dict.fromkeys(named(k) for pair in pairs for k in pair)),
                 ha="center", fontproperties=cn_font(9))
        fig.legend(handles=[marker("#ad5938", "中位差"),
                            Line2D([], [], color="#4a7896", lw=3, label="四分位区间"),
                            Line2D([], [], color="#999", lw=.7, label="零差参考线")],
                   loc="lower center", bbox_to_anchor=(.5, .045), ncol=3,
                   frameon=False, prop=cn_font(9))
        fig.tight_layout(rect=(0, .095, 1, .94))
        save(fig, out, number)
    return summary


def diagnostic_table(out, client, facility, streets, audits, refresh):
    path = out / "diagnosis_recomputed.json"
    if refresh or not path.exists():
        rows = [r.to_row() for r in diagnose_all(client, [facility], streets=streets)]
        if len(rows) != len(streets):
            raise RuntimeError(f"诊断只返回 {len(rows)}/{len(streets)} 行")
        pending = path.with_suffix(".tmp")
        pending.write_text(json.dumps(rows, ensure_ascii=False, default=str), encoding="utf-8")
        pending.replace(path)
    raw = index(unpack(path.read_text(encoding="utf-8")), lambda r: r["street_name"], "诊断")
    if set(raw) != set(streets) or any(r["facility_type"] != facility for r in raw.values()):
        raise ValueError("诊断补算范围与批次不符")
    result = {}
    for street, r in raw.items():
        access = (r.get("access") or {}).get("detail", {})
        row = {k: r[k] for k in ("street_name", "county", "facility_type", "severity_overall",
                                "coverage_rate", "accessibility_gini", "vulnerable_coverage",
                                "facility_count", "primary_dimension")}
        row.update(source="报告期统一补算", metric_basis=access.get("metric_basis"),
                   demand_pop=access.get("demand_pop"))
        row["equity_gap"] = (r.get("quality") or {}).get("detail", {}).get("equity_gap")
        for dimension in DIMENSIONS:
            entry = r.get(dimension) or {}
            for key in ("actual", "standard", "gap", "severity", "provenance"):
                row[f"{dimension}_{key}"] = entry.get(key)
        snapshot = audits.get(street, {}).get("diagnosis_snapshot") or {}
        for key in ("coverage_rate", "accessibility_gini", "vulnerable_coverage",
                    "scale_gap", "access_gap", "quality_gap"):
            old, new = snapshot.get(key), row.get(key)
            row[f"history_{key}"] = old
            row[f"delta_{key}"] = new - old if old is not None and new is not None else None
        row["history_severity_overall"] = snapshot.get("severity_overall")
        result[street] = row
    return result, raw


def case_outputs(out, client, boundaries, facility, street, a2, rounds, final, audit, values):
    from synplan.reporting.population_heatmap import add_population_heatmap
    from synplan.reporting.tianditu_basemap import fill_axes_extent, street_basemap
    terms = facility_terms(facility)

    sets = {code: points(row) for code, row in {"A2": a2, **rounds}.items()}
    terminal = final["round_id"]
    prior = {"R0": None, "R1": "R0", "R2": "R1"}[terminal]
    previous = sets[prior] if prior else {}
    selected = sets[terminal]
    added = sorted(selected.keys() - previous.keys()) if prior else []
    removed = sorted(previous.keys() - selected.keys()) if prior else []
    retained = selected.keys() & previous.keys()
    labels = {p: f"P{i:02d}" for i, p in enumerate(added, 1)}
    rows = [dict(code="现状", name="Pass B 运行现状", C=a2.get("before_coverage"),
                 G=a2.get("before_gini"), V=a2.get("before_vulnerable"),
                 T=a2.get("before_travel"), N=0, final_selection=False)]
    for code in sets:
        prev = {"R0": "A2", "R1": "R0", "R2": "R1"}.get(code)
        current = sets[code]
        rows.append(dict(code=code if code == "A2" else f"A3·{code}", name=named(code),
                         compares_with=named(prev) if prev else None,
                         in_both=len(current.keys() & sets[prev].keys()) if prev else None,
                         added=len(current.keys() - sets[prev].keys()) if prev else None,
                         removed=len(sets[prev].keys() - current.keys()) if prev else None,
                         final_selection=code == terminal, **values[code]))
    write_table(out, "6-11", rows)
    review = audit.get("final_independent_review", {})
    actions = audit.get("subject_agent_action", {})
    evidence = []
    for xy in added:
        p = selected[xy]
        screen = next((r for r in review.get("spatial_screen", [])
                       if r.get("candidate_id") == p.get("cand_id")), {})
        evidence.append(dict(figure_label=labels[xy], cand_id=p.get("cand_id"),
                             lon=xy[0], lat=xy[1], source=p.get("source"), round=terminal,
                             comparison=f"{terminal}−{prior}", feedback_action=actions,
                             spatial_decision=screen.get("decision"), spatial_hits=screen.get("hits"),
                             independent_review_scope="整个终选点集"))
    write_table(out, "6-12", evidence)
    (out / "case_audit.json").write_text(json.dumps({
        "rule_audit": audit.get("rule_audit"), "radius_rule": audit.get("radius_rule"),
        "negotiation_rounds": audit.get("negotiation_rounds"), "subject_agent_action": actions,
        "subject_actions": [{"role": r.get("role"), "action": r.get("action")}
                            for r in audit.get("subject_agent_reasoning", [])],
        "final_independent_review": review,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    region = boundaries[boundaries.street_name == street]
    geom = region.geometry.union_all()
    cells = loaders.load_street_cells(client, street)
    standards = load_standards(client, facility)
    access_minutes = standards.access_time.value if standards.access_time else 15.0
    catchment_m = unpack(a2.get("audit_json")).get("catchment_m")
    if catchment_m is None:
        catchment_m = access_minutes * config.WALK_SPEED_KMH * 1000 / 60
    radius_m = (audit.get("radius_rule") or {}).get("R_m") or 0
    query_buffer_m = max(catchment_m, radius_m)
    supply = loaders.load_supply(client, street, facility, buffer_m=query_buffer_m)
    inside_ids = {p["facility_id"] for p in loaders.load_local_supply(client, street, facility)}
    tx = Transformer.from_crs("EPSG:4326", MAP_CRS, always_xy=True)
    buffer_geom = geom.buffer(query_buffer_m)
    fig, panels, boxes = map_panels(2, 2)
    for ax in panels:
        map_extent(ax, buffer_geom.bounds, side_pad=.002, bottom_pad=.002, top_pad=.002)
    extent = fill_axes_extent(panels[0])
    basemap = "天地图"
    try:
        raster, _ = street_basemap(extent, key=config.TIANDITU_SERVER_KEY,
                                  cache_dir=config.CACHE_DIR / "tianditu", fade=.52)
    except (RuntimeError, OSError, ValueError):
        raster, basemap = None, "街道边界底图"
    facility_points = []
    for p in supply:
        x, y = tx.transform(p["lon"], p["lat"])
        inside = p["facility_id"] in inside_ids
        facility_points.append((x, y, p["name"], inside))
    write_table(out, "case_supply", [
        dict(facility_id=p["facility_id"], name=p["name"], lon=p["lon"], lat=p["lat"],
             location="街道内" if p["facility_id"] in inside_ids else "街道外查询缓冲区",
             supply_query_buffer_m=query_buffer_m,
             street_walk_threshold_m=catchment_m, policy_service_radius_m=radius_m) for p in supply
    ])
    planned_labels = {xy: f"S{i:02d}" for i, xy in enumerate(
        sorted(set().union(*(g.keys() for g in sets.values())) - labels.keys()), 1)}
    planned_labels.update(labels)
    write_table(out, "case_all_points", [dict(scheme=named(code), cand_id=p.get("cand_id"),
                lon=xy[0], lat=xy[1], source=p.get("source"), figure_label=planned_labels[xy],
                final_selection=code == terminal) for code, group in sets.items()
                for xy, p in sorted(group.items())])
    for ax, (code, group) in zip(panels, sets.items()):
        if raster is not None:
            ax.imshow(raster, extent=(extent[0], extent[2], extent[1], extent[3]), zorder=-1)
        else:
            region.plot(ax=ax, color="#f2f0e9", zorder=-1)
        ax.set_xlim(extent[0], extent[2])
        ax.set_ylim(extent[1], extent[3])
        add_population_heatmap(ax, cells, geom, demand_col=config.demand_col_for(facility),
                              max_alpha=.30)
        for line in ([buffer_geom] if buffer_geom.geom_type == "Polygon" else buffer_geom.geoms):
            ax.plot(*line.exterior.xy, color="#496984", linewidth=.75, linestyle="--", zorder=3)
        plot_outer_exteriors(ax, geom, color="#30343a", linewidth=1)
        for x, y, _, inside in facility_points:
            ax.scatter(x, y, marker="s", s=23, facecolor="#30343a" if inside else "white",
                       edgecolor="#30343a", linewidth=.7, zorder=4)
        for xy in group:
            is_new = code == terminal and xy in labels
            ax.scatter(*tx.transform(*xy), s=130 if is_new else 37, marker="*" if is_new else "o",
                       color=COLORS["A3"] if is_new else "#147b75",
                       edgecolor=COLORS["A3"] if is_new else "white", zorder=5)
        if code == terminal:
            for xy in removed:
                ax.scatter(*tx.transform(*xy), s=37, marker="x", color="#7b3331", zorder=5)
        label_named_points(ax, [(x, y, name) for x, y, name, _ in facility_points] +
                           [(*tx.transform(*xy), planned_labels[xy]) for xy in group],
                           fontsize=7, connectors=False, max_distance=17)
        ax.set_title(named(code) + ("（终选）" if code == terminal else ""),
                     fontproperties=cn_font(12, True))
        add_north_arrow(ax, x=.92, y=.91, size=.063)
        add_scale_bar(ax, x=.08, y=.055)
        handles = [
            Line2D([], [], color="#30343a", lw=1, label="街道界"),
            Line2D([], [], color="#496984", linestyle="--", lw=.8,
                   label=f"供给查询缓冲 {query_buffer_m:g} m"),
            marker("#30343a", "街道内现状设施", "s"),
            Line2D([], [], marker="s", linestyle="", markerfacecolor="white",
                   markeredgecolor="#30343a", markersize=4.5, label="街道外纳入供给"),
            marker("#147b75", f"终选保留 {prior} 点位（{len(retained)}）"
                   if code == terminal and prior else "本轮拟建点位"),
            Patch(facecolor="#e99073", alpha=.5, label=terms["heat"]),
        ]
        if code == terminal and added:
            handles.append(marker(COLORS["A3"], f"终选较 {prior} 新纳入（{len(added)}）", "*"))
        if code == terminal and removed:
            handles.append(marker("#7b3331", f"终选较 {prior} 移除（{len(removed)}）", "x"))
        map_legend(ax, handles)
    fig.suptitle(f"{street} · {facility}方案与点位演变", fontproperties=cn_font(17, True))
    save(fig, out, "6-7", zip((f"case_{code}" for code in sets), boxes))
    return basemap


def mechanism_outputs(out, case_doc):
    rule_rows = [
        ("规则识别", "设施类型、适用范围、指标、使用阶段",
         "已审核可执行规则、绑定与来源；适用性检查和消歧", "实际规则编号、条款和阈值来源"),
        ("诊断阈值", "规则值、方法学默认及路网评价",
         "按四维指标计算并记录缺口；缺少绑定时明示默认值", "四维诊断和阈值来源"),
        ("空间准入", "候选点、生态文化空间要素、硬规则绑定",
         "核验面相交与点邻域；已核验的强制规则或项目核心区约束可排除；提示类保留复核",
         "排除、待复核或通过的空间记录"),
        ("优化约束", "诊断结果、同类政策指标和规则服务半径",
         "静态界用于 A2；A3 保存共同静态界，并在允许范围内协商软目标；软界可按项目系数转换为求解约束",
         "候选排序权重、阈值、求解结果和违反量"),
        ("终选复核", "实际采用轮次与候选点",
         "重算网络指标、容量分配与空间筛查；市域统一复评合并后再计算",
         "终选结果、复算及空间风险台账"),
    ]
    agent_rows = [
        ("价值角色", "底线管控", "查规则和探测结果，给底线审查意见", "只读审查"),
        ("价值角色", "规模总量", "查数量和容量依据，给规模审查意见", "只读审查"),
        ("价值角色", "支撑能力", "查覆盖与可达证据，提交带规则编号的覆盖提案", "C 目标"),
        ("价值角色", "空间品质", "查均衡与重点人群证据，提交带规则编号的提案", "G、V 目标"),
        ("协调求解", "提案校验与协调器", "核对条款、角色、可谈界和硬规则；比较贪心探测方案、记录张力与软目标让步", "协商后约束 → R0"),
        ("仿真主体", "居民主体", "识别未满足需求及优先格网", "居民优先格网"),
        ("仿真主体", "设施主体", "识别容量压力及需优先关注的设施", "优先设施"),
        ("仿真主体", "规划主体", "检查方案效果与新增规模", "是否扩展、拟建数量上限"),
        ("闭环求解", "R1／R2 与终选", "仿真修正评价；溢出触发或主体要求扩展时补候选并重算；按共同口径排序", "R0／R1／R2 的实际终选"),
    ]
    write_table(out, "6-14", [dict(stage=s, input=i, implementation=m, output=o)
                              for s, i, m, o in rule_rows])
    write_table(out, "6-15", [dict(layer=l, role=r, implementation=m, output=o)
                              for l, r, m, o in agent_rows])
    negotiation = case_doc.get("negotiation_rounds", [])
    write_table(out, "6-16", [
        dict(phase="价值协商", round=r["round"], action=r.get("action"), bounds=r.get("bounds"),
             tensions=r.get("tensions"), concessions=r.get("concessions")) for r in negotiation
    ] + [
        dict(phase="提案校验", action=event) for event in case_doc.get("value_agent_reasoning", [])
        if "accepted" in event
    ] + [
        dict(phase="主体反馈", role=r.get("role"), action=r.get("action"))
        for r in case_doc.get("subject_agent_reasoning", [])
    ])
    diagrams = {
        "6-8": [
            ("规则输入", "已审核规则及运行绑定\n设施类型、指标、适用范围和使用阶段"),
            ("匹配与溯源", "读取适用规则并消歧\n记录规则编号、条款与方法学默认"),
            ("进入计算", "诊断阈值评估缺口\n空间要素筛查拟建候选\n指标界、服务半径和优先权重进入优化"),
            ("输出与复核", "保留阈值来源与候选筛查记录\n对终选点复算并再次筛查"),
        ],
        "6-9": [
            ("观察与提案", "四类价值角色 · 规则、诊断、试算和历史记录\n模型可多步调用已注册工具，产出核查意见或提案"),
            ("校验与 R0", "校验角色权限、条款编号及数值边界\n协调软目标，NSGA-II 生成协商后初始方案"),
            ("R1 与 R2", "居民、设施、规划主体回传动作\n仿真修正评价；触发时补候选或调整上限并重算"),
            ("终选与独立复算", "按强制项、共同规则、有效覆盖、均衡和点数等排序\n记录实际采用轮次与最终空间筛查"),
        ],
    }
    for number, stages in diagrams.items():
        fig, ax = plt.subplots(figsize=(8.8, 4.65))
        ax.set_axis_off()
        fig.suptitle(CAPTIONS[number], fontproperties=cn_font(16, True), y=.97)
        for i, (title, content) in enumerate(stages):
            y = .95 - i*.231
            ax.text(.03, y, title, transform=ax.transAxes, va="top",
                    color="#245b76", fontproperties=cn_font(12, True))
            ax.text(.30, y, content, transform=ax.transAxes, va="top", linespacing=1.4,
                    fontproperties=cn_font(10.5))
            if i < len(stages)-1:
                ax.annotate("", xy=(.082, y-.193), xytext=(.082, y-.082),
                            xycoords="axes fraction",
                            arrowprops={"arrowstyle":"-|>", "color":"#444", "lw":.8})
        fig.legend(handles=[Line2D([], [], color="#245b76", marker="s", linestyle="",
                                   label="处理阶段"),
                            marker("#444", "处理内容及证据", ".")],
                   loc="lower center", ncol=2, frameon=False, prop=cn_font(8.5))
        save(fig, out, number)


def rule_tables(out, audits, methods, raw):
    from collections import defaultdict

    hits = defaultdict(set)
    entries = {}

    def collect(street, stage, record):
        key = (stage, json.dumps(record, ensure_ascii=False, sort_keys=True))
        hits[key].add(street)
        entries[key] = record

    for street, doc in audits.items():
        audit = doc["audit"]
        for entry in audit.get("rule_audit", []):
            if "metric" in entry:
                collect(street, "Pass A 优化约束", entry)
        if audit.get("radius_rule"):
            radius = {k: v for k, v in audit["radius_rule"].items() if k != "unmet_now"}
            collect(street, "Pass A 服务半径", radius)
    for (street, arm), r in methods.items():
        if arm != "A2":
            continue
        doc = unpack(r.get("audit_json")) or {}
        for entry in doc.get("rule_audit", []):
            if "metric" in entry:
                collect(street, "Pass B 静态规则", entry)
        # policy 口径：千人学位标准进入街道池判定与市级总量核算（引用逐街道留痕）
        gate = doc.get("policy_gate")
        if gate and gate.get("gate") == "edu_scale_pool":
            import re as _re

            found = _re.search(r"NRM-[A-Z]{3}-[0-9A-F]+", gate.get("ratio_source") or "")
            collect(street, "规模池判定与市级总量（千人学位标准）", {
                "metric": "capacity_seats",
                "rule_id": found.group(0) if found else None,
                "ratio_source": gate.get("ratio_source"),
                "service_population": gate.get("service_population"),
                "ks": gate.get("ks"),
                "deficit_seats": gate.get("deficit_seats"),
                "note": "65座/千人，denominator=service_population（与规则声明一致）"})
    for street, row in raw.items():
        for entry in unpack(row.get("standards_provenance")) or []:
            collect(street, "报告期诊断阈值", entry)
    write_table(out, "6-4", [dict(stage=k[0], street_count=len(v), **entries[k])
                            for k, v in sorted(hits.items())])
    audit_rows = []
    for row in raw.values():
        for dim, label in DIMENSIONS.items():
            data = row.get(dim) or {}
            audit_rows.append(dict(street_name=row["street_name"], dimension=label,
                                   **{k: data.get(k) for k in ("headline", "actual", "standard",
                                                               "provenance", "detail")}))
    write_table(out, "6-5", audit_rows)


def review_tables(out, facility):
    reviews, rows = {}, []
    baseline = None
    for arm in ARMS:
        path = out / f"review_{arm}.json"
        if not path.exists():
            rows.append(dict(arm=arm, name=named(arm), status="待统一复评"))
            continue
        doc = unpack(path.read_text(encoding="utf-8"))
        if doc["arm"] != arm or not doc["full_city"] or doc["smoke_parameters"]:
            raise ValueError(f"{path} 的复评范围、参数或实验组不符")
        review = next(r for r in doc["results"] if r["facility_type"] == facility)
        if review["bases"] != ["network"]:
            raise ValueError(f"{arm} 复评未采用统一路网")
        if baseline is None:
            baseline = review["before"]
        else:
            for key, value in baseline.items():
                other = review["before"].get(key)
                if (value is None) != (other is None) or (value is not None and
                        not np.isclose(value, other, atol=1e-8, rtol=1e-10)):
                    raise ValueError(f"{arm} 市域共同基线不一致 {key}")
        reviews[arm] = review
        rows.append(dict(arm=arm, name=named(arm), status="统一路网复评", run_id=doc.get("source_run"),
                         recommended=review["input_recommendations"],
                         coordinate_unique=review["unique_recommendations"],
                         spatial_screened=len(review["spatial_screen"]),
                         spatial_review=sum(s["decision"] == "review" for s in review["spatial_screen"]),
                         admitted=review["new_facilities"], source_file=path.name,
                         **review["after"]))
    if baseline is not None:
        rows.insert(0, dict(arm="现状", name="已建供给共同基线", status="统一路网复评",
                            admitted=0, **baseline))
    write_table(out, "6-8", rows)
    return reviews, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pass-a", type=Path, required=True, help="PassA 产物目录")
    parser.add_argument("--pass-b", type=Path, required=True, help="PassB 产物目录")
    parser.add_argument("--facility-type", default="小学")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", default="安山街道")
    parser.add_argument("--refresh-diagnosis", action="store_true")
    args = parser.parse_args()
    out, facility = args.output, args.facility_type
    manifests, statuses, rounds, final, methods, audits, no_build = load_panel(
        args.pass_a, args.pass_b, facility)
    out.mkdir(parents=True, exist_ok=True)
    set_map_fonts()
    plt.rcParams.update({"font.family": ["Times New Roman", "SimSun"],
                         "mathtext.fontset": "custom",
                         "mathtext.rm": "Times New Roman", "mathtext.it": "SimSun",
                         "mathtext.bf": "Times New Roman", "mathtext.cal": "SimSun"})
    with PostGISClient() as client:
        boundaries = client.gdf("SELECT district_name AS street_name, district_code AS street_code, "
                                "county_name AS county, geom FROM data.data_boundaries")
        boundaries = boundaries[boundaries.street_name.isin(statuses["A"])].to_crs(MAP_CRS)
        boundaries["street_code"] = boundaries.street_code.replace(r"^\s*$", None, regex=True)
        actual_codes = boundaries.street_code.dropna()
        if boundaries.street_name.duplicated().any() or actual_codes.duplicated().any():
            raise ValueError("发现街道名或非空街道编码重复")
        street_codes = dict(zip(boundaries.street_name, boundaries.street_code))
        if street_codes.keys() != statuses["A"].keys():
            raise ValueError("实验范围与街道空间编码不一致")
        streets = sorted(street_codes)
        diagnosis, raw = diagnostic_table(out, client, facility, streets, audits, args.refresh_diagnosis)
        tasks, scheme, feedback, values = [], [], [], {}
        for street in streets:
            stage_a = statuses["A"][street]["stage_status"]
            stage_b = statuses["B"][street]["stage_status"]
            key = dict(street_name=street, street_code=street_codes[street],
                       join_key=street_codes[street] or f"name:{street}", facility_type=facility)
            d = diagnosis[street]
            d["street_code"] = street_codes[street]
            tasks.append(dict(**key, diagnosis_A=stage_a.get("diagnosis"),
                              diagnosis_B=stage_b.get("diagnosis"), **stage_b.get("arms", {}),
                              A3=("no_build" if street in no_build else stage_a.get("loop")),
                              terminal_round=final.get(street, {}).get("round_id")))
            common = unpack(methods.get((street, "A2"), {}).get("constraints_json"))
            values[street] = {}
            for code in (*ARMS, *ROUNDS):
                phase = "B" if code in ("A0", "A1", "A2") else "A"
                row = (methods.get((street, code)) if phase == "B" else
                       final.get(street) if code == "A3" else rounds.get((street, code)))
                row = row or {}
                metric = metric_values(row, phase, common)
                basis = ((unpack(row.get("audit_json")) or {}).get("metric_basis") if phase == "B"
                         else audits.get(street, {}).get("audit", {}).get("metric_basis"))
                scheme.append(dict(**key, pass_code=f"Pass {phase}", run_id=manifests[phase]["run_id"],
                                   arm=code if code in ARMS else "A3", record=code, name=named(code),
                                   round=row.get("round_id"), final_selection=row.get("final_selection"),
                                   status=row.get("status") or stage_a.get("loop"),
                                   metric_basis=basis, raw_common_violation=row.get("common_rule_violation"),
                                   common_threshold_source="Pass B A2 静态界" if common else None,
                                   **metric))
                if basis == "network" and row.get("status") == "ok":
                    values[street][code] = metric
            if street not in final:
                continue
            action = audits[street]["audit"].get("subject_agent_action", {})
            for left, right in PAIRS[3:]:
                first, second = (rounds[street, code] for code in (left, right))
                x, y = points(first), points(second)
                feedback.append(dict(**key, comparison=f"{right}−{left}", previous=named(left),
                                     next=named(right), added=len(y.keys()-x.keys()),
                                     removed=len(x.keys()-y.keys()), retained=len(x.keys() & y.keys()),
                                     action_expand=action.get("expand") if right == "R2" else None,
                                     method=second["method"], note=second.get("note"),
                                     terminal_round=final[street]["round_id"],
                                     accepted=second["final_selection"]))
        write_table(out, "6-6", tasks)
        write_table(out, "diagnosis", list(diagnosis.values()))
        write_table(out, "schemes", scheme)
        write_table(out, "6-10", feedback)
        rule_tables(out, audits, methods, raw)
        group = pd.DataFrame(diagnosis.values())
        district = group.groupby("county", dropna=False).agg(
            streets=("street_name", "count"), demand_pop=("demand_pop", "sum"),
            mean_street_coverage=("coverage_rate", "mean"),
            severe_streets=("severity_overall", lambda s: s.isin(["high", "critical"]).sum()),
            bottomline_evaluable=("bottomline_gap", "count"), scale_evaluable=("scale_gap", "count"),
            access_evaluable=("access_gap", "count"), quality_evaluable=("quality_gap", "count"),
            bottomline_gap_mean=("bottomline_gap", "mean"), scale_gap_mean=("scale_gap", "mean"),
            access_gap_mean=("access_gap", "mean"), quality_gap_mean=("quality_gap", "mean"))
        district.to_csv(out / "table_6-7.csv", encoding="utf-8-sig")
        reviews, city_rows = review_tables(out, facility)
        supply = {p["facility_id"]: p for street in streets
                  for p in loaders.load_local_supply(client, street, facility)}
        city_figures(out, boundaries, diagnosis, final, tasks, methods, reviews, list(supply.values()), facility)
        paired_tables(out, values, diagnosis)
        street = args.case
        round_streets = {k[0] for k in rounds}
        if street in no_build:
            raise ValueError(f"案例街道 {street} 为'本期不建'分支（无逐轮记录），"
                             "请改选池内有效方案街道（--case）")
        if street not in final or street not in round_streets:
            raise ValueError(f"案例街道 {street} 缺少完整逐轮记录，请改选（--case）")
        case_rounds = {r: rounds[street, r] for r in ROUNDS}
        basemap = case_outputs(out, client, boundaries, facility, street, methods[street, "A2"],
                               case_rounds, final[street], audits[street]["audit"], values[street])
        mechanism_outputs(out, audits[street]["audit"])

    write_table(out, "6-1", [dict(pass_code=f"Pass {p}", **m) for p, m in manifests.items()])
    write_table(out, "6-2a", [dict(pass_code="Pass A" if c == "A3" else "Pass B", code=c,
                                name=named(c), result="唯一终选" if c == "A3" else "该组结果")
                              for c in ARMS])
    write_table(out, "6-2b", [dict(code=f"A3·{r}", name=named(r),
                                final_count=sum(row["round_id"] == r for row in final.values()))
                              for r in ROUNDS])
    write_table(out, "6-3", [dict(code=k.replace("UR", "Uᴿ"), name=label, field_pass_a=a,
                               field_pass_b=b, field_city=city, definition=definition,
                               direction="增加" if direction > 0 else "减少",
                               delta_unit="百分点" if factor == 100 else "分钟" if k == "T"
                               else "处" if k == "N" else "无量纲")
                             for k, label, a, b, city, factor, direction, definition in METRICS])
    write_table(out, "6-13", [
        dict(issue="现状服务盲区", action="优先排查覆盖缺口高且适龄需求集中的地段",
             evidence="图6-1、图6-3；核对实际步行入口与通行条件"),
        dict(issue="候选点与提示图层重叠", action="核对法定边界和具体保护条款",
             evidence="表6-8、表6-12；warning 命中交业务复核"),
        dict(issue="容量多为方法学估计", action="补录学段实际学位、班额及跨界服务资料",
             evidence="表6-5、表6-8；取得实测资料后再核验千人配置"),
        dict(issue="完整方案增加设施投入", action="按覆盖、均衡和新增规模开展分期比选",
             evidence="表6-8、表6-9；地块和实施成本需独立核验"),
    ])
    retention_base = [v for v in values.values() if v.get("A2", {}).get("F") == 1]
    write_table(out, "compliance_retention", [{
        "A2_feasible": len(retention_base),
        "A3_retained": sum(v.get("A3", {}).get("F") == 1 for v in retention_base),
        "A3_lost": sum(v.get("A3", {}).get("F") == 0 for v in retention_base),
        "A3_unknown": sum(v.get("A3", {}).get("F") is None for v in retention_base),
    }])
    (out / "sources.json").write_text(json.dumps({
        "pass_a": str(args.pass_a.resolve()), "pass_b": str(args.pass_b.resolve()),
        "facility_type": facility, "case": street, "basemap": basemap, "streets": len(tasks),
        "reviewed_arms": list(reviews), "figures": figure_captions(facility),
        "missing_street_codes": int(boundaries.street_code.isna().sum()),
        "diagnosis_snapshot_comparisons": len(audits),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{out}  街道 {len(tasks)}  A3终选 {len(final)}  市域复评 {list(reviews)}  案例底图 {basemap}")


if __name__ == "__main__":
    main()
