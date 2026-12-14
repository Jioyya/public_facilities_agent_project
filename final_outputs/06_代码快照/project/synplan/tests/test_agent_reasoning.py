"""原生 function calling 多步循环的离线测试。"""
import json
import unittest
from types import SimpleNamespace

import numpy as np

from synplan.agent_runtime import AgentCycle, ToolRegistry, project_tool_registry
from synplan.agents4d.reasoning import run_value_council
from synplan.optimization.evaluator import EvalContext
from synplan.simulation.reasoning import run_subject_council


def call(name, number):
    return {"role": "assistant", "content": None, "tool_calls": [{
        "id": f"call_{number}", "type": "function",
        "function": {"name": name, "arguments": "{}"}}]}


def final(action=None):
    return {"role": "assistant", "content": json.dumps({
        "assessment": "supported", "reason": "已核对工具结果", "action": action or {}})}


class AgentReasoningTests(unittest.TestCase):
    def test_model_can_call_multiple_tools_before_final(self):
        registry = ToolRegistry()
        registry.register("first", "第一项", lambda _: {"value": 1})
        registry.register("second", "第二项", lambda _: {"value": 2})
        seen = []
        responses = [call("first", 1), call("second", 2), final({"value": 2})]

        def model(messages, schemas):
            seen.append((list(messages), [s["function"]["name"] for s in schemas]))
            return responses.pop(0)

        decision = AgentCycle(model, registry).run(
            "规划主体", "比较两项", {}, allowed_tools={"first", "second"})
        self.assertEqual(decision.action["value"], 2)
        self.assertEqual(len([e for e in decision.events if e["phase"] == "tool"]), 2)
        self.assertEqual(seen[2][0][-1]["role"], "tool")
        self.assertEqual(json.loads(seen[2][0][-1]["content"]), {"value": 2})

    def test_unauthorized_tool_is_rejected_then_model_can_revise(self):
        registry = ToolRegistry()
        registry.register("inspect", "核查", lambda _: {"ok": True})
        responses = [call("execute_sql", 1), call("inspect", 2), final()]
        decision = AgentCycle(lambda _m, _t: responses.pop(0), registry).run(
            "设施主体", "核查", {}, allowed_tools={"inspect"})
        self.assertEqual([e["phase"] for e in decision.events].count("tool_rejected"), 1)
        self.assertEqual(decision.tool_name, "inspect")

    def test_rejected_final_requires_more_evidence(self):
        registry = ToolRegistry()
        registry.register("inspect", "核查", lambda _: {"ok": True})
        responses = [call("inspect", 1), final({"value": -1}),
                     call("inspect", 2), final({"value": 1})]
        decision = AgentCycle(lambda _m, _t: responses.pop(0), registry).run(
            "规划主体", "核查", {}, allowed_tools={"inspect"},
            accept_final=lambda x: (x["action"].get("value", 0) > 0, "数值必须为正"))
        self.assertEqual(decision.action["value"], 1)
        self.assertIn("final_rejected", [e["phase"] for e in decision.events])

    def test_call_budget_stops_unbounded_loop(self):
        registry = ToolRegistry()
        registry.register("inspect", "核查", lambda _: 1)
        with self.assertRaisesRegex(RuntimeError, "超过工具调用上限"):
            AgentCycle(lambda _m, _t: call("inspect", 1), registry,
                       max_tool_calls=2).run("规划主体", "核查", {},
                                             allowed_tools={"inspect"})

    def test_shared_plan_tools_compute_and_validate_indices(self):
        ctx = EvalContext(cell_lon=np.array([0.0]), cell_lat=np.array([0.0]),
                          fac_lon=np.array([0.001]), fac_lat=np.array([0.0]),
                          pop=np.array([10.]), vulnerable=np.array([5.]),
                          catchment_m=1000., n_exist=0)
        registry = project_tool_registry({"_eval_context": ctx,
                                          "_capacity": 20., "_max_selected": 1})
        evaluated = registry.execute("evaluate_plan", {"selected": [0]},
                                     {"evaluate_plan"})
        simulated = registry.execute("simulate_plan", {"selected": [0]},
                                     {"simulate_plan"})
        self.assertGreater(evaluated["coverage"], 0)
        self.assertGreater(simulated["effective_coverage"], 0)
        with self.assertRaisesRegex(ValueError, "索引超出"):
            registry.execute("evaluate_plan", {"selected": [5]},
                             {"evaluate_plan"})

    def test_value_roles_reject_fabricated_rule_and_revise(self):
        role_turns = {}

        def model(messages, schemas):
            role = messages[0]["content"].split("。", 1)[0]
            n = role_turns.get(role, 0)
            role_turns[role] = n + 1
            if n == 0:
                return call(schemas[0]["function"]["name"], n)
            if "支撑能力" in role and n == 1:
                return final({"proposal": {"metric": "coverage", "value": 0.8,
                                           "rule_id": "FAKE"}})
            if "支撑能力" in role and n == 2:
                return call("inspect_rules", n)
            return final()

        proposals, audit = run_value_council(
            {"clause_pack": [{"rule_id": "REAL"}]}, model=model)
        self.assertEqual(proposals, [])
        self.assertEqual(len(audit), 4)
        self.assertIn("final_rejected", [e["phase"] for e in audit[2]["events"]])

    def test_subject_actions_derive_from_registered_tools(self):
        actions = {"居民主体": {"priority_cells": [1]},
                   "设施主体": {"priority_facilities": [0]},
                   "规划主体": {"expand": True, "n_cap": 999}}
        turns = {}

        def model(messages, schemas):
            role = next(k for k in actions if k in messages[0]["content"])
            n = turns.get(role, 0)
            turns[role] = n + 1
            if n == 0:
                return call(schemas[0]["function"]["name"], n)
            return final(actions[role])

        ctx = SimpleNamespace(n_exist=1, dist=np.array([[100.], [900.]]),
                              pop=np.array([10., 20.]), radius_m=500.,
                              evaluate=lambda _: SimpleNamespace(unmet_radius=0.5))
        sim = SimpleNamespace(served_share=np.array([0.5, 0.]),
                              loads=np.array([15.]), capacities=np.array([10.]))
        r0 = SimpleNamespace(coverage=0.4, overflow_ratio=0.1)
        r1 = SimpleNamespace(coverage=0.5, effective_coverage=0.3,
                             overflow_ratio=0.2)
        result = run_subject_council(
            ctx, [], sim, r0, r1, SimpleNamespace(max_unmet_radius=0.2), model=model)
        self.assertTrue(result["expand"])
        self.assertEqual(result["priority_cells"], [1])
        self.assertEqual(result["priority_facilities"], [0])


if __name__ == "__main__":
    unittest.main()
