"""模板化四维诊断报告：按「底线管控—规模总量—支撑能力—空间品质」组织，
数字、规则名、条款号全部程序化填充（strict 溯源），无 LLM 依赖。
"""
from __future__ import annotations

from datetime import date

import pandas as pd

from .. import config

_TYPE_ZH = {"基层医疗卫生机构": "基层医疗卫生机构（社区卫生服务中心/卫生院等）",
            "小学": "小学", "幼儿园": "幼儿园", "中学": "中学"}


def _load_standards(ftype: str) -> pd.DataFrame:
    df = pd.read_csv(config.rule_audit_file("diagnostic_standards.csv"),
                     encoding="utf-8-sig")
    return df[df["facility_type"] == ftype]


def _std_line(std: pd.DataFrame, metric: str) -> str:
    rows = std[std["metric"] == metric]
    if not len(rows):
        return "（标准表无该指标行）"
    r = rows.iloc[0]
    arrow = "≤" if r["direction"] == "upper" else "≥"
    prov = str(r.get("provenance", ""))[:110]
    unit = r.get("unit") if isinstance(r.get("unit"), str) else ""
    return f"{arrow} {r['standard_value']}{unit}（{r['source']}：{prov}）"


def diagnosis_report(client, street: str, ftype: str) -> str:
    """单街道 × 单类型四维诊断报告（模板填充，确定性输出）。"""
    row = client.query_one(
        "SELECT * FROM diagnostic.street_diagnostics_v2 "
        "WHERE street_name=%s AND facility_type=%s", [street, ftype])
    if row is None:
        return f"# {street} {ftype} 四维诊断报告\n\n无诊断记录（先运行 `python -m synplan diagnose`）。"
    d = dict(row)
    std = _load_standards(ftype)
    vul_zh = "老年覆盖" if d.get("vulnerable_field") == "elderly_coverage" else "儿童覆盖"

    sev_map = {"low": "低", "medium": "中", "high": "高", "critical": "严重"}
    sev = sev_map.get(str(d.get("severity_overall")), str(d.get("severity_overall")))

    L = [
        f"# {street} {TYPE_LABEL(ftype)} 四维诊断报告",
        "",
        f"生成日期：{date.today().isoformat()}｜模板化自动生成（数字/规则名/条款号程序化填充）",
        f"｜区县：{d.get('county','')}｜建成形态：{d.get('scenario_type','')}",
        "",
        f"**综合：CDI = {float(d.get('cdi_4d', 0)):.3f}，总体严重度「{sev}」，"
        f"主导缺口维度：{d.get('primary_dimension','')}**",
        "",
        f"人口：常住 {float(d.get('total_pop', 0)):,.0f}（老年 {float(d.get('elderly_ratio', 0))*100:.1f}% / "
        f"儿童 {float(d.get('child_ratio', 0))*100:.1f}%）｜面积 {float(d.get('area_km2', 0)):.1f} km²"
        f"｜现状设施 {int(d.get('facility_count', 0))} 处",
        "",
        "## ① 底线管控",
    ]
    n_bl = int(d.get("bottomline_count", 0))
    if n_bl > 0:
        L.append(f"- ⚠ 现状违规 {n_bl} 条（底线违规清单见诊断明细；优化端硬约束已内置规避）")
    else:
        L.append("- 现状无底线违规记录（硬约束违规清单为空）")
    L += ["", "## ② 规模总量",
          f"- 千人设施密度 {float(d.get('facility_density_per_1k', 0)):.3f}/千人，"
          f"规模缺口指数 {float(d.get('scale_gap', 0)):.3f}"
          f"（严重度 {d.get('scale_severity','')}）",
          f"- 医疗规模锚点：单设施服务人口 ≤ 100 000 人（rules_constraints 硬约束"
          f"「服务人口>10万增设」口径）；教育为千人学位 [36/65/35/21]（幼/小/初/高）",
          "", "## ③ 支撑能力",
          f"- 覆盖率 {float(d.get('coverage_rate', 0)):.3f}，标准 {_std_line(std, 'coverage')}",
          f"- 平均出行 {float(d.get('avg_travel_time_min', 0)):.1f} min，标准 {_std_line(std, 'access_time')}",
          f"- 支撑缺口指数 {float(d.get('access_gap', 0)):.3f}（{d.get('access_severity','')}）",
          "", "## ④ 空间品质",
          f"- 可达基尼 {float(d.get('accessibility_gini', 0)):.3f}，标准 {_std_line(std, 'accessibility_gini')}",
          f"- {vul_zh} {float(d.get('vulnerable_coverage', 0)):.3f}，标准 {_std_line(std, d.get('vulnerable_field','elderly_coverage'))}",
          f"- 品质缺口指数 {float(d.get('quality_gap', 0)):.3f}（{d.get('quality_severity','')}）",
          "",
          "## 引用标准全表（strict 溯源）",
          "",
          "| 维度 | 指标 | 方向 | 标准值 | 来源 | 规则依据（条款级） |",
          "| --- | --- | --- | --- | --- | --- |",
    ]
    for _, r in std.iterrows():
        unit = r.get("unit") if isinstance(r.get("unit"), str) else ""
        prov = str(r.get("provenance", "")).replace("|", "/")[:160]
        L.append(f"| {r['dimension']} | {r['metric']} | {'≤' if r['direction']=='upper' else '≥'} "
                 f"{r['standard_value']}{unit} | {r['source']} | {prov} |")
    L += ["",
          "（methodology_default = 规则库无可用锚点时的显式方法学默认值，报告须标注；",
          "rule_binding/rule_norm_direct = 规则直读，含条款号。）", ""]
    return "\n".join(L)


def TYPE_LABEL(ftype: str) -> str:
    return _TYPE_ZH.get(ftype, ftype)
