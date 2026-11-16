# -*- coding: utf-8 -*-
"""
benchmark_visualizer.py - v5.9-v17 统一benchmark可视化模块
run_5和run_6共享，生成方法对比图、配对消融图、HTML汇总报告等。
"""
import json
import os
import math
from pathlib import Path
from collections import defaultdict


def _safe_float(v, default=0.0):
    try:
        if v is None:
            return default
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return default
        return f
    except (ValueError, TypeError):
        return default


def generate_method_comparison_chart(records, output_path, title="方法综合得分对比"):
    """生成方法综合得分对比柱状图。"""
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        import numpy as np
        # v5.9-v17: 设置中文字体
        plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'DejaVu Sans']
        plt.rcParams['axes.unicode_minus'] = False
    except ImportError:
        print("[WARN] matplotlib未安装，跳过图表生成")
        return None

    by_method = defaultdict(list)
    for r in records:
        if r.get("ok") and r.get("composite_score") is not None:
            by_method[r["method"]].append(_safe_float(r.get("composite_score")))

    if not by_method:
        return None

    methods = sorted(by_method.keys())
    means = [np.mean(by_method[m]) for m in methods]
    stds = [np.std(by_method[m]) for m in methods]

    fig, ax = plt.subplots(figsize=(12, 6))
    x = np.arange(len(methods))
    bars = ax.bar(x, means, yerr=stds, capsize=5, color='#4F81BD', alpha=0.8, edgecolor='white')
    ax.set_xticks(x)
    ax.set_xticklabels(methods, rotation=30, ha='right', fontsize=9)
    ax.set_ylabel('综合得分', fontsize=11)
    ax.set_title(title, fontsize=13, fontweight='bold')
    ax.set_ylim(0, 1.05)
    ax.grid(axis='y', alpha=0.3)
    for bar, mean in zip(bars, means):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.02,
                f'{mean:.3f}', ha='center', va='bottom', fontsize=9)
    plt.tight_layout()
    fig.savefig(output_path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    return output_path


def generate_metrics_radar_chart(records, output_path, title="方法指标雷达图"):
    """生成四指标雷达图。"""
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        import numpy as np
        # v5.9-v17: 设置中文字体
        plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'DejaVu Sans']
        plt.rcParams['axes.unicode_minus'] = False
    except ImportError:
        return None

    metrics_keys = ["coverage", "elderly_coverage", "gini_inv", "travel_inv"]
    metrics_labels = ["覆盖率", "老年覆盖", "公平性", "可达性"]

    by_method = defaultdict(lambda: defaultdict(list))
    for r in records:
        if not r.get("ok") or not r.get("composite_gap"):
            continue
        gap = r["composite_gap"]
        for k in metrics_keys:
            by_method[r["method"]][k].append(_safe_float(gap.get(k)))

    if not by_method:
        return None

    methods = sorted(by_method.keys())
    angles = np.linspace(0, 2 * np.pi, len(metrics_keys), endpoint=False).tolist()
    angles += angles[:1]

    fig, ax = plt.subplots(figsize=(8, 8), subplot_kw=dict(polar=True))
    colors = ['#4F81BD', '#C0504D', '#9BBB59', '#8064A2', '#4BACC6', '#F79646']

    for i, m in enumerate(methods):
        values = [np.mean(by_method[m][k]) for k in metrics_keys]
        values += values[:1]
        ax.plot(angles, values, 'o-', linewidth=2, label=m, color=colors[i % len(colors)])
        ax.fill(angles, values, alpha=0.1, color=colors[i % len(colors)])

    ax.set_xticks(angles[:-1])
    ax.set_xticklabels(metrics_labels, fontsize=11)
    ax.set_ylim(0, 1)
    ax.set_title(title, fontsize=13, fontweight='bold', pad=20)
    ax.legend(loc='upper right', bbox_to_anchor=(1.3, 1.1), fontsize=9)
    plt.tight_layout()
    fig.savefig(output_path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    return output_path


def generate_paired_ablation_chart(records, output_path, title="配对消融对比（Critique vs NoCritique）"):
    """生成配对消融对比图。"""
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        import numpy as np
        # v5.9-v17: 设置中文字体
        plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'DejaVu Sans']
        plt.rcParams['axes.unicode_minus'] = False
    except ImportError:
        return None

    pairs = [
        ("MultiAgent", "MultiAgent-NoCritique"),
        ("Rules+MultiAgent", "Rules+MultiAgent-NoCritique"),
    ]

    fig, axes = plt.subplots(1, 2, figsize=(14, 6))
    metrics_to_plot = [
        ("composite_score", "综合得分"),
        ("coverage", "覆盖率"),
    ]

    for ax_idx, (metric_key, metric_label) in enumerate(metrics_to_plot):
        ax = axes[ax_idx]
        pair_labels = []
        crit_means = []
        nocrit_means = []
        x = np.arange(len(pairs))
        width = 0.35

        for crit_m, nocrit_m in pairs:
            crit_vals = [_safe_float(r.get(metric_key) if metric_key == "composite_score"
                         else (r.get("metrics") or {}).get(metric_key))
                         for r in records if r.get("method") == crit_m and r.get("ok")]
            nocrit_vals = [_safe_float(r.get(metric_key) if metric_key == "composite_score"
                           else (r.get("metrics") or {}).get(metric_key))
                           for r in records if r.get("method") == nocrit_m and r.get("ok")]
            pair_labels.append(f"{crit_m}\nvs\n{nocrit_m}")
            crit_means.append(np.mean(crit_vals) if crit_vals else 0)
            nocrit_means.append(np.mean(nocrit_vals) if nocrit_vals else 0)

        bars1 = ax.bar(x - width/2, crit_means, width, label='Critique（有批评）', color='#4F81BD', alpha=0.8)
        bars2 = ax.bar(x + width/2, nocrit_means, width, label='NoCritique（无批评）', color='#C0504D', alpha=0.8)
        ax.set_xticks(x)
        ax.set_xticklabels(pair_labels, fontsize=9)
        ax.set_ylabel(metric_label, fontsize=11)
        ax.set_title(f'{metric_label}对比', fontsize=12, fontweight='bold')
        ax.legend(fontsize=9)
        ax.grid(axis='y', alpha=0.3)
        for bars in [bars1, bars2]:
            for bar in bars:
                ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.01,
                        f'{bar.get_height():.3f}', ha='center', va='bottom', fontsize=8)

    plt.suptitle(title, fontsize=14, fontweight='bold')
    plt.tight_layout()
    fig.savefig(output_path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    return output_path


def generate_scenario_grouped_chart(records, output_path, title="按场景分组的综合得分"):
    """按场景分组生成对比图。"""
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        import numpy as np
        # v5.9-v17: 设置中文字体
        plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'DejaVu Sans']
        plt.rcParams['axes.unicode_minus'] = False
    except ImportError:
        return None

    by_scenario = defaultdict(lambda: defaultdict(list))
    for r in records:
        if r.get("ok") and r.get("composite_score") is not None:
            scenario = r.get("scenario", "unknown")
            by_scenario[scenario][r["method"]].append(_safe_float(r.get("composite_score")))

    if not by_scenario:
        return None

    scenarios = sorted(by_scenario.keys())
    all_methods = sorted({m for s in by_scenario for m in by_scenario[s]})
    x = np.arange(len(scenarios))
    width = 0.8 / max(len(all_methods), 1)

    fig, ax = plt.subplots(figsize=(14, 7))
    colors = ['#4F81BD', '#C0504D', '#9BBB59', '#8064A2', '#4BACC6', '#F79646']

    for i, m in enumerate(all_methods):
        means = [np.mean(by_scenario[s].get(m, [0])) for s in scenarios]
        ax.bar(x + i * width - 0.4 + width/2, means, width, label=m,
               color=colors[i % len(colors)], alpha=0.8)

    ax.set_xticks(x)
    ax.set_xticklabels(scenarios, fontsize=10)
    ax.set_ylabel('综合得分', fontsize=11)
    ax.set_title(title, fontsize=13, fontweight='bold')
    ax.legend(fontsize=9, ncol=2)
    ax.grid(axis='y', alpha=0.3)
    ax.set_ylim(0, 1.1)
    plt.tight_layout()
    fig.savefig(output_path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    return output_path


def generate_html_summary(records, output_path, metadata=None, paired_summary=None):
    """生成HTML汇总报告。"""
    metadata = metadata or {}
    by_method = defaultdict(list)
    for r in records:
        if r.get("ok"):
            by_method[r["method"]].append(r)

    # 方法汇总表
    method_rows = ""
    for m in sorted(by_method.keys()):
        recs = by_method[m]
        n = len(recs)
        composites = [_safe_float(r.get("composite_score")) for r in recs]
        avg_comp = sum(composites) / n if n else 0
        coverages = [_safe_float((r.get("metrics") or {}).get("coverage")) for r in recs]
        avg_cov = sum(coverages) / n if n else 0
        ginís = [_safe_float((r.get("metrics") or {}).get("gini")) for r in recs]
        avg_gini = sum(ginís) / n if n else 0
        elderlys = [_safe_float((r.get("metrics") or {}).get("elderly_coverage")) for r in recs]
        avg_elderly = sum(elderlys) / n if n else 0
        travels = [_safe_float((r.get("metrics") or {}).get("avg_travel_time")) for r in recs]
        avg_travel = sum(travels) / n if n else 0
        method_rows += f"""<tr>
            <td>{m}</td><td>{n}</td><td>{avg_comp:.4f}</td>
            <td>{avg_cov:.4f}</td><td>{avg_gini:.4f}</td>
            <td>{avg_elderly:.4f}</td><td>{avg_travel:.2f}</td>
        </tr>"""

    # 配对消融表
    paired_rows = ""
    if paired_summary:
        details = paired_summary.get("details", [])
        for d in details:
            pa = d.get("paired_ablation", {})
            paired_rows += f"""<tr>
                <td>{d.get('case_id', '')}</td>
                <td>{d.get('crit_method', '')}</td>
                <td>{d.get('nocrit_method', '')}</td>
                <td>{'✓' if pa.get('paired_ablation_valid') else '✗'}</td>
                <td>{'✓' if pa.get('proposal_hash_match') else '✗'}</td>
                <td>{'✓' if pa.get('candidate_pool_hash_match') else '✗'}</td>
            </tr>"""

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>Benchmark 汇总报告</title>
<style>
body {{ font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif; margin: 20px; background: #f8fafc; color: #1e293b; }}
h1 {{ color: #0f172a; border-bottom: 3px solid #4F81BD; padding-bottom: 10px; }}
h2 {{ color: #334155; margin-top: 30px; }}
.card {{ background: white; border-radius: 8px; padding: 20px; margin: 15px 0; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }}
table {{ border-collapse: collapse; width: 100%; margin: 10px 0; }}
th, td {{ border: 1px solid #e2e8f0; padding: 8px 12px; text-align: center; }}
th {{ background: #4F81BD; color: white; }}
tr:nth-child(even) {{ background: #f1f5f9; }}
.badge-pass {{ background: #dcfce7; color: #166534; padding: 2px 8px; border-radius: 4px; }}
.badge-fail {{ background: #fee2e2; color: #991b1b; padding: 2px 8px; border-radius: 4px; }}
.stats {{ display: flex; gap: 20px; flex-wrap: wrap; }}
.stat {{ background: #4F81BD; color: white; padding: 15px 25px; border-radius: 8px; text-align: center; }}
.stat .num {{ font-size: 24px; font-weight: bold; }}
.stat .label {{ font-size: 12px; opacity: 0.9; }}
</style>
</head>
<body>
<h1>🏥 Benchmark 汇总报告</h1>
<div class="stats">
    <div class="stat"><div class="num">{len(records)}</div><div class="label">总记录数</div></div>
    <div class="stat"><div class="num">{sum(1 for r in records if r.get('ok'))}</div><div class="label">通过数</div></div>
    <div class="stat"><div class="num">{len(by_method)}</div><div class="label">方法数</div></div>
    <div class="stat"><div class="num">{metadata.get('semantics_version', 'N/A')}</div><div class="label">语义版本</div></div>
</div>

<div class="card">
<h2>📊 方法汇总</h2>
<table>
<thead><tr><th>方法</th><th>记录数</th><th>平均综合得分</th><th>平均覆盖率</th><th>平均Gini</th><th>平均老年覆盖</th><th>平均出行时间(min)</th></tr></thead>
<tbody>{method_rows}</tbody>
</table>
</div>

<div class="card">
<h2>🔬 配对消融审计</h2>
<table>
<thead><tr><th>案例</th><th>Critique方法</th><th>NoCritique方法</th><th>配对有效</th><th>提案哈希匹配</th><th>候选池哈希匹配</th></tr></thead>
<tbody>{paired_rows or '<tr><td colspan="6">无配对数据</td></tr>'}</tbody>
</table>
</div>

<div class="card">
<h2>📋 运行元数据</h2>
<pre>{json.dumps(metadata, ensure_ascii=False, indent=2)}</pre>
</div>
</body>
</html>"""

    Path(output_path).write_text(html, encoding="utf-8")
    return output_path


def generate_all_visualizations(records, output_dir, metadata=None, paired_summary=None, prefix=""):
    """生成所有可视化图表和HTML报告。"""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    results = {}

    # 1. 方法综合得分对比
    p = output_dir / f"{prefix}method_comparison.png"
    if generate_method_comparison_chart(records, p):
        results["method_comparison"] = str(p)

    # 2. 指标雷达图
    p = output_dir / f"{prefix}metrics_radar.png"
    if generate_metrics_radar_chart(records, p):
        results["metrics_radar"] = str(p)

    # 3. 配对消融对比
    p = output_dir / f"{prefix}paired_ablation.png"
    if generate_paired_ablation_chart(records, p):
        results["paired_ablation"] = str(p)

    # 4. 按场景分组
    p = output_dir / f"{prefix}scenario_grouped.png"
    if generate_scenario_grouped_chart(records, p):
        results["scenario_grouped"] = str(p)

    # 5. HTML汇总报告
    p = output_dir / f"{prefix}summary_report.html"
    if generate_html_summary(records, p, metadata, paired_summary):
        results["html_summary"] = str(p)

    return results
