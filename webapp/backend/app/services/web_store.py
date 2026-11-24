"""web 计算结果写入层（唯一写入口）：全部落 app schema，绝不触碰 optimization.* 正式表。"""
from __future__ import annotations

from ..db import get_client

_SAVE_SQL = """
INSERT INTO app.web_optimization_results (
    street_name, facility_type, method, scenario_type, n_new,
    before_coverage, after_coverage, before_gini, after_gini,
    before_vulnerable, after_vulnerable, before_travel, after_travel,
    selected_json, constraints_json, audit_json, job_id, user_id, scenario_source)
VALUES (%(street_name)s, %(facility_type)s, %(method)s, %(scenario_type)s, %(n_new)s,
    %(before_coverage)s, %(after_coverage)s, %(before_gini)s, %(after_gini)s,
    %(before_vulnerable)s, %(after_vulnerable)s, %(before_travel)s, %(after_travel)s,
    %(selected_json)s, %(constraints_json)s, %(audit_json)s,
    %(job_id)s, %(user_id)s, 'web')
ON CONFLICT (street_name, facility_type, method, job_id) DO UPDATE SET
    scenario_type=EXCLUDED.scenario_type, n_new=EXCLUDED.n_new,
    before_coverage=EXCLUDED.before_coverage, after_coverage=EXCLUDED.after_coverage,
    before_gini=EXCLUDED.before_gini, after_gini=EXCLUDED.after_gini,
    before_vulnerable=EXCLUDED.before_vulnerable, after_vulnerable=EXCLUDED.after_vulnerable,
    before_travel=EXCLUDED.before_travel, after_travel=EXCLUDED.after_travel,
    selected_json=EXCLUDED.selected_json, constraints_json=EXCLUDED.constraints_json,
    audit_json=EXCLUDED.audit_json;
"""


def save_optimization(rows: list[dict], job_id: str, user_id: int) -> int:
    client = get_client()
    n = 0
    for r in rows:
        client.execute(_SAVE_SQL, {
            **{k: r.get(k) for k in (
                "street_name", "facility_type", "method", "scenario_type", "n_new",
                "before_coverage", "after_coverage", "before_gini", "after_gini",
                "before_vulnerable", "after_vulnerable", "before_travel", "after_travel",
                "selected_json", "constraints_json", "audit_json",
            )},
            "job_id": job_id,
            "user_id": user_id,
        })
        n += 1
    return n


def query_result(job_id: str) -> list[dict]:
    client = get_client()
    rows = client.query(
        "SELECT street_name, facility_type, method, scenario_type, n_new, "
        "before_coverage, after_coverage, before_gini, after_gini, "
        "before_vulnerable, after_vulnerable, before_travel, after_travel, "
        "selected_json, constraints_json, audit_json, job_id, scenario_source, created_at "
        "FROM app.web_optimization_results WHERE job_id = %s ORDER BY method",
        [job_id],
    )
    # selected_json/audit_json 落库为字符串（对齐 optimizer 口径）
    return rows


def query_web_sites(street: str | None = None, facility_type: str | None = None,
                    limit: int = 200) -> list[dict]:
    """web 实验选址点（地图 web 图层数据源）。"""
    client = get_client()
    where: list[str] = []
    params: list = []
    if street:
        where.append("street_name = %s")
        params.append(street)
    if facility_type:
        where.append("facility_type = %s")
        params.append(facility_type)
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    params.append(limit)
    return client.query(
        "SELECT street_name, facility_type, method, n_new, selected_json, job_id, created_at "
        f"FROM app.web_optimization_results{where_sql} "
        "ORDER BY created_at DESC LIMIT %s",
        params,
    )
