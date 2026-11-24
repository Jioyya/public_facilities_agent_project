"""规则溯源：从优化结果的 audit_json.rule_audit 提取规则引用，回查 knowledge.rules_norm 原文。"""
from __future__ import annotations

import json

from ..db import get_client

_RULE_COLS = (
    "rule_id, rule_name, metric_name, requirement_kind, requirement_expr, unit, "
    "evaluation_scope, severity, source_text, source_title, source_section_title, "
    "source_document_code"
)


def _parse_jsonb(v) -> dict:
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return {}
    return {}


def rule_audit_list(row: dict) -> list[dict]:
    """行（含 audit_json）→ rule_audit 条目列表（含 rule_id 来源标注）。"""
    audit = _parse_jsonb(row.get("audit_json"))
    out = []
    for item in audit.get("rule_audit", []):
        if not isinstance(item, dict):
            continue
        out.append({
            "metric": item.get("metric"),
            "target": item.get("target"),
            "value": item.get("value"),
            "source": item.get("source"),      # rule_binding=规则库 / diagnostic_relative=诊断基准
            "rule_id": item.get("rule_id"),
        })
    return out


def rules_detail(rule_ids: list[str]) -> dict[str, dict]:
    """按 rule_id 批量回查规则库条目（含原文段落溯源）。"""
    ids = [i for i in dict.fromkeys(rule_ids) if i]
    if not ids:
        return {}
    placeholders = ", ".join(["%s"] * len(ids))
    rows = get_client().query(
        f"SELECT {_RULE_COLS} FROM knowledge.rules_norm WHERE rule_id IN ({placeholders})",
        ids,
    )
    return {r["rule_id"]: r for r in rows}


def provenance_for_row(row: dict) -> dict:
    """单条优化结果 → {rule_audit, rules}（rules 含原文段落溯源）。"""
    audit = rule_audit_list(row)
    rule_ids = [a["rule_id"] for a in audit if a.get("rule_id") and a["rule_id"] != "4_rules_applied"]
    return {"rule_audit": audit, "rules": rules_detail(rule_ids)}
