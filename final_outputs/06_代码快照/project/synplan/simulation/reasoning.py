"""居民、设施、规划三主体依据仿真事实提出可验证的下一轮行动。"""
from __future__ import annotations

import numpy as np

from .. import config
from ..agent_runtime import AgentCycle, project_tool_registry
from ..nl.llm_client import chat_tool_turn


def run_subject_council(ctx, selected: list[int], sim_result, r0, r1,
                        constraints, *, model=None,
                        candidate_capacity: float | None = None,
                        memories: list[dict] | None = None) -> dict:
    """只允许从实际未满足单元/实际设施负荷中选动作，不改变原始数据。"""
    if model is None:
        def model(messages: list[dict], tools: list[dict]) -> dict:
            return chat_tool_turn(messages, tools, config.LLM_PROPOSER,
                                  base_url=config.LLM_BASE_URL, model=config.LLM_MODEL,
                                  api_key=config.LLM_API_KEY)

    cols = list(range(ctx.n_exist)) + [ctx.n_exist + i for i in selected]
    dist = ctx.dist[:, cols]
    nearest = dist.min(axis=1) if dist.shape[1] else np.full(ctx.pop.size, np.inf)
    served = sim_result.served_share
    if served.size != ctx.pop.size:
        served = np.zeros_like(ctx.pop, dtype=float)
    unmet = (1.0 - served) * ctx.pop
    if ctx.radius_m is not None:
        unmet = unmet + (nearest > ctx.radius_m) * ctx.pop
    valid_cells = [int(i) for i in np.argsort(-unmet)[: min(30, len(unmet))]
                   if unmet[i] > 0]
    valid_facilities = [int(i) for i, (load, cap) in enumerate(
        zip(sim_result.loads, sim_result.capacities)) if cap > 0 and load > cap]
    observation = {
        "rounds": {"R0": {"coverage": r0.coverage, "overflow": r0.overflow_ratio},
                   "R1": {"coverage": r1.coverage, "effective_coverage": r1.effective_coverage,
                          "overflow": r1.overflow_ratio}},
        "radius_unmet": ctx.evaluate(selected).unmet_radius if ctx.radius_m else None,
        "radius_bound": constraints.max_unmet_radius,
        "candidate_cells": valid_cells,
        "overloaded_facilities": valid_facilities,
        "max_new_facilities": config.LOOP_N_NEW_CAP_R2,
    }

    observation["unmet_population"] = {
        str(i): round(float(unmet[i]), 2) for i in valid_cells}
    observation["load_ratio"] = {
        str(i): round(float(sim_result.loads[i] / sim_result.capacities[i]), 3)
        for i in valid_facilities}
    registry = project_tool_registry({**observation, "_eval_context": ctx,
                                      "_existing_capacities": sim_result.capacities[:ctx.n_exist],
                                      "_capacity": (float(candidate_capacity) if candidate_capacity is not None
                                                    else float(sim_result.capacities[-1])
                                                    if sim_result.capacities.size else 0.0),
                                      "_max_selected": config.LOOP_N_NEW_CAP_R2})
    roles = (
        ("居民主体", "调用 inspect_unserved（必要时 compare_rounds）后，按未满足人口从高到低选最多5个 cell_ids。最终 action 必须为 {priority_cells:[整数]}；如无人未满足则给空列表。"),
        ("设施主体", "调用 inspect_capacity 后，从工具返回的 facility_ids 中选择负荷率最高的最多5个。最终 action 必须为 {priority_facilities:[整数]}；如无超载则给空列表。"),
        ("规划主体", "调用 compare_rounds 并结合已观测的 radius_gap/负荷状态判断是否扩大搜索。最终 action 必须为 {expand:true或false,n_cap:整数}；n_cap 不得超过 max_new_facilities。"),
    )
    decisions: list[dict] = []
    for role, task in roles:
        allowed = {"居民主体": {"inspect_unserved", "compare_rounds", "simulate_plan"},
                   "设施主体": {"inspect_capacity", "inspect_unserved", "simulate_plan"},
                   "规划主体": {"inspect_unserved", "inspect_capacity",
                                "compare_rounds", "evaluate_plan", "simulate_plan"}}[role]
        def accept_final(final: dict) -> tuple[bool, str]:
            action = final["action"]
            if role == "居民主体":
                ids = action.get("priority_cells", [])
                if not isinstance(ids, list) or any(type(i) is not int or i not in valid_cells for i in ids):
                    return False, "priority_cells 必须来自工具报告的网格列表"
            elif role == "设施主体":
                ids = action.get("priority_facilities", [])
                if not isinstance(ids, list) or any(type(i) is not int or i not in valid_facilities for i in ids):
                    return False, "priority_facilities 必须来自超载设施列表"
            else:
                if type(action.get("expand")) is not bool:
                    return False, "expand 必须为布尔值"
                if type(action.get("n_cap")) is not int:
                    return False, "n_cap 必须为整数"
            return True, ""

        decision = AgentCycle(model, registry,
                              max_turns=config.AGENT_MAX_TURNS,
                              max_tool_calls=config.AGENT_MAX_TOOL_CALLS).run(
            role, task, {**observation, "prior_actions": [d["action"] for d in decisions]},
            memories=memories, allowed_tools=allowed, accept_final=accept_final)
        decisions.append({"role": role, "action": decision.action,
                          "events": decision.events})

    resident = decisions[0]["action"]
    facility = decisions[1]["action"]
    planner = decisions[2]["action"]
    priority_cells = [i for i in resident.get("priority_cells", [])
                      if type(i) is int and i in valid_cells][:20]
    priority_facilities = [i for i in facility.get("priority_facilities", [])
                           if type(i) is int and i in valid_facilities][:10]
    cap_requested = planner.get("n_cap", config.LOOP_N_NEW_CAP_R2)
    n_cap = max(config.N_NEW_CAP, min(config.LOOP_N_NEW_CAP_R2,
                                    cap_requested if type(cap_requested) is int
                                    else config.LOOP_N_NEW_CAP_R2))
    radius_gap = (observation["radius_unmet"] is not None and
                  constraints.max_unmet_radius is not None and
                  observation["radius_unmet"] > constraints.max_unmet_radius + 1e-9)
    expand = bool(planner.get("expand") is True and (radius_gap or valid_facilities))
    return {"expand": expand, "n_cap": n_cap,
            "priority_cells": priority_cells,
            "priority_facilities": priority_facilities,
            "audit": decisions}
