"""七个角色共用的只读计算工具注册表；数据由当前街道任务绑定。"""
from __future__ import annotations

from .cycle import ToolRegistry


def project_tool_registry(context: dict) -> ToolRegistry:
    registry = ToolRegistry()

    def inspect_rules(args: dict) -> dict:
        metric = str(args.get("metric", ""))
        clauses = context.get("clause_pack") or []
        rows = [c for c in clauses if not metric or metric in str(c.get("metric_name", ""))]
        return {"rules": rows[:8],
                "known_rule_ids": context.get("known_rule_ids") or [],
                "negotiable": context.get("negotiable") or {}}

    registry.register("inspect_rules", "查询本类型已绑定规则及可谈区间", inspect_rules,
                      {"type": "object", "properties": {
                          "metric": {"type": "string", "description": "可选指标名"}},
                       "additionalProperties": False})
    registry.register("inspect_probe", "读取候选探针和诊断指标", lambda _args: {
        "probe": context.get("probe") or {},
        "diagnosis": context.get("diagnosis") or {},
        "radius": context.get("radius"),
        "negotiable": context.get("negotiable") or {}})
    registry.register("inspect_unserved", "计算未满足人口最多的网格单元", lambda _args: {
        "cell_ids": context.get("candidate_cells") or [],
        "unmet_population": context.get("unmet_population") or {}})
    registry.register("inspect_capacity", "计算超载设施及其负荷率", lambda _args: {
        "facility_ids": context.get("overloaded_facilities") or [],
        "load_ratio": context.get("load_ratio") or {}})
    registry.register("compare_rounds", "比较 R0 与 R1 的实际仿真结果", lambda _args: {
        "rounds": context.get("rounds") or {},
        "radius_unmet": context.get("radius_unmet"),
        "radius_bound": context.get("radius_bound")})

    def selected_indices(args: dict) -> list[int]:
        ctx = context.get("_eval_context")
        selected = args.get("selected", [])
        if ctx is None or not isinstance(selected, list) or len(selected) > context.get("_max_selected", 0):
            raise ValueError("候选组合无效或超过设施数量上限")
        if any(type(i) is not int or not 0 <= i < ctx.n_candidates for i in selected):
            raise ValueError("候选点索引超出当前候选池")
        if len(set(selected)) != len(selected):
            raise ValueError("候选点索引重复")
        return selected

    def evaluate_plan(args: dict) -> dict:
        result = context["_eval_context"].evaluate(selected_indices(args))
        return {"coverage": result.coverage,
                "gini": result.accessibility_gini,
                "vulnerable_coverage": result.vulnerable_coverage,
                "travel_min": result.avg_travel_time_min,
                "unmet_radius": result.unmet_radius}

    def simulate_plan(args: dict) -> dict:
        import numpy as np
        from ..simulation.resident_agent import ResidentSimulator

        ctx = context["_eval_context"]
        selected = selected_indices(args)
        columns = list(range(ctx.n_exist)) + [ctx.n_exist + i for i in selected]
        existing = np.asarray(context.get("_existing_capacities", []), dtype=float)
        if len(existing) != ctx.n_exist:
            raise ValueError("现有设施容量与设施数量不一致")
        capacities = np.concatenate([existing, np.full(len(selected), float(context["_capacity"]))])
        result = ResidentSimulator(ctx.dist[:, columns], ctx.pop,
                                   ctx.catchment_m, capacities).simulate()
        return {"effective_coverage": result.effective_coverage,
                "overflow_ratio": result.overflow_ratio,
                "assigned_travel_min": result.avg_assigned_travel_min}

    plan_args = {"type": "object", "properties": {
        "selected": {"type": "array", "items": {"type": "integer"},
                     "description": "当前候选池中的点位索引"}},
        "required": ["selected"], "additionalProperties": False}
    registry.register("evaluate_plan", "计算指定候选点组合的 C/G/V/T 与半径外人口占比",
                      evaluate_plan, plan_args)
    registry.register("simulate_plan", "计算指定候选点组合的容量配给、有效覆盖与溢出",
                      simulate_plan, plan_args)
    return registry
