# -*- coding: utf-8 -*-
"""
case_report_generator.py - v5.9-v17 单案例报告生成器
为每个 (case, method) 生成 JSON、Markdown、HTML、GeoJSON 四种输出。
run_5和run_6共享。
"""
import json
import math
from pathlib import Path
from datetime import datetime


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


def generate_geojson(record, output_path):
    """从selected_sites生成GeoJSON，包含新设施、原始设施和街道边界。"""
    metrics = record.get("metrics") or {}
    sites = metrics.get("selected_sites") or []
    geo_ctx = record.get("geo_context") or {}
    features = []
    # 新建设施（红色标记）
    for i, s in enumerate(sites):
        if isinstance(s, dict):
            lat = s.get("lat")
            lon = s.get("lon")
            name = s.get("name") or s.get("id") or f"site_{i}"
        elif isinstance(s, (list, tuple)) and len(s) >= 2:
            lon, lat = s[0], s[1]
            name = f"site_{i}"
        else:
            continue
        if lat is None or lon is None:
            continue
        features.append({
            "type": "Feature",
            "properties": {
                "name": name,
                "index": i,
                "method": record.get("method", ""),
                "case_id": record.get("case_id", ""),
                "feature_type": "new_facility",
            },
            "geometry": {
                "type": "Point",
                "coordinates": [float(lon), float(lat)],
            },
        })
    # 原始设施（灰色标记）
    for f in geo_ctx.get("existing_facilities") or []:
        features.append({
            "type": "Feature",
            "properties": {
                "name": f.get("name", ""),
                "facility_id": f.get("facility_id", ""),
                "feature_type": "existing_facility",
            },
            "geometry": {
                "type": "Point",
                "coordinates": [float(f["lon"]), float(f["lat"])],
            },
        })
    # 街道边界（蓝色多边形）
    boundary = geo_ctx.get("street_boundary") or {}
    if boundary.get("coordinates"):
        features.append({
            "type": "Feature",
            "properties": {
                "name": record.get("district", ""),
                "area_km2": boundary.get("area_km2", 0),
                "feature_type": "street_boundary",
            },
            "geometry": {
                "type": boundary.get("type", "Polygon"),
                "coordinates": boundary["coordinates"],
            },
        })
    geojson = {
        "type": "FeatureCollection",
        "metadata": {
            "case_id": record.get("case_id", ""),
            "district": record.get("district", ""),
            "method": record.get("method", ""),
            "n_new": record.get("n_new", 0),
            "n_selected": metrics.get("n_selected", len(sites)),
            "n_existing": len(geo_ctx.get("existing_facilities") or []),
            "coverage": metrics.get("coverage"),
            "gini": metrics.get("gini"),
            "elderly_coverage": metrics.get("elderly_coverage"),
            "avg_travel_time": metrics.get("avg_travel_time"),
            "generated_at": datetime.now().isoformat(),
        },
        "features": features,
    }
    Path(output_path).write_text(json.dumps(geojson, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path


def generate_markdown(record, output_path):
    """生成Markdown报告。"""
    metrics = record.get("metrics") or {}
    m = record
    lines = [
        f"# {m.get('case_id', '')} - {m.get('method', '')} 实验报告",
        "",
        f"**生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"**语义版本**: {m.get('benchmark_semantics_version', '')}",
        f"**实验ID**: {m.get('experiment_id', '')}",
        "",
        "## 基本信息",
        "",
        f"| 项目 | 值 |",
        f"|------|-----|",
        f"| 案例ID | {m.get('case_id', '')} |",
        f"| 街道 | {m.get('district', '')} |",
        f"| 设施类型 | {m.get('facility_type', '')} |",
        f"| 新增设施数 | {m.get('n_new', '')} |",
        f"| n_new来源 | {m.get('n_new_basis', '')} |",
        f"| 场景 | {m.get('scenario', '')} |",
        f"| 角色 | {m.get('selection_role', '')} |",
        f"| 随机种子 | {m.get('random_seed', '')} |",
        f"| 重复序号 | {m.get('repeat_index', 0)} |",
        f"| 耗时 | {m.get('elapsed_sec', 0)}s |",
        "",
        "## 运行状态",
        "",
        f"| 项目 | 值 |",
        f"|------|-----|",
        f"| 是否通过 | {'✅ 是' if m.get('ok') else '❌ 否'} |",
        f"| 硬审计通过 | {'✅ 是' if m.get('hard_audit_passed') else '❌ 否'} |",
        f"| 错误信息 | {m.get('error', '无')} |",
        "",
        "## 核心指标",
        "",
        f"| 指标 | 值 | 基线 | 变化 |",
        f"|------|-----|------|------|",
    ]
    for key, label in [
        ("coverage", "覆盖率"),
        ("gini", "公平性Gini"),
        ("elderly_coverage", "老年覆盖率"),
        ("avg_travel_time", "平均出行时间(min)"),
    ]:
        val = _safe_float(metrics.get(key))
        baseline = _safe_float(metrics.get(f"baseline_{key}"))
        delta = _safe_float(metrics.get(f"delta_{key}"))
        lines.append(f"| {label} | {val:.4f} | {baseline:.4f} | {delta:+.4f} |")

    lines.extend([
        "",
        "## 综合得分",
        "",
        f"| 项目 | 值 |",
        f"|------|-----|",
        f"| 综合得分 | {_safe_float(m.get('composite_score')):.4f} |",
    ])
    if m.get("composite_gap"):
        gap = m["composite_gap"]
        for k, v in gap.items():
            lines.append(f"| {k} | {_safe_float(v):.4f} |")

    # 硬约束审计
    lines.extend([
        "",
        "## 硬约束审计",
        "",
        f"| 项目 | 值 |",
        f"|------|-----|",
        f"| 硬违规数 | {metrics.get('hard_violation_count', 0)} |",
        f"| 间距满足 | {'✅' if metrics.get('spacing_satisfied') else '❌'} |",
        f"| 选中站点数 | {metrics.get('n_selected', 0)} |",
        f"| 不可行 | {'是' if metrics.get('infeasible') else '否'} |",
        f"| 自适应改善满足 | {'✅' if metrics.get('adaptive_improvement_satisfied') else '❌'} |",
    ])

    # 选中站点
    sites = metrics.get("selected_sites") or []
    if sites:
        lines.extend([
            "",
            "## 选中站点",
            "",
            f"| 序号 | 名称 | 纬度 | 经度 |",
            f"|------|------|------|------|",
        ])
        for i, s in enumerate(sites):
            if isinstance(s, dict):
                name = s.get("name") or s.get("id") or f"site_{i}"
                lat = s.get("lat", "")
                lon = s.get("lon", "")
            elif isinstance(s, (list, tuple)) and len(s) >= 2:
                name = f"site_{i}"
                lon, lat = s[0], s[1]
            else:
                continue
            lines.append(f"| {i} | {name} | {lat} | {lon} |")

    # 配对消融
    if m.get("paired_ablation"):
        pa = m["paired_ablation"]
        lines.extend([
            "",
            "## 配对消融审计",
            "",
            f"| 项目 | 值 |",
            f"|------|-----|",
            f"| 配对有效 | {'✅' if pa.get('paired_ablation_valid') else '❌'} |",
            f"| 提案哈希匹配 | {'✅' if pa.get('proposal_hash_match') else '❌'} |",
            f"| 候选池哈希匹配 | {'✅' if pa.get('candidate_pool_hash_match') else '❌'} |",
            f"| 种子匹配 | {'✅' if pa.get('seed_match') else '❌'} |",
            f"| 提案数量匹配 | {'✅' if pa.get('proposal_count_match') else '❌'} |",
        ])

    # timing
    if m.get("timing"):
        t = m["timing"]
        lines.extend([
            "",
            "## 耗时分解",
            "",
            f"| 阶段 | 耗时(s) |",
            f"|------|---------|",
            f"| 总计 | {t.get('total_sec', 0)} |",
            f"| 数据准备 | {t.get('data_prepare_sec', 0)} |",
            f"| 候选池构建 | {t.get('candidate_pool_sec', 0)} |",
            f"| 优化 | {t.get('optimization_sec', 0)} |",
            f"| 引擎优化 | {t.get('engine_optimization_sec', 0)} |",
            f"| 最终评估 | {t.get('final_evaluation_sec', 0)} |",
            f"| LLM调用 | {t.get('llm_sec', 0)} |",
        ])

    # traceback
    if m.get("traceback"):
        lines.extend([
            "",
            "## 异常堆栈",
            "",
            "```",
            m["traceback"],
            "```",
        ])

    Path(output_path).write_text("\n".join(lines), encoding="utf-8")
    return output_path


def generate_html(record, output_path, geojson_path=None):
    """生成HTML报告（带Leaflet地图，含街道边界、原始设施、新设施）。"""
    metrics = record.get("metrics") or {}
    m = record
    sites = metrics.get("selected_sites") or []
    sites_json = json.dumps(sites, ensure_ascii=False)
    geo_ctx = record.get("geo_context") or {}
    existing_facilities = geo_ctx.get("existing_facilities") or []
    existing_json = json.dumps(existing_facilities, ensure_ascii=False)
    boundary = geo_ctx.get("street_boundary") or {}
    boundary_json = json.dumps(boundary, ensure_ascii=False)

    ok_badge = '<span style="color:#16a34a;font-weight:bold;">✅ 通过</span>' if m.get("ok") else '<span style="color:#dc2626;font-weight:bold;">❌ 失败</span>'

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>{m.get('case_id', '')} - {m.get('method', '')}</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
body {{ font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif; margin: 20px; background: #f8fafc; color: #1e293b; }}
h1 {{ color: #0f172a; border-bottom: 3px solid #4F81BD; padding-bottom: 10px; }}
h2 {{ color: #334155; margin-top: 25px; }}
.card {{ background: white; border-radius: 8px; padding: 20px; margin: 15px 0; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }}
table {{ border-collapse: collapse; width: 100%; margin: 10px 0; }}
th, td {{ border: 1px solid #e2e8f0; padding: 8px 12px; text-align: center; }}
th {{ background: #4F81BD; color: white; }}
tr:nth-child(even) {{ background: #f1f5f9; }}
#map {{ height: 550px; border-radius: 8px; margin: 15px 0; }}
.stats {{ display: flex; gap: 15px; flex-wrap: wrap; }}
.stat {{ background: #4F81BD; color: white; padding: 12px 20px; border-radius: 8px; text-align: center; min-width: 100px; }}
.stat .num {{ font-size: 20px; font-weight: bold; }}
.stat .label {{ font-size: 11px; opacity: 0.9; }}
.legend {{ background: white; padding: 10px 15px; border-radius: 6px; box-shadow: 0 1px 3px rgba(0,0,0,0.2); font-size: 13px; line-height: 1.8; }}
.legend-item {{ display: flex; align-items: center; gap: 8px; }}
.legend-dot {{ width: 14px; height: 14px; border-radius: 50%; display: inline-block; }}
.legend-line {{ width: 20px; height: 3px; display: inline-block; }}
</style>
</head>
<body>
<h1>🏥 {m.get('case_id', '')} - {m.get('method', '')}</h1>
<div class="stats">
    <div class="stat"><div class="num">{ok_badge}</div><div class="label">运行状态</div></div>
    <div class="stat"><div class="num">{_safe_float(metrics.get('coverage')):.1%}</div><div class="label">覆盖率</div></div>
    <div class="stat"><div class="num">{_safe_float(metrics.get('gini')):.3f}</div><div class="label">Gini</div></div>
    <div class="stat"><div class="num">{_safe_float(metrics.get('elderly_coverage')):.1%}</div><div class="label">老年覆盖</div></div>
    <div class="stat"><div class="num">{_safe_float(metrics.get('avg_travel_time')):.1f}</div><div class="label">出行(min)</div></div>
    <div class="stat"><div class="num">{_safe_float(m.get('composite_score')):.3f}</div><div class="label">综合得分</div></div>
</div>

<div class="card">
<h2>📍 选址方案地图</h2>
<div id="map"></div>
</div>

<div class="card">
<h2>📊 核心指标</h2>
<table>
<thead><tr><th>指标</th><th>优化后</th><th>基线</th><th>变化</th></tr></thead>
<tbody>
<tr><td>覆盖率</td><td>{_safe_float(metrics.get('coverage')):.4f}</td><td>{_safe_float(metrics.get('baseline_coverage')):.4f}</td><td>{_safe_float(metrics.get('delta_coverage')):+.4f}</td></tr>
<tr><td>公平性Gini</td><td>{_safe_float(metrics.get('gini')):.4f}</td><td>{_safe_float(metrics.get('baseline_gini')):.4f}</td><td>{_safe_float(metrics.get('delta_gini')):+.4f}</td></tr>
<tr><td>老年覆盖率</td><td>{_safe_float(metrics.get('elderly_coverage')):.4f}</td><td>{_safe_float(metrics.get('baseline_elderly_coverage')):.4f}</td><td>{_safe_float(metrics.get('delta_elderly_coverage')):+.4f}</td></tr>
<tr><td>平均出行时间</td><td>{_safe_float(metrics.get('avg_travel_time')):.2f}</td><td>{_safe_float(metrics.get('baseline_avg_travel_time')):.2f}</td><td>{_safe_float(metrics.get('delta_avg_travel_time')):+.2f}</td></tr>
</tbody>
</table>
</div>

<div class="card">
<h2>🔍 硬约束审计</h2>
<table>
<thead><tr><th>项目</th><th>值</th></tr></thead>
<tbody>
<tr><td>硬违规数</td><td>{metrics.get('hard_violation_count', 0)}</td></tr>
<tr><td>间距满足</td><td>{'✅' if metrics.get('spacing_satisfied') else '❌'}</td></tr>
<tr><td>选中站点数</td><td>{metrics.get('n_selected', 0)} / {m.get('n_new', 0)}</td></tr>
<tr><td>自适应改善满足</td><td>{'✅' if metrics.get('adaptive_improvement_satisfied') else '❌'}</td></tr>
<tr><td>原始设施数</td><td>{len(existing_facilities)}</td></tr>
</tbody>
</table>
</div>

<div class="card">
<h2>📋 基本信息</h2>
<table>
<thead><tr><th>项目</th><th>值</th></tr></thead>
<tbody>
<tr><td>案例ID</td><td>{m.get('case_id', '')}</td></tr>
<tr><td>街道</td><td>{m.get('district', '')}</td></tr>
<tr><td>场景</td><td>{m.get('scenario', '')}</td></tr>
<tr><td>角色</td><td>{m.get('selection_role', '')}</td></tr>
<tr><td>随机种子</td><td>{m.get('random_seed', '')}</td></tr>
<tr><td>耗时</td><td>{m.get('elapsed_sec', 0)}s</td></tr>
<tr><td>语义版本</td><td>{m.get('benchmark_semantics_version', '')}</td></tr>
</tbody>
</table>
</div>

<script>
var sites = {sites_json};
var existingFacilities = {existing_json};
var boundary = {boundary_json};

// 确定地图中心点
var centerLat, centerLon;
if (boundary && boundary.center_lat) {{
    centerLat = boundary.center_lat;
    centerLon = boundary.center_lon;
}} else if (sites && sites.length > 0) {{
    var first = sites[0];
    centerLat = first.lat || (first[1]);
    centerLon = first.lon || (first[0]);
}} else {{
    centerLat = 30.59;
    centerLon = 114.30;
}}

var map = L.map('map').setView([centerLat, centerLon], 13);
L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{
    attribution: '© OpenStreetMap'
}}).addTo(map);

var allLayers = [];

// 1. 街道边界（蓝色多边形）
if (boundary && boundary.coordinates && boundary.coordinates.length > 0) {{
    try {{
        var boundaryLayer = L.geoJSON({{
            type: "Feature",
            geometry: {{ type: boundary.type || "Polygon", coordinates: boundary.coordinates }}
        }}, {{
            style: {{
                color: '#2563eb',
                weight: 3,
                fillColor: '#3b82f6',
                fillOpacity: 0.08
            }}
        }}).addTo(map);
        boundaryLayer.bindPopup('<b>' + (boundary.name || '{m.get("district", "")}') + '</b><br>面积: ' + (boundary.area_km2 || 0) + ' km²');
        allLayers.push(boundaryLayer);
    }} catch(e) {{ console.warn('边界渲染失败:', e); }}
}}

// 2. 原始设施（灰色圆点）
existingFacilities.forEach(function(f) {{
    var circle = L.circleMarker([f.lat, f.lon], {{
        radius: 7,
        fillColor: '#6b7280',
        color: '#374151',
        weight: 2,
        fillOpacity: 0.8
    }}).addTo(map)
    .bindPopup('<b>🏥 ' + (f.name || '原始设施') + '</b><br>类型: 原始设施');
    allLayers.push(circle);
}});

// 3. 新建设施（红色标记）
var newMarkers = [];
sites.forEach(function(s, i) {{
    var la = s.lat || (s[1]);
    var lo = s.lon || (s[0]);
    var name = s.name || s.id || ('site_' + i);
    var marker = L.marker([la, lo], {{
        icon: L.divIcon({{
            className: 'new-facility-marker',
            html: '<div style="background:#dc2626;color:white;width:24px;height:24px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:12px;font-weight:bold;border:2px solid white;box-shadow:0 1px 3px rgba(0,0,0,0.4);">' + (i+1) + '</div>',
            iconSize: [24, 24],
            iconAnchor: [12, 12]
        }})
    }}).addTo(map)
    .bindPopup('<b>🆕 ' + name + '</b><br>序号: ' + (i+1) + '<br>类型: 新建设施');
    newMarkers.push(marker);
    allLayers.push(marker);
}});

// 自适应缩放
if (allLayers.length > 0) {{
    var group = L.featureGroup(allLayers);
    map.fitBounds(group.getBounds().pad(0.15));
}}

// 图例
var legend = L.control({{position: 'bottomright'}});
legend.onAdd = function(map) {{
    var div = L.DomUtil.create('div', 'legend');
    div.innerHTML = '<div style="font-weight:bold;margin-bottom:5px;">图例</div>'
        + '<div class="legend-item"><span class="legend-line" style="background:#2563eb;"></span> 街道边界</div>'
        + '<div class="legend-item"><span class="legend-dot" style="background:#6b7280;"></span> 原始设施 (' + existingFacilities.length + ')</div>'
        + '<div class="legend-item"><span class="legend-dot" style="background:#dc2626;"></span> 新建设施 (' + sites.length + ')</div>';
    return div;
}};
legend.addTo(map);
</script>
</body>
</html>"""
    Path(output_path).write_text(html, encoding="utf-8")
    return output_path


def generate_all_case_reports(record, output_dir, prefix=""):
    """为单个记录生成所有四种报告。返回路径字典。"""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    case_id = record.get("case_id", "unknown")
    method = record.get("method", "unknown").replace(" ", "_").replace("+", "_")
    repeat = record.get("repeat_index", 0)
    base_name = f"{prefix}{case_id}_{method}_r{repeat:02d}" if prefix else f"{case_id}_{method}"

    results = {}

    # JSON
    json_path = output_dir / f"{base_name}.json"
    json_path.write_text(json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    results["json"] = str(json_path)

    # GeoJSON
    geojson_path = output_dir / f"{base_name}_scenarios.geojson"
    try:
        generate_geojson(record, geojson_path)
        results["geojson"] = str(geojson_path)
    except Exception as e:
        results["geojson_error"] = str(e)

    # Markdown
    md_path = output_dir / f"{base_name}.md"
    try:
        generate_markdown(record, md_path)
        results["markdown"] = str(md_path)
    except Exception as e:
        results["markdown_error"] = str(e)

    # HTML
    html_path = output_dir / f"{base_name}.html"
    try:
        generate_html(record, html_path, geojson_path)
        results["html"] = str(html_path)
    except Exception as e:
        results["html_error"] = str(e)

    return results
