"""step1：教育+医疗规则绑定全量审计（W0 验收物）。

产出（写 outputs/rule_audit/）：
  1. bindings_audit.csv —— 目标设施类型全部绑定逐行（含维度标注、binding_status、溯源）
  2. binding_status_summary.csv —— 六态 × consumer_stage × 维度 统计
  3. missing_data_gap.csv —— binding_status='missing_data' 数据缺口清单（结题报告数据说明章引用）
  4. disambiguation_checks.csv —— 每个 (type, metric, stage) 三级解析结果（含 source_level）
  5. source_level_summary.csv —— rule_binding/rule_norm_direct/methodology_default/none 分布（W1 验收证据）
  6. 写 knowledge.disambiguation_audit 表（全部解析留痕，冲突/非唯一项待人工确认）
  7. unmapped_metrics.csv —— 四维注册表未归类指标清单
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from .. import config
from ..db.postgis_client import PostGISClient
from .dimensions import DIMENSION, metric_dimension
from .runtime_provider import RuntimeRuleProvider, type_matches

AUDIT_SQL = """
SELECT rb.binding_id, rb.source_rule_table, rb.source_rule_id, rb.consumer_stage,
       rb.runtime_metric_name, rb.canonical_unit, rb.compiled_requirement_kind,
       rb.compiled_requirement_expr, rb.binding_status, rb.binding_errors,
       rb.binding_warnings, rb.severity AS binding_severity,
       rn.rule_name, rn.metric_name,
       rn.type_level2, rn.type_level3,
       rn.authority_level, rn.legal_effect, rn.severity AS rule_severity,
       rn.source_title, rn.source_clause_id, rn.source_effective_date,
       rn.review_status, rn.active
FROM knowledge.rules_runtime_bindings rb
LEFT JOIN knowledge.rules_norm rn
       ON rb.source_rule_table = 'rules_norm' AND rb.source_rule_id = rn.rule_id
WHERE rb.active = TRUE
ORDER BY rb.consumer_stage, rb.runtime_metric_name, rb.binding_id
"""


def _type_match(row: dict, facility_type: str) -> bool:
    """与 RuntimeRuleProvider.type_matches 同口径（L3 限定优先，含全域规则）。"""
    return type_matches(facility_type, row.get("type_level2"), row.get("type_level3"))


def _facility_label(row: dict) -> str:
    l2 = row.get("type_level2") or []
    l3 = row.get("type_level3") or []
    if not l2 and not l3:
        return "（全域/通用）"
    return " | ".join(l2 + l3)


def run_binding_audit(client: PostGISClient | None = None, out_dir: Path | None = None) -> dict:
    own = client is None
    client = client or PostGISClient()
    out_dir = out_dir or (config.OUTPUT_DIR / "rule_audit")
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = client.query(AUDIT_SQL)
    targets = list(config.FACILITY_TYPES.keys())

    # -- 1. 目标类型绑定逐行 -------------------------------------------------
    audit_rows: list[dict] = []
    for r in rows:
        for ftype in targets:
            if not _type_match(r, ftype):
                continue
            dim, hit = metric_dimension(r.get("runtime_metric_name") or "")
            audit_rows.append(
                {
                    "facility_type": ftype,
                    "binding_id": r.get("binding_id"),
                    "source_rule_table": r.get("source_rule_table"),
                    "source_rule_id": r.get("source_rule_id"),
                    "rule_name": r.get("rule_name"),
                    "consumer_stage": r.get("consumer_stage"),
                    "runtime_metric_name": r.get("runtime_metric_name"),
                    "requirement_kind": r.get("compiled_requirement_kind"),
                    "requirement_expr": r.get("compiled_requirement_expr"),
                    "unit": r.get("canonical_unit"),
                    "binding_status": r.get("binding_status"),
                    "binding_errors": r.get("binding_errors"),
                    "dimension": dim,
                    "dimension_match": hit,
                    "authority_level": r.get("authority_level"),
                    "legal_effect": r.get("legal_effect"),
                    "severity": r.get("rule_severity") or r.get("binding_severity"),
                    "effective_date": r.get("source_effective_date"),
                    "source_title": r.get("source_title"),
                    "source_clause_id": r.get("source_clause_id"),
                }
            )

    _write_csv(out_dir / "bindings_audit.csv", audit_rows)

    # -- 2. 统计 -------------------------------------------------------------
    summary: dict[tuple, int] = {}
    for a in audit_rows:
        key = (a["facility_type"], a["binding_status"], a["consumer_stage"], a["dimension"])
        summary[key] = summary.get(key, 0) + 1
    summary_rows = [
        {
            "facility_type": k[0],
            "binding_status": k[1],
            "consumer_stage": k[2],
            "dimension": k[3],
            "count": v,
        }
        for k, v in sorted(summary.items())
    ]
    _write_csv(out_dir / "binding_status_summary.csv", summary_rows)

    # -- 3. 数据缺口清单 ------------------------------------------------------
    gap_rows = [
        {
            "facility_type": a["facility_type"],
            "source_rule_id": a["source_rule_id"],
            "rule_name": a["rule_name"],
            "consumer_stage": a["consumer_stage"],
            "runtime_metric_name": a["runtime_metric_name"],
            "binding_errors": a["binding_errors"],
            "source_title": a["source_title"],
        }
        for a in audit_rows
        if a["binding_status"] == "missing_data"
    ]
    _write_csv(out_dir / "missing_data_gap.csv", gap_rows)

    # -- 4. 消歧检查（对 diagnostic_threshold + optimizer 各 stage 逐指标试解析）-
    provider = RuntimeRuleProvider(client, strict=True)
    stages = (
        "diagnostic_threshold",
        "optimizer_scenario_constraint",
        "optimizer_spatial_param",
        "service_compliance",
    )
    check_rows: list[dict] = []
    source_level_counts: dict[str, int] = {}
    all_audit_rows: list[dict] = []
    for ftype in targets:
        provider_ft = RuntimeRuleProvider(
            client, strict=True, method_defaults=config.method_defaults_for(ftype)
        )
        binding_set = provider_ft.resolve_binding_set(ftype, stages=stages)
        all_audit_rows.extend(provider_ft.flush_audit())
        for key, resolved in sorted(binding_set.items()):
            source_level_counts[resolved.source] = source_level_counts.get(resolved.source, 0) + 1
            check_rows.append(
                {
                    "facility_type": ftype,
                    "stage_metric": key,
                    "standard_value": resolved.standard_value,
                    "requirement_expr": resolved.requirement_expr,
                    "unit": resolved.unit,
                    "source_level": resolved.source,
                    "strategy": resolved.disambiguation,
                    "conflict": resolved.conflict,
                    "confidence": resolved.confidence,
                    "chosen_rule_id": resolved.source_rule_id,
                    "chosen_source_title": resolved.source_title,
                    "dimension": resolved.dimension,
                    "n_candidates": len(resolved.candidates_considered),
                }
            )
    _write_csv(out_dir / "disambiguation_checks.csv", check_rows)
    _write_csv(
        out_dir / "source_level_summary.csv",
        [{"source_level": k, "count": v} for k, v in sorted(source_level_counts.items())],
    )

    # -- 5. 写 knowledge.disambiguation_audit（幂等：全部解析留痕入库）-
    audit_db_rows = all_audit_rows
    n_db = 0
    if audit_db_rows:
        client.execute(
            """
            CREATE TABLE IF NOT EXISTS knowledge.disambiguation_audit (
                audit_id text PRIMARY KEY,
                facility_type text NOT NULL,
                metric_name text NOT NULL,
                consumer_stage text NOT NULL,
                chosen_rule_id text,
                chosen_expr text,
                strategy text,
                standard_value double precision,
                conflict boolean DEFAULT false,
                confidence double precision,
                candidates jsonb NOT NULL,
                manual_confirmed boolean DEFAULT false,
                confirmed_by text,
                confirmed_at timestamptz,
                created_at timestamptz DEFAULT now()
            )
            """
        )
        for row in audit_db_rows:
            audit_id = f"{row['facility_type']}|{row['consumer_stage']}|{row['metric_name']}"
            client.execute(
                """
                INSERT INTO knowledge.disambiguation_audit
                    (audit_id, facility_type, metric_name, consumer_stage, chosen_rule_id,
                     chosen_expr, strategy, standard_value, conflict, confidence, candidates)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (audit_id) DO UPDATE SET
                    chosen_rule_id = EXCLUDED.chosen_rule_id,
                    chosen_expr = EXCLUDED.chosen_expr,
                    strategy = EXCLUDED.strategy,
                    standard_value = EXCLUDED.standard_value,
                    conflict = EXCLUDED.conflict,
                    confidence = EXCLUDED.confidence,
                    candidates = EXCLUDED.candidates,
                    created_at = now()
                """,
                [
                    audit_id,
                    row["facility_type"],
                    row["metric_name"],
                    row["consumer_stage"],
                    row.get("chosen_rule_id"),
                    row.get("chosen_expr"),
                    row.get("strategy"),
                    row.get("standard_value"),
                    bool(row.get("conflict")),
                    row.get("confidence"),
                    json.dumps(row.get("candidates") or [], ensure_ascii=False, default=str),
                ],
            )
            n_db += 1

    # -- 6. 四维注册表未归类清单 ----------------------------------------------
    unmapped = sorted(
        {
            a["runtime_metric_name"]
            for a in audit_rows
            if a["dimension"] == DIMENSION.UNMAPPED and a["runtime_metric_name"]
        }
    )
    _write_csv(out_dir / "unmapped_metrics.csv", [{"metric_name": m} for m in unmapped])

    if own:
        client.close()

    stats = {
        "total_bindings_active": len(rows),
        "target_type_rows": len(audit_rows),
        "disambiguation_checks": len(check_rows),
        "source_level_counts": source_level_counts,
        "audit_db_rows": n_db,
        "missing_data_rows": len(gap_rows),
        "unmapped_metrics": len(unmapped),
        "out_dir": str(out_dir),
    }
    (out_dir / "audit_stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return stats


def _write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8-sig")
        return
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
