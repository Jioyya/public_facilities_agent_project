"""Minimal MARL environment coupled to the spatial optimizer."""
from typing import Dict

from trade_off.legacy_four_agent.benchmark.test_cases import TEST_CASES
from trade_off.legacy_four_agent.backend.spatial_engine import SpatialEngine
from trade_off.legacy_four_agent.marl.policies import ACTIONS
from trade_off.legacy_four_agent.marl.reward import STAKEHOLDER_AGENTS, rewards, stakeholder_satisfaction


class FacilityNegotiationEnv:
    def __init__(self, task_id: str, max_rounds: int = 5):
        self.task = self._find_task(task_id)
        self.max_rounds = max_rounds
        self.engine = SpatialEngine()
        self.current_round = 0
        self.weights = {
            "coverage": 0.4,
            "equity": 0.25,
            "elderly": 0.2,
            "compliance": 0.15,
        }
        self.soft_constraints = {
            "min_coverage": 0.70,
            "max_gini": 0.40,
            "min_elderly_coverage": 0.60,
        }
        self.state = {}

    def reset(self) -> Dict:
        self.current_round = 0
        self.state = self._optimize_state()
        return self.state

    def step(self, actions: Dict[str, str]):
        previous = self.state
        self.current_round += 1
        for action in actions.values():
            self._apply_action(action)
        self.state = self._optimize_state(previous_score=previous.get("score", 0))
        reward_values = rewards(self.state)
        done = self.current_round >= self.max_rounds or any(action == "ACCEPT_SCENARIO" for action in actions.values())
        return self.state, reward_values, done, {"actions": actions}

    def _optimize_state(self, previous_score: float = 0.0) -> Dict:
        result = self.engine.optimize_facility_locations(
            district=self.task.district,
            n_new=self.task.n_new,
            facility_type=self.task.facility_type,
            objective="balanced",
            constraints=self._optimizer_constraints(),
            algorithm="rules_nsga2",
        )
        evaluation = result.get("evaluation")
        metrics = result["metrics"]
        score = result.get("score", 0)
        state = {
            "coverage": metrics.coverage,
            "elderly_coverage": metrics.elderly_coverage,
            "gini": metrics.gini,
            "avg_travel_time": metrics.avg_travel_time,
            "avg_travel_time": metrics.avg_travel_time,
            "compliance_score": getattr(evaluation, "compliance_score", 1.0),
            "land_suitability": getattr(evaluation, "land_suitability", 1.0),
            "hard_violation_count": len(getattr(evaluation, "hard_violations", [])),
            "soft_violation_count": len(getattr(evaluation, "soft_violations", [])),
            "penalty": getattr(evaluation, "penalty", 0.0),
            "current_round": self.current_round,
            "improvement_delta": score - previous_score,
            "score": score,
        }
        for agent in STAKEHOLDER_AGENTS:
            state[f"{agent.split('_')[0]}_satisfaction"] = stakeholder_satisfaction(state, agent)
        return state

    def _apply_action(self, action: str):
        if action not in ACTIONS:
            return
        if action == "INCREASE_COVERAGE_WEIGHT":
            self.weights["coverage"] += 0.05
        elif action == "INCREASE_EQUITY_WEIGHT":
            self.weights["equity"] += 0.05
        elif action == "INCREASE_ELDERLY_WEIGHT":
            self.weights["elderly"] += 0.05
        elif action == "INCREASE_COMPLIANCE_WEIGHT":
            self.weights["compliance"] += 0.05
        elif action == "RELAX_COVERAGE_THRESHOLD":
            self.soft_constraints["min_coverage"] = max(0.50, self.soft_constraints["min_coverage"] - 0.03)
        elif action == "RELAX_GINI_THRESHOLD":
            self.soft_constraints["max_gini"] = min(0.60, self.soft_constraints["max_gini"] + 0.03)
        elif action == "RELAX_TRAVEL_TIME_THRESHOLD":
            self.soft_constraints["max_avg_travel_time"] = self.soft_constraints.get("max_avg_travel_time", 30) + 2

    def _optimizer_constraints(self) -> Dict:
        total = max(self.weights["coverage"] + self.weights["equity"] + self.weights["elderly"], 1e-9)
        compliance_tightening = max(0.0, self.weights["compliance"] - 0.15)
        return {
            **{
                **self.soft_constraints,
                "min_coverage": min(0.90, self.soft_constraints["min_coverage"] + compliance_tightening * 0.1),
                "max_gini": max(0.20, self.soft_constraints["max_gini"] - compliance_tightening * 0.1),
                "min_elderly_coverage": min(0.90, self.soft_constraints["min_elderly_coverage"] + compliance_tightening * 0.1),
            },
            "objective_weights": {
                "coverage": self.weights["coverage"] / total,
                "elderly_coverage": self.weights["elderly"] / total,
                "gini": self.weights["equity"] / total,
                "compliance": self.weights["compliance"],
            },
        }

    @staticmethod
    def _find_task(task_id: str):
        for task in TEST_CASES:
            if task.task_id == task_id:
                return task
        raise ValueError(f"Unknown task_id={task_id!r}")
