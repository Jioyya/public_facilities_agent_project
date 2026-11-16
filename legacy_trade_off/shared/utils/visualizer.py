"""
trade_off/utils/visualizer.py - 协商过程可视化

提供协商过程的多种可视化方式：
1. 控制台表格输出（实时）
2. Pareto前沿图（coverage vs gini）
3. 协商过程时间线
4. Agent立场对比图
5. HTML交互式报告
"""
import json
import os
from datetime import datetime
from typing import Dict, List, Optional, Any
from pathlib import Path
from dataclasses import asdict, is_dataclass

from trade_off.legacy_four_agent.shared.common.config import VISUALIZATION_DIR


def _to_dict(obj: Any) -> Dict:
    """将 dataclass 或 dict 统一转换为 dict"""
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return obj
    if is_dataclass(obj):
        return asdict(obj)
    return {k: getattr(obj, k) for k in dir(obj) if not k.startswith('_') and not callable(getattr(obj, k))}


def _safe_pct(v):
    try:
        return f"{float(v):.1%}"
    except (ValueError, TypeError):
        return str(v)


def _safe_num(v, d=3):
    try:
        return f"{float(v):.{d}f}"
    except (ValueError, TypeError):
        return str(v)


class NegotiationVisualizer:
    """协商过程可视化器"""

    def __init__(self, output_dir: str = VISUALIZATION_DIR):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    # ===== 控制台输出 =====

    @staticmethod
    def print_proposals_table(proposals: Dict[str, Any]):
        """打印提案对比表格"""
        print("\n" + "─" * 80)
        print(f"{'Agent':<15} | {'覆盖率':>8} | {'Gini':>8} | {'老年覆盖':>8} | {'核心诉求'}")
        print("─" * 80)

        for agent_name, proposal in proposals.items():
            p = _to_dict(proposal)
            metrics = p.get("expected_metrics", {})
            if not isinstance(metrics, dict):
                metrics = _to_dict(metrics)
            coverage = metrics.get("coverage", 0)
            gini = metrics.get("gini", 0)
            elderly = metrics.get("elderly_coverage", 0)

            constraints_data = p.get("constraints", {})
            if not isinstance(constraints_data, dict):
                constraints_data = _to_dict(constraints_data)
            constraints = constraints_data.get("constraints", [])

            core_demand = ""
            if constraints:
                for c in constraints[:1]:
                    if isinstance(c, dict):
                        core_demand = f"{c.get('metric', '')}{c.get('operator', '')}{c.get('value', '')}"
                    else:
                        c_dict = _to_dict(c)
                        core_demand = f"{c_dict.get('metric', '')}{c_dict.get('operator', '')}{c_dict.get('value', '')}"

            print(f"{agent_name:<15} | {coverage:>7.1%} | {gini:>8.3f} | {elderly:>7.1%} | {core_demand}")

        print("─" * 80)

    @staticmethod
    def print_critiques_matrix(critiques: List[Any], agents: List[str]):
        """打印批评矩阵"""
        print("\n" + "─" * 60)
        print("批评矩阵 (行=批评者, 列=被批评者):")
        print("─" * 60)

        matrix = {a: {b: 0 for b in agents} for a in agents}

        for c in critiques:
            c_dict = _to_dict(c)
            source = c_dict.get("source", "")
            target = c_dict.get("target", "")
            if source in matrix and target in matrix[source]:
                matrix[source][target] += 1

        header = " " * 12 + " | " + " | ".join(f"{a[:8]:>8}" for a in agents)
        print(header)
        print("─" * 60)

        for source in agents:
            row = f"{source:<12} | " + " | ".join(
                f"{'X' if matrix[source][target] > 0 else '.':>8}"
                for target in agents
            )
            print(row)

        print("─" * 60)

    @staticmethod
    def print_scenarios_table(scenarios: List[Any]):
        """打印最终情景对比表"""
        print("\n" + "═" * 80)
        print("最终情景对比")
        print("═" * 80)
        print(f"{'情景名称':<25} | {'覆盖率':>8} | {'Gini':>8} | {'权衡说明'}")
        print("─" * 80)

        for i, s in enumerate(scenarios[:5], 1):
            s_dict = _to_dict(s)
            name = s_dict.get("name", f"情景{i}")
            metrics = s_dict.get("metrics", {})
            if not isinstance(metrics, dict):
                metrics = _to_dict(metrics)
            tradeoff = s_dict.get("value_tradeoff", "-")

            if hasattr(metrics, "coverage"):
                coverage = metrics.coverage
                gini = metrics.gini
            else:
                coverage = metrics.get("coverage", 0)
                gini = metrics.get("gini", 0)

            tradeoff_short = tradeoff if isinstance(tradeoff, str) else str(tradeoff)
            print(f"{name:<25} | {coverage:>7.1%} | {gini:>8.3f} | {tradeoff_short}")

        print("═" * 80)

    # ===== 文本可视化 =====

    @staticmethod
    def generate_ascii_pareto(proposals: Dict[str, Any], scenarios: List[Any]) -> str:
        """生成ASCII字符画的Pareto图"""
        width = 50
        height = 15

        lines = []
        lines.append("\nPareto前沿示意 (覆盖率 ↑ vs Gini ↓)\n")
        lines.append("  " + "─" * width)

        points = []
        for name, p in proposals.items():
            p_dict = _to_dict(p)
            m = p_dict.get("expected_metrics", {})
            if not isinstance(m, dict):
                m = _to_dict(m)
            points.append((m.get("coverage", 0), m.get("gini", 0.5), name[:3]))

        for s in scenarios:
            s_dict = _to_dict(s)
            m = s_dict.get("metrics", {})
            if not isinstance(m, dict):
                m = _to_dict(m)
            name = s_dict.get("name", "方案")[:3]
            points.append((m.get("coverage", 0), m.get("gini", 0.5), name))

        for row in range(height):
            y = 0.5 - (row / height) * 0.5
            line = f"{y:.1f}│"

            for col in range(width):
                x = (col / width) * 1.0
                symbol = " "
                for cov, gini, label in points:
                    if abs(gini - y) < 0.03 and abs(cov - x) < 0.02:
                        symbol = label[0].upper()
                        break
                line += symbol

            lines.append(line)

        lines.append("  " + "─" * width)
        lines.append("   " + "".join(f"{(i/4):.1f}      "[:10] for i in range(5)))
        lines.append("   0%       25%      50%      75%     100%  (覆盖率)")

        return "\n".join(lines)

    # ===== HTML报告 =====

    def generate_html_report(self, task_id: str, result: Dict, log_data: Dict) -> str:
        """生成HTML交互式报告（v4.2.2 增强版）"""
        # 读取GeoJSON
        geojson_data = None
        geojson_path = self.output_dir / f"{task_id}_scenarios.geojson"
        if geojson_path.exists():
            try:
                with open(geojson_path, 'r', encoding='utf-8') as f:
                    geojson_data = f.read()
            except Exception:
                pass

        rounds = log_data.get("rounds", [])
        stats = log_data.get("statistics", {})
        metadata = log_data.get("metadata", {})

        # 提取各轮详情
        proposal_details = []
        critique_details = []
        adjustment_details = []
        interpretations = {}
        consensus_constraints = {}
        final_result_data = result.get("final_result") or result.get("result") or {}

        for r in rounds:
            for ev in r.get("events", []):
                etype = ev.get("type")
                if etype == "agent_action":
                    agent = ev.get("agent", "")
                    action = ev.get("action", "")
                    details = ev.get("details", {})
                    if action == "propose":
                        p = details.get("proposal", {})
                        constraints = p.get("constraints", {})
                        clist = constraints.get("constraints", []) if isinstance(constraints, dict) else constraints
                        proposal_details.append({
                            "agent": agent,
                            "rationale": p.get("rationale", ""),
                            "constraints": [f"{c.get('metric')} {c.get('operator')} {c.get('value')}" for c in clist if isinstance(c, dict)]
                        })
                    elif action == "critique":
                        c = details.get("critique", {})
                        critique_details.append({
                            "agent": agent,
                            "content": c.get("content", ""),
                            "reasoning": c.get("reasoning", "")
                        })
                    elif action == "adjust":
                        p = details.get("proposal", {})
                        constraints = p.get("constraints", {})
                        clist = constraints.get("constraints", []) if isinstance(constraints, dict) else constraints
                        adjustment_details.append({
                            "agent": agent,
                            "rationale": p.get("rationale", ""),
                            "constraints": [f"{c.get('metric')} {c.get('operator')} {c.get('value')}" for c in clist if isinstance(c, dict)]
                        })
                    elif action == "interpret":
                        interpretations[agent] = details.get("interpretation", "")
                elif etype == "consensus_extraction":
                    consensus_constraints = ev.get("extracted_constraints", {})
                elif etype == "final_result":
                    if not final_result_data:
                        final_result_data = ev.get("result", {})

        final_scenarios = result.get("final_scenarios") or final_result_data.get("final_scenarios") or result.get("scenarios", [])
        if not interpretations:
            interpretations = result.get("interpretations", {})

        # 基线和最优指标（优先用现状基线，其次用政策基线）
        baseline = result.get("status_quo_metrics") or final_result_data.get("status_quo_metrics") or result.get("metric_baselines") or final_result_data.get("metric_baselines") or {}
        best_metrics = {}
        if final_scenarios:
            s0 = final_scenarios[0]
            sdict = s0 if isinstance(s0, dict) else _to_dict(s0)
            best_metrics = sdict.get("metrics", {})
            if not isinstance(best_metrics, dict):
                best_metrics = _to_dict(best_metrics)

        # 时间线
        round_names = {"proposal": "各自提案", "critique": "交叉批评", "adjustment": "迭代调整", "synthesis": "综合产出"}
        timeline_items = ""
        for r in rounds:
            rt = r.get("round_type", "")
            rname = round_names.get(rt, rt)
            rnum = r.get("round_num", "?")
            desc = r.get("description", "")
            timeline_items += f'<div class="ti"><div class="tt">第 {rnum} 轮</div><div class="tc"><strong>{rname}</strong><span>{desc}</span></div></div>'

        # 提案卡片
        proposal_cards = ""
        for p in proposal_details:
            cs = "<br>".join(p["constraints"]) if p["constraints"] else "无"
            rat = p["rationale"] if p["rationale"] else "(无理由说明)"
            proposal_cards += f'<div class="ac"><div class="an">{p["agent"]}</div><div class="ar" style="white-space:pre-wrap;word-break:break-word;line-height:1.7;">{rat}</div><div class="aco"><strong>约束:</strong><br>{cs}</div></div>'

        # 批评列表
        critique_list = ""
        for c in critique_details:
            ct = c["content"] if c["content"] else "(无批评内容)"
            critique_list += f'<div class="ci" style="white-space:pre-wrap;word-break:break-word;line-height:1.7;"><strong>{c["agent"]}</strong>: {ct}</div>'

        # 调整卡片
        adjustment_cards = ""
        for a in adjustment_details:
            cs = "<br>".join(a["constraints"]) if a["constraints"] else "无"
            adjustment_cards += f'<div class="ac"><div class="an">{a["agent"]}</div><div class="aco"><strong>调整后约束:</strong><br>{cs}</div></div>'

        # 解读（完整可折叠）
        interp_blocks = ""
        for agent, text in interpretations.items():
            interp_blocks += f'<details class="id"><summary><strong>{agent}</strong> 方案解读</summary><p>{text}</p></details>'

        # 最终情景表
        scenario_rows = ""
        all_sites_sets = []
        for s in final_scenarios:
            sdict = s if isinstance(s, dict) else _to_dict(s)
            m = sdict.get("metrics", {})
            if not isinstance(m, dict):
                m = _to_dict(m)
            name = sdict.get("name", "-")
            cov = _safe_pct(m.get("coverage", 0))
            gini = _safe_num(m.get("gini", 0))
            eld = _safe_pct(m.get("elderly_coverage", 0))
            trav = _safe_num(m.get("avg_travel_time", 0), 1)
            tradeoff = sdict.get("value_tradeoff", "-")
            sites = sdict.get("facilities") or sdict.get("sites", [])
            all_sites_sets.append(tuple(sorted([(f.get("lat", 0), f.get("lon", 0)) for f in sites if isinstance(f, dict)])))
            scenario_rows += f"<tr><td>{name}</td><td>{cov}</td><td>{gini}</td><td>{eld}</td><td>{trav} min</td><td>{tradeoff}</td></tr>"

        # 三情景收敛检测
        converge_notice = ""
        if len(all_sites_sets) >= 2 and len(set(all_sites_sets)) == 1:
            converge_notice = '<div class="cn">注意：三个情景的站点完全相同，说明在当前候选池和约束下多目标优化收敛至同一方案。</div>'

        # 现有设施（用于地图叠加）
        existing_facilities = result.get("existing_facilities") or final_result_data.get("existing_facilities", [])
        existing_geojson = ""
        if existing_facilities:
            feats = []
            for ef in existing_facilities:
                efd = ef if isinstance(ef, dict) else _to_dict(ef)
                lat = efd.get("lat", efd.get("latitude", 0))
                lon = efd.get("lon", efd.get("longitude", 0))
                name = efd.get("name", "现有设施")
                feats.append(f'{{"type":"Feature","geometry":{{"type":"Point","coordinates":[{lon},{lat}]}},"properties":{{"name":"{name}"}}}}')
            existing_geojson = f'{{"type":"FeatureCollection","features":[{",".join(feats)}]}}'

        # 街道边界（用于地图渲染）
        boundary_geojson = result.get("boundary_geojson") or final_result_data.get("boundary_geojson", {})
        boundary_js = json.dumps(boundary_geojson, ensure_ascii=False) if boundary_geojson else "null"
        district_center = result.get("district_center") or final_result_data.get("district_center", {})
        district_name = district_center.get("name", "") if district_center else ""

        # 基线对比表
        baseline_rows = ""
        if baseline and best_metrics:
            for metric, label, hb in [("coverage", "覆盖率", True), ("gini", "Gini系数", False), ("elderly_coverage", "老年覆盖率", True), ("avg_travel_time", "平均出行时间(min)", False)]:
                bv = baseline.get(metric, "-")
                av = best_metrics.get(metric, "-")
                if bv != "-" and av != "-":
                    try:
                        d = float(av) - float(bv)
                        delta = f"{'+' if d >= 0 else ''}{d:.4f}"
                        dcls = "dp" if (hb and d >= 0) or (not hb and d < 0) else "dn"
                    except (ValueError, TypeError):
                        delta = "-"
                        dcls = ""
                else:
                    delta = "-"
                    dcls = ""
                bvf = _safe_pct(bv) if metric in ("coverage", "elderly_coverage") else (_safe_num(bv, 1) if metric == "avg_travel_time" else _safe_num(bv))
                avf = _safe_pct(av) if metric in ("coverage", "elderly_coverage") else (_safe_num(av, 1) if metric == "avg_travel_time" else _safe_num(av))
                baseline_rows += f"<tr><td>{label}</td><td>{bvf}</td><td>{avf}</td><td class='{dcls}'>{delta}</td></tr>"

        # 关键指标
        hard_violations = result.get("hard_violation_count", final_result_data.get("hard_violation_count", 0))
        spacing_ok = result.get("spacing_satisfied", final_result_data.get("spacing_satisfied", True))
        pds = result.get("pds", final_result_data.get("pds", {}))
        pds_hard = pds.get("pds_hard", "-") if isinstance(pds, dict) else "-"
        pds_soft = pds.get("pds_soft", "-") if isinstance(pds, dict) else "-"
        hard_badge = '<span class="bo">通过</span>' if hard_violations == 0 else '<span class="bf">违规</span>'
        spacing_badge = '<span class="bo">满足</span>' if spacing_ok else '<span class="bw">警告</span>'
        gen_time = metadata.get("start_time", datetime.now().isoformat())
        consensus_str = ", ".join(f"{k}={v}" for k, v in consensus_constraints.items()) if consensus_constraints else "无"

        # 条件块
        baseline_section = f'<div class="card"><h2>基线 vs 优化对比</h2><table><thead><tr><th>指标</th><th>基线</th><th>优化后</th><th>变化量</th></tr></thead><tbody>{baseline_rows}</tbody></table></div>' if baseline_rows else ""
        proposal_section = f'<div class="card"><h2>第一轮：各Agent提案</h2><div class="ag">{proposal_cards}</div></div>' if proposal_cards else ""
        critique_section = f'<div class="card"><h2>第二轮：交叉批评</h2>{critique_list}</div>' if critique_list else ""
        adjustment_section = f'<div class="card"><h2>第三轮：迭代调整</h2><div class="ag">{adjustment_cards}</div></div>' if adjustment_cards else ""
        interp_section = f'<div class="card"><h2>Agent方案解读</h2>{interp_blocks}</div>' if interp_blocks else '<div class="card"><h2>Agent方案解读</h2><p style="color:#94a3b8;">暂无解读数据</p></div>'

        geojson_js = geojson_data if geojson_data else "null"

        html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>协商优化报告 - {task_id}</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>
:root{{--p:#2563eb;--s:#64748b;--ok:#10b981;--w:#f59e0b;--d:#ef4444;--bg:#f8fafc;--card:#fff}}
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:var(--bg);color:#334155;line-height:1.6}}
.ct{{max-width:1200px;margin:0 auto;padding:20px}}
header{{background:linear-gradient(135deg,var(--p),#1d4ed8);color:#fff;padding:32px;border-radius:16px;margin-bottom:24px}}
h1{{font-size:1.8em;margin-bottom:8px}}
.sub{{opacity:.9;font-size:.95em}}
.sg{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:24px}}
.sc{{background:var(--card);padding:16px;border-radius:12px;box-shadow:0 1px 3px rgba(0,0,0,.1);text-align:center}}
.sv{{font-size:1.6em;font-weight:bold;color:var(--p)}}
.sl{{color:var(--s);font-size:.82em;margin-top:4px}}
.card{{background:var(--card);border-radius:12px;padding:24px;margin-bottom:20px;box-shadow:0 1px 3px rgba(0,0,0,.1)}}
.card h2{{font-size:1.2em;margin-bottom:16px;padding-bottom:10px;border-bottom:2px solid var(--bg)}}
table{{width:100%;border-collapse:collapse;margin-top:12px;font-size:.9em}}
th,td{{padding:10px 12px;text-align:left;border-bottom:1px solid #e2e8f0}}
th{{background:var(--bg);font-weight:600;color:var(--s);font-size:.8em;text-transform:uppercase}}
.tl{{position:relative;padding-left:28px}}
.tl::before{{content:'';position:absolute;left:7px;top:0;bottom:0;width:2px;background:#e2e8f0}}
.ti{{position:relative;padding:12px 0}}
.ti::before{{content:'';position:absolute;left:-25px;top:16px;width:10px;height:10px;border-radius:50%;background:var(--p);border:2px solid #fff}}
.tt{{font-size:.85em;color:var(--s)}}
.tc strong{{display:block}}
.tc span{{font-size:.88em;color:#64748b}}
.ag{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px;margin-top:12px}}
.ac{{background:var(--bg);padding:14px;border-radius:8px;border-left:3px solid var(--p)}}
.an{{font-weight:bold;color:var(--p);margin-bottom:6px}}
.ar{{font-size:.85em;color:#475569;margin-bottom:8px}}
.aco{{font-size:.85em}}
.ci{{padding:8px 0;border-bottom:1px solid #f1f5f9;font-size:.9em}}
.ci:last-child{{border-bottom:none}}
.id{{margin:8px 0;padding:10px;background:var(--bg);border-radius:8px}}
.id summary{{cursor:pointer;font-weight:600;color:var(--p)}}
.id p{{margin-top:8px;font-size:.9em;color:#475569;line-height:1.7}}
.bo{{display:inline-block;padding:3px 10px;border-radius:12px;font-size:.8em;background:#dcfce7;color:#15803d}}
.bf{{display:inline-block;padding:3px 10px;border-radius:12px;font-size:.8em;background:#fee2e2;color:#b91c1c}}
.bw{{display:inline-block;padding:3px 10px;border-radius:12px;font-size:.8em;background:#fef3c7;color:#b45309}}
.dp{{color:#15803d;font-weight:600}}
.dn{{color:#b91c1c;font-weight:600}}
.cn{{background:#fef3c7;border-left:4px solid var(--w);padding:12px 16px;border-radius:0 8px 8px 0;margin:12px 0;font-size:.9em}}
#map{{height:450px;width:100%;border-radius:8px;margin-top:12px}}
.legend{{background:rgba(255,255,255,.95);padding:10px 14px;border-radius:8px;box-shadow:0 1px 4px rgba(0,0,0,.2);font-size:.85em;line-height:1.8}}
.district-label{{background:transparent;border:none;box-shadow:none}}
</style>
</head>
<body>
<div class="ct">
<header>
<h1>协商优化报告</h1>
<p class="sub">任务: {task_id} | 生成时间: {gen_time} | 语义版本: v4.2.2</p>
</header>

<div class="sg">
<div class="sc"><div class="sv">{stats.get('total_agent_messages',0)}</div><div class="sl">Agent消息数</div></div>
<div class="sc"><div class="sv">{len(rounds)}</div><div class="sl">协商轮次</div></div>
<div class="sc"><div class="sv">{len(final_scenarios)}</div><div class="sl">最终情景数</div></div>
<div class="sc"><div class="sv">{len(critique_details)}</div><div class="sl">批评总数</div></div>
<div class="sc"><div class="sv">{hard_badge}</div><div class="sl">硬约束</div></div>
<div class="sc"><div class="sv">{spacing_badge}</div><div class="sl">间距约束</div></div>
</div>

{baseline_section}

<div class="card">
<h2>协商过程时间线</h2>
<div class="tl">{timeline_items}</div>
</div>

{proposal_section}
{critique_section}
{adjustment_section}

<div class="card">
<h2>第四轮：综合产出</h2>
<p><strong>共识约束:</strong> {consensus_str}</p>
{converge_notice}
<table>
<thead><tr><th>情景</th><th>覆盖率</th><th>Gini</th><th>老年覆盖</th><th>出行时间</th><th>权衡说明</th></tr></thead>
<tbody>{scenario_rows}</tbody>
</table>
</div>

{interp_section}

<div class="card">
<h2>规则机制指标</h2>
<table>
<tr><td>PDS 硬规则满足率</td><td><strong>{pds_hard}</strong></td></tr>
<tr><td>PDS 软方向满足率</td><td><strong>{pds_soft}</strong></td></tr>
<tr><td>硬约束违反数</td><td><strong>{hard_violations}</strong></td></tr>
<tr><td>间距满足</td><td><strong>{spacing_ok}</strong></td></tr>
</table>
</div>

<div class="card">
<h2>设施布局地图</h2>
<p>🔵 彩色=新增设施（按情景分色），⚪ 灰色=现有设施，⬜ 虚线=街道边界。使用右上角图层控制可切换显示。</p>
<div id="map"></div>
</div>
</div>

<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
var map=L.map('map');
L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',{{attribution:'© OpenStreetMap contributors'}}).addTo(map);
var colors={{'coverage':'#2563eb','equity':'#10b981','elderly':'#f59e0b','balanced':'#8b5cf6','default':'#64748b'}};
var scenarioColors=['#2563eb','#10b981','#f59e0b','#8b5cf6','#ef4444'];
var geojsonData={geojson_js};
var existingData={existing_geojson if existing_geojson else 'null'};
var boundaryData={boundary_js};
var districtName="{district_name}";
var allLayers=[];
if(geojsonData&&geojsonData!=="null"){{
try{{
var geojson=geojsonData;
var scenarios={{}};
geojson.features.forEach(function(f){{var sc=f.properties.scenario||'default';if(!scenarios[sc])scenarios[sc]=[];scenarios[sc].push(f);}});
var lc={{}},al=[];
Object.keys(scenarios).forEach(function(sn,idx){{
var color=scenarioColors[idx % scenarioColors.length];
var layer=L.geoJSON(scenarios[sn],{{pointToLayer:function(feat,latlng){{return L.circleMarker(latlng,{{radius:8,fillColor:color,color:'#fff',weight:2,opacity:1,fillOpacity:.9}});}},onEachFeature:function(feat,layer){{var p=feat.properties;layer.bindPopup('<b>'+(p.name||'新增设施')+'</b><br>情景: '+sn+'<br>坐标: '+feat.geometry.coordinates[1].toFixed(5)+', '+feat.geometry.coordinates[0].toFixed(5));}}}});
lc['🆕 '+sn]=layer;al.push(layer);allLayers.push(layer);
}});
// 现有设施图层
if(existingData&&existingData!=="null"){{
var exLayer=L.geoJSON(existingData,{{pointToLayer:function(feat,latlng){{return L.circleMarker(latlng,{{radius:6,fillColor:'#94a3b8',color:'#475569',weight:1,opacity:.7,fillOpacity:.5}});}},onEachFeature:function(feat,layer){{layer.bindPopup('<b>'+(feat.properties.name||'现有设施')+'</b><br>(已有)');}}}});
lc['🏥 现有设施']=exLayer;exLayer.addTo(map);allLayers.push(exLayer);
}}
// 街道边界图层
if(boundaryData&&boundaryData!=="null"){{
try{{
var bLayer=L.geoJSON(boundaryData,{{style:function(){{return{{color:'#64748b',weight:2,opacity:.8,fillColor:'#94a3b8',fillOpacity:.08,dashArray:'4'}};}}}});
bLayer.addTo(map);allLayers.push(bLayer);
}}catch(e){{console.error('Boundary error:',e);}}
}}
// 街道名称标注
if(districtName){{
var nameIcon=L.divIcon({{className:'district-label',html:'<div style="font-size:16px;font-weight:700;color:#1e293b;text-shadow:0 0 4px #fff,0 0 8px #fff;white-space:nowrap;">'+districtName+'</div>',iconSize:[120,24],iconAnchor:[60,12]}});
}}
L.control.layers({{}},lc,{{collapsed:false}}).addTo(map);
var g=new L.featureGroup(allLayers);g.addTo(map);
if(districtName&&allLayers.length>0){{
var center=g.getBounds().getCenter();
L.marker(center,{{icon:nameIcon,interactive:false}}).addTo(map);
}}
map.fitBounds(g.getBounds().pad(.15));
}}catch(e){{console.error('GeoJSON error:',e);map.setView([30.55,114.3],12);}}
}}else{{map.setView([30.55,114.3],12);}}
// 图例
var legend=L.control({{position:'bottomright'}});
legend.onAdd=function(){{
var div=L.DomUtil.create('div','legend');
div.innerHTML='<div style="font-weight:600;margin-bottom:6px;">图例</div>'+
'<div><span style="display:inline-block;width:12px;height:12px;border-radius:50%;background:#2563eb;margin-right:6px;"></span>新增设施</div>'+
'<div><span style="display:inline-block;width:12px;height:12px;border-radius:50%;background:#94a3b8;margin-right:6px;"></span>现有设施</div>'+
'<div><span style="display:inline-block;width:14px;height:3px;background:#64748b;margin-right:6px;vertical-align:middle;"></span>街道边界</div>';
return div;
}};
legend.addTo(map);
</script>
</body>
</html>"""

        filepath = self.output_dir / f"{task_id}.html"
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"  [网页] HTML报告已生成: {filepath}")
        return str(filepath)

    # ===== 导出方法 =====

    def export_to_geojson(self, scenarios: List[Any], task_id: str) -> str:
        """导出情景为GeoJSON格式（可用于GIS软件）"""
        features = []

        for i, s in enumerate(scenarios):
            s_dict = _to_dict(s)
            scenario_name = s_dict.get("name", f"情景{i+1}")
            facilities = s_dict.get("facilities", [])

            for f in facilities:
                f_dict = _to_dict(f)
                geo = {
                    "type": "Feature",
                    "geometry": {
                        "type": "Point",
                        "coordinates": [f_dict.get("lon", 0), f_dict.get("lat", 0)]
                    },
                    "properties": {
                        "name": f_dict.get("name", "新增设施"),
                        "type": f_dict.get("type", "proposed"),
                        "scenario": scenario_name
                    }
                }
                features.append(geo)

        geojson = {
            "type": "FeatureCollection",
            "metadata": {
                "task_id": task_id,
                "generated_at": datetime.now().isoformat(),
                "scenario_count": len(scenarios)
            },
            "features": features
        }

        filepath = self.output_dir / f"{task_id}_scenarios.geojson"
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(geojson, f, ensure_ascii=False, indent=2)

        print(f"  [地图] GeoJSON已导出: {filepath}")
        return str(filepath)
