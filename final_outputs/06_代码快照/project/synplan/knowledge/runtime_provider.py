"""RuntimeRuleProvider：规则 → 运行时指标解析（自建，替代缺失的 trade_off.knowledge.runtime）。

三级解析链（全程留痕，绝不静默降级）：
  1. rule_binding      —— knowledge.rules_runtime_bindings（runtime_bound，权威编译层）
  2. rule_norm_direct  —— knowledge.rules_norm 直读（binding 缺失时；executable+approved+active）
  3. methodology_default —— 显式方法学默认表（规则库无锚点的指标，报告须标注）

类型匹配：数据面类型经 TYPE_RULE_KEYS 映射到规则面键（含上级类目"学校"、医疗基层别名）。
语义过滤：coverage 类规则排除"入园率/普惠率"等政策达成率语义；单位校验（千人/分钟/%）。
消歧：knowledge.disambiguation.resolve_candidates 序贯决策表。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .. import config
from ..db.postgis_client import PostGISClient
from .disambiguation import DisambiguationResult, DisambiguationStrategy, RuleCandidate, resolve_candidates
from .expressions import parse_range, validate_requirement
from .dimensions import metric_direction, metric_dimension

# 绑定可用状态（六态中仅 runtime_bound 进运行时；其余见 binding_audit 审计）
RUNTIME_STATUS = "runtime_bound"

STAGES = (
    "diagnostic_threshold",
    "negotiation_constraint",
    "negotiation_reference",
    "optimizer_scenario_constraint",
    "optimizer_candidate_priority",
    "optimizer_candidate_filter",
    "optimizer_spatial_param",
    "service_compliance",
)

# 指标单位合理性校验（语义过滤第二道闸）
_UNIT_EXPECTATION = {
    "access_time": ("minute", "min", "分钟"),
    "avg_travel_time": ("minute", "min", "分钟"),
    "service_radius": ("meter", "m", "米"),
    "capacity_population_ratio": ("千人",),
    "student_seats_per_1000": ("千人",),
    "beds_per_1000": ("千人",),
    "service_population": ("person", "人", "万人"),
}
# coverage 标准值的合理性区间（空间覆盖率；≥0.98 视为政策完成率语义，不作空间阈值）
_COVERAGE_SANITY = (0.5, 0.98)


class RuleBindingError(RuntimeError):
    """strict 模式下必填指标三级解析全失败时抛出。"""


@dataclass
class ResolvedMetric:
    """一次 resolve_metric 的结果（含来源层级与全候选审计）。"""

    facility_type: str
    metric: str
    stage: str
    standard_value: float | None
    requirement_kind: str = ""
    requirement_expr: str = ""
    unit: str = ""
    direction: str = "upper"
    source: str = "rule_binding"             # rule_binding | rule_norm_direct | methodology_default
    source_rule_id: str = ""
    source_title: str = ""
    source_clause_id: str = ""
    authority_level: str = ""
    legal_effect: str = ""
    severity: str = ""
    dimension: str = ""
    disambiguation: str = ""                 # DisambiguationStrategy 值 / no_candidate / methodology_default
    conflict: bool = False
    confidence: float = 0.0
    candidates_considered: list[dict] = field(default_factory=list)
    note: str = ""

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def _semantic_ok(metric: str, rule_name: str, unit: str, value: float | None) -> bool:
    """语义过滤：排除政策达成率类表述；单位与数值合理性校验。"""
    name = rule_name or ""
    if any(w in name for w in config.SEMANTIC_EXCLUDE):
        return False
    if not _unit_ok(metric, unit):
        return False
    if metric == "coverage" and value is not None:
        lo, hi = _COVERAGE_SANITY
        if not (lo <= value <= hi):
            return False
    return True


def _unit_ok(metric: str, unit: str | None) -> bool:
    """单位闸：有单位期望的指标必须携带匹配单位（空/'none' 一律不通过）。"""
    expect = _UNIT_EXPECTATION.get(metric)
    if not expect:
        return True
    return any(u in (unit or "") for u in expect)


def type_matches(facility_type: str, type_level2: list | None, type_level3: list | None) -> bool:
    """规则面类型匹配（L3 限定优先）：

    - type_level3 非空 → 仅 L3 参与匹配（L2"学校"+L3"小学"的规则不得上卷到中学）；
    - 否则 L2 非空 → L2 参与匹配（学校类通用规则经别名"学校"上卷）；
    - 两者皆空 → 全域规则，匹配所有类型（调用方另行做全域降级处理）。
    """
    keys = config.TYPE_RULE_KEYS.get(facility_type, [facility_type])
    l3 = type_level3 or []
    l2 = type_level2 or []
    if l3:
        return any(k in l3 for k in keys)
    if l2:
        return any(k in l2 for k in keys)
    return True


_TIME_UNITS = ("minute", "min", "分钟")

# 指标重映射（可审计的语义修复）：metric 误标为 coverage 但带时间单位的"XX步行15分钟覆盖"
# 规则，实为 access_time 标准（如"社区中学步行15分钟覆盖率" [15,) 分钟 → (,15] 分钟）
_METRIC_REMAP = {
    "access_time": {"from_metric": "coverage", "units": _TIME_UNITS},
}


class RuntimeRuleProvider:
    """按 (facility_type, metric, stage) 解析规则标准，三级回退。"""

    def __init__(
        self,
        client: PostGISClient,
        strict: bool = True,
        method_defaults: dict[str, float] | None = None,
    ):
        self.client = client
        self.strict = strict
        self.method_defaults = method_defaults or {}
        self._cache: dict[tuple, ResolvedMetric] = {}
        self._pending_audit: list[dict] = []

    # ------------------------------------------------------------------ SQL

    _BINDING_SQL = """
        SELECT rb.binding_id, rb.source_rule_table, rb.source_rule_id,
               rb.consumer_stage, rb.runtime_metric_name, rb.canonical_unit,
               rb.compiled_requirement_kind, rb.compiled_requirement_expr,
               rb.binding_status, rb.binding_errors, rb.severity AS binding_severity,
               rn.rule_name, rn.metric_name,
               rn.requirement_kind AS norm_kind, rn.requirement_expr AS norm_expr,
               rn.unit AS norm_unit, rn.type_level2, rn.type_level3, rn.condition_expr,
               rn.spatial_scope_ids, rn.authority_level, rn.legal_effect,
               COALESCE(rn.severity, rb.severity) AS rule_severity,
               rn.source_title, rn.source_clause_id, rn.source_effective_date
        FROM knowledge.rules_runtime_bindings rb
        LEFT JOIN knowledge.rules_norm rn
               ON rb.source_rule_table = 'rules_norm' AND rb.source_rule_id = rn.rule_id
        WHERE rb.consumer_stage = %s
          AND rb.runtime_metric_name = %s
          AND rb.active = TRUE
          AND rb.binding_status = %s
    """

    _NORM_SQL = """
        SELECT rule_id, rule_name, metric_name, requirement_kind, requirement_expr,
               unit, condition_expr, spatial_scope_ids, type_level2, type_level3,
               authority_level, legal_effect, severity, source_title,
               source_clause_id, source_effective_date
        FROM knowledge.rules_norm
        WHERE metric_name = ANY(%s)
          AND executable = TRUE AND review_status = 'approved' AND active = TRUE
          AND ( (type_level2 IS NULL OR array_length(type_level2,1) IS NULL)
                AND (type_level3 IS NULL OR array_length(type_level3,1) IS NULL) )
              OR (metric_name = ANY(%s)
                  AND executable = TRUE AND review_status = 'approved' AND active = TRUE
                  AND (type_level2 && %s::text[] OR type_level3 && %s::text[]))
    """

    # ------------------------------------------------------------------ 工具

    def _rule_keys(self, facility_type: str) -> list[str]:
        return config.TYPE_RULE_KEYS.get(facility_type, [facility_type])

    @staticmethod
    def _candidate_from_row(r: dict, metric: str, stage: str, fallback_kind: str = "", fallback_expr: str = "") -> RuleCandidate:
        kind = r.get("compiled_requirement_kind") or r.get("requirement_kind") or fallback_kind or "interval"
        expr = r.get("compiled_requirement_expr") or r.get("requirement_expr") or fallback_expr or ""
        eff = r.get("source_effective_date")
        return RuleCandidate(
            rule_id=r.get("source_rule_id") or r.get("rule_id") or "",
            rule_name=r.get("rule_name") or "",
            requirement_kind=kind,
            requirement_expr=expr,
            unit=r.get("canonical_unit") or r.get("unit") or "",
            authority_level=(r.get("authority_level") or "unknown").lower(),
            legal_effect=(r.get("legal_effect") or "recommended").lower(),
            severity=(r.get("rule_severity") or r.get("severity") or "soft").lower(),
            effective_date=eff if isinstance(eff, date) else None,
            source_title=r.get("source_title") or "",
            source_clause_id=r.get("source_clause_id") or "",
            metric_name=metric,
            stage=stage,
        )

    def _qualified(self, cand: RuleCandidate) -> bool:
        """候选最终资格：语义过滤 + 标准值派生成功。"""
        value = self._standard_value(cand, metric_direction(cand.metric_name))
        return _semantic_ok(cand.metric_name, cand.rule_name, cand.unit, value)

    # ------------------------------------------------------------------ 取候选

    @staticmethod
    def _prefer_typed(rows: list[tuple[list | None, list | None, "RuleCandidate"]]) -> list[RuleCandidate]:
        """类型限定优先：有类型标注的候选存在时，忽略全域（无类型标注）候选。

        依据：库中存在无类型标注的通用规则（如"5分钟可达要求 hard"），直接参与消歧会
        以 hard/severity 一步压过类型精确规则，产生荒谬口径；全域规则仅作无类型规则时的兜底。
        """
        typed = [c for l2, l3, c in rows if l2 or l3]
        return typed if typed else [c for _, _, c in rows]

    def _fetch_binding_candidates(self, facility_type: str, metric: str, stage: str) -> list[RuleCandidate]:
        rows = self.client.query(self._BINDING_SQL, [stage, metric, RUNTIME_STATUS])
        collected: list[tuple[list | None, list | None, RuleCandidate]] = []
        for r in rows:
            l2 = r.get("type_level2") or []
            l3 = r.get("type_level3") or []
            if not type_matches(facility_type, l2, l3):
                continue
            cand = self._candidate_from_row(r, metric, stage)
            if self._qualified(cand):
                collected.append((l2, l3, cand))
        return self._prefer_typed(collected)

    def _fetch_norm_candidates(self, facility_type: str, metric: str, stage: str) -> list[RuleCandidate]:
        keys = self._rule_keys(facility_type)
        remap = _METRIC_REMAP.get(metric)
        metrics = [metric] + ([remap["from_metric"]] if remap else [])
        rows = self.client.query(self._NORM_SQL, [metrics, metrics, keys, keys])
        collected: list[tuple[list | None, list | None, RuleCandidate]] = []
        for r in rows:
            l2 = r.get("type_level2") or []
            l3 = r.get("type_level3") or []
            if not type_matches(facility_type, l2, l3):
                continue
            if r.get("metric_name") != metric:
                # 重映射候选（coverage→access_time）：仅接受时间单位者
                if not (remap and any(u in (r.get("unit") or "") for u in remap["units"])):
                    continue
            cand = self._candidate_from_row(r, metric, stage)
            if self._qualified(cand):
                collected.append((l2, l3, cand))
        return self._prefer_typed(collected)

    # ------------------------------------------------------------------ 解析

    def resolve_metric(
        self, facility_type: str, metric: str, stage: str, district: str = ""
    ) -> ResolvedMetric:
        key = (facility_type, metric, stage, district)
        if key in self._cache:
            return self._cache[key]

        direction = metric_direction(metric)
        dimension, _ = metric_dimension(metric)

        # 1) runtime bindings
        runtime = self._fetch_binding_candidates(facility_type, metric, stage)
        source = "rule_binding"
        # 2) rules_norm 直读回退
        if not runtime:
            runtime = self._fetch_norm_candidates(facility_type, metric, stage)
            source = "rule_norm_direct"

        if runtime:
            result: DisambiguationResult = resolve_candidates(runtime, metric_name=metric, stage=stage)
            chosen = result.chosen
            value = self._standard_value(chosen, direction)
            if value is None:
                # 表达式不可派生（如 category/条件式）→ 视为无运行时值
                resolved = self._no_candidate(facility_type, metric, stage, direction, dimension, runtime)
            else:
                confidence = {
                    DisambiguationStrategy.UNIQUE: 0.95,
                    DisambiguationStrategy.AUTHORITY: 0.90,
                    DisambiguationStrategy.LEGAL: 0.88,
                    DisambiguationStrategy.SEVERITY: 0.86,
                    DisambiguationStrategy.DATE: 0.85,
                    DisambiguationStrategy.STRICTEST: 0.80,
                    DisambiguationStrategy.MANUAL: 0.60,
                }.get(result.strategy, 0.60)
                resolved = ResolvedMetric(
                    facility_type=facility_type,
                    metric=metric,
                    stage=stage,
                    standard_value=value,
                    requirement_kind=chosen.requirement_kind,
                    requirement_expr=chosen.requirement_expr,
                    unit=chosen.unit,
                    direction=direction,
                    source=source,
                    source_rule_id=chosen.rule_id,
                    source_title=chosen.source_title,
                    source_clause_id=chosen.source_clause_id,
                    authority_level=chosen.authority_level,
                    legal_effect=chosen.legal_effect,
                    severity=chosen.severity,
                    dimension=dimension,
                    disambiguation=result.strategy,
                    conflict=result.conflict,
                    confidence=confidence,
                    candidates_considered=[c.__dict__.copy() for c in runtime],
                )
        else:
            resolved = self._no_candidate(facility_type, metric, stage, direction, dimension, [])

        self._pending_audit.append(self._audit_row(resolved))
        self._cache[key] = resolved
        return resolved

    def _no_candidate(
        self,
        facility_type: str,
        metric: str,
        stage: str,
        direction: str,
        dimension: str,
        considered: list,
    ) -> ResolvedMetric:
        # 3) 方法学默认（显式，非静默）
        if metric in self.method_defaults:
            value = self.method_defaults[metric]
            return ResolvedMetric(
                facility_type=facility_type,
                metric=metric,
                stage=stage,
                standard_value=float(value),
                direction=direction,
                dimension=dimension,
                source="methodology_default",
                disambiguation="methodology_default",
                confidence=0.50,
                candidates_considered=[c.__dict__.copy() if isinstance(c, RuleCandidate) else c for c in considered],
                note="规则库无可用锚点，采用显式方法学默认值（报告须标注）",
            )
        return ResolvedMetric(
            facility_type=facility_type,
            metric=metric,
            stage=stage,
            standard_value=None,
            direction=direction,
            dimension=dimension,
            source="none",
            disambiguation="no_candidate",
            confidence=0.0,
            candidates_considered=[c.__dict__.copy() if isinstance(c, RuleCandidate) else c for c in considered],
        )

    @staticmethod
    def _standard_value(cand: RuleCandidate, direction: str) -> float | None:
        """从编译表达式派生代表性标准值；unit 含 % 时归一到 0-1。"""
        kind = cand.requirement_kind
        expr = cand.requirement_expr
        try:
            validate_requirement(kind, expr)
        except Exception:
            return None
        value: float | None = None
        if kind == "interval":
            rng = parse_range(expr)
            value = rng.upper if direction == "upper" else rng.lower
            if value is None:
                # 方向侧缺失时取另一侧（如重映射规则 [15,) 分钟实际表达"15 分钟以内"）
                value = rng.lower if direction == "upper" else rng.upper
        elif kind == "boolean":
            try:
                value = float(expr)
            except ValueError:
                value = None
        elif kind == "increment":
            try:
                value = float(expr.split("+")[0])
            except (ValueError, IndexError):
                value = None
        if value is not None and "%" in (cand.unit or ""):
            value = value / 100.0
        return value

    def require(self, facility_type: str, metric: str, stage: str, district: str = "") -> float:
        """strict 取值：三级解析全失败即抛 RuleBindingError。"""
        r = self.resolve_metric(facility_type, metric, stage, district)
        if r.standard_value is None:
            raise RuleBindingError(
                f"{facility_type}/{metric}@{stage} 三级解析均无可用标准 "
                f"(source={r.source})，strict 模式拒绝继续"
            )
        return r.standard_value

    # ---------------------------------------------------------- 半径通道（方案R）

    _RADIUS_SQL = """
        SELECT rule_id, rule_name, metric_name, requirement_kind, requirement_expr,
               unit, type_level2, type_level3, authority_level, legal_effect, severity,
               source_title, source_clause_id,
               left(source_text, 300) AS src_text
        FROM knowledge.rules_norm
        WHERE metric_name = 'service_radius'
          AND executable = TRUE AND review_status = 'approved' AND active = TRUE
    """

    def resolve_radius(self, facility_type: str) -> ResolvedMetric:
        """服务半径锚（方案R 半径通道，gen2_radius_audit 审计后设计）。

        service_radius 语料存在三类质量问题，闸后再走标准消歧决策表
        （resolve_candidates，direction=upper→最小有限上界最严）：
          闸1 单位/语义：meter|m|米；名称含 config.RADIUS_SEMANTIC_EXCLUDE 剔除
              （出入口=非服务半径语义；测算/缓冲=覆盖评估方法条款；避难=混合条款）
          闸2 片段降级：source_text 以 (N)/（N） 开头的原文片段，存在完整条款时降级
              （如"（1）不宜大于300m"实为幼儿园段值误标小学）
          闸3 伞形降级：L3 精确候选存在时，L2 伞形（L3 空）条目不上卷
              （如"教育设施服务半径控制"300m 把幼儿园值带小学/中学）
        人工覆盖：config.RADIUS_MANUAL_OVERRIDE_M 优先（MANUAL 策略，审计留痕）。
        """
        stage = "negotiation_reference"
        cache_key = (facility_type, "service_radius", stage, "")
        if cache_key in self._cache:
            return self._cache[cache_key]

        dimension, _ = metric_dimension("service_radius")

        # 0) 人工确认覆盖表
        manual = config.RADIUS_MANUAL_OVERRIDE_M.get(facility_type)
        if manual is not None:
            resolved = ResolvedMetric(
                facility_type=facility_type, metric="service_radius", stage=stage,
                standard_value=float(manual), requirement_kind="interval",
                requirement_expr=f"(,{float(manual)}]", unit="meter",
                direction="upper", dimension=dimension,
                source="manual_override", disambiguation=DisambiguationStrategy.MANUAL,
                confidence=0.60,
                note="人工确认覆盖表（config.RADIUS_MANUAL_OVERRIDE_M）",
            )
            self._pending_audit.append(self._audit_row(resolved))
            self._cache[cache_key] = resolved
            return resolved

        # 闸1：类型/语义/单位/表达式/数值合理性
        rows = self.client.query(self._RADIUS_SQL)
        pool: list[RuleCandidate] = []
        for r in rows:
            l2 = r.get("type_level2") or []
            l3 = r.get("type_level3") or []
            if not type_matches(facility_type, l2, l3):
                continue
            # 语义排除双查：名称+条文文本（如"500m 设置一处"密度语义藏在 text 而非名称）
            blob = "%s %s" % (r.get("rule_name") or "", r.get("src_text") or "")
            if any(w in blob for w in config.RADIUS_SEMANTIC_EXCLUDE):
                continue
            if not _unit_ok("service_radius", r.get("unit")):
                continue
            try:
                rng = parse_range(r.get("requirement_expr") or "")
            except Exception:
                continue
            if rng is None or rng.upper is None:
                continue
            lo, hi = config.RADIUS_SANITY_M
            if not (lo <= rng.upper <= hi):
                continue
            cand = self._candidate_from_row(r, "service_radius", stage)
            cand.extra["l3_specific"] = bool(l3)
            src0 = str(r.get("src_text") or "").lstrip()[:1]
            cand.extra["is_fragment"] = src0 in ("(", "（")
            pool.append(cand)

        if not pool:
            resolved = ResolvedMetric(
                facility_type=facility_type, metric="service_radius", stage=stage,
                standard_value=None, direction="upper", dimension=dimension,
                source="none", disambiguation="no_candidate", confidence=0.0,
                note="半径通道：无通过质量闸的候选",
            )
            self._pending_audit.append(self._audit_row(resolved))
            self._cache[cache_key] = resolved
            return resolved

        # 闸2/闸3 分级降级（逐级回退：降级后为空则保留上一级）
        tier = [c for c in pool if c.extra.get("l3_specific")] or pool
        tier2 = [c for c in tier if not c.extra.get("is_fragment")] or tier
        result = resolve_candidates(tier2, metric_name="service_radius", stage=stage)
        chosen = result.chosen
        value = parse_range(chosen.requirement_expr).upper
        confidence = {
            DisambiguationStrategy.UNIQUE: 0.95,
            DisambiguationStrategy.AUTHORITY: 0.90,
            DisambiguationStrategy.LEGAL: 0.88,
            DisambiguationStrategy.SEVERITY: 0.86,
            DisambiguationStrategy.DATE: 0.85,
            DisambiguationStrategy.STRICTEST: 0.80,
            DisambiguationStrategy.MANUAL: 0.60,
        }.get(result.strategy, 0.60)
        resolved = ResolvedMetric(
            facility_type=facility_type, metric="service_radius", stage=stage,
            standard_value=float(value), requirement_kind=chosen.requirement_kind,
            requirement_expr=chosen.requirement_expr, unit=chosen.unit,
            direction="upper", dimension=dimension, source="rule_norm_direct",
            source_rule_id=chosen.rule_id, source_title=chosen.source_title,
            source_clause_id=chosen.source_clause_id,
            authority_level=chosen.authority_level, legal_effect=chosen.legal_effect,
            severity=chosen.severity,
            disambiguation=result.strategy, conflict=result.conflict,
            confidence=confidence,
            candidates_considered=[c.__dict__.copy() for c in pool],
            note="半径通道质量闸：闸前%d候选→L3精确%d→非片段%d" % (len(pool), len(tier), len(tier2)),
        )
        self._pending_audit.append(self._audit_row(resolved))
        self._cache[cache_key] = resolved
        return resolved

    # ------------------------------------------------------------------ 审计

    @staticmethod
    def _audit_row(r: ResolvedMetric) -> dict:
        return {
            "facility_type": r.facility_type,
            "metric_name": r.metric,
            "consumer_stage": r.stage,
            "source_level": r.source,
            "chosen_rule_id": r.source_rule_id or None,
            "chosen_expr": r.requirement_expr or None,
            "strategy": r.disambiguation,
            "candidates": r.candidates_considered,
            "standard_value": r.standard_value,
            "conflict": r.conflict,
            "confidence": r.confidence,
        }

    def flush_audit(self) -> list[dict]:
        rows, self._pending_audit = self._pending_audit, []
        return rows

    # ------------------------------------------------------------------ 批量

    def resolve_binding_set(
        self, facility_type: str, stages: tuple[str, ...] = STAGES, district: str = ""
    ) -> dict[str, ResolvedMetric]:
        """对指定 stage 组合解析该设施类型的常用指标集（审计/诊断入口）。"""
        metrics = self.known_metrics(facility_type)
        out: dict[str, ResolvedMetric] = {}
        for stage in stages:
            for metric in metrics:
                out[f"{stage}:{metric}"] = self.resolve_metric(facility_type, metric, stage, district)
        return out

    _CORE_METRICS = (
        "coverage", "access_time", "avg_travel_time", "service_radius",
        "accessibility_gini", "elderly_coverage", "child_coverage",
        "capacity_population_ratio", "service_population", "facility_density_per_1k",
    )
    # 注：facility_count（逐所配建标准，如"居住区配 24 班/1 所"）对街道尺度诊断无意义，
    # 不入核心指标集；其规则仍可通过 rules_constraints 通道参与优化硬约束。

    def known_metrics(self, facility_type: str) -> tuple[str, ...]:
        return self._CORE_METRICS
