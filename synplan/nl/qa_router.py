"""qa_router：关键词意图路由 → SQL 模板查询 → 确定性模板作答。

意图集（教育+医疗示范）：
1. plan_query      优化/方案/新增/选址  → 闭环末轮 + 推荐方案点位
2. coverage_query  覆盖/可达/出行       → 诊断行四维指标
3. top_problems    最严重/排行/问题街道 → CDI Top10
4. standard_query  标准/阈值/规则/要求  → 标准表（含条款溯源）
5. help            兜底

设计约束：数字与规则引用仅来自库表查询结果；不生成任何数值（LLM 增强只改措辞）。
"""
from __future__ import annotations

import pandas as pd

from .. import config

_TYPE_KEYWORDS = {
    "基层医疗卫生机构": ("医疗", "医院", "卫生", "诊所", "社区卫生"),
    "小学": ("小学",),
    "幼儿园": ("幼儿园", "幼"),
    "中学": ("中学", "初中", "高中"),
}
_METRIC_KEYWORDS = {
    "access_time": ("出行", "时间", "分钟", "可达"),
    "coverage": ("覆盖",),
    "capacity_population_ratio": ("千人", "学位", "床位"),
    "accessibility_gini": ("基尼", "均衡", "公平"),
    "facility_density_per_1k": ("密度", "配置"),
}

_street_cache: list[str] | None = None


def _streets(client) -> list[str]:
    global _street_cache
    if _street_cache is None:
        rows = client.query(
            "SELECT district_name FROM data.data_boundaries ORDER BY district_name")
        _street_cache = [r["district_name"] for r in rows]
    return _street_cache


def _find_street(q: str, streets: list[str]) -> str | None:
    for s in streets:
        if s in q:
            return s
    return None


def _find_type(q: str) -> str | None:
    for t, kws in _TYPE_KEYWORDS.items():
        if any(k in q for k in kws):
            return t
    return None


def route(question: str, client) -> str:
    """主入口：返回模板化答案（中文）。"""
    q = question.strip()
    streets = _streets(client)
    street = _find_street(q, streets)
    ftype = _find_type(q)

    if any(k in q for k in ("最严重", "排行", "排名", "问题街道", "哪些街道", "top", "Top", "TOP")):
        return _top_problems(client, ftype, q)
    if any(k in q for k in ("标准", "阈值", "规则", "规定", "要求", "依据", "多少")) \
            and any(k in q for k in ("规则", "标准", "阈值", "规定", "依据")):
        return _standard_query(ftype, q)
    if any(k in q for k in ("优化", "方案", "新增", "选址", "建议", "布局")):
        return _plan_query(client, street, ftype)
    if any(k in q for k in ("覆盖", "可达", "出行", "诊断", "怎么样", "情况", "如何")):
        return _coverage_query(client, street, ftype)
    return _help()


# ---------------------------------------------------------------------------
# 意图实现
# ---------------------------------------------------------------------------

def _coverage_query(client, street: str | None, ftype: str | None) -> str:
    if street is None:
        return ("请指明街道名（例如：「佛祖岭街道医疗覆盖怎么样」）。\n"
                + _type_hint(ftype))
    ftype = ftype or "基层医疗卫生机构"
    row = client.query_one(
        "SELECT * FROM diagnostic.street_diagnostics_v2 "
        "WHERE street_name=%s AND facility_type=%s", [street, ftype])
    if row is None:
        return f"{street} 暂无 {ftype} 诊断记录（诊断覆盖 172 街道 × 4 类，可先运行 diagnose）。"
    d = dict(row)
    sev = {"low": "低", "medium": "中", "high": "高", "critical": "严重"}.get(
        str(d.get("severity_overall")), str(d.get("severity_overall")))
    return (
        f"{street}（{d.get('county','')}）{ftype} 四维诊断：\n"
        f"· 支撑能力：覆盖率 {float(d['coverage_rate']):.3f}，平均出行 {float(d['avg_travel_time_min']):.1f} min；\n"
        f"· 空间品质：可达基尼 {float(d['accessibility_gini']):.3f}，"
        f"{'老年' if d.get('vulnerable_field') == 'elderly_coverage' else '儿童'}覆盖 "
        f"{float(d['vulnerable_coverage']):.3f}；\n"
        f"· 规模总量：设施 {int(d['facility_count'])} 处，千人密度 "
        f"{float(d['facility_density_per_1k']):.3f}/千人；\n"
        f"· 底线管控：违规 {int(d['bottomline_count'])} 条。\n"
        f"综合 CDI {float(d['cdi_4d']):.3f}（严重度：{sev}），主导缺口：{d.get('primary_dimension','')}。\n"
        f"口径：直线 {('15' if ftype != '幼儿园' else '10')}min 步行（规则绑定阈值）。"
    )


def _top_problems(client, ftype: str | None, q: str) -> str:
    ftype = ftype or "基层医疗卫生机构"
    n = 10
    digits = [c for c in q if c.isdigit()]
    if digits:
        n = max(3, min(30, int("".join(digits))))
    rows = client.query(
        "SELECT street_name, county, coverage_rate, cdi_4d, severity_overall, "
        "primary_dimension FROM diagnostic.street_diagnostics_v2 "
        "WHERE facility_type=%s ORDER BY cdi_4d DESC LIMIT %s", [ftype, n])
    lines = [f"{ftype} CDI 综合缺口 Top{len(rows)}（街道级，直线口径）：", ""]
    for i, r in enumerate(rows, 1):
        sev = {"low": "低", "medium": "中", "high": "高", "critical": "严重"}.get(
            r["severity_overall"], r["severity_overall"])
        lines.append(f"{i:>2}. {r['street_name']}（{r.get('county','')}）"
                     f"CDI={float(r['cdi_4d']):.3f}｜覆盖率 {float(r['coverage_rate']):.3f}"
                     f"｜{sev}｜主导：{r['primary_dimension']}")
    lines += ["", "明细见交付包 02_问题清单/top50_问题清单.csv。"]
    return "\n".join(lines)


def _plan_query(client, street: str | None, ftype: str | None) -> str:
    if street is None:
        return ("请指明街道（例如：「纸坊街道小学有什么优化方案」）。"
                "典型街道：医疗 8 例（佛祖岭/四新/工人村/滠口/左岭/龙泉/舒安/罗汉寺）、"
                "小学 3 例（关东/纸坊/邾城）。")
    ftype = ftype or "基层医疗卫生机构"
    row = client.query_one(
        "SELECT method, n_new, after_coverage, selected_json "
        "FROM optimization.street_optimization_v2 "
        "WHERE street_name=%s AND facility_type=%s "
        "ORDER BY CASE method WHEN 'rules_nsga2' THEN 0 WHEN 'nsga2' THEN 1 ELSE 2 END "
        "LIMIT 1", [street, ftype])
    if row is None:
        return f"{street}/{ftype} 暂无优化方案（示范覆盖 11 个典型组合）。"
    sel = row["selected_json"]
    if isinstance(sel, str):
        import json

        sel = json.loads(sel)
    loop = client.query(
        "SELECT round_id, effective_coverage, overflow_ratio FROM "
        "optimization.street_closed_loop_v2 WHERE street_name=%s AND facility_type=%s "
        "ORDER BY round_id", [street, ftype])
    loop_txt = "；".join(
        f"{r['round_id']} 有效覆盖 {float(r['effective_coverage']):.3f}/溢出 "
        f"{float(r['overflow_ratio']):.3f}" for r in loop) or "（无闭环记录）"
    pts = "、".join(f"({s['lon']:.4f},{s['lat']:.4f},{s.get('source','')})"
                    for s in sel[:4])
    more = f" 等 {len(sel)} 处" if len(sel) > 4 else ""
    return (
        f"{street} {ftype} 推荐方案（{row['method']}）：新增 {row['n_new']} 处，"
        f"优化后覆盖率 {float(row['after_coverage']):.3f}。\n"
        f"点位：{pts}{more}（完整点位见交付包 04_优化建议 / scenarios_新增选址.geojson）。\n"
        f"闭环仿真：{loop_txt}。\n"
        f"规则依据（约束审计）见优化建议文档第三节。"
    )


def _standard_query(ftype: str | None, q: str) -> str:
    ftype = ftype or "基层医疗卫生机构"
    std = pd.read_csv(config.rule_audit_file("diagnostic_standards.csv"),
                      encoding="utf-8-sig")
    rows = std[std["facility_type"] == ftype]
    metric = None
    for m, kws in _METRIC_KEYWORDS.items():
        if any(k in q for k in kws):
            metric = m
            break
    if metric:
        rows = rows[rows["metric"] == metric]
    if not len(rows):
        return f"{ftype} 标准表无匹配行（指标关键词未命中）。"
    lines = [f"{ftype} 诊断标准（strict 溯源）：", ""]
    for _, r in rows.iterrows():
        arrow = "≤" if r["direction"] == "upper" else "≥"
        unit = r.get("unit") if isinstance(r.get("unit"), str) else ""
        prov = str(r.get("provenance", ""))[:100]
        lines.append(f"· [{r['dimension']}] {r['metric']} {arrow} {r['standard_value']}{unit}"
                     f"（{r['source']}）{prov}")
    lines += ["", "methodology_default = 显式方法学默认值（规则库无锚点，报告须标注）。"]
    return "\n".join(lines)


def _type_hint(ftype: str | None) -> str:
    return f"（当前识别设施类型：{ftype or '未识别，默认基层医疗卫生机构'}）"


def _help() -> str:
    return (
        "支持的问题类型（示例）：\n"
        "· 诊断查询：「佛祖岭街道医疗覆盖怎么样」「纸坊街道小学诊断情况」\n"
        "· 问题排行：「哪些街道医疗问题最严重」「小学问题 Top5」\n"
        "· 优化方案：「舒安街道医疗有什么优化方案」「四新增选几个点」\n"
        "· 规则标准：「小学 access_time 的规则标准是什么」「幼儿园千人学位标准」"
    )
