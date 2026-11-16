"""agents/tools.py — P4 受控工具集合（固定 7 个，PLAN.md §P4）。

设计要点：
- 全部是对既有引擎方法的薄封装，**不新增空间计算**；指标一律以工具返回为准，
  Agent 不得凭记忆/编造数值作证据。
- dispatch_tool(name, args, ctx) 是唯一分发入口：参数不合法返回 {"error": ...}
  工具错误（允许循环中一次修正），不再调用引擎。
- request_spatial_search 由协调者统一调度，计入全任务预算（ctx.spatial_search_used），
  预算耗尽返回错误——不允许 Agent 无限触发空间优化。
- 比较已有方案 / 调整偏好后方案重排 只对**已有评价档案**重排，显式区别于重新空间优化。
"""
import json
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

# 工具调用预算（PLAN.md §P4）：每 Agent 每轮最多 4 次、任务最多 5 轮
MAX_TOOL_CALLS_PER_ROUND = 4
MAX_ROUNDS = 5
# 全任务受控空间搜索预算（协调者调度口径）
MAX_SPATIAL_SEARCH_PER_TASK = 3


# ===== 工具上下文 =====

@dataclass
class ToolContext:
    """工具执行上下文：引擎、黑板、评价档案与预算计数器。"""
    engine: Any                                   # SpatialEngine
    blackboard: Any = None                        # DecisionBlackboard（可后置注入）
    spatial_search_used: int = 0                  # 全任务空间搜索已用次数
    max_spatial_search: int = MAX_SPATIAL_SEARCH_PER_TASK
    # 已评价方案档案：plan_id -> {"metrics": {coverage/gini/elderly_coverage/avg_travel_time}, "sites": [...], "evaluation": {...}}
    plan_archive: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    # 规则检索缓存：key=(facility_type, district) -> rules 列表
    _rules_cache: Dict[Any, List[Dict[str, Any]]] = field(default_factory=dict)

    def register_plan(self, plan_id: str, metrics: Dict[str, float], sites=None, evaluation=None) -> None:
        """把一个已评价方案登记进档案（评价数据必须来自 evaluate_plan 的真实结果）。"""
        self.plan_archive[str(plan_id)] = {
            "metrics": dict(metrics),
            "sites": list(sites or []),
            "evaluation": evaluation or {},
        }


# 软目标 (metric, operator) → search_pareto 约束键（_extract_constraints 同族口径）
_SOFT_TARGET_CONSTRAINT_KEYS = {
    ("coverage", ">="): "min_coverage",
    ("gini", "<="): "max_accessibility_gini",
    ("accessibility_gini", "<="): "max_accessibility_gini",
    ("elderly_coverage", ">="): "min_elderly_coverage",
    ("avg_travel_time", "<="): "max_avg_travel_time",
}


def _soft_targets_to_constraints(soft_targets: Any) -> Dict[str, float]:
    """{metric: {operator, value}} 软目标 → 搜索约束 dict；未知指标/方向忽略并留痕。"""
    out: Dict[str, float] = {}
    for metric, spec in (soft_targets or {}).items():
        if not isinstance(spec, dict):
            continue
        key = _SOFT_TARGET_CONSTRAINT_KEYS.get((str(metric), str(spec.get("operator"))))
        if key is None or spec.get("value") is None:
            continue
        try:
            value = float(spec["value"])
        except (TypeError, ValueError):
            continue
        out[key] = min(value, out[key]) if key in out else value  # 同键取更严格
    return out


# ===== OpenAI function calling 工具注册表 =====

TOOL_SPECS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "query_status_quo",
            "description": "查询街道现状与数据完整性：总人口/老年人口、现有设施、当前覆盖率/Gini/老年覆盖率/平均出行时间。",
            "parameters": {
                "type": "object",
                "properties": {
                    "district": {"type": "string", "description": "街道名称"},
                    "facility_type": {"type": "string", "description": "设施类型，默认 community_health"},
                },
                "required": ["district"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_applicable_rules",
            "description": "检索该街道/设施类型适用的已审核规则（含强制/软性、指标要求、空间参数），证据必须来自本工具。",
            "parameters": {
                "type": "object",
                "properties": {
                    "district": {"type": "string"},
                    "facility_type": {"type": "string"},
                },
                "required": ["district"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "verify_candidate_site",
            "description": "核验单个候选地块：以该点为新增设施评价合规与指标变化（硬约束违规/软违规/参数口径）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "district": {"type": "string"},
                    "lon": {"type": "number"},
                    "lat": {"type": "number"},
                    "facility_type": {"type": "string"},
                },
                "required": ["district", "lon", "lat"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "evaluate_plan",
            "description": "评价指定选址方案（新增设施坐标列表），返回指标与规则合规结果；结果自动登记入方案档案。",
            "parameters": {
                "type": "object",
                "properties": {
                    "district": {"type": "string"},
                    "sites": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "lon": {"type": "number"},
                                "lat": {"type": "number"},
                                "name": {"type": "string"},
                            },
                            "required": ["lon", "lat"],
                        },
                    },
                    "facility_type": {"type": "string"},
                },
                "required": ["district", "sites"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_plans",
            "description": "比较方案档案中已有方案：按当前目标权重计算加权效用并排序。只重排，不做空间优化。",
            "parameters": {
                "type": "object",
                "properties": {
                    "plan_ids": {"type": "array", "items": {"type": "string"}},
                    "objective_weights": {
                        "type": "object",
                        "description": "可选；缺省用档案当前权重 {coverage, elderly_coverage, gini}",
                        "properties": {
                            "coverage": {"type": "number"},
                            "elderly_coverage": {"type": "number"},
                            "gini": {"type": "number"},
                        },
                    },
                },
                "required": ["plan_ids"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "reweight_plans",
            "description": "调整偏好（目标权重）后对已有方案重排。这是\"重排\"不是\"重新空间优化\"，不改变任何选址坐标。",
            "parameters": {
                "type": "object",
                "properties": {
                    "plan_ids": {"type": "array", "items": {"type": "string"}},
                    "objective_weights": {
                        "type": "object",
                        "properties": {
                            "coverage": {"type": "number"},
                            "elderly_coverage": {"type": "number"},
                            "gini": {"type": "number"},
                        },
                        "required": ["coverage", "elderly_coverage", "gini"],
                    },
                },
                "required": ["plan_ids", "objective_weights"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_spatial_search",
            "description": "请求受控空间搜索（由协调者调度、计入全任务预算）：在给定 district/n_new 下产出可行选址方案并自动登记档案。",
            "parameters": {
                "type": "object",
                "properties": {
                    "district": {"type": "string"},
                    "n_new": {"type": "integer", "minimum": 1},
                    "facility_type": {"type": "string"},
                    "soft_targets": {
                        "type": "object",
                        "description": "可选软目标（如 {\"metric\":\"avg_travel_time\",\"operator\":\"<=\",\"value\":10}），作为搜索约束传入",
                    },
                    "objective_weights": {
                        "type": "object",
                        "properties": {
                            "coverage": {"type": "number"},
                            "elderly_coverage": {"type": "number"},
                            "gini": {"type": "number"},
                        },
                    },
                },
                "required": ["district", "n_new"],
            },
        },
    },
]

_TOOL_NAMES = {spec["function"]["name"] for spec in TOOL_SPECS}


def tool_safety_report() -> Dict[str, Any]:
    """自检：注册表内工具名唯一、schema 基本完整（供单测与冒烟）。"""
    names = [spec["function"]["name"] for spec in TOOL_SPECS]
    assert len(names) == len(set(names)), f"工具名重复: {names}"
    assert len(names) == 7, f"工具数量应为 7（PLAN.md §P4），当前 {len(names)}"
    for spec in TOOL_SPECS:
        fn = spec["function"]
        assert fn["name"] in _TOOL_NAMES
        assert isinstance(fn.get("parameters", {}), dict)
    return {"tools": names, "n_tools": len(names), "budget": {
        "max_tool_calls_per_round": MAX_TOOL_CALLS_PER_ROUND,
        "max_rounds": MAX_ROUNDS,
        "max_spatial_search_per_task": MAX_SPATIAL_SEARCH_PER_TASK,
    }}


# ===== 分发实现 =====

def _err(message: str) -> Dict[str, Any]:
    return {"error": message}


def _require(args: Dict[str, Any], key: str) -> Any:
    if key not in args or args[key] in (None, ""):
        raise KeyError(f"缺少必填参数: {key}")
    return args[key]


def _norm_weights(raw: Optional[Dict[str, Any]]) -> Dict[str, float]:
    """归一化目标权重（与 common.decision.normalized_weights 同口径）。"""
    from trade_off.legacy_four_agent.shared.common.decision import normalized_weights
    clean = {}
    for k in ("coverage", "elderly_coverage", "gini"):
        v = (raw or {}).get(k)
        if v is not None:
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise ValueError(f"权重 {k}={v!r} 不是数值")
            if math.isnan(v) or math.isinf(v) or v < 0:
                raise ValueError(f"权重 {k}={v!r} 非法（须为非负有限数值）")
            clean[k] = v
    return normalized_weights(clean)


def _serialize_metrics(metrics: Any) -> Dict[str, float]:
    return {
        "coverage": float(getattr(metrics, "coverage")),
        "gini": float(getattr(metrics, "accessibility_gini")),
        "elderly_coverage": float(getattr(metrics, "elderly_coverage")),
        "avg_travel_time": float(getattr(metrics, "avg_travel_time")),
    }


def _summarize_evaluation(evaluation: Any) -> Dict[str, Any]:
    """EvaluationResult → 精简 JSON（与 engine 同源，见 rule_schema.summarize_evaluation）。"""
    from trade_off.legacy_four_agent.shared.constraints.rule_schema import summarize_evaluation
    return summarize_evaluation(evaluation)


def _tool_query_status_quo(ctx: ToolContext, args: Dict[str, Any]) -> Dict[str, Any]:
    district = str(_require(args, "district"))
    facility_type = str(args.get("facility_type") or "community_health")
    result = ctx.engine.query_status_quo(district, facility_type)
    # 数据完整性如实呈现（population_cells=0 即数据缺失，不粉饰）
    result["data_completeness"] = {
        "population_cells": result.get("population_cells", 0),
        "existing_facilities_count": result.get("existing_facilities_count", 0),
        "complete": bool(result.get("population_cells", 0)) and bool(result.get("existing_facilities_count", 0)),
    }
    return result


def _tool_search_applicable_rules(ctx: ToolContext, args: Dict[str, Any]) -> Dict[str, Any]:
    district = str(_require(args, "district"))
    facility_type = str(args.get("facility_type") or "community_health")
    cache_key = (facility_type, district)
    if cache_key in ctx._rules_cache:
        return {"district": district, "facility_type": facility_type, "rules": ctx._rules_cache[cache_key],
                "cached": True}
    from trade_off.knowledge.runtime.provider import RuntimeRuleProvider
    from trade_off.knowledge.runtime.compiler import (
        NEGOTIATION_REFERENCE_STAGE,
        OPTIMIZER_CANDIDATE_STAGE,
        OPTIMIZER_PRIORITY_STAGE,
    )
    provider = RuntimeRuleProvider(ctx.engine.data_client)
    rules: List[Dict[str, Any]] = []
    table_bindings = (
        ("rules_norm", provider.norm_bindings, NEGOTIATION_REFERENCE_STAGE),
        ("rules_constraints", provider.constraint_bindings, OPTIMIZER_CANDIDATE_STAGE),
        ("rules_priorities", provider.priority_bindings, OPTIMIZER_PRIORITY_STAGE),
    )
    for table, getter, stage in table_bindings:
        try:
            bindings = getter(facility_type, district, stage)
        except Exception as exc:
            raise RuntimeError(f"规则检索失败（{table}）: {exc}")
        for b in bindings:
            src = getattr(b, "source_rule", None) or {}
            rules.append({
                "table": table,
                "rule_id": getattr(b, "source_rule_id", ""),
                "rule_name": src.get("rule_name") if isinstance(src, dict) else getattr(src, "rule_name", ""),
                "binding_status": str(getattr(b, "binding_status", "")),
                "severity": src.get("severity") if isinstance(src, dict) else getattr(src, "severity", None),
                "requirement_expr": getattr(b, "compiled_requirement_expr", ""),
                "canonical_unit": getattr(b, "canonical_unit", ""),
                "confidence": getattr(b, "confidence", None),
            })
    ctx._rules_cache[cache_key] = rules
    return {"district": district, "facility_type": facility_type, "rules": rules, "cached": False}


def _tool_verify_candidate_site(ctx: ToolContext, args: Dict[str, Any]) -> Dict[str, Any]:
    district = str(_require(args, "district"))
    lon = float(_require(args, "lon"))
    lat = float(_require(args, "lat"))
    facility_type = str(args.get("facility_type") or "community_health")
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        return _err(f"坐标超出经纬度合法范围: lon={lon}, lat={lat}（修正后重试，仅一次）")
    evaluation = ctx.engine.evaluate_config_full(
        proposed_sites=[{"lon": lon, "lat": lat}], district=district, facility_type=facility_type,
    )
    return {"district": district, "site": {"lon": lon, "lat": lat},
            "metrics": _serialize_metrics(evaluation.metrics), "evaluation": _summarize_evaluation(evaluation)}


def _tool_evaluate_plan(ctx: ToolContext, args: Dict[str, Any]) -> Dict[str, Any]:
    district = str(_require(args, "district"))
    sites = _require(args, "sites")
    if not isinstance(sites, list) or not sites:
        return _err("sites 必须为非空数组")
    facility_type = str(args.get("facility_type") or "community_health")
    clean_sites = []
    for i, s in enumerate(sites):
        if not isinstance(s, dict) or "lon" not in s or "lat" not in s:
            return _err(f"sites[{i}] 缺少 lon/lat")
        clean_sites.append({"lon": float(s["lon"]), "lat": float(s["lat"]),
                            "name": s.get("name", f"proposed_{i + 1}")})
    evaluation = ctx.engine.evaluate_config_full(
        proposed_sites=clean_sites, district=district, facility_type=facility_type,
    )
    metrics = _serialize_metrics(evaluation.metrics)
    plan_id = f"{district}-{len(ctx.plan_archive) + 1:02d}"
    ctx.register_plan(plan_id, metrics, sites=clean_sites, evaluation=_summarize_evaluation(evaluation))
    return {"plan_id": plan_id, "district": district, "n_sites": len(clean_sites),
            "metrics": metrics, "evaluation": _summarize_evaluation(evaluation)}


def _rank_plans(ctx: ToolContext, plan_ids: List[str], weights: Dict[str, float]) -> List[Dict[str, Any]]:
    from trade_off.legacy_four_agent.shared.common.decision import weighted_utility
    from trade_off.legacy_four_agent.shared.common.core_types import Metrics
    ranked = []
    missing = [pid for pid in plan_ids if pid not in ctx.plan_archive]
    if missing:
        raise KeyError(f"方案档案中不存在: {missing}（可先调用 evaluate_plan / request_spatial_search）")
    for pid in plan_ids:
        rec = ctx.plan_archive[pid]
        m = Metrics(
            coverage=rec["metrics"]["coverage"],
            accessibility_gini=rec["metrics"]["gini"],
            elderly_coverage=rec["metrics"]["elderly_coverage"],
        )
        u = weighted_utility(m, weights)
        ranked.append({"plan_id": pid, "weighted_utility": round(float(u), 6), "metrics": rec["metrics"]})
    ranked.sort(key=lambda x: (-x["weighted_utility"], x["plan_id"]))  # 稳定标识作并列裁决
    for i, r in enumerate(ranked, 1):
        r["rank"] = i
    return ranked


def _tool_compare_plans(ctx: ToolContext, args: Dict[str, Any]) -> Dict[str, Any]:
    plan_ids = _require(args, "plan_ids")
    if not isinstance(plan_ids, list) or not plan_ids:
        return _err("plan_ids 必须为非空数组")
    try:
        weights = _norm_weights(args.get("objective_weights") or {})
    except ValueError as exc:
        return _err(str(exc))
    bb_weights = {}
    if ctx.blackboard is not None:
        bb_weights = getattr(ctx.blackboard, "stakeholder_preferences", {}).get("__objective_weights__", {})
    merged = {**bb_weights, **weights} if weights else dict(bb_weights)
    ranked = _rank_plans(ctx, plan_ids, merged)
    return {"ranking": ranked, "weights_used": merged, "mode": "reorder_only_not_reoptimization"}


def _tool_reweight_plans(ctx: ToolContext, args: Dict[str, Any]) -> Dict[str, Any]:
    plan_ids = _require(args, "plan_ids")
    raw_w = _require(args, "objective_weights")
    if not isinstance(plan_ids, list) or not plan_ids:
        return _err("plan_ids 必须为非空数组")
    try:
        weights = _norm_weights(raw_w)
    except ValueError as exc:
        return _err(str(exc))
    ranked = _rank_plans(ctx, plan_ids, weights)
    return {"ranking": ranked, "weights_used": weights,
            "mode": "reweight_reorder_only_not_reoptimization"}


def _tool_request_spatial_search(ctx: ToolContext, args: Dict[str, Any]) -> Dict[str, Any]:
    district = str(_require(args, "district"))
    n_new = int(_require(args, "n_new"))
    if n_new < 1:
        return _err("n_new 必须 ≥ 1")
    facility_type = str(args.get("facility_type") or "community_health")
    if ctx.spatial_search_used >= ctx.max_spatial_search:
        return _err(
            f"受控空间搜索预算已耗尽（{ctx.spatial_search_used}/{ctx.max_spatial_search}）——"
            "请基于已有方案档案比较重排，或提出弃权/调整偏好动作"
        )
    ctx.spatial_search_used += 1
    constraints: Dict[str, Any] = {}
    try:
        w = _norm_weights(args.get("objective_weights"))
        if w:
            constraints["objective_weights"] = w
    except ValueError as exc:
        return _err(str(exc))
    soft_constraints = _soft_targets_to_constraints(args.get("soft_targets"))
    if soft_constraints:
        # P3：软目标真正进入搜索约束（不再只写约束集不进搜索）
        constraints.update(soft_constraints)
    solutions = ctx.engine.search_pareto(constraints, district, n_new=n_new, facility_type=facility_type)
    out_solutions = []
    for i, sol in enumerate(solutions[:3], 1):
        raw_metrics = sol.get("metrics", {}) or {}
        # P3：完整登记指标（含 avg_travel_time）与评价摘要——
        # 不再丢弃出行时间与合规评价（缺评价会被协商层判为不可行而非默认合规）
        metrics = {
            "coverage": float(raw_metrics.get("coverage", 0.0)),
            "gini": float(raw_metrics.get("accessibility_gini", raw_metrics.get("gini", 0.0))),
            "elderly_coverage": float(raw_metrics.get("elderly_coverage", 0.0)),
            "avg_travel_time": float(raw_metrics.get("avg_travel_time", 0.0)),
        }
        sites = sol.get("sites", []) or []
        evaluation = sol.get("evaluation") or {}
        plan_id = f"{district}-search{ctx.spatial_search_used}-{i}"
        ctx.register_plan(plan_id, metrics, sites=sites, evaluation=evaluation)
        out_solutions.append({"plan_id": plan_id, "objective": sol.get("objective", ""),
                              "metrics": metrics, "evaluation": evaluation, "n_sites": len(sites)})
    return {"district": district, "budget_used": f"{ctx.spatial_search_used}/{ctx.max_spatial_search}",
            "solutions": out_solutions}


_DISPATCH = {
    "query_status_quo": _tool_query_status_quo,
    "search_applicable_rules": _tool_search_applicable_rules,
    "verify_candidate_site": _tool_verify_candidate_site,
    "evaluate_plan": _tool_evaluate_plan,
    "compare_plans": _tool_compare_plans,
    "reweight_plans": _tool_reweight_plans,
    "request_spatial_search": _tool_request_spatial_search,
}


def dispatch_tool(name: str, args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """唯一分发入口。参数不合法 → {"error": ...}（由循环允许一次修正）；引擎异常向上抛或包装为 error。"""
    if name not in _TOOL_NAMES:
        return _err(f"未知工具: {name}；可用工具: {sorted(_TOOL_NAMES)}")
    if not isinstance(args, dict):
        return _err("工具参数必须是 JSON 对象")
    handler = _DISPATCH[name]
    try:
        return handler(ctx, dict(args or {}))
    except KeyError as exc:
        return _err(str(exc))
    except (TypeError, ValueError) as exc:
        return _err(f"参数不合法: {exc}")
