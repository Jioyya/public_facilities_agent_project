"""W3 典型街道优化编排：装载 → 候选合成 → 规则约束 → 三方法 → 落库/导出。

方法：
- greedy        Greedy-Coverage（无规则，覆盖增益贪心）
- nsga2         NSGA-II（无规则，四目标帕累托）
- rules_nsga2   Rules+NSGA-II（规则松弛硬约束 + 优先级偏移 + 约束占优）

2026-11-11 口径重构：
- 需求/脆弱列经 config.demand_col_for / vulnerable_col_for（适龄化）；
- EvalContext 注入路网距离矩阵（network.matrix，basis 留痕 audit_json）；
- 候选合成盲区判定同步用路网矩阵切片（k-medoids/最小间距保持直线）。

落表 optimization.street_optimization_v2（PK street+type+method，幂等 upsert）。
"""
from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path

import numpy as np

from .. import config
from ..dataio import loaders
from ..db.postgis_client import PostGISClient
from ..diagnosis.engine import classify_morphology
from ..diagnosis.standards import load_standards
from ..network.accessibility import NetworkAccessibilityEngine
from ..network.matrix import network_distance_matrix
from .candidates import synthesize_candidates
from .evaluator import EvalContext, EvalResult
from .greedy import greedy_select
from .nsga2 import nsga2_select
from .rule_constraints import merge_approved_rule_constraints

DDL = """
CREATE SCHEMA IF NOT EXISTS optimization;
CREATE TABLE IF NOT EXISTS optimization.street_optimization_v2 (
    street_name text NOT NULL,
    facility_type text NOT NULL,
    method text NOT NULL,
    scenario_type text,
    n_new int,
    before_coverage numeric,
    after_coverage numeric,
    before_gini numeric,
    after_gini numeric,
    before_vulnerable numeric,
    after_vulnerable numeric,
    before_travel numeric,
    after_travel numeric,
    selected_json jsonb,
    constraints_json jsonb,
    audit_json jsonb,
    updated_at timestamptz DEFAULT now(),
    PRIMARY KEY (street_name, facility_type, method)
);
"""

UPSERT = """
INSERT INTO optimization.street_optimization_v2 (
    street_name, facility_type, method, scenario_type, n_new,
    before_coverage, after_coverage, before_gini, after_gini,
    before_vulnerable, after_vulnerable, before_travel, after_travel,
    selected_json, constraints_json, audit_json)
VALUES (%(street_name)s, %(facility_type)s, %(method)s, %(scenario_type)s, %(n_new)s,
    %(before_coverage)s, %(after_coverage)s, %(before_gini)s, %(after_gini)s,
    %(before_vulnerable)s, %(after_vulnerable)s, %(before_travel)s, %(after_travel)s,
    %(selected_json)s, %(constraints_json)s, %(audit_json)s)
ON CONFLICT (street_name, facility_type, method) DO UPDATE SET
    scenario_type=EXCLUDED.scenario_type, n_new=EXCLUDED.n_new,
    before_coverage=EXCLUDED.before_coverage, after_coverage=EXCLUDED.after_coverage,
    before_gini=EXCLUDED.before_gini, after_gini=EXCLUDED.after_gini,
    before_vulnerable=EXCLUDED.before_vulnerable, after_vulnerable=EXCLUDED.after_vulnerable,
    before_travel=EXCLUDED.before_travel, after_travel=EXCLUDED.after_travel,
    selected_json=EXCLUDED.selected_json, constraints_json=EXCLUDED.constraints_json,
    audit_json=EXCLUDED.audit_json, updated_at=now();
"""


def _load_diag(client: PostGISClient, street: str, ftype: str) -> dict:
    row = client.query_one(
        "SELECT * FROM diagnostic.street_diagnostics_v2 "
        "WHERE street_name=%s AND facility_type=%s",
        [street, ftype],
    )
    return dict(row) if row else {}


def street_boundary_geom(client: PostGISClient, street: str):
    """读取街道边界并解码为 shapely 几何（查询下沉 loaders，此处保留解码别名）。

    closed_loop / agents4d 沿用本入口；shapely 解码供候选过滤 contains 判定，
    路网引擎对 WKB hex 另有内部解码。
    """
    import shapely

    raw = loaders.street_boundary_geom(client, street)
    if raw is None:
        raise ValueError(f"街道不存在：{street}")
    if isinstance(raw, memoryview):
        raw = bytes(raw)
    return shapely.from_wkb(raw) if isinstance(raw, (str, bytes)) else raw


def _selection_increment(ctx: EvalContext, sel: list[int], cand: list,
                         cells: dict, demand_col: str, catchment_m: float) -> list[dict] | None:
    """policy 模式：每选中候选相对现状供给的增量覆盖格网（市级择优的数据基础）。

    返回 [{cand_id, lon, lat, source, increment_pop, cells:[[lon,lat,pop],...]}]；
    格网键为全局经纬度（跨街道可比），cells 只含未被现状覆盖的格网——
    市级择优按 covered_mask 并集去重后取人口边际收益。
    """
    if ctx.dist is None or not sel:
        return None
    dist = ctx.dist
    pop = np.asarray(cells[demand_col], dtype=float)
    lon_all = np.asarray(cells["lon"], dtype=float)
    lat_all = np.asarray(cells["lat"], dtype=float)
    covered_existing = ((dist[:, :ctx.n_exist] <= catchment_m).any(axis=1)
                        if ctx.n_exist else np.zeros(dist.shape[0], dtype=bool))
    out: list[dict] = []
    for j in sel:
        cov = (dist[:, ctx.n_exist + j] <= catchment_m) & ~covered_existing
        idx = np.where(cov)[0]
        c = cand[j]
        out.append({
            "cand_id": c.cand_id, "lon": c.lon, "lat": c.lat, "source": c.source,
            "increment_pop": round(float(pop[idx].sum()), 1),
            "cells": [[round(float(lon_all[i]), 6), round(float(lat_all[i]), 6),
                       round(float(pop[i]), 1)] for i in idx],
        })
    return out


def optimize_street(
    client: PostGISClient,
    street: str,
    facility_type: str,
    methods: tuple[str, ...] = ("greedy", "nsga2", "rules_nsga2"),
    use_cell_cache: bool = True,
    net_engine: NetworkAccessibilityEngine | None = None,
    diagnosis: dict | None = None,
) -> list[dict]:
    """单街道 × 单类型三方法优化（路网主口径 + 适龄需求列）。

    距离矩阵在入口一次性算好（n_cells × (n_exist+候选池)）注入 EvalContext，
    NSGA-II 内层纯 numpy 列切片零改动；net_engine 可跨街道共享。
    """
    std = load_standards(client, facility_type)
    catchment = std.access_time.value if std.access_time else 15.0
    catchment_m = catchment / 60.0 * (config.WALK_SPEED_KMH * 1000.0)
    from ..knowledge.service_radius import resolve_service_radius, radius_matrix_time
    radius_ctx = resolve_service_radius(client, facility_type)
    matrix_time = radius_matrix_time(catchment, radius_ctx)
    cells = loaders.load_street_cells(client, street, use_cache=use_cell_cache)
    if cells["pop"].size == 0:
        return []
    meta = loaders.street_meta(client, street)
    boundary_geom = street_boundary_geom(client, street)

    # -- policy 模式：千人指标合格街道池门控（fixed8 模式跳过，旧口径不变） ------
    cap_s = config.N_NEW_CAP
    policy_audit = None
    if config.N_NEW_CAP_MODE == "policy":
        from .policy_caps import street_policy_cap

        diag_for_gate = diagnosis if diagnosis is not None else _load_diag(client, street, facility_type)
        pol = street_policy_cap(std, diag_for_gate, facility_type)
        cap_s = min(pol["cap"], config.N_NEW_CAP)
        policy_audit = pol["audit"]
        if cap_s <= 0:
            # 规模达标·本期不建：返回空（runner 层先查池状态并写 pool_out，不会走到这里）
            return []

    demand_col = config.demand_col_for(facility_type)
    vulnerable_col = config.vulnerable_col_for(facility_type)
    vul_metric = config.vulnerable_metric_for(facility_type)

    supply = loaders.load_supply(
        client, street, facility_type,
        buffer_m=max(catchment_m, radius_ctx["R_m"] if radius_ctx else 0.0))
    ex_lon = np.array([f["lon"] for f in supply], dtype=float)
    ex_lat = np.array([f["lat"] for f in supply], dtype=float)

    cell_lon = np.asarray(cells["lon"], dtype=float)
    cell_lat = np.asarray(cells["lat"], dtype=float)

    # 路网矩阵（先 cells×现有设施，供盲区判定与评估同源同口径；候选点确定后扩全矩阵）
    dist_exist, basis = None, "straightline"
    engine = None
    if config.ACCESSIBILITY_MODE == "network":
        engine = net_engine or NetworkAccessibilityEngine()
        dist_exist, basis = network_distance_matrix(
            engine, boundary_geom, street,
            cell_lon, cell_lat, ex_lon, ex_lat, max_time=matrix_time,
        )
        if basis != "network":
            print(f"[optimize] {street} × {facility_type} 路网不可用，回退直线（basis={basis}）")

    cand, excluded = synthesize_candidates(
        cell_lon, cell_lat, np.asarray(cells[demand_col], dtype=float),
        ex_lon, ex_lat, catchment_m,
        n_target=config.N_NEW_CAP, boundary_geom=boundary_geom,
        dist_to_existing=dist_exist,
        min_demand=(config.NEWFAC_MIN_DEMAND.get(facility_type, 0.0)
                    if config.N_NEW_CAP_MODE == "policy" else 0.0),
    )
    from .spatial_constraints import screen_candidates
    cand, spatial_audit = screen_candidates(
        client, cand, facility_type=facility_type)
    excluded.extend(["spatial_rule_exclude"] * sum(
        r["decision"] == "excluded" for r in spatial_audit))
    if not cand:
        return []

    all_lon = np.concatenate([ex_lon, np.array([c.lon for c in cand])])
    all_lat = np.concatenate([ex_lat, np.array([c.lat for c in cand])])
    vul = loaders.baseline_vulnerable_weights(
        facility_type, np.asarray(cells[demand_col], dtype=float), dist_exist,
        catchment_m, np.asarray(cells[vulnerable_col], dtype=float),
    )

    ctx = EvalContext(
        cell_lon=cell_lon, cell_lat=cell_lat, fac_lon=all_lon, fac_lat=all_lat,
        pop=np.asarray(cells[demand_col], dtype=float), vulnerable=vul,
        catchment_m=catchment_m, n_exist=len(supply),
        radius_m=radius_ctx["R_m"] if radius_ctx else None,
    )
    if engine is not None:
        dist, _b = network_distance_matrix(
            engine, boundary_geom, street,
            cell_lon, cell_lat, all_lon, all_lat, max_time=matrix_time,
        )
        ctx.dist = dist
        ctx.basis = basis

    if radius_ctx:
        radius_ctx["unmet_now"] = ctx.evaluate([]).unmet_radius

    diag = diagnosis if diagnosis is not None else _load_diag(client, street, facility_type)
    baseline_travel = ctx.evaluate([]).avg_travel_time_min
    constraints = merge_approved_rule_constraints(
        client, facility_type, street, diag,
        baseline_travel_min=min(baseline_travel, 1e9),
        vulnerable_metric=vul_metric,
    )

    n_cap = cap_s
    # -- 四维价值智能体多轮协商（SYNPLAN_NEGOTIATION_ROUNDS>0 时启用；0=与 W3 同解）--
    neg_log: list[dict] = []
    llm_audit: dict | None = None
    external_proposals: list[dict] | None = None
    if config.NEGOTIATION_ROUNDS > 0:
        from ..agents4d import run_negotiation
        from ..loop.after_action_review import memories_for_negotiation

        probe_sel, _tr, _st = greedy_select(ctx, n_cap, None)
        probe_res = ctx.evaluate(probe_sel)
        # -- L1 升级：LLM 提案接入协商（SYNPLAN_LLM_IN_LOOP=1；默认关=逐比特同上）--
        # 提案强制过 validate_proposals（指标白名单 + rule_id 存在性 + 可谈区间），
        # 仅作为协商初始界；任何失败（无 KEY/超时/格式错）→ 空提案 → 纯确定性路径
        if config.LLM_IN_LOOP:
            from ..agents4d.llm_proposer import propose_constraints, validate_proposals
            from ..knowledge.clause_retrieval import build_proposal_context, enrich_proposals
            from ..nl.llm_client import COMPAT_PROVIDERS

            if str(config.LLM_PROPOSER).strip().lower() in COMPAT_PROVIDERS:
                context = {
                    "street": street, "facility_type": facility_type,
                    "rule_soft_constraints": {
                        k: v for k, v in constraints.rule_soft_constraints.items()
                        if not k.endswith("_source")},
                    "diagnosis": {k: diag.get(k) for k in (
                        "coverage_rate", "accessibility_gini", "vulnerable_coverage",
                        "access_gap", "quality_gap", "severity_overall", "scenario_type")
                        if k in diag},
                    "probe": {"coverage": probe_res.coverage,
                              "gini": probe_res.accessibility_gini,
                              "vulnerable": probe_res.vulnerable_coverage},
                    "radius": ({"R_m": radius_ctx["R_m"], "unmet_now": radius_ctx["unmet_now"]}
                               if radius_ctx else None),
                    "negotiable": {
                        "coverage": [constraints.min_coverage * 0.85,
                                     float(constraints.rule_soft_constraints.get("min_coverage", 0.0) or 0.0)],
                        "accessibility_gini": [float(constraints.rule_soft_constraints.get("max_gini", 1.0) or 1.0),
                                               constraints.max_gini * 1.10],
                        "vulnerable": [constraints.min_vulnerable * 0.85,
                                       float(constraints.rule_soft_constraints.get("min_vulnerable", 0.0) or 0.0)],
                    },
                }
                context = build_proposal_context(
                    client, facility_type, context)
                from ..loop.after_action_review import recall_memory
                context["agent_memory"] = recall_memory(
                    client, street, facility_type,
                    scenario=str(diag.get("scenario_type") or ""))
                reasoning_audit = []
                if config.AGENT_REASONING:
                    from ..agents4d.reasoning import run_value_council
                    try:
                        raw, reasoning_audit = run_value_council(context)
                    except Exception:
                        if config.LLM_REQUIRED:
                            raise
                        raw = []
                else:
                    raw = propose_constraints(
                        context, f"街道：{street}；类型：{facility_type}",
                        required=bool(getattr(config, "LLM_REQUIRED", False)))
                try:
                    known = {r["rule_id"] for r in client.query(
                        "SELECT rule_id FROM knowledge.rules_norm")}
                except Exception:  # noqa: BLE001
                    known = None
                accepted, rejected = validate_proposals(
                    raw, constraints, vulnerable_metric=vul_metric, known_rule_ids=known)
                external_proposals = accepted
                llm_audit = {"provider": str(config.LLM_PROPOSER),
                             "model": str(config.LLM_MODEL),
                             "n_raw": len(raw),
                             "agent_reasoning": reasoning_audit,
                             "accepted": enrich_proposals(client, accepted),
                             "rejected": enrich_proposals(client, rejected)}

        neg = run_negotiation(constraints, probe_res,
                              vulnerable_metric=vul_metric, diag=diag,
                              memories=memories_for_negotiation(
                                  client, street, facility_type,
                                  scenario=str(diag.get("scenario_type") or "")) or None,
                              radius_ctx=radius_ctx,
                              external_proposals=external_proposals)
        constraints = neg.constraints
        neg_log = neg.rounds
    results: list[dict] = []
    for method in methods:
        if method == "greedy":
            sel, trace, stop = greedy_select(ctx, n_cap, None)
        elif method == "nsga2":
            sel, best, pareto = nsga2_select(ctx, n_cap, None)
            stop = f"pareto_knee(|F0|={len(pareto)})"
        elif method == "rules_nsga2":
            sel, best, pareto = nsga2_select(ctx, n_cap, constraints)
            stop = f"rule_feasible_knee(|F0|={len(pareto)})"
        else:
            continue
        before = ctx.evaluate([])
        after = ctx.evaluate(sel)
        rule_violation = constraints.violation(
            after.coverage, after.accessibility_gini, after.vulnerable_coverage,
            after.unmet_radius, after.avg_travel_time_min)
        if method == "rules_nsga2" and rule_violation > 1e-9:
            stop = f"nonfeasible_pareto_fallback(violation={rule_violation:.6f})"
        selection_increment = (_selection_increment(ctx, sel, cand, cells, demand_col, catchment_m)
                               if config.N_NEW_CAP_MODE == "policy" else None)
        row = {
            "street_name": street,
            "facility_type": facility_type,
            "method": method,
            "scenario_type": diag.get("scenario_type") or classify_morphology(meta.get("isf")),
            "n_new": after.n_new,
            "before_coverage": round(before.coverage, 4),
            "after_coverage": round(after.coverage, 4),
            "before_gini": round(before.accessibility_gini, 4),
            "after_gini": round(after.accessibility_gini, 4),
            "before_vulnerable": round(before.vulnerable_coverage, 4),
            "after_vulnerable": round(after.vulnerable_coverage, 4),
            "before_travel": round(min(before.avg_travel_time_min, 999), 2),
            "after_travel": round(min(after.avg_travel_time_min, 999), 2),
            "after_unmet_radius": round(after.unmet_radius, 4),
            "common_rule_violation": round(rule_violation, 6),
            "common_rule_feasible": rule_violation <= 1e-9,
            "selected_json": json.dumps([
                {"cand_id": cand[i].cand_id, "lon": cand[i].lon, "lat": cand[i].lat,
                 "source": cand[i].source} for i in sel
            ], ensure_ascii=False),
            "constraints_json": json.dumps({
                "min_coverage": constraints.min_coverage,
                "max_gini": constraints.max_gini,
                "min_vulnerable": constraints.min_vulnerable,
                "max_unmet_radius": constraints.max_unmet_radius,
                "max_avg_travel_time": constraints.max_avg_travel_time,
                "travel_time_hard": constraints.travel_time_hard,
                "rules_enabled_for_arm": method == "rules_nsga2",
                "rule_soft_constraints": constraints.rule_soft_constraints,
                "rule_priority_offsets": constraints.rule_priority_offsets,
            }, ensure_ascii=False),
            "audit_json": json.dumps({
                "rule_audit": constraints.audit,
                "negotiation_rounds": neg_log,
                "candidate_pool": len(cand),
                "candidate_excluded": excluded,
                "spatial_screen": spatial_audit,
                "stop_reason": stop,
                "catchment_m": catchment_m,
                "n_exist": len(supply),
                "metric_basis": ctx.basis,
                "demand_col": demand_col,
                "demand_pop": float(np.asarray(cells[demand_col], dtype=float).sum()),
                "vulnerable_col": vulnerable_col,
                "vulnerable_metric": vul_metric,
                "vulnerable_population_basis": (
                    "baseline_underserved_stage_population" if config.FACILITY_TYPES[facility_type]["domain"] == "edu"
                    and dist_exist is not None else
                    "demographic_group_or_straightline_fallback"),
                "after_unmet_radius": after.unmet_radius,
                "common_rule_violation": rule_violation,
                "common_rule_feasible": rule_violation <= 1e-9,
                "radius_anchor": radius_ctx,
                **({"policy_gate": policy_audit, "street_cap": cap_s,
                    "selection_increment": selection_increment}
                   if config.N_NEW_CAP_MODE == "policy" else {}),
            }, ensure_ascii=False),
        }
        if llm_audit is not None:
            row["audit_json"] = json.dumps({
                **json.loads(row["audit_json"]),
                "llm_proposals": llm_audit,
            }, ensure_ascii=False)
        results.append(row)
    return results


def persist(rows: list[dict], client: PostGISClient) -> int:
    client.execute(DDL)
    n = 0
    for r in rows:
        client.execute(UPSERT, {**r, "selected_json": r["selected_json"],
                                "constraints_json": r["constraints_json"],
                                "audit_json": r["audit_json"]})
        n += 1
    return n


def export_csv(rows: list[dict]) -> Path:
    out_dir = config.OUTPUT_DIR / "optimization"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "street_optimization_v2.csv"
    fields = [k for k in rows[0].keys() if not k.endswith("_json")]
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return out
