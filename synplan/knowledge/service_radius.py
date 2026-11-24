"""按设施类型解析政策服务半径；主方法要求有可追溯的规则依据。"""
from __future__ import annotations

import math

from .. import config
from .runtime_provider import RuntimeRuleProvider


def resolve_service_radius(client, facility_type: str) -> dict | None:
    """返回半径及来源；仅显式关闭时返回 None，缺规则时中止该组合。"""
    if not config.RADIUS_CHANNEL:
        return None
    rule = RuntimeRuleProvider(client, strict=False).resolve_radius(facility_type)
    radius = rule.standard_value
    if radius is None or not math.isfinite(float(radius)) or float(radius) <= 0:
        raise ValueError(f"{facility_type} 未解析到有效服务半径规则；请核对规则库与适用类型")
    return {
        "R_m": float(radius),
        "rule_id": rule.source_rule_id,
        "source_clause_id": rule.source_clause_id,
        "source_title": rule.source_title,
        "source": rule.source,
        "disambiguation": str(rule.disambiguation),
    }


def radius_matrix_time(catchment_min: float, radius_ctx: dict | None) -> int:
    """保证路网矩阵的搜索范围至少覆盖规则服务半径。"""
    radius_min = (radius_ctx["R_m"] / (config.WALK_SPEED_KMH * 1000.0 / 60.0)
                  if radius_ctx else 0.0)
    return max(1, math.ceil(max(float(catchment_min), radius_min)))
