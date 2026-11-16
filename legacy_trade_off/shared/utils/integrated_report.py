"""Unified integrated report generator covering the full pipeline.

Produces a single self-contained HTML file with inline JSON data,
ECharts for statistical charts, and Leaflet for maps. No backend server
is required to view the report.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from trade_off.legacy_four_agent.shared.common.config import VISUALIZATION_DIR


@dataclass
class IntegratedReportData:
    task_id: str = ""
    district: str = ""
    facility_type: str = ""
    # Extraction quality
    extraction_total: int = 0
    extraction_auto_approved: int = 0
    extraction_flagged: int = 0
    extraction_manual: int = 0
    extraction_conflicts_auto_resolved: int = 0
    extraction_conflicts_blocking: int = 0
    metric_coverage: Dict[str, str] = field(default_factory=dict)
    # Diagnostics
    diagnostic_streets: List[Dict] = field(default_factory=list)
    cdi_weights: Dict[str, float] = field(default_factory=dict)
    # Negotiation
    metric_baselines: Dict[str, float] = field(default_factory=dict)
    metric_baseline_evidence: Dict[str, Any] = field(default_factory=dict)
    optimization_iterations: int = 0
    optimization_history: List[Dict] = field(default_factory=list)
    proposals: List[Dict] = field(default_factory=list)
    # Validation
    before_after: Dict[str, Any] = field(default_factory=dict)
    scenarios: List[Dict] = field(default_factory=list)
    # Map data
    existing_facilities: List[Dict] = field(default_factory=list)
    boundary_geojson: Dict[str, Any] = field(default_factory=dict)
    district_center: Dict[str, Any] = field(default_factory=dict)
    # Rule trace
    rule_trace: Dict[str, Any] = field(default_factory=dict)
    # Full agent proposals (v5.9-v19: complete rationale without truncation)
    full_proposals: List[Dict] = field(default_factory=list)
    # Agent rule references (v5.9-v19: trace every rule cited in agent rationale)
    agent_rule_references: Dict[str, Any] = field(default_factory=dict)


class IntegratedReportGenerator:
    """Generate a single HTML report for the full extraction-diagnosis-negotiation-optimization pipeline."""

    def __init__(self, output_dir: Optional[Path] = None):
        self.output_dir = output_dir or Path(VISUALIZATION_DIR)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def generate(self, data: IntegratedReportData) -> Path:
        path = self.output_dir / f"{data.task_id}_integrated_report.html"
        html = self._build_html(data)
        path.write_text(html, encoding="utf-8")
        return path

    def _build_html(self, data: IntegratedReportData) -> str:
        json_data = json.dumps(asdict(data), ensure_ascii=False, indent=2)
        return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>全链路报告 - {data.task_id}</title>
<script src="https://cdn.bootcdn.net/ajax/libs/echarts/5.4.3/echarts.min.js"></script>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  :root {{ --primary:#2563eb; --success:#16a34a; --warning:#ca8a04; --danger:#dc2626; --bg:#f8fafc; --card:#fff; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif; background: var(--bg); margin: 0; padding: 0; color: #1e293b; }}
  header {{ background: linear-gradient(90deg, var(--primary), #1d4ed8); color: #fff; padding: 2rem 1rem; text-align: center; }}
  header h1 {{ margin: 0; font-size: 1.5rem; }}
  header p {{ margin: .5rem 0 0; opacity: .9; }}
  .container {{ max-width: 1200px; margin: 0 auto; padding: 1rem; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 1rem; margin-bottom: 1.5rem; }}
  .card {{ background: var(--card); border-radius: .75rem; box-shadow: 0 1px 3px rgba(0,0,0,.08); padding: 1.25rem; }}
  .card h3 {{ margin: 0 0 .75rem; font-size: 1.05rem; color: #334155; border-left: 4px solid var(--primary); padding-left: .6rem; }}
  .stat {{ display: flex; justify-content: space-between; align-items: center; padding: .5rem 0; border-bottom: 1px solid #f1f5f9; }}
  .stat:last-child {{ border-bottom: none; }}
  .stat .label {{ color: #64748b; font-size: .9rem; }}
  .stat .value {{ font-weight: 600; font-size: 1.1rem; }}
  .badge {{ display: inline-block; padding: .15rem .5rem; border-radius: 999px; font-size: .75rem; font-weight: 600; }}
  .badge-success {{ background: #dcfce7; color: var(--success); }}
  .badge-warning {{ background: #fef9c3; color: var(--warning); }}
  .badge-danger {{ background: #fee2e2; color: var(--danger); }}
  .chart {{ width: 100%; height: 320px; }}
  #map {{ width: 100%; height: 420px; border-radius: .5rem; }}
  .ir-legend {{ background:rgba(255,255,255,.95); padding:10px 14px; border-radius:8px; box-shadow:0 1px 4px rgba(0,0,0,.2); font-size:.85em; line-height:1.8; }}
  .ir-district-label {{ background:transparent; border:none; box-shadow:none; }}
  table {{ width: 100%; border-collapse: collapse; font-size: .9rem; }}
  th, td {{ text-align: left; padding: .6rem .5rem; border-bottom: 1px solid #e2e8f0; }}
  th {{ color: #64748b; font-weight: 500; }}
  tr:hover {{ background: #f8fafc; }}
  .section {{ margin-bottom: 2rem; }}
  .section-title {{ font-size: 1.25rem; font-weight: 700; margin-bottom: 1rem; color: #0f172a; }}
</style>
</head>
<body>
<header>
  <h1>规则提取–诊断–协商–优化 全链路报告</h1>
  <p>任务ID: {data.task_id} | 区域: {data.district} | 设施: {data.facility_type} | 生成时间: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}</p>
</header>
<div class="container">

  <div class="section">
    <div class="section-title">📋 规则提取质量</div>
    <div class="grid">
      <div class="card">
        <h3>提取与审核统计</h3>
        <div class="stat"><span class="label">提取总量</span><span class="value">{data.extraction_total}</span></div>
        <div class="stat"><span class="label">自动通过</span><span class="value" style="color:var(--success)">{data.extraction_auto_approved}</span></div>
        <div class="stat"><span class="label">低置信度通过</span><span class="value" style="color:var(--warning)">{data.extraction_flagged}</span></div>
        <div class="stat"><span class="label">待人工审核</span><span class="value" style="color:var(--danger)">{data.extraction_manual}</span></div>
      </div>
      <div class="card">
        <h3>冲突消解统计</h3>
        <div class="stat"><span class="label">自动消解</span><span class="value" style="color:var(--success)">{data.extraction_conflicts_auto_resolved}</span></div>
        <div class="stat"><span class="label">阻塞冲突待裁决</span><span class="value" style="color:var(--danger)">{data.extraction_conflicts_blocking}</span></div>
      </div>
      <div class="card">
        <h3>指标规则覆盖度</h3>
        <div id="coverageRadar" class="chart"></div>
      </div>
    </div>
  </div>

  <div class="section">
    <div class="section-title">🔍 诊断溯源</div>
    <div class="grid">
      <div class="card">
        <h3>街道缺口分布</h3>
        <div id="diagnosticBar" class="chart"></div>
      </div>
      <div class="card" style="grid-column: 1 / -1;">
        <h3>标准来源追踪（规则全链路）</h3>
        <div class="tab-buttons" style="margin-bottom:12px;">
          <button class="tab-btn active" onclick="switchTab('tab-baseline', this)">指标基线标准</button>
          <button class="tab-btn" onclick="switchTab('tab-hard', this)">硬性空间约束</button>
          <button class="tab-btn" onclick="switchTab('tab-soft', this)">软约束与权重</button>
          <button class="tab-btn" onclick="switchTab('tab-agent-rules', this)">Agent提案规则引用</button>
        </div>
        <div id="tab-baseline" class="tab-content">
          <p style="color:#666;font-size:12px;margin:0 0 8px 0;">本层规则在协商提案阶段生效，作为 Agent 提出约束的政策依据，同时进入优化器软约束。</p>
          <table id="sourceTable">
            <thead><tr><th>指标</th><th>基线值</th><th>来源</th><th>规则ID</th><th>生效环节</th></tr></thead>
            <tbody></tbody>
          </table>
        </div>
        <div id="tab-hard" class="tab-content" style="display:none;">
          <p style="color:#666;font-size:12px;margin:0 0 8px 0;">本层规则在候选池构建阶段生效，直接排除不符合条件的候选点。</p>
          <table id="hardConstraintTable">
            <thead><tr><th>约束类型</th><th>约束表达式</th><th>来源规则ID</th><th>生效环节</th><th>排除候选点数</th></tr></thead>
            <tbody></tbody>
          </table>
        </div>
        <div id="tab-soft" class="tab-content" style="display:none;">
          <p style="color:#666;font-size:12px;margin:0 0 8px 0;">本层规则在 NSGA-II 优化器适应度函数中生效，通过惩罚项和权重偏移影响最终选址。</p>
          <table id="softConstraintTable">
            <thead><tr><th>规则类型</th><th>指标</th><th>阈值/权重</th><th>惩罚系数</th><th>来源规则ID</th><th>生效环节</th></tr></thead>
            <tbody></tbody>
          </table>
        </div>
        <div id="tab-agent-rules" class="tab-content" style="display:none;">
          <p style="color:#666;font-size:12px;margin:0 0 8px 0;">本层追踪各Agent在提案理由（rationale）中引用的每一条规则，确保规则使用可追溯。</p>
          <div id="agentRuleRefs"></div>
        </div>
      </div>
    </div>
  </div>

  <div class="section">
    <div class="section-title">🤝 协商轨迹</div>
    <div class="grid">
      <div class="card">
        <h3>优化迭代收敛</h3>
        <div id="convergenceLine" class="chart"></div>
      </div>
      <div class="card">
        <h3>协商提案约束</h3>
        <table id="proposalTable">
          <thead><tr><th>轮次</th><th>Agent</th><th>覆盖率≥</th><th>Gini≤</th><th>老年覆盖≥</th></tr></thead>
          <tbody></tbody>
        </table>
      </div>
    </div>
    <div class="card" style="margin-top:1rem;">
      <h3>各Agent完整提案（含理由与规则引用）</h3>
      <div id="fullProposals"></div>
    </div>
  </div>

  <div class="section">
    <div class="section-title">✅ 优化验证</div>
    <div class="grid">
      <div class="card">
        <h3>Before / After 对比</h3>
        <div id="beforeAfter" class="chart"></div>
      </div>
      <div class="card">
        <h3>新增设施分布</h3>
        <div id="map"></div>
      </div>
    </div>
  </div>

</div>

<script>
const REPORT_DATA = {json_data};

// Coverage radar
(function(){{
  const metrics = Object.keys(REPORT_DATA.metric_coverage || {{}});
  const values = metrics.map(m => REPORT_DATA.metric_coverage[m] === 'policy_exact' ? 1 : 0.3);
  const chart = echarts.init(document.getElementById('coverageRadar'));
  chart.setOption({{
    radar: {{ indicator: metrics.map(m=>({{name:m,max:1}})) }},
    series: [{{ type:'radar', data:[{{value:values,name:'覆盖度'}}] }}]
  }});
}})();

// Diagnostic bar
(function(){{
  const streets = REPORT_DATA.diagnostic_streets.slice(0,12);
  const names = streets.map(s=>s.street_name||s.name||'未知');
  const gaps = streets.map(s=>(s.coverage_gap||0));
  const chart = echarts.init(document.getElementById('diagnosticBar'));
  chart.setOption({{
    tooltip: {{}},
    xAxis: {{ type:'category', data:names, axisLabel:{{rotate:30}} }},
    yAxis: {{ type:'value', name:'覆盖率缺口' }},
    series: [{{ data:gaps, type:'bar', itemStyle:{{color:'#2563eb'}} }}]
  }});
}})();

// Tab switch
function switchTab(tabId, btn) {{
  document.querySelectorAll('.tab-content').forEach(el => el.style.display = 'none');
  document.querySelectorAll('.tab-btn').forEach(el => el.classList.remove('active'));
  document.getElementById(tabId).style.display = 'block';
  if(btn) btn.classList.add('active');
}}

// Tab 1: 指标基线标准
(function(){{
  const tbody = document.querySelector('#sourceTable tbody');
  const evidence = REPORT_DATA.metric_baseline_evidence || {{}};
  const stageMap = {{
    'coverage': 'Agent提案约束 + NSGA-II软约束',
    'gini': 'Agent提案约束 + NSGA-II软约束',
    'elderly_coverage': 'Agent提案约束 + NSGA-II软约束',
    'avg_travel_time': '硬约束（优化器直接过滤）',
    'facility_density_per_1k': 'Agent提案约束'
  }};
  Object.entries(REPORT_DATA.metric_baselines || {{}}).forEach(([metric, value])=>{{
    const ev = evidence[metric] || {{}};
    const src = ev.source_class || 'unknown';
    const badge = src.startsWith('policy') ? '<span class="badge badge-success">'+src+'</span>' : '<span class="badge badge-warning">'+src+'</span>';
    const ids = (ev.rule_ids||[]).join(', ') || '-';
    const stage = stageMap[metric] || '协商约束';
    tbody.innerHTML += `<tr><td>${{metric}}</td><td>${{value}}</td><td>${{badge}}</td><td>${{ids}}</td><td>${{stage}}</td></tr>`;
  }});
  if (!tbody.innerHTML) tbody.innerHTML = '<tr><td colspan="5" style="text-align:center;color:#999;">无政策基线规则</td></tr>';
}})();

// Tab 2: 硬性空间约束
(function(){{
  const tbody = document.querySelector('#hardConstraintTable tbody');
  const trace = REPORT_DATA.rule_trace || {{}};
  const hardList = trace.hard_constraints || [];
  hardList.forEach(h => {{
    tbody.innerHTML += `<tr><td>${{h.type||'-'}}</td><td>${{h.expr||'-'}}</td><td>${{h.rule_id||'-'}}</td><td>${{h.stage||'-'}}</td><td>${{h.excluded_count ?? '-'}}</td></tr>`;
  }});
  if (!tbody.innerHTML) tbody.innerHTML = '<tr><td colspan="5" style="text-align:center;color:#999;">无硬性约束数据</td></tr>';
}})();

// Tab 3: 软约束与权重
(function(){{
  const tbody = document.querySelector('#softConstraintTable tbody');
  const trace = REPORT_DATA.rule_trace || {{}};
  const softList = trace.soft_constraints || [];
  softList.forEach(s => {{
    tbody.innerHTML += `<tr><td>${{s.type||'-'}}</td><td>${{s.metric||'-'}}</td><td>${{s.threshold||'-'}}</td><td>${{s.penalty||'-'}}</td><td>${{s.rule_id||'-'}}</td><td>${{s.stage||'-'}}</td></tr>`;
  }});
  if (!tbody.innerHTML) tbody.innerHTML = '<tr><td colspan="6" style="text-align:center;color:#999;">无软约束数据（纯优化器默认权重）</td></tr>';
}})();

// Convergence line
(function(){{
  const hist = REPORT_DATA.optimization_history || [];
  const chart = echarts.init(document.getElementById('convergenceLine'));
  if(hist.length > 0){{
    chart.setOption({{
      tooltip: {{}},
      xAxis: {{ type:'category', data:hist.map((_,i)=>'Iter '+i) }},
      yAxis: {{ type:'value' }},
      series: [{{ data:hist.map(h=>h.score||h.coverage||0), type:'line', smooth:true }}]
    }});
  }} else {{
    chart.setOption({{ title:{{text:'无迭代数据',left:'center',top:'center'}} }});
  }}
}})();

// Proposal table
(function(){{
  const tbody = document.querySelector('#proposalTable tbody');
  const proposals = REPORT_DATA.proposals || [];
  proposals.forEach((p,idx)=>{{
    const c = p.constraints || {{}};
    tbody.innerHTML += `<tr><td>R${{idx+1}}</td><td>${{p.agent||'-'}}</td><td>${{c.coverage||'-'}}</td><td>${{c.gini||'-'}}</td><td>${{c.elderly_coverage||'-'}}</td></tr>`;
  }});
}})();

// Full agent proposals (complete rationale, no truncation)
(function(){{
  const container = document.getElementById('fullProposals');
  if(!container) return;
  const full = REPORT_DATA.full_proposals || REPORT_DATA.proposals || [];
  if(full.length === 0){{
    container.innerHTML = '<p style="color:#999;text-align:center;">无提案数据</p>';
    return;
  }}
  const agentColors = {{
    '效率Agent': '#2563eb', '公平Agent': '#16a34a', '弱势关怀Agent': '#ca8a04', '规范专家Agent': '#8b5cf6',
    'efficiency': '#2563eb', 'equity': '#16a34a', 'vulnerable': '#ca8a04', 'expert': '#8b5cf6'
  }};
  full.forEach((p, idx)=>{{
    const agent = p.agent || '未知';
    const color = agentColors[agent] || '#64748b';
    const rationale = p.rationale || '(无理由说明)';
    const constraints = p.constraints_detail || [];
    let consHtml = '';
    if(constraints.length > 0){{
      consHtml = '<div style="margin-top:8px;"><strong>约束条件：</strong><ul style="margin:4px 0 0 16px;padding:0;">';
      constraints.forEach(c=>{{
        const op = c.operator || '>=';
        const val = c.value;
        const rat = c.rationale ? ' <span style="color:#64748b;font-size:12px;">('+c.rationale+')</span>' : '';
        const hardened = c.hardened_by_critique ? ' <span class="badge badge-warning" style="font-size:10px;">批评硬化</span>' : '';
        consHtml += '<li><code>'+c.metric+' '+op+' '+val+'</code>'+hardened+rat+'</li>';
      }});
      consHtml += '</ul></div>';
    }} else {{
      const c = p.constraints || {{}};
      const parts = [];
      for(const [k,v] of Object.entries(c)){{
        parts.push('<code>'+k+' >= '+v+'</code>');
      }}
      if(parts.length > 0){{
        consHtml = '<div style="margin-top:8px;"><strong>约束条件：</strong>'+parts.join('、 ')+'</div>';
      }}
    }}
    const expected = p.expected_metrics || {{}};
    let expHtml = '';
    if(Object.keys(expected).filter(k=>expected[k]!==null).length > 0){{
      expHtml = '<div style="margin-top:6px;"><strong>预期指标：</strong>';
      for(const [k,v] of Object.entries(expected)){{
        if(v !== null && v !== undefined) expHtml += '<span style="margin-right:12px;"><code>'+k+'='+v+'</code></span>';
      }}
      expHtml += '</div>';
    }}
    container.innerHTML += '<div style="border-left:4px solid '+color+';padding:12px 16px;margin-bottom:12px;background:#f8fafc;border-radius:0 8px 8px 0;"><div style="font-weight:700;color:'+color+';margin-bottom:6px;">R'+(idx+1)+' · '+agent+'</div><div style="white-space:pre-wrap;word-break:break-word;line-height:1.7;color:#334155;">'+rationale+'</div>'+consHtml+expHtml+'</div>';
  }});
}})();

// Agent rule references trace
(function(){{
  const container = document.getElementById('agentRuleRefs');
  if(!container) return;
  const refs = REPORT_DATA.agent_rule_references || {{}};
  const allRules = refs.all_referenced_rules || [];
  const agentRefs = refs.agent_references || {{}};
  const ruleSources = refs.rule_sources || {{}};

  if(allRules.length === 0){{
    container.innerHTML = '<p style="color:#999;text-align:center;">Agent提案中未引用命名规则（可能使用了通用描述而非【规则名】格式）</p>';
    return;
  }}

  let html = '<div style="margin-bottom:12px;padding:10px;background:#eff6ff;border-radius:6px;"><strong>规则引用统计：</strong>共引用 <span style="color:#2563eb;font-weight:700;">'+allRules.length+'</span> 条不同规则，总引用次数 <span style="color:#2563eb;font-weight:700;">'+(refs.total_references || 0)+'</span> 次，涉及 <span style="color:#2563eb;font-weight:700;">'+Object.keys(agentRefs).length+'</span> 个Agent。</div>';

  html += '<table style="margin-bottom:16px;"><thead><tr><th>规则名称</th><th>来源类型</th><th>来源详情</th><th>匹配指标</th><th>引用Agent</th></tr></thead><tbody>';
  allRules.forEach(ruleName=>{{
    const info = ruleSources[ruleName] || {{}};
    const src = info.source || '政策文档引用';
    const srcBadge = src.includes('policy') ? '<span class="badge badge-success">'+src+'</span>' : '<span class="badge badge-warning">'+src+'</span>';
    const detail = info.source_detail || '-';
    const metric = info.matched_metric || '-';
    const agents = (info.referenced_by || []).join('、') || '-';
    html += '<tr><td><strong>【'+ruleName+'】</strong></td><td>'+srcBadge+'</td><td>'+detail+'</td><td>'+metric+'</td><td>'+agents+'</td></tr>';
  }});
  html += '</tbody></table>';

  html += '<h4 style="margin:16px 0 8px;color:#334155;">各Agent引用明细</h4>';
  for(const [agent, rules] of Object.entries(agentRefs)){{
    html += '<div style="margin-bottom:8px;"><strong>'+agent+'：</strong>';
    html += rules.map(r=>'【'+r+'】').join(' ');
    html += '</div>';
  }}

  container.innerHTML = html;
}})();

// Before/After bar
(function(){{
  const ba = REPORT_DATA.before_after || {{}};
  const before = ba.before || {{}};
  const after = ba.after || {{}};
  const metrics = ['coverage','gini','elderly_coverage','avg_travel_time'];
  const chart = echarts.init(document.getElementById('beforeAfter'));
  chart.setOption({{
    tooltip: {{ trigger:'axis' }},
    legend: {{ data:['Before','After'] }},
    xAxis: {{ type:'category', data:metrics }},
    yAxis: {{ type:'value' }},
    series: [
      {{ name:'Before', type:'bar', data:metrics.map(m=>before[m]||0) }},
      {{ name:'After', type:'bar', data:metrics.map(m=>after[m]||0) }}
    ]
  }});
}})();

// Map
(function(){{
try{{
  // 先设置默认视图，避免空白
  const map = L.map('map').setView([30.59, 114.31], 11);
  L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{ attribution: '&copy; OpenStreetMap contributors' }}).addTo(map);
  const allLayers = [];
  const scenarioColors = ['#2563eb','#10b981','#f59e0b','#8b5cf6','#ef4444'];
  let allLatLngs = [];

  // 新增设施：按情景分组
  const scenarios = REPORT_DATA.scenarios || [];
  const lc = {{}};
  scenarios.forEach((sc, idx)=>{{
    const color = scenarioColors[idx % scenarioColors.length];
    const facs = (sc.facilities||[]).filter(f=>f.lat && f.lon && isFinite(f.lat) && isFinite(f.lon));
    if(facs.length === 0) return;
    const features = facs.map(f=>({{
      type:'Feature',
      geometry:{{type:'Point',coordinates:[parseFloat(f.lon), parseFloat(f.lat)]}},
      properties:{{name:f.name||'新增设施',scenario:sc.name||('情景'+(idx+1))}}
    }}));
    facs.forEach(f=>allLatLngs.push([parseFloat(f.lat), parseFloat(f.lon)]));
    const layer = L.geoJSON(features, {{
      pointToLayer:function(feat,latlng){{return L.circleMarker(latlng,{{radius:8,fillColor:color,color:'#fff',weight:2,opacity:1,fillOpacity:.9}});}},
      onEachFeature:function(feat,layer){{layer.bindPopup('<b>'+(feat.properties.name||'新增设施')+'</b><br>情景: '+feat.properties.scenario);}}
    }});
    layer.addTo(map); allLayers.push(layer);
    lc['🆕 '+(sc.name||('情景'+(idx+1)))] = layer;
  }});

  // 现有设施
  const existing = REPORT_DATA.existing_facilities || [];
  const exFacs = existing.filter(f=>f.lat && f.lon && isFinite(f.lat) && isFinite(f.lon));
  if(exFacs.length > 0){{
    const exFeatures = exFacs.map(f=>({{
      type:'Feature',
      geometry:{{type:'Point',coordinates:[parseFloat(f.lon), parseFloat(f.lat)]}},
      properties:{{name:f.name||'现有设施'}}
    }}));
    exFacs.forEach(f=>allLatLngs.push([parseFloat(f.lat), parseFloat(f.lon)]));
    const exLayer = L.geoJSON(exFeatures, {{
      pointToLayer:function(feat,latlng){{return L.circleMarker(latlng,{{radius:6,fillColor:'#94a3b8',color:'#475569',weight:1,opacity:.7,fillOpacity:.5}});}},
      onEachFeature:function(feat,layer){{layer.bindPopup('<b>'+(feat.properties.name||'现有设施')+'</b><br>(已有)');}}
    }});
    exLayer.addTo(map); allLayers.push(exLayer);
    lc['🏥 现有设施'] = exLayer;
  }}

  // 街道边界（支持 Polygon 和 MultiPolygon）
  const boundary = REPORT_DATA.boundary_geojson;
  if(boundary && boundary.coordinates){{
    try{{
      const bLayer = L.geoJSON(boundary, {{style:{{color:'#64748b',weight:2,opacity:.8,fillColor:'#94a3b8',fillOpacity:.06,dashArray:'4'}}}});
      bLayer.addTo(map); allLayers.push(bLayer);
    }}catch(e){{console.error('Boundary render error:',e);}}
  }}

  // 街道名称
  const dc = REPORT_DATA.district_center || {{}};
  if(dc.name && dc.lat && dc.lon && isFinite(dc.lat) && isFinite(dc.lon)){{
    const nameIcon = L.divIcon({{className:'ir-district-label',html:'<div style="font-size:15px;font-weight:700;color:#1e293b;text-shadow:0 0 4px #fff,0 0 8px #fff;white-space:nowrap;">'+dc.name+'</div>',iconSize:[140,22],iconAnchor:[70,11]}});
    L.marker([parseFloat(dc.lat), parseFloat(dc.lon)], {{icon:nameIcon, interactive:false}}).addTo(map);
  }}

  // 图层控制
  if(Object.keys(lc).length > 0){{
    L.control.layers({{}},lc,{{collapsed:false}}).addTo(map);
  }}

  // 自动适配范围：优先用 allLatLngs 计算边界，更可靠
  if(allLatLngs.length > 0){{
    const bounds = L.latLngBounds(allLatLngs);
    if(bounds.isValid()){{
      map.fitBounds(bounds.pad(0.2));
    }}else if(dc.lat && dc.lon){{
      map.setView([parseFloat(dc.lat), parseFloat(dc.lon)], 13);
    }}
  }}else if(allLayers.length > 0){{
    try{{
      const group = L.featureGroup(allLayers);
      const bounds = group.getBounds();
      if(bounds.isValid()){{
        map.fitBounds(bounds.pad(0.15));
      }}
    }}catch(e){{console.error('fitBounds error:',e);}}
  }}

  // 确保地图尺寸正确
  setTimeout(function(){{ map.invalidateSize(); }}, 100);

  // 图例
  const legend = L.control({{position:'bottomright'}});
  legend.onAdd = function(){{
    const div = L.DomUtil.create('div','ir-legend');
    let legendHtml = '<div style="font-weight:600;margin-bottom:6px;">图例</div>';
    scenarios.forEach((sc,idx)=>{{
      const color = scenarioColors[idx % scenarioColors.length];
      legendHtml += '<div><span style="display:inline-block;width:12px;height:12px;border-radius:50%;background:'+color+';margin-right:6px;"></span>'+(sc.name||('情景'+(idx+1)))+'</div>';
    }});
    if(exFacs.length > 0){{
      legendHtml += '<div><span style="display:inline-block;width:12px;height:12px;border-radius:50%;background:#94a3b8;margin-right:6px;"></span>现有设施('+exFacs.length+')</div>';
    }}
    if(boundary && boundary.coordinates){{
      legendHtml += '<div><span style="display:inline-block;width:14px;height:3px;background:#64748b;margin-right:6px;vertical-align:middle;"></span>街道边界</div>';
    }}
    div.innerHTML = legendHtml;
    return div;
  }};
  legend.addTo(map);
}}catch(e){{console.error('Map render error:',e);document.getElementById('map').innerHTML='<div style="padding:20px;color:#dc2626;">地图渲染失败: '+e.message+'</div>';}}
}})();
</script>
</body>
</html>"""
