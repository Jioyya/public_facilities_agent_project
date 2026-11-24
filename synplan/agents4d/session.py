"""协商会话编排（DB 级）：单街道×类型 的完整四维协商流程 + 结果导出。

流程：merge 单轮约束 → greedy 可达探针 →（可选）LLM 提案过校验器 →
多轮协商 → 落盘 outputs/negotiation/{negotiation_audit.csv, negotiated_constraints.json,
llm_proposals.json}。
`negotiate` CLI 每组合调用一次；optimize/simulate 的接线走 config.NEGOTIATION_ROUNDS。

2026-11-11 口径重构：需求/脆弱列经 config 映射（适龄化），EvalContext 注入
路网距离矩阵（与 optimize/diagnose 同源同口径，basis 随 ctx.basis）；规则键名不改。
"""
from __future__ import annotations

import csv
import json

import numpy as np

from .. import config
from ..dataio import loaders
from ..diagnosis.standards import load_standards
from ..network.accessibility import NetworkAccessibilityEngine
from ..network.matrix import network_distance_matrix
from ..optimization.candidates import synthesize_candidates
from ..optimization.evaluator import EvalContext
from ..optimization.greedy import greedy_select
from ..optimization.optimizer import _load_diag, street_boundary_geom
from ..optimization.rule_constraints import merge_approved_rule_constraints
from ..loop.after_action_review import memories_for_negotiation
from .llm_proposer import propose_constraints, validate_proposals
from .negotiation import run_negotiation

PROPOSE_METRIC_ZH = {
    "coverage": "覆盖率下界", "accessibility_gini": "基尼上界",
    "elderly_coverage": "老年覆盖下界", "child_coverage": "儿童覆盖下界",
}


def negotiate_street(client, street: str, facility_type: str,
                     use_llm: bool = False, use_cell_cache: bool = True,
                     net_engine: NetworkAccessibilityEngine | None = None) -> dict | None:
    """单组合四维协商（路网主口径 + 适龄需求列）；无需求/候选时 None。"""
    std = load_standards(client, facility_type)
    catchment = std.access_time.value if std.access_time else 15.0
    catchment_m = catchment / 60.0 * (config.WALK_SPEED_KMH * 1000.0)
    from ..knowledge.service_radius import resolve_service_radius, radius_matrix_time
    radius_ctx = resolve_service_radius(client, facility_type)
    matrix_time = radius_matrix_time(catchment, radius_ctx)
    cells = loaders.load_street_cells(client, street, use_cache=use_cell_cache)
    if cells["pop"].size == 0:
        return None
    boundary_geom = street_boundary_geom(client, street)
    supply = loaders.load_supply(
        client, street, facility_type,
        buffer_m=max(catchment_m, radius_ctx["R_m"] if radius_ctx else 0.0))

    ex_lon_np = np.asarray([f["lon"] for f in supply], dtype=float)
    ex_lat_np = np.asarray([f["lat"] for f in supply], dtype=float)
    demand_col = config.demand_col_for(facility_type)
    vulnerable_col = config.vulnerable_col_for(facility_type)
    vul_metric = config.vulnerable_metric_for(facility_type)
    demand = np.asarray(cells[demand_col], dtype=float)

    engine, dist_exist, basis = None, None, "straightline"
    if config.ACCESSIBILITY_MODE == "network":
        engine = net_engine or NetworkAccessibilityEngine()
        dist_exist, basis = network_distance_matrix(
            engine, boundary_geom, street,
            np.asarray(cells["lon"], dtype=float), np.asarray(cells["lat"], dtype=float),
            ex_lon_np, ex_lat_np, max_time=matrix_time,
        )
        if basis != "network":
            print(f"[negotiate] {street} × {facility_type} 路网不可用，回退直线（basis={basis}）")

    cand, _ex = synthesize_candidates(
        cells["lon"], cells["lat"], demand, ex_lon_np, ex_lat_np, catchment_m,
        n_target=config.N_NEW_CAP, boundary_geom=boundary_geom,
        dist_to_existing=dist_exist)
    if not cand:
        return None

    ctx = EvalContext(
        cell_lon=cells["lon"], cell_lat=cells["lat"],
        fac_lon=np.concatenate([ex_lon_np, np.array([c.lon for c in cand])]),
        fac_lat=np.concatenate([ex_lat_np, np.array([c.lat for c in cand])]),
        pop=demand, vulnerable=loaders.baseline_vulnerable_weights(
            facility_type, demand, dist_exist, catchment_m,
            np.asarray(cells[vulnerable_col], dtype=float)),
        catchment_m=catchment_m, n_exist=len(supply),
        radius_m=radius_ctx["R_m"] if radius_ctx else None,
    )
    if engine is not None:
        dist, _b = network_distance_matrix(
            engine, boundary_geom, street,
            np.asarray(cells["lon"], dtype=float), np.asarray(cells["lat"], dtype=float),
            np.concatenate([ex_lon_np, np.array([c.lon for c in cand])]),
            np.concatenate([ex_lat_np, np.array([c.lat for c in cand])]),
            max_time=matrix_time,
        )
        ctx.dist = dist
        ctx.basis = basis
    diag = _load_diag(client, street, facility_type)
    base = merge_approved_rule_constraints(
        client, facility_type, street, diag,
        baseline_travel_min=min(ctx.evaluate([]).avg_travel_time_min, 1e9),
        vulnerable_metric=vul_metric,
    )

    probe_sel, _tr, _st = greedy_select(ctx, config.N_NEW_CAP, None)
    if radius_ctx:
        radius_ctx["unmet_now"] = ctx.evaluate([]).unmet_radius
    probe = ctx.evaluate(probe_sel)

    accepted: list[dict] = []
    rejected: list[dict] = []
    if use_llm:
        context = {
            "street": street, "facility_type": facility_type,
            "rule_soft_constraints": {k: v for k, v in base.rule_soft_constraints.items()
                                      if not k.endswith("_source")},
            "diagnosis": {k: diag.get(k) for k in
                          ("coverage_rate", "accessibility_gini", "vulnerable_coverage",
                           "access_gap", "quality_gap", "scenario_type") if k in diag},
            "probe": {"coverage": probe.coverage, "gini": probe.accessibility_gini,
                      "vulnerable": probe.vulnerable_coverage},
            # 真实规则编号供模型引用（编造编号会被校验器拒绝）
            "available_rule_ids": {a["metric"]: a["rule_id"] for a in base.audit
                                   if a.get("rule_id")
                                   and not str(a["rule_id"]).endswith("_rules_applied")
                                   and "rounds=" not in str(a["rule_id"])},
            "negotiable": {
                "coverage": [base.min_coverage * 0.85, base.rule_soft_constraints.get("min_coverage", 0.0)],
                "accessibility_gini": [base.rule_soft_constraints.get("max_gini", 1.0),
                                       base.max_gini * 1.10],
                "vulnerable": [base.min_vulnerable * 0.85,
                               base.rule_soft_constraints.get("min_vulnerable", 0.0)],
            },
        }
        # L3 条款依据包：绑定条款原文 + 检索语料（模型只能引用见过的真实编号）
        from ..knowledge.clause_retrieval import build_proposal_context

        context = build_proposal_context(client, facility_type, context)
        from ..loop.after_action_review import recall_memory
        context["agent_memory"] = recall_memory(
            client, street, facility_type,
            scenario=str(diag.get("scenario_type") or ""))
        reasoning_audit = []
        if config.AGENT_REASONING:
            from .reasoning import run_value_council
            proposals, reasoning_audit = run_value_council(context)
        else:
            proposals = propose_constraints(context, f"街道：{street}；类型：{facility_type}")
        try:
            known = {r["rule_id"] for r in client.query(
                "SELECT rule_id FROM knowledge.rules_norm")}
        except Exception:  # noqa: BLE001
            known = None
        accepted, rejected = validate_proposals(
            proposals, base, vulnerable_metric=vul_metric, known_rule_ids=known)

    neg = run_negotiation(base, probe, vulnerable_metric=vul_metric,
                          max_rounds=max(config.NEGOTIATION_ROUNDS, config.NEGOTIATION_MAX_ROUNDS)
                          if config.NEGOTIATION_ROUNDS else config.NEGOTIATION_MAX_ROUNDS,
                          external_proposals=accepted,
                          radius_ctx=radius_ctx,
                          diag=diag,
                          memories=memories_for_negotiation(
                              client, street, facility_type,
                              scenario=str(diag.get("scenario_type") or "")) or None)
    return {
        "street_name": street,
        "facility_type": facility_type,
        "metric_basis": ctx.basis,
        "demand_col": demand_col,
        "vulnerable_col": vulnerable_col,
        "base_bounds": {"min_coverage": base.min_coverage, "max_gini": base.max_gini,
                        "min_vulnerable": base.min_vulnerable},
        "final_bounds": {"min_coverage": neg.constraints.min_coverage,
                         "max_gini": neg.constraints.max_gini,
                         "min_vulnerable": neg.constraints.min_vulnerable},
        "probe": {"coverage": probe.coverage, "gini": probe.accessibility_gini,
                  "vulnerable": probe.vulnerable_coverage,
                  "unmet_radius": probe.unmet_radius},
        "radius_rule": radius_ctx,
        "rounds": neg.rounds,
        "converged": neg.converged,
        "llm_accepted": accepted,
        "llm_rejected": rejected,
        "agent_reasoning": reasoning_audit if use_llm else [],
        "constraints": neg.constraints,
    }


def export_results(results: list[dict]) -> list:
    """导出协商审计 CSV + 最终约束 JSON + LLM 提案审计；返回文件路径列表。"""
    out_dir = config.OUTPUT_DIR / "negotiation"
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list = []

    p_csv = out_dir / "negotiation_audit.csv"
    with p_csv.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["street_name", "facility_type", "round", "action", "converged",
                    "min_coverage", "max_gini", "min_vulnerable",
                    "tension_coverage", "tension_gini", "tension_vulnerable"])
        for r in results:
            for rnd in r["rounds"]:
                b, t = rnd["bounds"], rnd["tensions"]
                w.writerow([r["street_name"], r["facility_type"], rnd["round"],
                            rnd["action"], r["converged"],
                            b["min_coverage"], b["max_gini"], b["min_vulnerable"],
                            t.get("支撑能力-覆盖", ""), t.get("空间品质-均衡", ""),
                            t.get("空间品质-脆弱", "")])
    paths.append(p_csv)

    p_json = out_dir / "negotiated_constraints.json"
    p_json.write_text(json.dumps(
        [{k: r[k] for k in ("street_name", "facility_type", "base_bounds",
                            "final_bounds", "probe", "converged")} for r in results],
        ensure_ascii=False, indent=2), encoding="utf-8")
    paths.append(p_json)

    llm_rows = [{"street_name": r["street_name"], "facility_type": r["facility_type"],
                 **p} for r in results for p in r["llm_accepted"]]
    rej_rows = [{"street_name": r["street_name"], "facility_type": r["facility_type"],
                 **p} for r in results for p in r["llm_rejected"]]
    if llm_rows or rej_rows:
        p_llm = out_dir / "llm_proposals.json"
        p_llm.write_text(json.dumps({"accepted": llm_rows, "rejected": rej_rows},
                                    ensure_ascii=False, indent=2), encoding="utf-8")
        paths.append(p_llm)
        # 人类可读审核报告（接纳/拒绝全过程 + 条款依据）
        from ..knowledge.clause_retrieval import enrich_proposals as _enrich, review_markdown
        from ..db.postgis_client import PostGISClient

        client2 = PostGISClient()
        try:
            acc_e = _enrich(client2, llm_rows)
            rej_e = _enrich(client2, rej_rows)
        finally:
            client2.close()
        md = ["# LLM 提案审核（negotiate 会话汇总）", ""]
        for r in results:
            if not r["llm_accepted"] and not r["llm_rejected"]:
                continue
            acc = [p for p in acc_e if p.get("street_name") == r["street_name"]
                   and p.get("facility_type") == r["facility_type"]]
            rej = [p for p in rej_e if p.get("street_name") == r["street_name"]
                   and p.get("facility_type") == r["facility_type"]]
            md.append(review_markdown(
                {"street": r["street_name"], "ftype": r["facility_type"]}, acc, rej,
                r.get("base_bounds"), r.get("final_bounds")))
        p_md = out_dir / "llm_proposals_review.md"
        p_md.write_text("\n".join(md), encoding="utf-8")
        paths.append(p_md)
    return paths
