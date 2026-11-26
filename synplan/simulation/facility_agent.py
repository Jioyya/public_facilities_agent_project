"""设施智能体（项目书仿真层）：容量解析 + 状态机（open/crowded/saturated）。

容量口径（每设施可承载服务人数）：
- 教育：EDU_SEATS_PER_FACILITY（班额×班数方法学假设，库内无学位数据——报告标注）
- 医疗：MEDICAL_SERVICE_POP_PER_FACILITY（规则锚点：rules_constraints hard
  「社区卫生服务中心服务人口>10万应增设」→ 单设施承载上限 10 万人）
"""
from __future__ import annotations

import numpy as np

from .. import config


def resolve_capacity_per_facility(facility_type: str, subtype: str | None = None) -> float:
    """按设施类型返回单设施容量（人数）。

    医疗在 policy 模式下按分型容量假设（center 10万 / 卫生院 3万 / 站 8000 /
    村室 1000）；fixed8 模式与既有口径一致（统一 10 万）。
    """
    if facility_type in config.EDU_SEATS_PER_FACILITY:
        return float(config.EDU_SEATS_PER_FACILITY[facility_type])
    if facility_type in config.MEDICAL_TYPES:
        if config.N_NEW_CAP_MODE == "policy" and subtype:
            return float(config.MEDICAL_SUBTYPE_CAPACITY.get(subtype, 10_000))
        return float(config.MEDICAL_SERVICE_POP_PER_FACILITY)
    raise ValueError(f"未知设施类型：{facility_type}")


def resolve_existing_capacity(facility_type: str, facility: dict) -> tuple[float, str]:
    """优先用库内教育学位容量；缺失时返回可追溯的方法学默认值。

    医疗 policy 模式按 subtype 分型容量假设（来源逐条登记 method_default:subtype_*）。
    """
    if facility_type in config.EDU_TYPES:
        if facility.get("type_level3") in {"九年一贯制", "完全中学"}:
            return (resolve_capacity_per_facility(facility_type),
                    "method_default:composite_stage_capacity_unavailable")
        try:
            seats = float(facility.get("capacity_seats"))
        except (TypeError, ValueError):
            seats = 0.0
        if np.isfinite(seats) and seats > 0:
            return seats, "data_facilities_edu.capacity_seats"
        return resolve_capacity_per_facility(facility_type), "method_default:EDU_SEATS_PER_FACILITY"
    subtype = facility.get("subtype")
    if config.N_NEW_CAP_MODE == "policy" and subtype:
        return (resolve_capacity_per_facility(facility_type, str(subtype)),
                f"method_default:subtype_{subtype}")
    return resolve_capacity_per_facility(facility_type), "rule_or_method_capacity_default"


def classify_status(load: float, cap: float, sat_ratio: float | None = None) -> str:
    """单体状态：open（<sat_ratio）/ crowded（[sat_ratio,1]）/ saturated（>1）。"""
    sat = config.SIM_SATURATION_RATIO if sat_ratio is None else sat_ratio
    if cap <= 0:
        return "saturated"
    r = load / cap
    if r > 1.0:
        return "saturated"
    if r >= sat:
        return "crowded"
    return "open"


def facility_statuses(loads, capacities) -> list[dict]:
    """逐设施状态机（open/crowded/saturated + 负载率）。"""
    sat = config.SIM_SATURATION_RATIO
    out: list[dict] = []
    for j, (load, cap) in enumerate(zip(loads, capacities)):
        r = float(load) / float(cap) if cap > 0 else float("inf")
        out.append({
            "facility_idx": j,
            "load": round(float(load), 1),
            "capacity": float(cap),
            "load_ratio": round(r, 4) if cap > 0 else None,
            "status": classify_status(float(load), float(cap), sat),
        })
    return out


def overflow_cells(dist: np.ndarray, catchment_m: float, fac_idx: int) -> np.ndarray:
    """高分配权重（>0.1）指向指定设施的单元索引（R2 超载盲区定位）。"""
    d_j = dist[:, fac_idx]
    ratio_j = np.where(d_j <= catchment_m, d_j / catchment_m, np.inf)
    decay_j = np.where(np.isfinite(ratio_j), np.exp(-2.0 * ratio_j * ratio_j), 0.0)
    ratio = np.where(dist <= catchment_m, dist / catchment_m, np.inf)
    decay = np.where(np.isfinite(ratio), np.exp(-2.0 * ratio * ratio), 0.0)
    w_sum = decay.sum(axis=1)
    p_j = np.where(w_sum > 0, decay_j / np.maximum(w_sum, 1e-12), 0.0)
    return np.where(p_j > 0.1)[0]
