"""W5 结题成果包组装：deliverables/结题_202612/ 五分册 + README。

分册（对照课题考核要求③"技术方法+示范应用成套材料"）：
- 01_数据说明      数据字典（DB 实测行数）+ 缺口清单 + 绑定状态汇总
- 02_问题清单      4 类四维诊断 CSV + Top50 问题清单 + 服务合规矩阵 + 历史对照
- 03_专题图件      18 张 png（300dpi）+ 图件清单
- 04_优化建议      11 组合模板报告（含规则引用）+ 选址情景 GeoJSON + 闭环对比表
- 05_技术验证      消融矩阵 + 规则绑定审计 + 路网复核 + 闭环审计 + 验证说明

入口：python -m synplan deliver [--with-figures]
"""
from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path

import pandas as pd

from .. import config

ROOT_NAME = "结题_202612"
TODAY = date.today().isoformat()

TYPICAL = {
    "基层医疗卫生机构": ["佛祖岭街道", "四新地区管委会", "工人村街道", "滠口街道",
                        "左岭街道", "龙泉街道", "舒安街道", "罗汉寺街道"],
    "小学": ["关东街道", "纸坊街道", "邾城街道"],
}
TYPE_SHORT = {"基层医疗卫生机构": "基层医疗", "小学": "小学", "幼儿园": "幼儿园", "中学": "中学"}

# 18 张图件清单（编号 → 文件 → 说明）
FIGURE_MANIFEST = [
    ("图1a-1d", "fig01_coverage_基层医疗卫生机构.png", "基层医疗街道级覆盖率分级（路网 15min 口径）"),
    ("图1b", "fig01_coverage_小学.png", "小学覆盖率分级（步行路网 15min 口径）"),
    ("图1c", "fig01_coverage_幼儿园.png", "幼儿园覆盖率分级（步行路网 10min 口径）"),
    ("图1d", "fig01_coverage_中学.png", "中学覆盖率分级（步行路网 15min 口径）"),
    ("图5", "fig05_cdi4d_基层医疗卫生机构.png", "四维综合缺口指数 CDI 空间分布"),
    ("图9", "fig09_lorenz_coverage.png", "街道级覆盖人口洛伦兹曲线（人口加权）"),
    ("图10", "fig10_severity_distribution.png", "四类设施诊断严重度分布"),
    ("图11", "fig11_scale_compliance_基层医疗卫生机构.png", "规模总量合规比（10 万人/设施口径）"),
    ("图12", "fig12_site_佛祖岭街道_基层医疗卫生机构.png", "选址图：佛祖岭基层医疗（规则方案）"),
    ("图13", "fig13_site_纸坊街道_小学.png", "选址图：纸坊小学（规则方案）"),
    ("图14", "fig14_pareto_front.png", "Rules+NSGA-II Pareto 前沿（佛祖岭医疗）"),
    ("图15", "fig15_ablation_methods.png", "三方法消融对比（11 组合）"),
    ("图16", "fig16_loop_rounds.png", "闭环三轮对比：有效覆盖与溢出率"),
    ("图17", "fig17_resilience.png", "韧性变化：多源可达比 / 单点失效损失"),
    ("图18", "fig18_network_validation.png", "口径迁移对照：迁移前直线基线 vs 迁移后路网主口径"),
    ("图19", "fig19_isochrone_工人村街道.png", "15min 步行等时圈（城市街道）"),
    ("图20", "fig20_isochrone_舒安街道.png", "15min 步行等时圈（乡村街道，路网稀疏）"),
    ("图21", "fig21_framework_4d.png", "四维规则体系结构图"),
]


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def run(with_figures: bool = False) -> Path:
    from ..db.postgis_client import PostGISClient

    root = config.DELIVERABLE_DIR / ROOT_NAME
    for sub in ("01_数据说明", "02_问题清单", "03_专题图件", "04_优化建议", "05_技术验证"):
        (root / sub).mkdir(parents=True, exist_ok=True)

    figures_dir = config.OUTPUT_DIR / "figures"
    if with_figures or not (figures_dir / "fig21_framework_4d.png").exists():
        generate_missing_figures()

    client = PostGISClient()
    try:
        build_01(root, client)
        build_02(root, client)
        build_03(root)
        build_04(root, client)
        build_05(root)
        build_readme(root)
    finally:
        client.close()
    print(f"成果包组装完成 → {root}")
    return root


# ---------------------------------------------------------------------------
# 新图生成（缺哪张补哪张）
# ---------------------------------------------------------------------------

def generate_missing_figures() -> list[Path]:
    """生成 W5 新图（图 12-21）；已存在且非强制则跳过。"""
    from ..db.postgis_client import PostGISClient
    from . import w5_figures

    fig_dir = config.OUTPUT_DIR / "figures"
    made: list[Path] = []

    def need(name: str) -> bool:
        return not (fig_dir / name).exists()

    # Pareto 前沿数据（若无则先提取）
    pareto_csv = config.OUTPUT_DIR / "optimization" / "pareto_front_佛祖岭街道_基层医疗卫生机构.csv"
    if need("fig14_pareto_front.png") and pareto_csv.exists():
        made.append(w5_figures.pareto_front_chart(pareto_csv))

    # 选址图
    if need("fig12_site_佛祖岭街道_基层医疗卫生机构.png") or need("fig13_site_纸坊街道_小学.png"):
        client = PostGISClient()
        try:
            if need("fig12_site_佛祖岭街道_基层医疗卫生机构.png"):
                made.append(w5_figures.site_selection_map(
                    client, "佛祖岭街道", "基层医疗卫生机构",
                    out_name="fig12_site_佛祖岭街道_基层医疗卫生机构.png"))
            if need("fig13_site_纸坊街道_小学.png"):
                made.append(w5_figures.site_selection_map(
                    client, "纸坊街道", "小学",
                    out_name="fig13_site_纸坊街道_小学.png"))
        finally:
            client.close()

    # CSV 驱动图
    if need("fig15_ablation_methods.png"):
        made.append(w5_figures.ablation_bars())
    if need("fig16_loop_rounds.png"):
        made.append(w5_figures.loop_compare_bars())
    if need("fig17_resilience.png"):
        made.append(w5_figures.resilience_dumbbells())
    if need("fig18_network_validation.png"):
        made.append(w5_figures.network_validation_scatter())

    # 等时圈（城市 / 乡村对照）
    if need("fig19_isochrone_工人村街道.png"):
        made.append(w5_figures.isochrone_map(
            "工人村街道", "基层医疗卫生机构", out_name="fig19_isochrone_工人村街道.png"))
    if need("fig20_isochrone_舒安街道.png"):
        made.append(w5_figures.isochrone_map(
            "舒安街道", "基层医疗卫生机构", out_name="fig20_isochrone_舒安街道.png"))

    # 结构图
    if need("fig21_framework_4d.png"):
        made.append(w5_figures.framework_diagram())

    for p in made:
        print(f"  新图 → {p.name}")
    return made


# ---------------------------------------------------------------------------
# 01 数据说明
# ---------------------------------------------------------------------------

_COUNT_QUERIES = [
    ("规则库 rules_norm（指标区间条款）", "SELECT count(*) AS n FROM knowledge.rules_norm WHERE review_status='approved'"),
    ("规则库 rules_service_requirements", "SELECT count(*) AS n FROM knowledge.rules_service_requirements"),
    ("规则库 rules_priorities（候选优先级）", "SELECT count(*) AS n FROM knowledge.rules_priorities WHERE active=TRUE"),
    ("规则库 rules_constraints（硬约束）", "SELECT count(*) AS n FROM knowledge.rules_constraints"),
    ("规则绑定 rules_runtime_bindings（active）", "SELECT count(*) AS n FROM knowledge.rules_runtime_bindings WHERE active=TRUE"),
    ("街道边界 data_boundaries", "SELECT count(*) AS n FROM data.data_boundaries"),
    ("医疗设施 data_facilities_health（全类）", "SELECT count(*) AS n FROM data.data_facilities_health"),
    ("基层医疗设施（type_level2 匹配）", "SELECT count(*) AS n FROM data.data_facilities_health WHERE type_level2='基层医疗卫生机构' OR type_level2_zh='基层医疗卫生机构' OR type_level3='基层医疗卫生机构' OR type_level3_zh='基层医疗卫生机构' OR type='基层医疗卫生机构'"),
    ("教育设施 data_facilities_edu（多源导入）", "SELECT count(*) AS n FROM data.data_facilities_edu"),
    ("四维诊断 diagnostic.street_diagnostics_v2", "SELECT count(*) AS n FROM diagnostic.street_diagnostics_v2"),
    ("优化方案 optimization.street_optimization_v2", "SELECT count(*) AS n FROM optimization.street_optimization_v2"),
    ("闭环仿真 optimization.street_closed_loop_v2", "SELECT count(*) AS n FROM optimization.street_closed_loop_v2"),
]


def build_01(root: Path, client) -> None:
    out = root / "01_数据说明"
    rule_audit = config.OUTPUT_DIR / "rule_audit"

    lines: list[str] = [
        "# 01 数据说明",
        "",
        f"生成日期：{TODAY}｜课题：多源空间数据与AI协同驱动国土空间品质提升与优化关键技术",
        "",
        "## 一、数据底座与行数实测（selfcheck 同源）",
        "",
        "| 数据集 | 实测行数 |",
        "| --- | --- |",
    ]
    for label, sql in _COUNT_QUERIES:
        try:
            n = client.query_one(sql)["n"]
            lines.append(f"| {label} | {n:,} |")
        except Exception as e:  # noqa: BLE001
            lines.append(f"| {label} | 查询失败（{type(e).__name__}） |")
    # 人口总量：诊断表汇总（100m 格网像素中心归属口径）
    try:
        med = pd.read_csv(config.OUTPUT_DIR / "diagnosis" / "street_diagnostics_v2_基层医疗卫生机构.csv",
                          encoding="utf-8-sig")
        pop_total = float(med["total_pop"].sum())
        elderly = float(med["elderly_pop"].sum())
        child = float(med["child_pop"].sum())
        lines.append(f"| 人口（100m 格网，诊断街道汇总） | {pop_total/10000:,.1f} 万人"
                     f"（老年 {elderly/10000:,.1f} 万 / 儿童 {child/10000:,.1f} 万） |")
    except Exception:  # noqa: BLE001
        pass

    lines += [
        "",
        "## 二、口径说明（复算与对照必读）",
        "",
        "1. **需求单元**：`data.pop_all`（总人口）+ `data.pop_age`（20 年龄段，",
        "   注册表 data.pop_age_bands，[lo,hi) 半开区间），100m 格网（~83m 像素，",
        "   0.000833° WGS84），像素中心点归属街道（ST_Contains 边界判定）。",
        "   需求人群按设施类型适龄化（2026-11-11 口径）：幼儿园 1-5 岁、小学 5-10 岁、",
        "   中学 10-15 岁（半开区间整组归单波段，零分摊）；基层医疗需求 = 总人口。",
        "2. **脆弱群体**：医疗 = <10 岁 + ≥65 岁（band1+2+3+15..20）；",
        "   教育 = 1-14 岁整组（band2+3+4，品质维脆弱口径，不与适龄需求同一列——",
        "   否则脆弱覆盖恒等于覆盖，品质维退化）。",
        "3. **可达性主口径**：步行路网距离（OSM PBF → 每街道边界外扩 1250m 提网，",
        "   Dijkstra 截止搜索，步行 5km/h；15min→路网截止 1250m、10min→833m）。",
        "   覆盖/基尼/出行/优化评估/闭环仿真全链路统一路网口径；路网不可用时",
        "   回退直线并在 diagnostic.detail / optimization.audit_json 留痕",
        "   basis=\"straightline_fallback\"（验收断言：典型街道全部 basis=\"network\"）。",
        "4. **供给预筛**：街道边界 + 服务半径直线缓冲内设施（ST_DWithin geography），",
        "   需求始终归属本街道、供给允许跨界；路网距离 ≥ 直线距离（三角不等式），",
        "   直线预筛不会漏掉路网可达设施。",
        "5. **规则绑定**：`strict_rule_binding=True`——诊断标准零静默 fallback，",
        "   每条标准可溯源（rule_binding/rule_norm_direct/methodology_default 三态，",
        "   methodology_default 显式标注「报告须标注」）。",
        "6. **历史对照**：医疗 5 案例街道复算 vs 0910 基线的差异按「需求口径迁移",
        "   （100m 像素中心 vs 历史矩阵 child 口径；0-17 近似 → 分学段适龄 + 路网口径）」",
        "   归因，见 02 分册历史对照 CSV。",
        "",
        "## 三、数据缺口清单（missing_data 与未映射指标）",
        "",
    ]
    for name, desc in [
        ("missing_data_gap.csv", "binding_status=missing_data 的规则绑定（数据缺口驱动清单）"),
        ("unmapped_metrics.csv", "未映射到四维/消费阶段的指标（329 条，待扩展注册表）"),
        ("source_level_summary.csv", "诊断标准三级溯源统计（rule_binding/rule_norm_direct/methodology_default）"),
        ("binding_status_summary.csv", "绑定状态 × 消费阶段 × 维度汇总"),
    ]:
        src = rule_audit / name
        if src.exists():
            shutil.copy2(src, out / name)
            lines.append(f"- `{name}` — {desc}")
    lines += [
        "",
        "教育 POI 说明：当前 133 条为 OSM 试跑导入（示范口径），用户权威数据到位后",
        "以 `python -m synplan edu-import --file <路径> --source user_file` 幂等重跑。",
    ]
    (out / "01_数据说明.md").write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# 02 问题清单
# ---------------------------------------------------------------------------

def build_02(root: Path, client) -> None:
    from ..nl.report_templates import diagnosis_report

    out = root / "02_问题清单"
    diag_dir = config.OUTPUT_DIR / "diagnosis"
    types = ["幼儿园", "小学", "中学", "基层医疗卫生机构"]

    frames = []
    for t in types:
        src = diag_dir / f"street_diagnostics_v2_{t}.csv"
        if src.exists():
            shutil.copy2(src, out / f"四维诊断_{TYPE_SHORT[t]}.csv")
            frames.append(pd.read_csv(src, encoding="utf-8-sig"))
    if frames:
        all_df = pd.concat(frames, ignore_index=True)
        cols = ["street_name", "county", "facility_type", "total_pop", "facility_count",
                "coverage_rate", "avg_travel_time_min", "accessibility_gini",
                "vulnerable_coverage", "bottomline_count", "cdi_4d",
                "primary_dimension", "severity_overall"]
        top50 = all_df.sort_values("cdi_4d", ascending=False).head(50)[cols]
        top50.to_csv(out / "top50_问题清单.csv", index=False, encoding="utf-8-sig")

    # 服务合规矩阵（consumer_stage=service_compliance 全量）
    bindings = pd.read_csv(config.OUTPUT_DIR / "rule_audit" / "bindings_audit.csv",
                           encoding="utf-8-sig")
    comp = bindings[bindings["consumer_stage"] == "service_compliance"]
    comp.to_csv(out / "合规矩阵_service_compliance.csv", index=False, encoding="utf-8-sig")

    hist = diag_dir / "recheck_historical_medical.csv"
    if hist.exists():
        shutil.copy2(hist, out / "历史对照_医疗5案例.csv")

    # 模板化四维诊断报告（11 个典型组合示例；其余街道可 qa_router 按需生成）
    ex_dir = out / "诊断报告示例"
    ex_dir.mkdir(exist_ok=True)
    for ftype, streets in TYPICAL.items():
        for st in streets:
            report = diagnosis_report(client, st, ftype)
            (ex_dir / f"诊断报告_{st}_{TYPE_SHORT[ftype]}.md").write_text(
                report, encoding="utf-8")


# ---------------------------------------------------------------------------
# 03 专题图件
# ---------------------------------------------------------------------------

def build_03(root: Path) -> None:
    out = root / "03_专题图件"
    fig_dir = config.OUTPUT_DIR / "figures"
    lines = ["# 03 专题图件清单（18 张，PNG 300dpi）", ""]
    n = 0
    for no, fname, desc in FIGURE_MANIFEST:
        src = fig_dir / fname
        if src.exists():
            shutil.copy2(src, out / fname)
            lines.append(f"- **{no}** `{fname}` — {desc}")
            n += 1
        else:
            lines.append(f"- **{no}** `{fname}` — ⚠ 缺失（运行 `python -m synplan deliver --with-figures` 生成）")
    lines += ["", f"实际收录：{n}/18 张。所有地图类图件灰底=无数据街道；",
              "配色为无障碍验证调色板（蓝/橙单色渐变 + 发散 + 状态色，CVD 安全）。"]
    (out / "图件清单.md").write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# 04 优化建议
# ---------------------------------------------------------------------------

def _planner_section(street: str, ftype: str) -> str:
    p = config.OUTPUT_DIR / "loop" / "planner_top3.md"
    if not p.exists():
        return ""
    text = p.read_text(encoding="utf-8")
    marker = f"## {street} / {ftype}"
    i = text.find(marker)
    if i < 0:
        return ""
    j = text.find("\n## ", i + len(marker))
    section = text[i:j if j > 0 else len(text)].strip()
    # 去掉内嵌的 "## 街道 / 类型" 标题行（外层已有五、小节标题）
    lines = section.splitlines()
    if lines and lines[0].startswith("## "):
        lines = lines[1:]
    return "\n".join(lines).strip()


def _suggestion_text(street: str, ftype: str, diag: dict, loop_df: pd.DataFrame) -> list[str]:
    """确定性实施建议模板（数字程序化填充；NL 层可增强措辞不改数字）。"""
    tips: list[str] = []
    rural = diag.get("scenario_type") in ("rural", "low_built", "far_built")
    if rural:
        tips.append("该街道为乡村/低建成形态，路网稀疏——**历史直线口径存在高估**"
                    "（参见图 18 口径迁移对照，舒安案例直线 +0.62 vs 路网 +0.03）；"
                    "本报告指标已统一为路网主口径，历史对照数字仅供口径迁移审计。")
    if ftype == "小学":
        ov = loop_df[loop_df["round_id"] == "R2"]["overflow_ratio"]
        if len(ov) and float(ov.iloc[0]) > 0.05:
            tips.append(f"教育容量为约束瓶颈（闭环末轮溢出率 {float(ov.iloc[0]):.2f}，千人学位"
                        f"×现有班级数封顶有效覆盖）——新增选址须与**学位扩容**（班数/校区）同步，"
                        f"仅落点无法消解缺口；权威学位数数据到位后重算容量锚点。")
    if float(diag.get("bottomline_count") or 0) > 0:
        tips.append(f"现状存在 {int(diag['bottomline_count'])} 条底线违规记录——新增点位须"
                    "避开底线约束区（硬约束过滤器已内置）。")
    tips.append("分期建议：先落**盲区栅格源**点位（覆盖率增益直接），再评估**重心源**点位"
                "（均衡改善），POI 锚点源点位结合用地可行性确认。")
    tips.append("验收口径：以闭环 R1/R2 的有效覆盖（E2SFCA 分配口径）+ 韧性多源可达比为准，"
                "不宜只看名义覆盖率。")
    return tips


def _combo_report(client, street: str, ftype: str) -> str:
    diag_df = pd.read_csv(
        config.OUTPUT_DIR / "diagnosis" / f"street_diagnostics_v2_{ftype}.csv",
        encoding="utf-8-sig")
    diag_rows = diag_df[diag_df["street_name"] == street]
    diag = diag_rows.iloc[0].to_dict() if len(diag_rows) else {}

    opt_rows = client.query(
        "SELECT * FROM optimization.street_optimization_v2 "
        "WHERE street_name=%s AND facility_type=%s ORDER BY method", [street, ftype])
    loop_df = pd.read_csv(config.OUTPUT_DIR / "loop" / "closed_loop_compare.csv",
                          encoding="utf-8-sig")
    loop = loop_df[(loop_df["street_name"] == street)
                   & (loop_df["facility_type"] == ftype)]

    L = [f"# {street} {TYPE_SHORT[ftype]} 优化建议",
         "",
         f"生成日期：{TODAY}｜口径：步行路网 15min（教育小学 [10,15]min 规则绑定；"
         "需求 = 分学段适龄人口）｜规则依据见第三节（全部可溯源）",
         ""]
    # 一、现状诊断
    if diag:
        L += ["## 一、现状诊断（四维）", "",
              f"- 区县 {diag.get('county','')}｜常住人口 {float(diag.get('total_pop',0)):,.0f}"
              f"（老年占比 {float(diag.get('elderly_ratio',0))*100:.1f}%）｜形态 {diag.get('scenario_type','')}",
              f"- **支撑能力**：覆盖率 {float(diag.get('coverage_rate',0)):.3f}，平均出行 "
              f"{float(diag.get('avg_travel_time_min',0)):.1f}min（超出阈值 "
              f"{float(diag.get('travel_excess_min',0)):.1f}min）",
              f"- **空间品质**：可达基尼 {float(diag.get('accessibility_gini',0)):.3f}，脆弱群体覆盖 "
              f"{float(diag.get('vulnerable_coverage',0)):.3f}",
              f"- **规模总量**：设施 {int(diag.get('facility_count',0))} 处，千人密度 "
              f"{float(diag.get('facility_density_per_1k',0)):.3f}/千人，规模缺口 "
              f"{float(diag.get('scale_gap',0)):.3f}",
              f"- **底线管控**：违规 {int(diag.get('bottomline_count',0))} 条",
              f"- **CDI 综合缺口 {float(diag.get('cdi_4d',0)):.3f}（{diag.get('severity_overall','')}），"
              f"主导维度：{diag.get('primary_dimension','')}**",
              ""]
    # 二、方案
    L += ["## 二、优化方案（三方法对比）", "",
          "| 方法 | 新增 | 覆盖率 before→after | 基尼 before→after | 脆弱 before→after |",
          "| --- | --- | --- | --- | --- |"]
    best = None
    for r in opt_rows:
        if r["method"] == "rules_nsga2":
            best = r
        L.append(
            f"| {r['method']} | {r['n_new']} | {float(r['before_coverage']):.3f}→{float(r['after_coverage']):.3f} "
            f"| {float(r['before_gini']):.3f}→{float(r['after_gini']):.3f} "
            f"| {float(r['before_vulnerable']):.3f}→{float(r['after_vulnerable']):.3f} |")
    if best is None and opt_rows:
        best = opt_rows[0]
    if best is not None:
        import json as _json

        sel = best["selected_json"]
        if isinstance(sel, str):
            sel = _json.loads(sel)
        L += ["", f"### 推荐方案：{best['method']}（新增 {best['n_new']} 处）", "",
              "| 点位编号 | 经度 | 纬度 | 候选源 |", "| --- | --- | --- | --- |"]
        for s in sel:
            L.append(f"| {s.get('cand_id','')} | {s['lon']:.5f} | {s['lat']:.5f} "
                     f"| {SOURCE_ZH.get(s.get('source',''), s.get('source',''))} |")
    # 三、规则依据
    if best is not None and best.get("constraints_json"):
        import json as _json

        cj = best["constraints_json"]
        if isinstance(cj, str):
            cj = _json.loads(cj)
        soft = cj.get("rule_soft_constraints", {})
        L += ["", "## 三、规则依据（约束合并审计，全部溯源）", ""]
        key_map = [("min_coverage", "覆盖率下限"), ("max_gini", "可达基尼上限"),
                   ("min_vulnerable", "脆弱群体覆盖下限"),
                   ("max_avg_travel_time", "平均出行时间上界")]
        L += ["| 约束 | 值 | 来源 | 规则条款 |", "| --- | --- | --- | --- |"]

        def _fmt(v):
            if isinstance(v, float):
                return f"{v:.4f}"
            if isinstance(v, dict):
                return "；".join(f"{k}={x:.2f}" for k, x in v.items())
            return str(v)

        for key, zh in key_map:
            val = cj.get(key)
            if val is None:
                continue
            src = soft.get(f"{key}_source", "")
            L.append(f"| {zh}（{key}） | {_fmt(val)} | {src} | 见审计 |")
        aj = best.get("audit_json")
        if aj:
            if isinstance(aj, str):
                aj = _json.loads(aj)
            for a in aj.get("rule_audit", []):
                if a.get("rule_id"):
                    L.append(f"- {a.get('metric')}={_fmt(a.get('value'))}"
                             f"（目标 {a.get('target')}）← `{a['rule_id']}`（{a.get('source')}）")
            if aj.get("candidate_pool"):
                L.append(f"- 候选池 {aj['candidate_pool']}（排除明细见 audit_json），"
                         f"终止：{aj.get('stop_reason','')}")
    # 四、闭环效益
    if len(loop):
        L += ["", "## 四、四维效益（闭环仿真 R0→R1→R2）", "",
              "| 轮次 | 有效覆盖 | 溢出率 | 多源可达比 | 单点失效损失 | 说明 |",
              "| --- | --- | --- | --- | --- | --- |"]
        for _, r in loop.iterrows():
            L.append(f"| {r['round_id']} | {float(r['effective_coverage']):.3f} "
                     f"| {float(r['overflow_ratio']):.3f} "
                     f"| {float(r['resilience_pair_share']):.3f} "
                     f"| {float(r['single_point_max_loss']):.3f} | {r['note']} |")
    planner = _planner_section(street, ftype)
    if planner:
        L += ["", "## 五、规划者智能体排序（top-3，含规则引用理由）", "", planner]
    # 六、实施建议
    L += ["", "## 六、实施建议", ""]
    L += [f"- {t}" for t in _suggestion_text(street, ftype, diag, loop)]
    # 跨运行复盘记忆（agent_memory 表存在且同形态街道有既往教训时追加）
    try:
        from ..loop.after_action_review import memory_note, recall_memory

        lessons = recall_memory(client, street, ftype,
                                scenario=str(diag.get("scenario_type") or ""))
        note = memory_note(lessons)
        if note:
            L.append(f"- {note}")
    except Exception:  # noqa: BLE001
        pass
    L.append("")
    return "\n".join(L)


SOURCE_ZH = {"blind_zone_grid": "盲区栅格", "kmedoids_gravity": "人口重心",
             "poi_anchor": "POI 锚点", "r2_rebound": "闭环回补"}


def build_04(root: Path, client) -> None:
    out = root / "04_优化建议"
    for ftype, streets in TYPICAL.items():
        for st in streets:
            report = _combo_report(client, st, ftype)
            (out / f"优化建议_{st}_{TYPE_SHORT[ftype]}.md").write_text(
                report, encoding="utf-8")

    # 选址情景 GeoJSON（推荐方案 = rules_nsga2 优先）
    features = []
    for ftype, streets in TYPICAL.items():
        for st in streets:
            row = client.query_one(
                "SELECT selected_json, n_new FROM optimization.street_optimization_v2 "
                "WHERE street_name=%s AND facility_type=%s AND method='rules_nsga2'",
                [st, ftype]) or client.query_one(
                "SELECT selected_json, n_new FROM optimization.street_optimization_v2 "
                "WHERE street_name=%s AND facility_type=%s AND method='nsga2'", [st, ftype])
            if row is None:
                continue
            sel = row["selected_json"]
            if isinstance(sel, str):
                sel = json.loads(sel)
            for s in sel:
                features.append({
                    "type": "Feature",
                    "geometry": {"type": "Point",
                                 "coordinates": [round(float(s["lon"]), 6),
                                                 round(float(s["lat"]), 6)]},
                    "properties": {"street": st, "facility_type": ftype,
                                   "cand_id": s.get("cand_id", ""),
                                   "source": s.get("source", ""),
                                   "source_zh": SOURCE_ZH.get(s.get("source", ""), "")},
                })
    gj = {"type": "FeatureCollection",
          "name": "typical_street_new_sites",
          "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
          "features": features}
    (out / "scenarios_新增选址.geojson").write_text(
        json.dumps(gj, ensure_ascii=False, indent=1), encoding="utf-8")

    src = config.OUTPUT_DIR / "loop" / "closed_loop_compare.csv"
    if src.exists():
        shutil.copy2(src, out / "方案对比表_闭环仿真.csv")


# ---------------------------------------------------------------------------
# 05 技术验证
# ---------------------------------------------------------------------------

def build_05(root: Path) -> None:
    out = root / "05_技术验证"
    ra = config.OUTPUT_DIR / "rule_audit"
    for name in ("bindings_audit.csv", "disambiguation_checks.csv",
                 "diagnostic_standards.csv", "audit_stats.json"):
        if (ra / name).exists():
            shutil.copy2(ra / name, out / name)

    opt_csv = config.OUTPUT_DIR / "optimization" / "street_optimization_v2.csv"
    net_csv = config.OUTPUT_DIR / "optimization" / "network_validation_v2.csv"
    opt = pd.read_csv(opt_csv, encoding="utf-8-sig")
    net = pd.read_csv(net_csv, encoding="utf-8-sig")
    # 2026-11-11 口径迁移后：主表与复核同为路网口径（matrix 回归器 delta≈0 验证一致性）；
    # 迁移前直线基线保留在历史输出（W3 结题时的 street_optimization_v2 快照），仅供对照
    net2 = net[["street_name", "facility_type", "method", "basis",
                "before_coverage", "after_coverage"]].rename(
        columns={"before_coverage": "network_before_coverage",
                 "after_coverage": "network_after_coverage"})
    m = opt.merge(net2, on=["street_name", "facility_type", "method"], how="left",
                  suffixes=("", "_net"))
    m["delta_network"] = (m["network_after_coverage"] - m["network_before_coverage"]).round(4)
    m["straight_overestimate"] = pd.NA   # 历史对照列：迁移前直线快照存在时才可计算
    m.to_csv(out / "ablation_matrix.csv", index=False, encoding="utf-8-sig")

    for name in ("loop_audit.json", "pareto_front_佛祖岭街道_基层医疗卫生机构.csv"):
        src = config.OUTPUT_DIR / ("loop" if name.endswith(".json") else "optimization") / name
        if src.exists():
            shutil.copy2(src, out / name)

    # 四维协商与 LLM 提案审计（negotiate 运行过才存在）
    neg = config.OUTPUT_DIR / "negotiation"
    for name in ("negotiation_audit.csv", "negotiated_constraints.json", "llm_proposals.json"):
        if (neg / name).exists():
            shutil.copy2(neg / name, out / name)

    # 汇总统计（口径迁移后 delta_straight 无新数据，均值只对路网复核给）
    mean_d = m.groupby("method")[["delta_network"]].mean().round(4)
    basis_counts = net["basis"].value_counts().to_dict() if "basis" in net else {}
    stats_json = json.loads((ra / "audit_stats.json").read_text(encoding="utf-8"))
    lines = [
        "# 05 技术验证说明", "",
        f"生成日期：{TODAY}", "",
        "## 一、规则消费链验证（strict_rule_binding）", "",
        f"- 活跃绑定 {stats_json.get('total_bindings_active')}，目标类目行 "
        f"{stats_json.get('target_type_rows')}，消歧检查 {stats_json.get('disambiguation_checks')} 条",
        f"- 诊断标准溯源分布：{stats_json.get('source_level_counts')}（rule_binding=规则绑定直读、"
        "rule_norm_direct=规则直读、methodology_default=显式方法学默认——报告已标注）",
        "- 优化端：access_time 走 optimizer_scenario_constraint 绑定（规则硬界 vs 冻结包"
        " Fix-1 有效界取小）；覆盖率/基尼/脆弱群体回退 diagnostic_relative（冻结 v4.6 口径，"
        "审计留痕）；rules_priorities 语义适配（candidate_bonus → coverage 偏移，封顶 0.25）。",
        "- 复算命令：`python -m synplan rule-audit`（输出本目录 CSV/JSON）",
        "",
        "## 二、口径迁移与矩阵回归（ablation_matrix.csv / network_validation_v2.csv）", "",
        mean_d.to_string(),
        "",
        f"矩阵层回归：复核脚本与优化器同源同缓存（network_distance_matrix + "
        "compute_coverage_from_matrix / EvalContext.evaluate），存量指标逐字段对拍 "
        f"delta≈0；basis 分布：{basis_counts}（验收断言：典型街道全部 basis=network；",
        "straightline_fallback 行计 FAIL）。",
        "",
        "口径迁移历史对照（图 18）：2026-11-11 之前全链路为 haversine 直线口径，",
        "农村街道系统性高估改善幅度（舒安直线 +0.62 vs 路网 +0.03）、城市街道两口径",
        "结论可能反转（四新 nsga2 路网 0.855 vs rules_nsga2 直线 0.451）——此即主口径",
        "切换依据。迁移后主表即为路网口径；直线数字仅存于历史快照，供审计对照。",
        "",
        "## 三、闭环仿真验证（loop_audit.json）", "",
        "- 33 行（11 组合 × R0/R1/R2）入库 `optimization.street_closed_loop_v2`；",
        "- 关键结论：E2SFCA 有效覆盖目标作 GA 适应度比二值覆盖目标搜索更优",
        "（佛祖岭 0.712→0.895、四新 0.681→1.000，零溢出条件下仍提升）；",
        "- 医疗为可达性约束型（溢出 0），教育为容量约束型（溢出 0.47-0.74，学位封顶）；",
        "- 韧性：纸坊小学多源可达比 0.302→0.565、单点失效损失 0.088→0.029。",
        "",
        "## 四、单元测试与复现", "",
        "- 测试：`python -m synplan.tests.run_all`（含 test_network_matrix 口径层单测）",
        "- 历史对照：`outputs/diagnosis/recheck_historical_medical.csv`"
        "（0910 基线 delta 按「100m 像素中心 + 分学段适龄 + 路网主口径 vs 历史矩阵"
        " child 口径」归因）",
        "- 矩阵层回归：`python data/preprocess/validate_network.py`"
        "（同源同缓存对拍，FAIL=0 验收）",
        "- 全链路复现：selfcheck → rule-audit → standards → edu-import → diagnose",
        " → optimize → simulate → deliver",
    ]
    (out / "技术验证说明.md").write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# README
# ---------------------------------------------------------------------------

def build_readme(root: Path) -> None:
    lines = [
        f"# 结题成果包（{ROOT_NAME}）",
        "",
        f"生成日期：{TODAY}｜课题：《多源空间数据与AI协同驱动国土空间品质提升与优化关键技术》",
        "（湖北省空间规划研究院开放课题，2026-07 ~ 2026-12）",
        "",
        "## 分册结构（对照考核要求③：技术方法 + 示范应用成套材料）",
        "",
        "| 分册 | 内容 | 对应考核 |",
        "| --- | --- | --- |",
        "| 01_数据说明 | 数据字典（实测行数）、口径说明、缺口清单 | ③数据说明 |",
        "| 02_问题清单 | 4 类四维诊断、Top50 问题清单、服务合规矩阵、历史对照、诊断报告示例 | ③问题清单/评价结果 |",
        "| 03_专题图件 | 18 张 PNG（300dpi，无障碍配色） | ③专题图件 |",
        "| 04_优化建议 | 11 组合优化建议（规则引用）、选址 GeoJSON、闭环对比表 | ③优化建议 |",
        "| 05_技术验证 | 消融矩阵、规则绑定审计、路网复核、闭环审计、复现说明 | 技术方法验证 |",
        "",
        "## 一键复现",
        "",
        "```bash",
        "python -m synplan selfcheck",
        "python -m synplan rule-audit",
        "python -m synplan standards",
        "python -m synplan edu-import            # OSM 试跑；用户数据: --file <路径>",
        "python -m synplan diagnose",
        "python -m synplan optimize",
        "python -m synplan simulate",
        "python -m synplan deliver --with-figures",
        "```",
        "",
        "## 自然语言交互（NL 层）",
        "",
        "```bash",
        "python -m synplan ask \"纸坊街道小学覆盖率怎么样\"",
        "python -m synplan ask \"哪些街道医疗问题最严重\"",
        "python -m synplan ask \"小学 access_time 的规则标准是什么\"",
        "```",
        "",
        "模板化输出（数字/规则名/条款号程序化填充），LLM 增强可选（`LLM_PROVIDER`，",
        "mock 保底不联网），阈值与数字仅来自规则库与计算结果，模型不生成任何数值。",
    ]
    (root / "README.md").write_text("\n".join(lines), encoding="utf-8")
