"""规则→优化约束合并（母本：backend/spatial_engine.py `_merge_approved_rule_constraints`
L1685-1860，语义逐条移植到 synplan RuntimeRuleProvider）。

1. 出行硬界自适应：effective = max(15, 现状×0.95)；merged = min(现有, effective)
2. 软约束：optimizer_scenario_constraint 阶段绑定优先；无绑定→诊断相对目标
   （coverage ≥ cov+gap×0.5 且至少 +0.02；gini ≤ max(g×0.9, 0.3)；
   vulnerable ≥ (1-gap)+gap×0.3 且至少 +0.02，source=diagnostic_relative）
3. 松弛转硬（v4.6-fix）：min_coverage=soft×0.95；max_gini=soft×1.05；
   min_vulnerable=soft×0.95 —— 使 Rules+NSGA-II 真正向规则目标优化
4. 规则优先级偏移：rules_priorities（priority=TRUE 且 candidate_bonus）按类型
   匹配 → weight × level_base（severity 缺省 medium）计入 coverage 轴偏移，
   总偏移封顶 +0.25（hx 库实际 schema 适配，见函数内注释）
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .. import config
from ..knowledge.runtime_provider import RuntimeRuleProvider

OPTIMIZER_STAGE = "optimizer_scenario_constraint"

_TRAVEL_TIME_REFERENCE_DEFAULT = 15.0
_LEVEL_MAP = {"low": 0.02, "medium": 0.04, "high": 0.06, "critical": 0.08}


@dataclass
class RuleConstraints:
    """合并后的优化约束集（供 fitness/nsga2 消费）。"""

    max_avg_travel_time: float = _TRAVEL_TIME_REFERENCE_DEFAULT
    travel_time_hard: bool = False
    mandatory_bounds: dict = field(default_factory=dict)
    min_coverage: float = 0.0
    max_gini: float = 1.0
    min_vulnerable: float = 0.0
    max_unmet_radius: float | None = None   # 半径锚界（None=通道关，violation 跳过该项）
    rule_soft_constraints: dict = field(default_factory=dict)
    rule_priority_offsets: dict = field(default_factory=lambda: {
        "coverage": 0.0, "vulnerable": 0.0, "gini": 0.0})
    audit: list[dict] = field(default_factory=list)

    def violation(self, coverage: float, gini: float, vulnerable: float,
                  unmet_radius: float = 0.0,
                  avg_travel_time: float | None = None) -> float:
        """约束违反量（正值=违反；0=可行）。unmet_radius 仅半径通道开启时计入。"""
        v = max(0.0, self.min_coverage - coverage) \
          + max(0.0, gini - self.max_gini) \
          + max(0.0, self.min_vulnerable - vulnerable)
        if self.max_unmet_radius is not None:
            v += max(0.0, unmet_radius - self.max_unmet_radius)
        if self.travel_time_hard and avg_travel_time is not None:
            v += max(0.0, float(avg_travel_time) - self.max_avg_travel_time)
        return v

    @property
    def has_rules(self) -> bool:
        return (bool(self.rule_soft_constraints) or self.max_unmet_radius is not None
                or self.travel_time_hard)


def _baseline_gap_value(metric: str, diag: dict) -> float | None:
    """诊断相对软约束（v4.6-fix 兜底，语义照抄冻结包）。"""
    cov_rate = float(diag.get("coverage_rate") or 0.0)
    cov_gap = float(diag.get("access_gap") or 0.0)
    vul_gap = float(diag.get("quality_gap") or 0.0)
    gini_val = float(diag.get("accessibility_gini") or 0.5)
    if metric == "coverage":
        return round(max(cov_rate + cov_gap * 0.5, cov_rate + 0.02), 4)
    if metric == "accessibility_gini":
        return round(max(gini_val * 0.9, 0.3), 4)
    if metric in ("elderly_coverage", "child_coverage"):
        vul_rate = max(1.0 - vul_gap, 0.0)
        return round(max(vul_rate + vul_gap * 0.3, vul_rate + 0.02), 4)
    return None


def merge_approved_rule_constraints(
    client,
    facility_type: str,
    street: str,
    diag: dict,
    baseline_travel_min: float,
    vulnerable_metric: str = "elderly_coverage",
) -> RuleConstraints:
    """合并规则硬/软约束与优先级偏移（严格隔离：synplan provider 自实现）。"""
    provider = RuntimeRuleProvider(client, strict=False)
    merged = RuleConstraints()
    vulnerable_metrics = ("elderly_coverage", "child_coverage")

    # -- 1. 仅将 mandatory+hard 的适用出行条款作为硬界 -----------------------
    resolved_t = provider.resolve_metric(facility_type, "access_time", OPTIMIZER_STAGE, street)
    is_hard_travel_rule = (
        resolved_t.standard_value is not None
        and resolved_t.disambiguation != "no_candidate"
        and resolved_t.legal_effect == "mandatory"
        and resolved_t.severity == "hard"
    )
    if is_hard_travel_rule:
        merged.max_avg_travel_time = float(resolved_t.standard_value)
        merged.travel_time_hard = True
        merged.audit.append({
            "metric": "access_time", "target": "max_avg_travel_time",
            "value": float(resolved_t.standard_value), "source": resolved_t.source,
            "rule_id": resolved_t.source_rule_id or None,
        })
    else:
        merged.max_avg_travel_time = _TRAVEL_TIME_REFERENCE_DEFAULT
        if resolved_t.standard_value is not None:
            merged.audit.append({
                "metric": "access_time", "target": "objective_only",
                "value": float(resolved_t.standard_value), "source": resolved_t.source,
                "legal_effect": resolved_t.legal_effect, "severity": resolved_t.severity,
                "rule_id": resolved_t.source_rule_id or None,
            })

    # -- 2. 软约束（规则绑定优先，诊断相对兜底） ------------------------------
    soft_metric_map = {
        "coverage": ("coverage_min", "lower"),
        "accessibility_gini": ("gini_max", "upper"),
        vulnerable_metric: ("vulnerable_min", "lower"),
    }
    for metric, (target, bound) in soft_metric_map.items():
        resolved = provider.resolve_metric(facility_type, metric, OPTIMIZER_STAGE, street)
        value = None
        source = ""
        rule_id = None
        if resolved.standard_value is not None and resolved.disambiguation != "no_candidate":
            value = float(resolved.standard_value)
            source = resolved.source
            rule_id = resolved.source_rule_id or None
            if resolved.legal_effect == "mandatory" and resolved.severity == "hard":
                merged.mandatory_bounds[metric] = {"value": value, "direction": bound,
                                                   "rule_id": rule_id}
        else:
            value = _baseline_gap_value(metric, diag)
            source = "diagnostic_relative"
        if value is None:
            continue
        key = {"coverage_min": "min_coverage", "gini_max": "max_gini",
               "vulnerable_min": "min_vulnerable"}[target]
        merged.rule_soft_constraints[key] = value
        merged.rule_soft_constraints[f"{key}_source"] = source
        merged.audit.append({"metric": metric, "target": key, "value": value, "source": source,
                             "rule_id": rule_id})

    # -- 3. 松弛转硬（v4.6-fix） ---------------------------------------------
    soft = merged.rule_soft_constraints
    if "min_coverage" in soft:
        merged.min_coverage = max(merged.min_coverage, soft["min_coverage"] * config.RULE_HARD_MARGIN)
    if "max_gini" in soft:
        merged.max_gini = min(merged.max_gini, soft["max_gini"] * config.RULE_HARD_MARGIN_GINI)
    if "min_vulnerable" in soft:
        merged.min_vulnerable = max(merged.min_vulnerable,
                                    soft["min_vulnerable"] * config.RULE_HARD_MARGIN)

    # -- 4. 规则优先级偏移（hx schema 适配版） --------------------------------
    # 冻结包假设 priority_expr="metric:level" 字符串；hx 库实际 schema 为
    # priority(bool)/priority_weight(float)/optimization_effect('candidate_bonus')/
    # type_level2,type_level3 数组。适配：类型匹配的 priority 规则以
    # weight × level_base(severity 缺省 medium=0.04) 计入 coverage 轴偏移，
    # 封顶 PRIORITY_OFFSET_CAP。
    offsets = merged.rule_priority_offsets
    from ..knowledge.runtime_provider import type_matches

    try:
        rows = client.query(
            "SELECT rule_id, priority_weight, severity, type_level2, type_level3 "
            "FROM knowledge.rules_priorities "
            "WHERE active = TRUE AND priority = TRUE "
            "AND optimization_effect = 'candidate_bonus'"
        )
        n_applied = 0
        for row in rows:
            l2 = row.get("type_level2") or []
            l3 = row.get("type_level3") or []
            if not type_matches(facility_type, l2, l3):
                continue
            weight = float(row.get("priority_weight") or 1.0)
            base = _LEVEL_MAP.get((row.get("severity") or "medium").lower(),
                                  _LEVEL_MAP["medium"])
            offsets["coverage"] += weight * base
            n_applied += 1
        for k in offsets:
            offsets[k] = min(offsets[k], config.PRIORITY_OFFSET_CAP)
        if n_applied:
            merged.audit.append({
                "metric": "rules_priorities", "target": "priority_offsets",
                "value": {k: round(v, 4) for k, v in offsets.items()},
                "source": "rule_priorities", "rule_id": f"{n_applied}_rules_applied",
            })
    except Exception:  # noqa: BLE001  规则优先级缺表时不阻断优化
        pass

    # 消费 provider 消歧审计（紧凑留痕，剔除大字段 candidates）
    for row in provider.flush_audit():
        merged.audit.append({k: v for k, v in row.items() if k != "candidates"})
    return merged


def rule_weighted_score(res, constraints: RuleConstraints) -> float:
    """规则加权适应度标量（NSGA-II 解的排序用）：三轴缺口加权 + 优先级偏移调权。"""
    off = constraints.rule_priority_offsets
    w_cov = 1.0 + off.get("coverage", 0.0)
    w_vul = 1.0 + off.get("vulnerable", 0.0)
    w_gini = 1.0 + off.get("gini", 0.0)
    cov_deficit = max(0.0, constraints.min_coverage - res.coverage) \
        if constraints.min_coverage > 0 else (1.0 - res.coverage)
    gini_excess = max(0.0, res.accessibility_gini - constraints.max_gini) \
        if constraints.max_gini < 1.0 else res.accessibility_gini
    vul_deficit = max(0.0, constraints.min_vulnerable - res.vulnerable_coverage) \
        if constraints.min_vulnerable > 0 else (1.0 - res.vulnerable_coverage)
    return -(w_cov * cov_deficit) - (w_gini * gini_excess) - (w_vul * vul_deficit)
