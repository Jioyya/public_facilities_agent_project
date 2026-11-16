"""Shared rule-evidence resolver for diagnostic evaluation methods.

Diagnosis and evaluation consumers call this module so that raw diagnosis, relative
classification, and evaluation reporting use the same evidence decision.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, Iterable, List, Optional, Tuple


METRICS = [
    ("coverage_rate", "覆盖率"),
    ("accessibility_gini", "机会可达性基尼"),
    ("travel_time_gini", "出行时间基尼"),
    ("elderly_coverage_gap", "老年覆盖缺口"),
    ("facility_density_per_1k", "每千人设施数"),
    ("avg_travel_time_min", "平均出行时间"),
]

SEMANTIC_FALLBACK = {
    "coverage_rate": ("ceiling_gap", "higher_better", 1.0),
    "accessibility_gini": ("relative_compare", "higher_worse", None),
    "travel_time_gini": ("relative_compare", "higher_worse", None),
    "elderly_coverage_gap": ("relative_compare", "higher_worse", None),
    "facility_density_per_1k": ("relative_compare", "higher_better", None),
    "avg_travel_time_min": ("threshold", "higher_worse", 15.0),
}

RULE_KEYWORDS = {
    "coverage_rate": ["覆盖", "可及", "15分钟"],
    "accessibility_gini": ["公平", "均衡", "布局", "均等", "机会"],
    "travel_time_gini": ["公平", "均衡", "布局", "均等", "出行"],
    "elderly_coverage_gap": ["老年", "友善", "养老"],
    "facility_density_per_1k": ["千人", "密度"],
    "avg_travel_time_min": ["分钟", "出行", "可达", "15"],
}

METRIC_RULE_NAME = {
    "avg_travel_time_min": "avg_travel_time",
    "coverage_rate": "coverage_rate",
    "accessibility_gini": "accessibility_gini",
    "travel_time_gini": "travel_time_gini",
    "elderly_coverage_gap": "elderly_coverage_gap",
    "facility_density_per_1k": "facility_density_per_1k",
}


def _parse_interval(expr: str) -> Optional[Tuple[Optional[float], Optional[float]]]:
    text = str(expr or "").strip()
    if len(text) < 2 or "," not in text[1:-1]:
        return None
    lower_text, upper_text = text[1:-1].split(",", 1)
    try:
        lower = float(lower_text) if lower_text.strip() else None
        upper = float(upper_text) if upper_text.strip() else None
    except ValueError:
        return None
    return lower, upper


def _interval_direction(interval):
    lower, upper = interval
    if lower is None and upper is not None:
        return "higher_worse", upper
    if lower is not None and upper is None:
        return "higher_better", lower
    if lower is not None and upper is not None:
        return ("exact" if lower == upper else "range"), lower
    return None, None


def _scope_list(value) -> List[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def ensure_eval_method_table(client) -> None:
    client.execute("""
        CREATE TABLE IF NOT EXISTS knowledge.metric_eval_methods (
            type_level2 VARCHAR(80) NOT NULL,
            metric_name VARCHAR(40) NOT NULL,
            metric_cn VARCHAR(20) DEFAULT '',
            eval_method VARCHAR(20) DEFAULT 'relative_compare',
            direction VARCHAR(16) DEFAULT '',
            ideal_value DECIMAL(10,4),
            rule_weight DECIMAL(4,2) DEFAULT 1.0,
            evidence_type VARCHAR(24) DEFAULT 'semantic_fallback',
            evidence_detail VARCHAR(200) DEFAULT '',
            evidence_rule_id VARCHAR(40) DEFAULT '',
            evidence_source VARCHAR(120) DEFAULT '',
            updated_at TIMESTAMP DEFAULT NOW(),
            PRIMARY KEY (type_level2, metric_name)
        )
    """)


def resolve_eval_methods(client, type_levels: Iterable[str]) -> List[Dict]:
    """Resolve type×metric methods from approved quantitative and qualitative rules."""
    norm_rows = client.query(
        "SELECT metric_name, requirement_expr, unit, type_level2, rule_id, "
        "source_title, review_status, executable FROM rules_norm"
    )
    norm_by_metric = defaultdict(list)
    for row in norm_rows:
        if row.get("review_status") == "approved" and row.get("executable"):
            norm_by_metric[row["metric_name"]].append(row)

    priority_rows = client.query(
        "SELECT rule_id, rule_type, rule_name, priority_expr, type_level2, "
        "severity, source_title FROM rules_priorities WHERE active"
    )
    decisions = []
    for facility_type in sorted(set(type_levels)):
        for metric, metric_cn in METRICS:
            interval = None
            evidence = None
            rule_metric = METRIC_RULE_NAME.get(metric, metric)
            for row in norm_by_metric.get(rule_metric, []):
                scopes = _scope_list(row.get("type_level2"))
                if scopes and facility_type not in scopes:
                    continue
                parsed = _parse_interval(row.get("requirement_expr"))
                if parsed:
                    interval = parsed
                    evidence = {
                        "type": "policy_standard",
                        "detail": f"{metric} {row.get('requirement_expr') or ''} {row.get('unit') or ''}".strip(),
                        "rule_id": row.get("rule_id") or "",
                        "source": row.get("source_title") or "",
                    }
                    break

            hits = []
            for row in priority_rows:
                scopes = _scope_list(row.get("type_level2"))
                if scopes and facility_type not in scopes:
                    continue
                blob = " ".join(str(row.get(key) or "") for key in ("rule_name", "priority_expr", "rule_type"))
                if any(keyword in blob for keyword in RULE_KEYWORDS.get(metric, [])):
                    hits.append(row)
            elderly_hits = [
                row for row in hits
                if "老年" in f"{row.get('rule_name') or ''}{row.get('priority_expr') or ''}"
            ]
            equity_hits = [
                row for row in hits
                if any(word in f"{row.get('rule_name') or ''}{row.get('priority_expr') or ''}"
                       for word in ("公平", "均衡", "均等"))
            ]

            if interval is not None:
                method = "threshold"
                direction, ideal = _interval_direction(interval)
                chosen = evidence
            elif elderly_hits:
                method = "rule_weighted"
                direction, ideal = SEMANTIC_FALLBACK[metric][1:]
                row = elderly_hits[0]
                chosen = {
                    "type": "priority_rule", "detail": row.get("rule_name") or "",
                    "rule_id": row.get("rule_id") or "", "source": row.get("source_title") or "",
                }
            elif equity_hits:
                method = "relative_compare"
                direction, ideal = SEMANTIC_FALLBACK[metric][1:]
                row = equity_hits[0]
                chosen = {
                    "type": "priority_rule", "detail": row.get("rule_name") or "",
                    "rule_id": row.get("rule_id") or "", "source": row.get("source_title") or "",
                }
            else:
                method, direction, ideal = SEMANTIC_FALLBACK[metric]
                chosen = {
                    "type": "semantic_fallback",
                    "detail": "规则库无适用量化标准或定性规则，按指标语义选择",
                    "rule_id": "", "source": "",
                }
            decisions.append({
                "type_level2": facility_type,
                "metric_name": metric,
                "metric_cn": metric_cn,
                "eval_method": method,
                "direction": direction,
                "ideal_value": ideal,
                "rule_weight": 1.0,
                "evidence_type": chosen["type"],
                "evidence_detail": chosen["detail"],
                "evidence_rule_id": chosen["rule_id"],
                "evidence_source": chosen["source"],
            })
    return decisions


def persist_eval_methods(client, decisions: List[Dict], overwrite: bool = False) -> None:
    ensure_eval_method_table(client)
    if overwrite:
        client.execute("DELETE FROM metric_eval_methods")
    for item in decisions:
        client.execute("""
            INSERT INTO metric_eval_methods (
                type_level2, metric_name, metric_cn, eval_method, direction,
                ideal_value, rule_weight, evidence_type, evidence_detail,
                evidence_rule_id, evidence_source
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (type_level2, metric_name) DO UPDATE SET
                metric_cn=EXCLUDED.metric_cn, eval_method=EXCLUDED.eval_method,
                direction=EXCLUDED.direction, ideal_value=EXCLUDED.ideal_value,
                rule_weight=EXCLUDED.rule_weight, evidence_type=EXCLUDED.evidence_type,
                evidence_detail=EXCLUDED.evidence_detail,
                evidence_rule_id=EXCLUDED.evidence_rule_id,
                evidence_source=EXCLUDED.evidence_source, updated_at=NOW()
        """, [
            item["type_level2"], item["metric_name"], item["metric_cn"],
            item["eval_method"], item["direction"], item["ideal_value"],
            item["rule_weight"], item["evidence_type"], item["evidence_detail"],
            item["evidence_rule_id"], item["evidence_source"],
        ])


def refresh_eval_methods(client, type_levels: Iterable[str], overwrite: bool = False) -> List[Dict]:
    decisions = resolve_eval_methods(client, type_levels)
    persist_eval_methods(client, decisions, overwrite=overwrite)
    return decisions
