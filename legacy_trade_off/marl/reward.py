"""Reward functions for negotiation-strategy MARL."""
from typing import Dict


STAKEHOLDER_AGENTS = [
    "planning_authority",
    "health_service",
    "community_governance",
    "resident_representative",
    "mediator",
]


def stakeholder_satisfaction(state: Dict, agent: str) -> float:
    coverage = float(state.get("coverage", 0))
    elderly = float(state.get("elderly_coverage", 0))
    gini = float(state.get("gini", 1))
    travel = float(state.get("avg_travel_time", 30))
    compliance = float(state.get("compliance_score", 0))
    if agent == "planning_authority":
        return compliance
    if agent == "health_service":
        return 0.7 * coverage + 0.3 * compliance
    if agent == "community_governance":
        return 0.5 * coverage + 0.5 * max(0, 1 - gini)
    if agent == "resident_representative":
        return 0.6 * elderly + 0.4 * max(0, 1 - travel / 30)
    return 0.25 * coverage + 0.25 * elderly + 0.25 * max(0, 1 - gini) + 0.25 * compliance


def rewards(state: Dict, alpha: float = 0.6, beta: float = 0.4) -> Dict[str, float]:
    hard_penalty = float(state.get("hard_violation_count", 0)) * 2.0
    soft_penalty = float(state.get("soft_violation_count", 0)) * 0.2
    round_penalty = float(state.get("current_round", 0)) * 0.02
    mean_satisfaction = sum(stakeholder_satisfaction(state, agent) for agent in STAKEHOLDER_AGENTS) / len(STAKEHOLDER_AGENTS)
    global_reward = (
        float(state.get("improvement_delta", 0))
        + float(state.get("compliance_score", 0))
        + mean_satisfaction
        - hard_penalty
        - soft_penalty
        - round_penalty
    )
    return {
        agent: alpha * stakeholder_satisfaction(state, agent) + beta * global_reward
        for agent in STAKEHOLDER_AGENTS
    }
