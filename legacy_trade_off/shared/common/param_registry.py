"""P2c 统一参数解析层（PLAN.md §统一参数解析）。

三类对象严格分离：空间数据事实 / 政策规则 / 研究与偏好配置。
解析顺序（高→低）：
    1. 任务显式配置（task_config，研究/偏好层，不得违反强制规则）；
    2. 已审核适用的参数规则（rules_runtime_bindings，stage=optimizer_spatial_param，
       severity='hard' 的为**强制规则 = 不可违反边界**，不作为可被 env 覆盖的默认值；
       多条适用且取值冲突 → **阻断运行**，不按等级/日期任选一条）；
    3. 环境配置（common.config 的 env 变量）；
    4. 版本化默认值（此处代码内 DEFAULTS，与 CONFIG_VERSION 对应）。

强制规则处理：任何下层来源（env/默认）与强制规则冲突时以强制规则为准；
任务显式配置可以比强制规则更严格，不得更宽松。调权（偏好层）永远不能使
禁建位置重新进入候选集——禁建由硬规则在准入层先行过滤，与权重无关。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from trade_off.knowledge.runtime.compiler import OPTIMIZER_SPATIAL_PARAM_STAGE  # noqa: F401

# 版本化默认值（第 4 优先级；与 experiment_audit.config_snapshot 的 CONFIG_VERSION 对应）
DEFAULTS: Dict[str, float] = {
    "max_time_min": 15.0,        # 服务时间上限（分钟）
    "catchment_m": 1000.0,       # E2SFCA catchment 尺寸（米）
    "min_separation_km": 0.5,    # 设施最小间距（公里）
    "rule_soft_lambda": 0.5,     # 软规则罚项系数
    "candidate_soft_rule_weight": 0.1,  # 候选评分 soft_rule_score 占 pre_score 比例
}

# 参数键 → rules_norm metric_semantic 候选（按顺序尝试）。
# 注意口径纪律（PLAN.md）：avg_travel_time / reachable_time 是"状态评价"或"服务
# 覆盖"语义，不得自动编译为时间上限参数——此处只接受显式上限语义。
_PARAM_METRIC_SEMANTICS: Dict[str, List[str]] = {
    "max_time_min": ["max_travel_time", "service_time_limit"],
    "min_separation_km": ["min_separation_km", "facility_spacing"],
    "catchment_m": ["catchment_size_m", "service_radius_m"],
}

# "更严格"的方向：upper=取值必须 ≤ 强制上界；lower=取值必须 ≥ 强制下界
_PARAM_STRICTNESS: Dict[str, str] = {
    "max_time_min": "upper",
    "catchment_m": "upper",
    "min_separation_km": "lower",
    "rule_soft_lambda": "upper",
}

SPATIAL_PARAM_STAGE = OPTIMIZER_SPATIAL_PARAM_STAGE  # 与 compiler 2.0 同源，防口径漂移


class ParamResolutionError(RuntimeError):
    """适用强制规则互相冲突或解析失败——阻断运行，不任选一条。"""


@dataclass
class SpatialParams:
    max_time_min: float
    catchment_m: float
    min_separation_km: float
    rule_soft_lambda: float
    candidate_soft_rule_weight: float = 0.1
    # provenance[key] = {"value", "source", "rule_id", "precedence"}
    provenance: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "max_time_min": self.max_time_min,
            "catchment_m": self.catchment_m,
            "min_separation_km": self.min_separation_km,
            "rule_soft_lambda": self.rule_soft_lambda,
            "candidate_soft_rule_weight": self.candidate_soft_rule_weight,
            "provenance": self.provenance,
        }


def _from_task_config(task_config: Optional[Dict[str, Any]]) -> Dict[str, float]:
    """任务显式配置（兼容常见的旧配置键名）。"""
    if not task_config:
        return {}
    aliases = {
        "max_time_min": ("max_time_min", "max_time", "DEFAULT_MAX_TIME"),
        "catchment_m": ("catchment_m", "catchment_size", "CATCHMENT_SIZE"),
        "min_separation_km": ("min_separation_km", "MIN_FACILITY_SEPARATION_KM"),
        "rule_soft_lambda": ("rule_soft_lambda",),
        "candidate_soft_rule_weight": ("candidate_soft_rule_weight",),
    }
    out: Dict[str, float] = {}
    for key, names in aliases.items():
        for name in names:
            if name in task_config and task_config[name] is not None:
                out[key] = float(task_config[name])
                break
    return out


def mandatory_param_rules(
    client,
    district: str = "",
    facility_type: str = "",
) -> Dict[str, List[Dict[str, Any]]]:
    """从 rules_runtime_bindings 读取已审核的参数类规则（severity=hard 视为强制）。

    适用范围过滤：仅取 active 绑定；传入 district / facility_type 时 JOIN
    rules_norm 源规则表按适用范围过滤（与 PostGISClient.get_norm_rules 同口径）。

    返回 {param_key: [{"rule_id", "value", "bound_side", "severity", "metric"}]}：
    value 按参数严格方向取（upper 参数取区间上界，lower 取下界）；
    极性相反的边界也保留（bound_side 记录实际来源侧），
    由 resolve_spatial_params 判定极性冲突并阻断。
    """
    clauses = [
        "rb.consumer_stage = %s",
        "rb.binding_status = 'runtime_bound'",
        "rb.active = TRUE",
    ]
    params: List[Any] = [SPATIAL_PARAM_STAGE]
    join_sql = ""
    if district or facility_type:
        join_sql = "JOIN rules_norm src ON src.rule_id = rb.source_rule_id"
    if facility_type:
        facility_group = ""
        getter = getattr(client, "_facility_group_for_type", None)
        if callable(getter):
            facility_group = getter(facility_type) or ""
        clauses.append(
            "(src.facility_scope_mode IN ('aggregate_all', 'each_type') "
            "OR (src.facility_scope_mode = 'specified' AND ("
            "cardinality(src.type_level2) = 0 AND cardinality(src.type_level3) = 0 "
            "OR %s = ANY(src.type_level3) OR %s = ANY(src.type_level2))))"
        )
        params.extend([facility_type, facility_group])
    if district:
        clauses.append(
            "(src.spatial_scope_type = 'global' "
            "OR '全域' = ANY(src.spatial_scope_ids) OR %s = ANY(src.spatial_scope_ids))"
        )
        params.append(district)
    try:
        ready = client.query(
            "SELECT to_regclass('policy_rules.runtime_bindings') IS NOT NULL AS ok")
        if ready and ready[0].get("ok"):
            policy_rows = client.query(
                """
                SELECT b.runtime_metric AS metric, b.compiled_arguments,
                       v.severity, b.binding_id AS rule_id,
                       v.facility_types, v.regions
                FROM policy_rules.runtime_bindings b
                JOIN policy_rules.rule_versions v ON v.rule_version_id = b.rule_version_id
                JOIN policy_rules.rules r ON r.rule_id = v.rule_id
                WHERE b.consumer_stage = 'optimizer_spatial_param'
                  AND b.binding_status = 'runtime_bound' AND b.active AND r.active
                """
            )
        else:
            policy_rows = []
    except Exception:
        policy_rows = []
    # Keep the legacy query last: besides compatibility, several audit clients
    # expose the last executed SQL for contract verification.
    rows = client.query(
        f"""
        SELECT rb.runtime_metric_name AS metric, rb.compiled_requirement_expr AS requirement_expr,
               rb.severity, rb.source_rule_id AS rule_id
        FROM rules_runtime_bindings rb
        {join_sql}
        WHERE {' AND '.join(clauses)}
        """,
        tuple(params),
    )
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows or []:
        for param_key, metrics in _PARAM_METRIC_SEMANTICS.items():
            if row.get("metric") in metrics:
                lo, hi = _parse_interval_bound(row.get("requirement_expr"))
                for side, value in (("lower", lo), ("upper", hi)):
                    if value is None:
                        continue
                    grouped.setdefault(param_key, []).append({
                        "rule_id": row.get("rule_id"),
                        "value": value,
                        "bound_side": side,
                        "severity": (row.get("severity") or "soft").lower(),
                        "metric": row.get("metric"),
                    })
                break
    for row in policy_rows:
        facilities = [str(item) for item in (row.get("facility_types") or [])]
        regions = [str(item) for item in (row.get("regions") or [])]
        if facility_type and facilities and facility_type not in facilities and "all" not in facilities:
            continue
        if district and regions and district not in regions and not ({"all", "全域"} & set(regions)):
            continue
        arguments = dict(row.get("compiled_arguments") or {})
        metric = row.get("metric")
        value = arguments.get("value")
        operator = str(arguments.get("operator") or "")
        for param_key, metrics in _PARAM_METRIC_SEMANTICS.items():
            if metric not in metrics or value is None:
                continue
            side = "lower" if operator in {">", ">="} else "upper" if operator in {"<", "<="} else ""
            if side:
                grouped.setdefault(param_key, []).append({
                    "rule_id": row.get("rule_id"), "value": float(value),
                    "bound_side": side, "severity": (row.get("severity") or "soft").lower(),
                    "metric": metric,
                })
            break
    return grouped


def _parse_interval_upper(expr: Optional[str]) -> Optional[float]:
    """"(,15]" / "(,15)" / "[0,15]" → 上界 15.0；解析失败返回 None（不猜）。"""
    return _parse_interval_bound(expr)[1]


def _parse_interval_bound(expr: Optional[str]):
    """解析区间表达式 → (lower, upper)；缺侧为 None。

    支持 "(,15]"、"[0.3,)"、"[0,15]"、"(2,8)" 等。非法输入返回 (None, None)。
    """
    if not expr:
        return None, None
    text = str(expr).strip().replace("，", ",")
    if "," not in text:
        return None, None
    lo_raw = text.split(",", 1)[0].lstrip("([").strip()
    hi_raw = text.split(",", 1)[1].rstrip(")]").strip()
    try:
        lo = float(lo_raw) if lo_raw else None
    except ValueError:
        lo = None
    try:
        hi = float(hi_raw) if hi_raw else None
    except ValueError:
        hi = None
    return lo, hi


def resolve_spatial_params(
    client=None,
    district: str = "",
    facility_type: str = "",
    task_config: Optional[Dict[str, Any]] = None,
) -> SpatialParams:
    """四级解析：任务配置 → 已审核规则 → env → 版本化默认值。

    - severity=hard 的适用规则为**强制边界**：最终值必须满足边界（方向按
      _PARAM_STRICTNESS），任何更宽松的下层来源都被收紧到边界；
    - 多条强制规则边界互相冲突（upper 与 lower 同时存在且不可满足）→
      ParamResolutionError（阻断，不任选一条）；
    - 软参数规则提供参考值，可被任务配置覆盖。
    """
    from trade_off.legacy_four_agent.shared.common import config as env_cfg

    rule_params = (
        mandatory_param_rules(client, district=district, facility_type=facility_type)
        if client is not None else {}
    )
    provenance: Dict[str, Dict[str, Any]] = {}
    values: Dict[str, float] = {}
    sources: Dict[str, str] = {}

    env_map = {
        "max_time_min": float(env_cfg.DEFAULT_MAX_TIME),
        "catchment_m": float(env_cfg.CATCHMENT_SIZE),
        "min_separation_km": float(env_cfg.MIN_FACILITY_SEPARATION_KM),
        "rule_soft_lambda": 0.5,
        "candidate_soft_rule_weight": DEFAULTS["candidate_soft_rule_weight"],
    }
    task_vals = _from_task_config(task_config)

    for key, default in DEFAULTS.items():
        rules_for_key = rule_params.get(key, [])
        mandatory = [r for r in rules_for_key if r["severity"] == "hard"]
        soft = [r for r in rules_for_key if r["severity"] != "hard"]

        # 冲突强制规则 → 阻断（两类：极性冲突、同侧边界互斥）
        if mandatory:
            strictness = _PARAM_STRICTNESS.get(key)
            # 极性冲突：某条规则**只**给出与参数严格方向相反一侧的边界
            # （如对"间距≥x"型参数只给"≤0.3"的上界——语义无法在不任选的情况下调和）。
            # 同一条规则同时给出两侧（闭区间 [0,15]）不算冲突——那就是规则自身
            # 的合法取值区间，两侧边界均并入边界集合参与收紧。
            by_rule: Dict[Any, List[Dict[str, Any]]] = {}
            for r in mandatory:
                by_rule.setdefault(r["rule_id"], []).append(r)
            mismatched = [
                r for rules in by_rule.values()
                if all(x["bound_side"] != strictness for x in rules)
                for r in rules
            ]
            if mismatched:
                raise ParamResolutionError(
                    f"参数 {key} 的强制规则边界极性与参数语义冲突"
                    f"（参数要求 {_PARAM_STRICTNESS.get(key)} 侧边界）："
                    f"{[(r['rule_id'], r['bound_side']) for r in mismatched]}"
                    f"——请先在规则库裁决，不静默丢弃"
                )
            uppers = [r["value"] for r in mandatory if r["bound_side"] == "upper"]
            lowers = [r["value"] for r in mandatory if r["bound_side"] == "lower"]
            if uppers and lowers and min(uppers) < max(lowers) - 1e-9:
                raise ParamResolutionError(
                    f"参数 {key} 的强制规则边界冲突（上界 {min(uppers)} < 下界 {max(lowers)}）："
                    f"{[r['rule_id'] for r in mandatory]}——请先在规则库裁决"
                )

        # 第 3/4 级：env 或版本化默认
        val = env_map[key]
        sources[key] = "env" if env_map[key] != default else "versioned_default"
        # 第 2 级（软）：单条软规则作为参考值
        if soft:
            distinct = {round(r["value"], 6) for r in soft}
            if len(distinct) == 1:
                val = distinct.pop()
                sources[key] = "approved_rule_soft"
        # 第 1 级：任务显式配置
        if key in task_vals:
            val = task_vals[key]
            sources[key] = "task_config"
        # 第 2 级（硬）：强制边界最终收紧（对任何更宽松来源生效）
        # （极性冲突在上面已阻断，此处两侧必与参数严格方向一致）
        if mandatory:
            uppers = [r["value"] for r in mandatory if r["bound_side"] == "upper"]
            lowers = [r["value"] for r in mandatory if r["bound_side"] == "lower"]
            clamped = None
            if uppers and val > min(uppers) + 1e-9:
                clamped = min(uppers)
            if lowers and val < max(lowers) - 1e-9:
                clamped = max(lowers)
            if clamped is not None:
                val = clamped
                sources[key] = "clamped_by_mandatory_rule"

        values[key] = val
        chosen_rule = None
        if mandatory:
            chosen_rule = mandatory[0]["rule_id"]
        elif soft:
            chosen_rule = soft[0]["rule_id"]
        provenance[key] = {
            "value": val, "source": sources[key], "rule_id": chosen_rule,
            "precedence": (
                "mandatory_boundary" if sources[key] == "clamped_by_mandatory_rule"
                else "task_config" if sources[key] == "task_config"
                else "soft_rule" if sources[key] == "approved_rule_soft"
                else "env_or_default"
            ),
        }

    return SpatialParams(
        max_time_min=values["max_time_min"],
        catchment_m=values["catchment_m"],
        min_separation_km=values["min_separation_km"],
        rule_soft_lambda=values["rule_soft_lambda"],
        candidate_soft_rule_weight=values["candidate_soft_rule_weight"],
        provenance=provenance,
    )
