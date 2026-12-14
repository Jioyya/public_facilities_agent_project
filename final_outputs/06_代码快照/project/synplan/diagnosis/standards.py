"""诊断标准装配：规则解析结果 → 四维诊断标准（W2 诊断引擎的唯一标准入口）。

设计要点：
- 每个字段一条 FieldStandard，携带完整溯源（来源层级/规则号/条款/权威级/法律效力/消歧策略），
  报告与 CSV 逐行可引用，杜绝"阈值凭空出现"；
- 三级解析链见 knowledge.runtime_provider（rule_binding → rule_norm_direct → methodology_default），
  方法学默认值显式标注、绝不静默；
- access_time(分钟) → 距离(米) 按 WALK_SPEED_KMH 换算（幼 10min→833m、15min→1250m）。
  2026-11-11 口径重构后，可达性主口径 = 步行路网距离（config.ACCESSIBILITY_MODE="network"），
  该换算值不再直接作覆盖判定半径，而是同值复用为两个用途：
  ① 路网矩阵截止距离（access_time × 步速 = Dijkstra cutoff，语义即"步行 t 分钟"）；
  ② 供给预筛直线缓冲（loaders.load_supply 的 ST_DWithin 半径；路网距 ≥ 直线距，
  预筛不漏设施）。对拍口径（ACCESSIBILITY_MODE="straightline"）下才直接作覆盖半径。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .. import config
from ..db.postgis_client import PostGISClient
from ..knowledge.runtime_provider import ResolvedMetric, RuleBindingError, RuntimeRuleProvider

DIAGNOSTIC_STAGE = "diagnostic_threshold"


@dataclass
class FieldStandard:
    """单字段标准值 + 溯源。"""

    name: str                    # 运行时指标名
    dimension: str               # 四维：底线管控/规模总量/支撑能力/空间品质
    direction: str               # upper=实际值应≤标准；lower=实际值应≥标准
    value: float | None
    unit: str = ""
    source: str = ""             # rule_binding / rule_norm_direct / methodology_default
    rule_id: str = ""
    rule_title: str = ""
    clause_id: str = ""
    requirement_expr: str = ""
    authority_level: str = ""
    legal_effect: str = ""
    severity: str = ""
    strategy: str = ""           # 消歧策略
    conflict: bool = False
    note: str = ""

    @property
    def is_default(self) -> bool:
        return self.source == "methodology_default"

    def provenance(self) -> str:
        """一行溯源串（报告/CSV 引用格式）。"""
        if self.source == "methodology_default":
            return f"方法学默认({self.value})：{self.note}"
        if self.source == "none" or self.value is None:
            return "无可用规则锚点"
        src = {"rule_binding": "规则绑定", "rule_norm_direct": "规则直读"}.get(self.source, self.source)
        clause = f"/条款{self.clause_id}" if self.clause_id else ""
        return f"{src} {self.rule_id}《{self.rule_title}》{clause} {self.requirement_expr}"


@dataclass
class DiagnosticStandards:
    """单设施类型的四维诊断标准集。"""

    facility_type: str
    domain: str                  # edu / medical
    access_time: FieldStandard | None = None          # 支撑能力：出行时间上界
    access_distance_m: float | None = None            # access_time×步速（米）=路网截止/预筛缓冲
    coverage: FieldStandard | None = None             # 支撑能力：空间覆盖率下界
    capacity_per_1000: FieldStandard | None = None    # 规模总量：千人学位/人员
    service_population_max: FieldStandard | None = None  # 规模总量：单设施服务人口上界（医疗）
    gini_max: FieldStandard | None = None             # 空间品质：可达基尼上界
    vulnerable_coverage: FieldStandard | None = None  # 空间品质：脆弱群体覆盖下界（老/儿）
    extra: dict[str, ResolvedMetric] = field(default_factory=dict)
    missing_critical: list[str] = field(default_factory=list)

    def to_rows(self) -> list[dict]:
        rows = []
        for f in (self.access_time, self.coverage, self.capacity_per_1000,
                  self.service_population_max, self.gini_max, self.vulnerable_coverage):
            if f is None:
                continue
            rows.append({
                "facility_type": self.facility_type,
                "dimension": f.dimension,
                "metric": f.name,
                "direction": f.direction,
                "standard_value": f.value,
                "unit": f.unit,
                "source": f.source,
                "provenance": f.provenance(),
                "strategy": f.strategy,
                "conflict": f.conflict,
                "severity": f.severity,
                "authority_level": f.authority_level,
                "legal_effect": f.legal_effect,
            })
        return rows


def _to_field(r: ResolvedMetric) -> FieldStandard:
    return FieldStandard(
        name=r.metric,
        dimension=r.dimension,
        direction=r.direction,
        value=r.standard_value,
        unit=r.unit,
        source=r.source,
        rule_id=r.source_rule_id,
        rule_title=r.source_title,
        clause_id=r.source_clause_id,
        requirement_expr=r.requirement_expr,
        authority_level=r.authority_level,
        legal_effect=r.legal_effect,
        severity=r.severity,
        strategy=r.disambiguation,
        conflict=r.conflict,
        note=r.note,
    )


def minutes_to_meters(minutes: float, speed_kmh: float = config.WALK_SPEED_KMH) -> float:
    """步行时间 → 距离（米）。15min × 5km/h = 1250m。

    主口径下该值 = 路网矩阵截止距离（步速×时间），并同值复用为供给预筛
    直线缓冲；仅对拍口径（straightline）直接作覆盖判定半径。
    """
    return minutes / 60.0 * speed_kmh * 1000.0


def load_standards(client: PostGISClient, facility_type: str, strict: bool | None = None) -> DiagnosticStandards:
    """装配单设施类型诊断标准。strict=True 时关键维度字段缺失即抛 RuleBindingError。"""
    strict = config.STRICT_RULE_BINDING if strict is None else strict
    meta = config.FACILITY_TYPES[facility_type]
    domain = meta["domain"]
    provider = RuntimeRuleProvider(client, strict=strict, method_defaults=config.method_defaults_for(facility_type))

    def resolve(metric: str) -> FieldStandard | None:
        r = provider.resolve_metric(facility_type, metric, DIAGNOSTIC_STAGE)
        return _to_field(r) if r.standard_value is not None else None

    s = DiagnosticStandards(facility_type=facility_type, domain=domain)

    # -- 支撑能力 ------------------------------------------------------------
    s.access_time = resolve("access_time")
    if s.access_time and s.access_time.value:
        s.access_distance_m = minutes_to_meters(s.access_time.value)
    s.coverage = resolve("coverage")

    # -- 规模总量 ------------------------------------------------------------
    # 教育规模锚点 = 千人学位（幼36/小65/中35 座·名/千人，规则直读）；
    # 医疗规模锚点 = 单设施服务人口上界（≤10万人/中心，规则直读）——
    # 库中医疗 capacity_population_ratio 仅有"村卫生室人员配备比例"（人员比≠设施容量，
    # 语义闸滤除），故医疗不以千人容量为关键字段。
    s.capacity_per_1000 = resolve("capacity_population_ratio")
    if domain == "medical":
        s.service_population_max = resolve("service_population")

    # -- 空间品质 ------------------------------------------------------------
    gini_metric = "accessibility_gini"
    s.gini_max = resolve(gini_metric)
    if domain == "medical":
        s.vulnerable_coverage = resolve("elderly_coverage")
    else:
        s.vulnerable_coverage = resolve("child_coverage")

    # -- 关键字段校验（按域分派规模锚点）----------------------------------------
    critical = {
        "access_time": s.access_time,
        "coverage": s.coverage,
        "accessibility_gini": s.gini_max,
        ("service_population" if domain == "medical" else "capacity_population_ratio"): (
            s.service_population_max if domain == "medical" else s.capacity_per_1000
        ),
        ("elderly_coverage" if domain == "medical" else "child_coverage"): s.vulnerable_coverage,
    }
    s.missing_critical = [k for k, v in critical.items() if v is None or v.value is None]
    if strict and s.missing_critical:
        raise RuleBindingError(
            f"{facility_type} 诊断关键标准缺失：{s.missing_critical}（strict 模式拒绝继续；"
            f"可通过 SYNPLAN_STRICT_RULE_BINDING=0 放行并强制标注）"
        )
    return s


def load_all_standards(client: PostGISClient, strict: bool | None = None) -> dict[str, DiagnosticStandards]:
    """装配全部诊断设施类型。"""
    return {ft: load_standards(client, ft, strict=strict) for ft in config.FACILITY_TYPES}


def standards_table(all_stds: dict[str, DiagnosticStandards]) -> list[dict]:
    """全部标准 → 行列表（CSV/表导出用）。"""
    rows: list[dict] = []
    for s in all_stds.values():
        rows.extend(s.to_rows())
    return rows
