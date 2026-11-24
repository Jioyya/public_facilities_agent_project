"""结果检索：诊断结果多条件组合查询（只读正式表 diagnostic.street_diagnostics_v2）。

与 NL 问答/地图展示同源同口径；street 名必须与库内逐字一致（前端下拉提供）。
"""
from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Query

from synplan.config import FACILITY_TYPES

from ..db import get_client

router = APIRouter(prefix="/api/diagnosis", tags=["results"])

# 基线优化结果（含规则溯源）——独立前缀 /api/optimization
router_opt = APIRouter(prefix="/api/optimization", tags=["results"])

# 允许排序的列白名单（防注入）
_ORDERABLE = {
    "cdi_4d", "coverage_rate", "accessibility_gini", "vulnerable_coverage",
    "avg_travel_time_min", "severity_overall", "street_name", "total_pop",
}
_SEVERITIES = {"critical", "high", "medium", "low"}
_RETURN_COLS = (
    "street_name, county, facility_type, scenario_type, total_pop, child_pop, "
    "facility_count, coverage_rate, avg_travel_time_min, accessibility_gini, "
    "vulnerable_coverage, access_gap, quality_gap, scale_gap, bottomline_count, "
    "cdi_4d, primary_dimension, severity_overall"
)


def _validate_type(ftype: str | None) -> None:
    if ftype is not None and ftype not in FACILITY_TYPES:
        raise HTTPException(400, f"未知设施类型: {ftype}（可选: {list(FACILITY_TYPES)}）")


@router.get("")
def search_diagnosis(
    street: str | None = Query(default=None, description="街道名（精确，含'街道'后缀）"),
    street_like: str | None = Query(default=None, description="街道名模糊匹配"),
    county: str | None = Query(default=None, description="区县名"),
    type: str | None = Query(default=None, description="设施类型（4 主口径）"),
    severity: str | None = Query(default=None, description="严重度，逗号分隔如 critical,high"),
    min_coverage: float | None = Query(default=None),
    max_coverage: float | None = Query(default=None),
    order_by: str = Query(default="cdi_4d"),
    order: str = Query(default="desc"),
    limit: int = Query(default=200, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
):
    _validate_type(type)
    client = get_client()

    where: list[str] = []
    params: list = []
    if street:
        where.append("street_name = %s")
        params.append(street)
    if street_like:
        where.append("street_name LIKE %s")
        params.append(f"%{street_like}%")
    if county:
        where.append("county = %s")
        params.append(county)
    if type:
        where.append("facility_type = %s")
        params.append(type)
    if severity:
        sevs = [s.strip() for s in severity.split(",") if s.strip() in _SEVERITIES]
        if sevs:
            where.append(f"severity_overall = ANY(%s)")
            params.append(sevs)
    if min_coverage is not None:
        where.append("coverage_rate >= %s")
        params.append(min_coverage)
    if max_coverage is not None:
        where.append("coverage_rate <= %s")
        params.append(max_coverage)

    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    order_col = order_by if order_by in _ORDERABLE else "cdi_4d"
    order_dir = "ASC" if order.lower() == "asc" else "DESC"

    total = client.query_one(
        f"SELECT COUNT(*) AS n FROM diagnostic.street_diagnostics_v2{where_sql}", params
    )["n"]
    rows = client.query(
        f"SELECT {_RETURN_COLS} FROM diagnostic.street_diagnostics_v2{where_sql} "
        f"ORDER BY {order_col} {order_dir} LIMIT %s OFFSET %s",
        [*params, limit, offset],
    )
    return {"total": total, "limit": limit, "offset": offset, "rows": rows}


@router_opt.get("/{street}/{ftype}")
def street_optimization(street: str, ftype: str):
    """基线优化结果（含规则引用溯源：引用了哪些规则条目 + 原始文本段落）。"""
    _validate_type(ftype)
    client = get_client()
    from ..services.rule_provenance import provenance_for_row

    rows = client.query(
        "SELECT street_name, facility_type, method, scenario_type, n_new, "
        "before_coverage, after_coverage, before_gini, after_gini, "
        "before_vulnerable, after_vulnerable, before_travel, after_travel, "
        "selected_json, constraints_json, audit_json "
        "FROM optimization.street_optimization_v2 "
        "WHERE street_name = %s AND facility_type = %s ORDER BY method",
        [street, ftype],
    )
    out = []
    for r in rows:
        selected = r.get("selected_json")
        if isinstance(selected, str):
            try:
                selected = json.loads(selected)
            except ValueError:
                selected = []
        prov = provenance_for_row(r)
        out.append({
            "street": r["street_name"], "facility_type": r["facility_type"],
            "method": r["method"], "scenario_type": r["scenario_type"], "n_new": r["n_new"],
            "before_coverage": float(r["before_coverage"]) if r["before_coverage"] is not None else None,
            "after_coverage": float(r["after_coverage"]) if r["after_coverage"] is not None else None,
            "before_gini": float(r["before_gini"]) if r["before_gini"] is not None else None,
            "after_gini": float(r["after_gini"]) if r["after_gini"] is not None else None,
            "points": selected or [],
            "rule_audit": prov["rule_audit"],
            "rules": prov["rules"],
        })
    return {"street": street, "facility_type": ftype, "rows": out}


@router.get("/streets")
def list_streets(county: str | None = None):
    """街道名清单（检索下拉数据源，保证与库内逐字一致）。"""
    client = get_client()
    if county:
        rows = client.query(
            "SELECT district_name, county_name FROM data.data_boundaries "
            "WHERE county_name = %s ORDER BY district_name",
            [county],
        )
    else:
        rows = client.query(
            "SELECT district_name, county_name FROM data.data_boundaries "
            "ORDER BY county_name, district_name"
        )
    return {"streets": [{"street": r["district_name"], "county": r["county_name"]} for r in rows]}


@router.get("/counties")
def list_counties():
    client = get_client()
    rows = client.query(
        "SELECT county_name, COUNT(*) AS n FROM data.data_boundaries "
        "GROUP BY county_name ORDER BY county_name"
    )
    return {"counties": [{"county": r["county_name"], "n_streets": r["n"]} for r in rows]}
