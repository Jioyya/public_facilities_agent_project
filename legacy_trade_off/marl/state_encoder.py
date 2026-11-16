"""State encoder for facility negotiation MARL."""
from typing import Any, Dict, List


STATE_KEYS = [
    "coverage",
    "elderly_coverage",
    "gini",
    "avg_travel_time",
    "compliance_score",
    "land_suitability",
    "hard_violation_count",
    "soft_violation_count",
    "penalty",
    "planning_satisfaction",
    "health_satisfaction",
    "community_satisfaction",
    "resident_satisfaction",
    "current_round",
    "improvement_delta",
]


def encode_state(state: Dict[str, Any]) -> List[float]:
    return [float(state.get(key, 0.0) or 0.0) for key in STATE_KEYS]


def discretize_state(state: Dict[str, Any]) -> tuple:
    encoded = encode_state(state)
    return tuple(round(value, 1) for value in encoded)
