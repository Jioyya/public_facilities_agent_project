"""Deterministic extraction of representative legacy benchmark cases."""
from __future__ import annotations

from typing import Any


def extract_representative_cases(*, facility_type: str,
                                 per_group: int = 1) -> list[dict[str, Any]]:
    """Select severe cases per morphology/problem group from PostGIS diagnostics.

    This is deliberately a read-only query. Export and manual freezing of a
    benchmark configuration remain a separate research decision.
    """
    if per_group < 1:
        raise ValueError("per_group must be positive")
    from trade_off.data.postgis_client import create_data_client

    client = create_data_client()
    sql = """
    WITH ranked AS (
        SELECT street_name, district_name, type_level2, scenario_type,
               primary_issue, severity, facility_count,
               facility_density_per_1k, coverage_rate, accessibility_gini,
               coverage_gap, equity_gap, elderly_coverage_gap,
               rule_ids, standard_source,
               ROW_NUMBER() OVER (
                   PARTITION BY scenario_type, primary_issue
                   ORDER BY CASE severity
                              WHEN 'critical' THEN 4 WHEN 'high' THEN 3
                              WHEN 'medium' THEN 2 ELSE 1 END DESC,
                            COALESCE(coverage_gap, 0) DESC,
                            COALESCE(equity_gap, 0) DESC,
                            COALESCE(elderly_coverage_gap, 0) DESC,
                            street_name
               ) AS group_rank
        FROM street_diagnostics
        WHERE type_level2 = %s
    )
    SELECT * FROM ranked
    WHERE group_rank <= %s
    ORDER BY scenario_type, primary_issue, group_rank
    """
    try:
        return list(client.query(sql, [facility_type, per_group]))
    finally:
        close = getattr(client, "close", None)
        if close:
            close()
