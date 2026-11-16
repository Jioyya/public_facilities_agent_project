"""Data structures for the three executable rule families."""
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from trade_off.legacy_four_agent.shared.common.core_types import Metrics


@dataclass
class RuleViolation:
    rule_id: str
    rule_name: str
    metric_name: str
    severity: str
    message: str
    actual_value: Any = None
    required_value: Any = None
    penalty: float = 0.0
    source_chunk_id: str = ""

    @property
    def threshold_value(self):
        """Compatibility alias for older callers."""
        return self.required_value


@dataclass
class RuleScope:
    target_population_groups: List[str] = field(default_factory=lambda: ["全部人群"])
    facility_scope_mode: str = "specified"
    type_level2: List[str] = field(default_factory=list)
    type_level3: List[str] = field(default_factory=list)
    spatial_scope_type: str = "global"
    spatial_scope_ids: List[str] = field(default_factory=lambda: ["全域"])
    travel_mode: str = ""


@dataclass
class NormRule(RuleScope):
    rule_id: str = ""
    rule_name: str = ""
    rule_type: str = "service_capacity"
    condition_expr: str = "TRUE"
    metric_name: str = ""
    requirement_kind: str = "interval"
    requirement_expr: str = ""
    unit: str = "none"
    authority_level: str = "unknown"
    legal_effect: str = "recommended"
    severity: str = "soft"
    weight: float = 1.0
    source_chunk_id: str = ""
    source_text: str = ""
    confidence: float = 0.0
    policy_metric_name: str = ""
    metric_semantic: str = ""
    evaluation_scope: str = ""
    aggregation_level: str = ""
    denominator_metric: str = ""
    calculator_code: str = ""
    source_document_id: str = ""
    source_valid_status: str = "active"
    source_effective_date: Any = None


@dataclass
class ServiceRequirement(RuleScope):
    rule_id: str = ""
    rule_name: str = ""
    rule_type: str = "service_requirement"
    condition_expr: str = "TRUE"
    service_component: str = ""
    requirement_mode: str = "required"
    service_level: str = ""
    minimum_capacity: Optional[float] = None
    unit: str = "none"
    authority_level: str = "unknown"
    legal_effect: str = "recommended"
    severity: str = "soft"
    weight: float = 1.0
    source_chunk_id: str = ""
    source_text: str = ""
    confidence: float = 0.0
    source_document_id: str = ""
    source_valid_status: str = "active"
    source_effective_date: Any = None


@dataclass
class PlanningConstraint(RuleScope):
    rule_id: str = ""
    rule_name: str = ""
    rule_type: str = "spatial"
    condition_expr: str = "TRUE"
    constraint_expr: str = ""
    authority_level: str = "unknown"
    legal_effect: str = "mandatory"
    severity: str = "hard"
    weight: float = 1.0
    source_chunk_id: str = ""
    source_text: str = ""
    confidence: float = 0.0
    scope_geom: Optional[Dict[str, Any]] = None


@dataclass
class PlanningPriority(RuleScope):
    rule_id: str = ""
    rule_name: str = ""
    rule_type: str = "area"
    condition_expr: str = "TRUE"
    priority: bool = True
    priority_expr: str = ""
    priority_weight: float = 1.0
    optimization_effect: str = "candidate_bonus"
    authority_level: str = "unknown"
    legal_effect: str = "recommended"
    severity: str = "soft"
    weight: float = 1.0
    source_chunk_id: str = ""
    source_text: str = ""
    confidence: float = 0.0
    scope_geom: Optional[Dict[str, Any]] = None


@dataclass
class ComplianceResult:
    hard_violations: List[RuleViolation] = field(default_factory=list)
    soft_violations: List[RuleViolation] = field(default_factory=list)
    compliance_score: float = 1.0
    land_suitability: float = 1.0
    penalty: float = 0.0
    explanation: str = ""
    missing_required_data: List[str] = field(default_factory=list)

    @property
    def feasible(self) -> bool:
        return not self.hard_violations


@dataclass
class EvaluationResult(ComplianceResult):
    metrics: Metrics = field(default_factory=Metrics)
    matched_rule_ids: List[str] = field(default_factory=list)
    # P2c：本次评价使用的空间参数口径（SpatialParams.to_dict()，含 provenance）
    spatial_params: Dict[str, Any] = field(default_factory=dict)
    # P2c：软规则罚项统一登记 {rule_id: penalty}——同一条规则在适宜性/候选排序/
    # 方案目标中只允许处罚一次，跨模块去重以此登记表为准
    soft_penalty_registry: Dict[str, float] = field(default_factory=dict)

    @property
    def applicability_matched_rules(self):
        return self.matched_rule_ids

    @property
    def unmet_conditional_rules(self):
        return []

    @property
    def unmet_service_component_rules(self):
        return []


def summarize_evaluation(evaluation: Any) -> Dict[str, Any]:
    """EvaluationResult → 精简 JSON 摘要（硬/软违规计数、合规分、参数口径）。

    engine（search_pareto 解登记）与 agents/tools 同源使用，避免两端口径漂移。
    """
    out: Dict[str, Any] = {}
    if evaluation is None:
        return out
    hard = getattr(evaluation, "hard_violations", None) or []
    soft = getattr(evaluation, "soft_violations", None) or []
    out["compliance_score"] = getattr(evaluation, "compliance_score", None)
    out["penalty"] = float(getattr(evaluation, "penalty", 0.0) or 0.0)
    out["hard_violation_count"] = len(hard)
    out["hard_violations"] = [
        {"rule_id": getattr(v, "rule_id", ""), "description": getattr(v, "description", "")}
        for v in hard[:5]
    ]
    out["soft_violation_count"] = len(soft)
    out["soft_penalty_registry"] = dict(getattr(evaluation, "soft_penalty_registry", {}) or {})
    out["spatial_params"] = dict(getattr(evaluation, "spatial_params", {}) or {})
    return out
