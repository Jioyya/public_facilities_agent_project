"""Structured actions used by stakeholder agents and MARL policies."""
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict


class ActionType(str, Enum):
    PROPOSE_PREFERENCE = "PROPOSE_PREFERENCE"
    REQUEST_EVALUATION = "REQUEST_EVALUATION"
    CRITIQUE_SCENARIO = "CRITIQUE_SCENARIO"
    COMPARE_SCENARIOS = "COMPARE_SCENARIOS"
    REFLECT = "REFLECT"
    REVISE_PREFERENCE = "REVISE_PREFERENCE"
    ACCEPT = "ACCEPT"
    REJECT = "REJECT"
    REQUEST_REOPTIMIZATION = "REQUEST_REOPTIMIZATION"


@dataclass
class AgentAction:
    agent_name: str
    action_type: ActionType
    target_scenario: str = ""
    evidence: Dict[str, Any] = field(default_factory=dict)
    recommendation: Dict[str, Any] = field(default_factory=dict)
    rationale: str = ""


# ===== P5: 结构化协商动作（PLAN.md §P5） =====

class StructuredActionType(str, Enum):
    """结构化动作类型：接受/拒绝/修改软目标/修改偏好/建议位置替换/请求重新优化。"""
    ACCEPT = "accept"
    REJECT = "reject"
    MODIFY_SOFT_TARGET = "modify_soft_target"
    MODIFY_PREFERENCE = "modify_preference"
    SUGGEST_SITE_REPLACEMENT = "suggest_site_replacement"
    REQUEST_REOPTIMIZATION = "request_reoptimization"


# Agent 不能做的事（PLAN.md §P5 硬边界）
FORBIDDEN_OPERATIONS = (
    "modify_n_new",              # 修改新增设施数量
    "delete_all_candidates",     # 永久删除合法候选全集
    "relax_hard_constraint",     # 放松政策硬约束
)


@dataclass
class StructuredAction:
    """结构化协商动作对象。

    - agent_id / scenario_id / version: 动作针对的方案版本（版本过期=拒绝）；
    - evidence_id: 证据引用（黑板 event_index 中的 evt_N，缺失=拒绝）；
    - soft_target: {metric: {operator, value}}——仅软目标，不得触碰硬约束；
    - preference_weights: 目标权重偏好 {coverage, elderly_coverage, gini}；
    - site_replacement: {"remove_index": int, "add_site": {lon, lat}}——1:1 替换，不改 n_new。
    """
    agent_id: str
    action_type: StructuredActionType
    scenario_id: str = ""
    version: int = 0
    evidence_id: str = ""
    rationale: str = ""
    soft_target: Dict[str, Any] = field(default_factory=dict)
    preference_weights: Dict[str, float] = field(default_factory=dict)
    site_replacement: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "action_type": self.action_type.value if isinstance(self.action_type, StructuredActionType) else str(self.action_type),
            "scenario_id": self.scenario_id,
            "version": self.version,
            "evidence_id": self.evidence_id,
            "rationale": self.rationale,
            "soft_target": self.soft_target,
            "preference_weights": self.preference_weights,
            "site_replacement": self.site_replacement,
        }

    @staticmethod
    def from_dict(raw: Dict[str, Any]) -> "StructuredAction":
        return StructuredAction(
            agent_id=str(raw.get("agent_id", "")),
            action_type=StructuredActionType(str(raw.get("action_type", ""))),
            scenario_id=str(raw.get("scenario_id", "")),
            version=int(raw.get("version", 0)),
            evidence_id=str(raw.get("evidence_id", "")),
            rationale=str(raw.get("rationale", "")),
            soft_target=dict(raw.get("soft_target", {}) or {}),
            preference_weights=dict(raw.get("preference_weights", {}) or {}),
            site_replacement=dict(raw.get("site_replacement", {}) or {}),
        )
