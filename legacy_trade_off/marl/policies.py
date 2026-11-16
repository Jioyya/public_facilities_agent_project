"""MARL policy baselines for negotiation actions."""
import json
import random
from collections import defaultdict
from typing import Dict

from trade_off.legacy_four_agent.marl.state_encoder import discretize_state


ACTIONS = [
    "KEEP",
    "INCREASE_COVERAGE_WEIGHT",
    "INCREASE_EQUITY_WEIGHT",
    "INCREASE_ELDERLY_WEIGHT",
    "INCREASE_COMPLIANCE_WEIGHT",
    "RELAX_COVERAGE_THRESHOLD",
    "RELAX_GINI_THRESHOLD",
    "RELAX_TRAVEL_TIME_THRESHOLD",
    "REQUEST_REOPTIMIZATION",
    "ACCEPT_SCENARIO",
    "REJECT_SCENARIO",
]


class RuleBasedPolicy:
    def act(self, state: Dict, agent: str) -> str:
        if state.get("hard_violation_count", 0) > 0:
            return "REQUEST_REOPTIMIZATION"
        if agent == "planning_authority" and state.get("compliance_score", 1) < 0.8:
            return "INCREASE_COMPLIANCE_WEIGHT"
        if agent == "health_service" and state.get("coverage", 0) < 0.75:
            return "INCREASE_COVERAGE_WEIGHT"
        if agent == "resident_representative" and state.get("elderly_coverage", 0) < 0.7:
            return "INCREASE_ELDERLY_WEIGHT"
        if state.get("soft_violation_count", 0) == 0:
            return "ACCEPT_SCENARIO"
        return "REQUEST_REOPTIMIZATION"


class IndependentQLearningPolicy:
    def __init__(self, epsilon: float = 0.2, learning_rate: float = 0.1, discount: float = 0.9):
        self.epsilon = epsilon
        self.learning_rate = learning_rate
        self.discount = discount
        self.q_values = defaultdict(lambda: {action: 0.0 for action in ACTIONS})

    def act(self, state: Dict, agent: str) -> str:
        key = (agent, discretize_state(state))
        if random.random() < self.epsilon:
            return random.choice(ACTIONS)
        values = self.q_values[key]
        return max(values, key=values.get)

    def update(self, agent: str, state: Dict, action: str, reward: float, next_state: Dict):
        key = (agent, discretize_state(state))
        next_key = (agent, discretize_state(next_state))
        old_value = self.q_values[key][action]
        next_best = max(self.q_values[next_key].values())
        self.q_values[key][action] = old_value + self.learning_rate * (
            reward + self.discount * next_best - old_value
        )

    def save(self, path: str):
        serializable = {
            f"{agent}|{state}": values for (agent, state), values in self.q_values.items()
        }
        with open(path, "w", encoding="utf-8") as file:
            json.dump(serializable, file, ensure_ascii=False, indent=2)


class CentralizedCriticStub:
    """Placeholder for CTDE/MAPPO-style future integration."""

    def act(self, state: Dict, agent: str) -> str:
        return RuleBasedPolicy().act(state, agent)
