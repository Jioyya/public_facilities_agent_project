"""Second-pass diagnostic classification using evaluation-method decisions."""
from __future__ import annotations

import json
from collections import defaultdict
from typing import Dict, Iterable, List, Optional


DIMENSIONS = {
    "coverage": "coverage_rate",
    "equity": "accessibility_gini",
    "elderly": "elderly_coverage_gap",
}


def average_percentile(values: List[float], value: float) -> float:
    if not values:
        return 0.5
    less = sum(item < value for item in values)
    equal = sum(item == value for item in values)
    return (less + 0.5 * equal) / len(values)


def diagnostic_badness(
    value: Optional[float],
    peer_values: List[float],
    method: str,
    direction: str,
    ideal_value: Optional[float],
    zero_is_ideal: bool = False,
) -> Optional[float]:
    """Return a comparable 0..1 diagnostic badness score (larger is worse)."""
    if value is None:
        return None
    value = float(value)
    if zero_is_ideal and value <= 0.0:
        return 0.0
    if method in {"relative_compare", "rule_weighted"}:
        comparison_values = (
            [float(item) for item in peer_values if float(item) > 0.0]
            if zero_is_ideal else peer_values
        )
        percentile = average_percentile(comparison_values, value)
        return percentile if direction == "higher_worse" else 1.0 - percentile
    if method == "ceiling_gap":
        return min(max(1.0 - value, 0.0), 1.0)
    if method == "threshold":
        ideal = float(ideal_value or 0.0)
        scale = max(abs(ideal), 1e-9)
        if direction == "higher_worse":
            gap = max(value - ideal, 0.0)
        else:
            gap = max(ideal - value, 0.0)
        return min(gap / scale, 1.0)
    # Unknown method: preserve the semantic default of relative comparison.
    percentile = average_percentile(peer_values, value)
    return percentile if direction == "higher_worse" else 1.0 - percentile


def _severity(score: float) -> str:
    """Percentile-class severity; cut points describe relative ranks, not metric thresholds."""
    if score >= 0.90:
        return "critical"
    if score >= 0.75:
        return "high"
    if score >= 0.50:
        return "medium"
    return "low"


def ensure_columns(client) -> None:
    for definition in (
        "coverage_diagnostic_score DECIMAL(7,4)",
        "equity_diagnostic_score DECIMAL(7,4)",
        "elderly_diagnostic_score DECIMAL(7,4)",
        "diagnostic_eval_methods JSONB",
    ):
        client.execute(
            f"ALTER TABLE street_diagnostics ADD COLUMN IF NOT EXISTS {definition}"
        )


def refresh_relative_classification(client, type_levels: Optional[Iterable[str]] = None) -> Dict:
    """Classify all rows after raw metrics are complete.

    Relative methods compare within facility type × intrinsic scenario. Absolute
    methods retain their evidence-backed ideal value. This makes results stable
    and independent of street execution order.
    """
    ensure_columns(client)
    params = []
    where = "WHERE d.total_pop > 0"
    selected_types = sorted(set(type_levels or []))
    if selected_types:
        where += " AND d.type_level2 = ANY(%s)"
        params.append(selected_types)
    rows = client.query(
        "SELECT d.street_name, d.type_level2, d.scenario_type, d.coverage_rate, "
        "d.accessibility_gini, d.elderly_coverage_gap, d.accessibility_available "
        f"FROM street_diagnostics d {where} ORDER BY d.type_level2, d.scenario_type, d.street_name",
        params,
    )
    method_rows = client.query(
        "SELECT type_level2, metric_name, eval_method, direction, ideal_value, "
        "rule_weight, evidence_type, evidence_rule_id FROM metric_eval_methods"
    )
    methods = {
        (row["type_level2"], row["metric_name"]): row for row in method_rows
    }
    grouped = defaultdict(list)
    for row in rows:
        grouped[(row["type_level2"], row["scenario_type"])].append(row)

    counts = defaultdict(int)
    for (facility_type, scenario), group in grouped.items():
        peer_values = {
            field: [float(row[field]) for row in group if row.get(field) is not None]
            for field in DIMENSIONS.values()
        }
        for row in group:
            scores = {}
            snapshot = {"comparison_scope": "type_level2+scenario", "dimensions": {}}
            for dimension, field in DIMENSIONS.items():
                decision = methods.get((facility_type, field))
                if decision is None:
                    raise RuntimeError(
                        f"metric_eval_methods缺少 {facility_type}/{field}；先刷新评价方法决策"
                    )
                value = None if row.get(field) is None else float(row[field])
                score = diagnostic_badness(
                    value,
                    peer_values[field],
                    decision["eval_method"],
                    decision["direction"],
                    decision.get("ideal_value"),
                    zero_is_ideal=(field == "elderly_coverage_gap"),
                )
                scores[dimension] = score
                snapshot["dimensions"][dimension] = {
                    "field": field,
                    "method": decision["eval_method"],
                    "direction": decision["direction"],
                    "ideal_value": (
                        None if decision.get("ideal_value") is None
                        else float(decision["ideal_value"])
                    ),
                    "evidence_type": decision.get("evidence_type") or "",
                    "evidence_rule_id": decision.get("evidence_rule_id") or "",
                }
            active = {name: value for name, value in scores.items() if value is not None}
            if not active:
                primary_issue, severity = "none", "low"
            else:
                primary_issue = max(active, key=active.get)
                maximum = active[primary_issue]
                severity = _severity(maximum)
                if severity == "low":
                    primary_issue = "none"
            equity_decision = methods[(facility_type, "accessibility_gini")]
            raw_gini = row.get("accessibility_gini")
            equity_gap = None
            if raw_gini is not None and equity_decision["eval_method"] == "threshold":
                ideal = float(equity_decision.get("ideal_value") or 0.0)
                if equity_decision["direction"] == "higher_worse":
                    equity_gap = max(float(raw_gini) - ideal, 0.0)
                else:
                    equity_gap = max(ideal - float(raw_gini), 0.0)
            client.execute(
                "UPDATE street_diagnostics SET coverage_diagnostic_score=%s, "
                "equity_diagnostic_score=%s, elderly_diagnostic_score=%s, "
                "equity_gap=%s, primary_issue=%s, severity=%s, "
                "diagnostic_eval_methods=%s::jsonb, "
                "updated_at=NOW() WHERE street_name=%s AND type_level2=%s",
                [
                    scores["coverage"], scores["equity"], scores["elderly"],
                    equity_gap, primary_issue, severity,
                    json.dumps(snapshot, ensure_ascii=False),
                    row["street_name"], facility_type,
                ],
            )
            counts[severity] += 1
    return {"rows": len(rows), "groups": len(grouped), "severity": dict(counts)}
