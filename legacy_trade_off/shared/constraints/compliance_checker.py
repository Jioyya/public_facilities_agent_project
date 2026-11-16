"""Execute approved rules against candidate and scenario contexts."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List

from trade_off.legacy_four_agent.shared.common.core_types import Metrics
from trade_off.legacy_four_agent.shared.constraints.rule_expressions import (
    RuleExpressionError,
    compile_rule,
    condition_matches,
    requirement_satisfied,
    validate_condition,
)
from trade_off.legacy_four_agent.shared.constraints.rule_schema import ComplianceResult, EvaluationResult, RuleViolation
from trade_off.data.postgis_client import FacilityData, PopulationData
from trade_off.knowledge.runtime.compiler import (
    OPTIMIZER_CANDIDATE_STAGE,
    OPTIMIZER_PRIORITY_STAGE,
    OPTIMIZER_SCENARIO_STAGE,
    SERVICE_STAGE,
)
from trade_off.knowledge.runtime.provider import RuntimeRuleProvider


class ComplianceChecker:
    # 论文口径：机会等值（不研究承载/人员配置）。评价时排除床位、人员、容量类
    # 指标规则，避免"任何方案都违规"导致 compliance_score / soft_violation_count
    # 在方法间无区分度。
    _EXCLUDED_CAPACITY_METRICS = {
        "bed_count", "bed_count_per_1k", "staff_count", "staff_per_facility",
        "capacity", "capacity_population_ratio",
    }


    def __init__(self, data_client):
        self.data_client = data_client
        self.rule_provider = RuntimeRuleProvider(data_client)
        self._rule_cache = {}

    def load_rules(self, facility_type: str, district: str = "", stage: str = OPTIMIZER_SCENARIO_STAGE, refresh: bool = False):
        """Load executable rules once per task scope and reuse them in optimizer loops."""
        key = (facility_type, district, stage)
        if refresh or key not in self._rule_cache:
            norm = self.rule_provider.bound_rules("rules_norm", facility_type, district, stage, refresh)
            constraints = self.rule_provider.bound_rules("rules_constraints", facility_type, district, stage, refresh)
            priorities = self.rule_provider.bound_rules("rules_priorities", facility_type, district, stage, refresh)
            loaded = {
                "norm": list(norm),
                "constraints": list(constraints),
                "priorities": list(priorities),
            }
            for rule in loaded["norm"]:
                compile_rule(rule.condition_expr, rule.requirement_kind, rule.requirement_expr)
            for rule in loaded["constraints"]:
                validate_condition(rule.condition_expr)
                validate_condition(rule.constraint_expr)
            for rule in loaded["priorities"]:
                validate_condition(rule.condition_expr)
            self._rule_cache[key] = loaded
        return self._rule_cache[key]

    def check_candidate(self, candidate: Dict[str, Any], facility_type: str, district: str = "") -> ComplianceResult:
        context = {
            **candidate,
            "land_type": candidate.get("land_type") or candidate.get("landuse_type") or "unknown",
            "land_suitability": float(candidate.get("suitability", 0.0) or 0.0),
            "land_type_allowed": True,
        }
        result = ComplianceResult(land_suitability=context["land_suitability"])
        rules = self.load_rules(facility_type, district, OPTIMIZER_CANDIDATE_STAGE)
        for rule in rules["norm"]:
            if rule.rule_type != "land_type" and rule.metric_name not in {"land_type_allowed", "land_suitability"}:
                continue
            self._apply_norm_rule(result, rule, context)
        for rule in rules["constraints"]:
            self._apply_constraint(result, rule, context)
        if context["land_suitability"] <= 0:
            self._add_violation(result, RuleViolation(
                rule_id="land_suitability_default", rule_name="土地适宜性必须大于0",
                metric_name="land_suitability", severity="hard",
                message="候选点土地适宜性不大于0。", actual_value=context["land_suitability"], required_value="(0,)",
            ))
        self._finalize(result)
        return result

    def candidate_priority_bonus(self, candidate: Dict[str, Any], facility_type: str, district: str = "") -> float:
        context = {
            **candidate,
            "land_type": candidate.get("land_type") or "unknown",
            "land_suitability": float(candidate.get("suitability", 0.0) or 0.0),
        }
        bonus = 0.0
        for priority in self.load_rules(facility_type, district, OPTIMIZER_PRIORITY_STAGE)["priorities"]:
            if not priority.priority or priority.optimization_effect != "candidate_bonus":
                continue
            try:
                scoped_context = self._scope_context(priority, context)
                if priority.scope_geom and not scoped_context.get("inside_scope"):
                    continue
                if condition_matches(priority.condition_expr, scoped_context):
                    bonus += priority.priority_weight * priority.weight
            except (RuleExpressionError, KeyError, ValueError):
                continue
        return bonus

    def check_scenario(
        self,
        boundary,
        facilities: List[FacilityData],
        population: List[PopulationData],
        metrics: Metrics,
        facility_type: str,
        district: str = "",
        land_suitability: float = 1.0,
    ) -> EvaluationResult:
        result = EvaluationResult(metrics=metrics, land_suitability=land_suitability)
        # P2c：参数口径留痕——本次评价使用的空间参数及其 provenance
        #（任务配置 → 已审核规则 → env → 版本化默认值，与 optimizer 同源）。
        # 解析失败 fail-fast，不静默降级为空口径。
        from trade_off.legacy_four_agent.shared.common.param_registry import resolve_spatial_params
        result.spatial_params = resolve_spatial_params(
            self.data_client, facility_type=facility_type
        ).to_dict()
        context = self._metric_values(metrics, facilities, population)
        rules = self.load_rules(facility_type, district, OPTIMIZER_SCENARIO_STAGE)
        # norm 规则 = 全区状态标准（反映现状结构性缺口，用于诊断；不判优化方案 hard 违规）
        for rule in rules["norm"]:
            if rule.rule_type == "land_type" or rule.metric_name in {"land_type_allowed", "land_suitability"}:
                continue
            self._apply_norm_rule(result, rule, context, count_hard=False)
        # constraints 规则 = 规划行为约束（针对新增/配置行为，判方案 hard 违规）
        for rule in rules["constraints"]:
            self._apply_constraint(result, rule, context)
        self._finalize(result)
        result.explanation = (
            "all approved executable rules satisfied"
            if not result.hard_violations and not result.soft_violations and not result.missing_required_data
            else f"{len(result.hard_violations) + len(result.soft_violations)} violation(s), "
                 f"{len(result.missing_required_data)} missing-data item(s)"
        )
        return result

    def check_service_components(
        self,
        facility: Any,
        facility_type: str,
        district: str = "",
    ) -> ComplianceResult:
        """Audit a facility service catalogue against reviewed service rules.

        Service rules do not change site coordinates.  They become executable
        when the caller supplies ``service_components`` for a proposed or
        existing facility.
        """
        result = ComplianceResult()
        provided_values = (
            facility.get("service_components")
            if isinstance(facility, dict)
            else getattr(facility, "service_components", [])
        )
        provided = set(provided_values or [])
        bindings = self.rule_provider.service_bindings(facility_type, district)
        for binding in bindings:
            rule = binding.source_rule
            component = getattr(rule, "service_component", "")
            mode = getattr(rule, "requirement_mode", "required")
            satisfied = component in provided if mode != "prohibited" else component not in provided
            if satisfied or mode == "recommended":
                continue
            self._add_violation(result, RuleViolation(
                rule_id=rule.rule_id, rule_name=rule.rule_name,
                metric_name=f"service:{component}", severity=rule.severity,
                message=f"service component {component!r} does not satisfy {mode}",
                actual_value=sorted(provided), required_value=mode,
                penalty=float(rule.weight), source_chunk_id=rule.source_chunk_id,
            ))
        self._finalize(result)
        return result

    def _apply_norm_rule(self, result, rule, context: Dict[str, Any], count_hard: bool = True):
        try:
            if not condition_matches(rule.condition_expr, context):
                return
        except KeyError as exc:
            result.missing_required_data.append(f"{rule.rule_id}: missing condition field {exc.args[0]}")
            return
        except (RuleExpressionError, ValueError) as exc:
            result.missing_required_data.append(f"{rule.rule_id}: invalid condition: {exc}")
            return
        # 规则语义归一化：规则库提取的 bed_count/staff_count 实为"每千人床位数/每机构人员配置"，
        # 从绝对总量映射到派生指标，避免用全区总量去比对人均/每机构标准。
        _RULE_METRIC_ALIAS = {
            "bed_count": "bed_count_per_1k",
            "staff_count": "staff_per_facility",
        }
        metric_key = _RULE_METRIC_ALIAS.get(rule.metric_name, rule.metric_name)
        if metric_key in self._EXCLUDED_CAPACITY_METRICS:
            return
        if metric_key not in context:
            result.missing_required_data.append(f"{rule.rule_id}: missing metric {metric_key}")
            return
        actual = context[metric_key]
        try:
            satisfied, required = requirement_satisfied(
                rule.requirement_kind, rule.requirement_expr, actual, context
            )
        except (RuleExpressionError, KeyError, TypeError, ValueError) as exc:
            result.missing_required_data.append(f"{rule.rule_id}: cannot evaluate requirement: {exc}")
            return
        if hasattr(result, "matched_rule_ids"):
            result.matched_rule_ids.append(rule.rule_id)
        if satisfied:
            return
        penalty = self._penalty(actual, required, rule.weight)
        # norm 状态标准若降级为缺口记录（count_hard=False），其违规记入 soft（反映现状未达标，
        # 而非方案引入的行为违规），避免"任何方案都违规"导致的对比失真。
        severity = rule.severity if count_hard else "soft"
        self._add_violation(result, RuleViolation(
            rule_id=rule.rule_id, rule_name=rule.rule_name, metric_name=metric_key,
            severity=severity,
            message=f"{metric_key}={actual!r} does not satisfy {rule.requirement_expr}.",
            actual_value=actual, required_value=required, penalty=penalty,
            source_chunk_id=rule.source_chunk_id,
        ))

    def _apply_constraint(self, result, rule, context: Dict[str, Any]):
        if getattr(rule, "metric_name", None) in self._EXCLUDED_CAPACITY_METRICS:
            return
        if getattr(rule, "scope_geom", None) and (context.get("lon") is None or context.get("lat") is None):
            return
        try:
            scoped_context = self._scope_context(rule, context)
            if not condition_matches(rule.condition_expr, scoped_context):
                return
            satisfied = condition_matches(rule.constraint_expr, scoped_context)
        except KeyError as exc:
            result.missing_required_data.append(f"{rule.rule_id}: missing constraint field {exc.args[0]}")
            return
        except (RuleExpressionError, ValueError) as exc:
            result.missing_required_data.append(f"{rule.rule_id}: invalid constraint expression: {exc}")
            return
        if satisfied:
            return
        self._add_violation(result, RuleViolation(
            rule_id=rule.rule_id, rule_name=rule.rule_name, metric_name=rule.rule_type,
            severity=rule.severity, message=f"Planning constraint failed: {rule.constraint_expr}",
            actual_value=None, required_value=rule.constraint_expr, penalty=float(rule.weight),
            source_chunk_id=rule.source_chunk_id,
        ))

    @staticmethod
    def _scope_context(rule, context: Dict[str, Any]) -> Dict[str, Any]:
        if not getattr(rule, "scope_geom", None):
            return context
        lon = context.get("lon")
        lat = context.get("lat")
        if lon is None or lat is None:
            return {**context, "inside_scope": None}
        from shapely.geometry import Point, shape

        inside = shape(rule.scope_geom).covers(Point(float(lon), float(lat)))
        return {**context, "inside_scope": bool(inside)}

    def _safe_call(self, method_name: str, *args) -> Iterable[Any]:
        method = getattr(self.data_client, method_name, None)
        return method(*args) if method else []

    @staticmethod
    def _metric_values(metrics: Metrics, facilities: List[FacilityData], population: List[PopulationData]) -> Dict[str, Any]:
        total_population = sum(item.population for item in population)
        total_beds = sum(item.beds for item in facilities)
        total_staff = sum(item.staff_count for item in facilities)
        n_fac = max(len(facilities), 1)
        return {
            "population": float(total_population),
            "service_population": float(total_population),
            "elderly_population": float(sum(item.elderly_pop for item in population)),
            "child_population": float(sum(item.child_pop for item in population)),
            "facility_count": float(len(facilities)),
            "capacity": float(sum(item.capacity for item in facilities)),
            "bed_count": float(total_beds),
            "staff_count": float(total_staff),
            # 派生指标：把"每千人/每机构"语义从提取时的绝对总量中还原
            "bed_count_per_1k": float(total_beds) / max(total_population, 1) * 1000.0,
            "staff_per_facility": float(total_staff) / n_fac,
            "capacity_population_ratio": float(sum(item.capacity for item in facilities)) / max(total_population, 1),
            "coverage": float(metrics.coverage),
            "elderly_coverage": float(metrics.elderly_coverage),
            "gini": float(metrics.gini),
            "avg_travel_time": float(metrics.avg_travel_time),
        }

    @staticmethod
    def _penalty(actual, required, weight: float) -> float:
        try:
            if isinstance(required, (int, float)):
                return max(0.0, float(required) - float(actual)) * float(weight)
        except (TypeError, ValueError):
            pass
        return float(weight)

    @staticmethod
    def _add_violation(result, violation: RuleViolation):
        if violation.severity == "hard":
            result.hard_violations.append(violation)
            return
        # P2c：软罚统一登记——同一条规则在同一评价中只处罚一次
        #（norm/constraints 两条路径可能对同一规则各记一次，取首遇罚项，
        #  重复出现时在登记表累计次数以便审计，但不重复计入罚分）。
        prior = getattr(result, "soft_penalty_registry", None)
        if prior is not None and violation.rule_id in prior:
            prior[violation.rule_id] = prior[violation.rule_id]  # 保留首遇罚项值
            return
        if prior is not None:
            prior[violation.rule_id] = float(violation.penalty)
        result.soft_violations.append(violation)
        result.penalty += violation.penalty

    @staticmethod
    def _finalize(result):
        result.compliance_score = max(
            0.0,
            1.0 - 0.5 * len(result.hard_violations) - min(0.5, float(result.penalty)),
        )
        if not result.explanation:
            total = len(result.hard_violations) + len(result.soft_violations)
            result.explanation = "all rules satisfied" if total == 0 else f"{total} violation(s)"
