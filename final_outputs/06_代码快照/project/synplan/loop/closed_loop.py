"""SimInformedLoop：优化↔仿真闭环（项目书"优化决策-仿真交互验证"）。

- R0 规则基线：Rules+NSGA-II（与 W3 street_optimization_v2.rules_nsga2 同口径同解）
- R1 仿真修正：居民智能体分配 → 适应度 = 规则加权分 − λ_c·overflow_ratio，
  coverage 目标换有效覆盖 → NSGA-II 重选
- R2 约束反馈：overflow > 触发阈值时，对 saturated 设施盲区补候选
  （超载设施高分配单元重聚合为候选点），n_cap 上调至 LOOP_N_NEW_CAP_R2 重跑

韧性指标（方法学扩展，报告标注无规则锚点）：
- 多源可达：15min 内 ≥RESILIENCE_MIN_FACS 个同类设施的人口占比
- 单点失效最大损失：逐一移除供给点（现有+新增）后最大 coverage 降幅

落表 optimization.street_closed_loop_v2（PK street+type+round_id，幂等）
+ outputs/loop/{closed_loop_compare.csv, loop_audit.json}。
"""
from __future__ import annotations

import csv
import copy
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from .. import config
from ..dataio import loaders
from ..db.postgis_client import PostGISClient
from ..diagnosis.engine import classify_morphology
from ..diagnosis.standards import load_standards
from ..network.accessibility import NetworkAccessibilityEngine
from ..network.matrix import network_distance_matrix
from ..optimization.candidates import Candidate, synthesize_candidates
from ..optimization.evaluator import EvalContext
from ..optimization.nsga2 import (
    _crowding_distance,
    _greedy_seed,
    _nondominated_sort,
    _repair,
    _tournament,
    nsga2_select,
)
from ..optimization.optimizer import street_boundary_geom
from ..optimization.rule_constraints import merge_approved_rule_constraints, rule_weighted_score
from ..simulation.facility_agent import overflow_cells, resolve_capacity_per_facility
from ..simulation.resident_agent import ResidentSimulator

DDL = """
CREATE SCHEMA IF NOT EXISTS optimization;
CREATE TABLE IF NOT EXISTS optimization.street_closed_loop_v2 (
    street_name text NOT NULL,
    facility_type text NOT NULL,
    round_id text NOT NULL,
    method text,
    n_new int,
    coverage numeric,
    effective_coverage numeric,
    overflow_ratio numeric,
    accessibility_gini numeric,
    vulnerable_coverage numeric,
    travel_min numeric,
    fitness numeric,
    rule_violation numeric,
    rule_feasible boolean,
    resilience_pair_share numeric,
    single_point_max_loss numeric,
    n_candidates int,
    n_saturated int,
    note text,
    selected_json jsonb,
    updated_at timestamptz DEFAULT now(),
    PRIMARY KEY (street_name, facility_type, round_id)
);
ALTER TABLE optimization.street_closed_loop_v2
    ADD COLUMN IF NOT EXISTS rule_violation numeric,
    ADD COLUMN IF NOT EXISTS rule_feasible boolean;
"""

UPSERT = """
INSERT INTO optimization.street_closed_loop_v2 (
    street_name, facility_type, round_id, method, n_new,
    coverage, effective_coverage, overflow_ratio, accessibility_gini,
    vulnerable_coverage, travel_min, fitness, resilience_pair_share,
    single_point_max_loss, rule_violation, rule_feasible,
    n_candidates, n_saturated, note, selected_json)
VALUES (%(street_name)s, %(facility_type)s, %(round_id)s, %(method)s, %(n_new)s,
    %(coverage)s, %(effective_coverage)s, %(overflow_ratio)s, %(accessibility_gini)s,
    %(vulnerable_coverage)s, %(travel_min)s, %(fitness)s, %(resilience_pair_share)s,
    %(single_point_max_loss)s, %(rule_violation)s, %(rule_feasible)s,
    %(n_candidates)s, %(n_saturated)s, %(note)s, %(selected_json)s)
ON CONFLICT (street_name, facility_type, round_id) DO UPDATE SET
    method=EXCLUDED.method, n_new=EXCLUDED.n_new, coverage=EXCLUDED.coverage,
    effective_coverage=EXCLUDED.effective_coverage, overflow_ratio=EXCLUDED.overflow_ratio,
    accessibility_gini=EXCLUDED.accessibility_gini,
    vulnerable_coverage=EXCLUDED.vulnerable_coverage, travel_min=EXCLUDED.travel_min,
    fitness=EXCLUDED.fitness, resilience_pair_share=EXCLUDED.resilience_pair_share,
    single_point_max_loss=EXCLUDED.single_point_max_loss,
    rule_violation=EXCLUDED.rule_violation, rule_feasible=EXCLUDED.rule_feasible,
    n_candidates=EXCLUDED.n_candidates, n_saturated=EXCLUDED.n_saturated,
    note=EXCLUDED.note, selected_json=EXCLUDED.selected_json, updated_at=now();
"""


@dataclass
class LoopRound:
    round_id: str                    # R0 | R1 | R2
    method: str                      # rules_nsga2 | sim_nsga2 | sim_nsga2_expanded | converged
    selected: list = field(default_factory=list)   # [{cand_id, lon, lat, source}]
    n_new: int = 0
    coverage: float = 0.0
    effective_coverage: float = 0.0
    overflow_ratio: float = 0.0
    accessibility_gini: float = 0.0
    vulnerable_coverage: float = 0.0
    travel_min: float = 0.0
    fitness: float = 0.0
    rule_violation: float = 0.0
    rule_feasible: bool = True
    unmet_radius: float = 0.0
    resilience_pair_share: float = 0.0
    single_point_max_loss: float = 0.0
    n_candidates: int = 0
    n_saturated: int = 0
    note: str = ""
    final_selection: bool = False
    common_rule_violation: float = 0.0
    mandatory_rule_violation: float = 0.0


def _sim_fitness(res, sim_res, constraints) -> float:
    """R1 适应度：规则加权分 − λ_c·overflow_ratio（闭环修正项）。"""
    return rule_weighted_score(res, constraints) \
        - config.SIM_LOOP_LAMBDA * sim_res.overflow_ratio


def _objectives_sim(res, sim_res) -> tuple[float, float, float, float]:
    """仿真模式四目标：有效覆盖替代名义覆盖、出行用分配期望出行。"""
    travel = sim_res.avg_assigned_travel_min
    if not np.isfinite(travel):
        travel = min(res.avg_travel_time_min, 999.0)
    return (sim_res.effective_coverage, -res.accessibility_gini,
            res.vulnerable_coverage, -travel)


def _sim_on(ctx: EvalContext, selected: list[int], cap: float,
            existing_capacities: np.ndarray | None = None) -> ResidentSimulator:
    """居民智能体：现有 + 选中候选构成供给（未选中候选不参与分配）。"""
    cols = list(range(ctx.n_exist)) + [ctx.n_exist + c for c in selected]
    old_caps = (np.full(ctx.n_exist, cap) if existing_capacities is None
                else np.asarray(existing_capacities, dtype=float))
    capacities = np.concatenate([old_caps, np.full(len(selected), cap)])
    return ResidentSimulator(
        ctx.dist[:, cols], ctx.pop, ctx.catchment_m, capacities)


def resilience_metrics(ctx: EvalContext, selected: list[int]) -> tuple[float, float]:
    """韧性：多源可达占比 + 单点失效最大损失（口径随 ctx.dist：路网主口径/直线对拍）。"""
    cols = list(range(ctx.n_exist)) + [ctx.n_exist + c for c in selected]
    if not cols:
        return 0.0, 0.0
    d = ctx.dist[:, cols]
    within = d <= ctx.catchment_m
    n_access = within.sum(axis=1)
    pair = float((ctx.pop[n_access >= config.RESILIENCE_MIN_FACS]).sum() / ctx.total_pop)

    base = float(ctx.pop[within.any(axis=1)].sum())
    worst = 0.0
    for j in range(len(cols)):
        keep = [k for k in range(len(cols)) if k != j]
        cov_j = float(ctx.pop[within[:, keep].any(axis=1)].sum()) if keep else 0.0
        worst = max(worst, base - cov_j)
    loss = worst / ctx.total_pop if ctx.total_pop > 0 else 0.0
    return pair, loss


def run_loop(
    client: PostGISClient,
    street: str,
    facility_type: str,
    use_cell_cache: bool = True,
    net_engine: NetworkAccessibilityEngine | None = None,
    diagnosis: dict | None = None,
    memory_snapshot: list[dict] | None = None,
    persist_memory: bool = True,
) -> dict | None:
    """单街道 × 单类型闭环（R0→R1→R2；路网主口径 + 适龄需求列）。

    距离矩阵入口一次注入（R0/R1 共用）；R2 rebound 追加候选后对 cand2
    全点位重算矩阵（GraphML 内存 LRU 命中，秒级）。回退直线时 basis 留痕。
    """
    std = load_standards(client, facility_type)
    catchment = std.access_time.value if std.access_time else 15.0
    catchment_m = catchment / 60.0 * (config.WALK_SPEED_KMH * 1000.0)
    from ..knowledge.service_radius import resolve_service_radius, radius_matrix_time
    radius_ctx = resolve_service_radius(client, facility_type)
    matrix_time = radius_matrix_time(catchment, radius_ctx)
    cells = loaders.load_street_cells(client, street, use_cache=use_cell_cache)
    if cells["pop"].size == 0:
        return None

    # -- policy 模式：千人指标池门控；K_s=0 输出"规模达标·本期不建" stub --------
    cap_s = config.N_NEW_CAP
    policy_audit = None
    diag0 = diagnosis
    if config.N_NEW_CAP_MODE == "policy":
        from ..optimization.policy_caps import street_policy_cap

        if diag0 is None:
            row0 = client.query_one(
                "SELECT * FROM diagnostic.street_diagnostics_v2 "
                "WHERE street_name=%s AND facility_type=%s", [street, facility_type])
            diag0 = dict(row0) if row0 else {}
        pol = street_policy_cap(std, diag0 or {}, facility_type)
        cap_s = pol["cap"]
        policy_audit = pol["audit"]
        if cap_s <= 0:
            stub = LoopRound(
                round_id="R0", method="scale_sufficient_no_build", selected=[], n_new=0,
                final_selection=True, note=(
                    "规模达标·本期不建：千人指标合格池外（K_s=0），覆盖空白转入"
                    "迁建/办学点/共享需求清单，不进入新增选址搜索"))
            demand_col0 = config.demand_col_for(facility_type)
            return {
                "street_name": street, "facility_type": facility_type,
                "scenario_type": (diag0 or {}).get("scenario_type"),
                "rounds": [stub], "constraints": None,
                "demand_total": float(np.asarray(cells[demand_col0], dtype=float).sum()),
                "audit": {"policy_gate": policy_audit, "no_build": True,
                          "demand_pop": float(np.asarray(cells[demand_col0], dtype=float).sum()),
                          "metric_basis": "network"},
            }

    meta = loaders.street_meta(client, street)
    boundary_geom = street_boundary_geom(client, street)
    supply = loaders.load_supply(
        client, street, facility_type,
        buffer_m=max(catchment_m, radius_ctx["R_m"] if radius_ctx else 0.0))
    ex_lon = np.array([f["lon"] for f in supply], dtype=float)
    ex_lat = np.array([f["lat"] for f in supply], dtype=float)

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
            ex_lon, ex_lat, max_time=matrix_time,
        )
        if basis != "network":
            print(f"[loop] {street} × {facility_type} 路网不可用，回退直线（basis={basis}）")

    cand, excluded = synthesize_candidates(
        cells["lon"], cells["lat"], demand, ex_lon, ex_lat, catchment_m,
        n_target=config.N_NEW_CAP, boundary_geom=boundary_geom,
        dist_to_existing=dist_exist,
        min_demand=(config.NEWFAC_MIN_DEMAND.get(facility_type, 0.0)
                    if config.N_NEW_CAP_MODE == "policy" else 0.0),
    )
    from ..optimization.spatial_constraints import screen_candidates
    cand, spatial_audit = screen_candidates(
        client, cand, facility_type=facility_type)
    excluded.extend(["spatial_rule_exclude"] * sum(
        r["decision"] == "excluded" for r in spatial_audit))
    if not cand:
        return None

    ctx = EvalContext(
        cell_lon=cells["lon"], cell_lat=cells["lat"],
        fac_lon=np.concatenate([ex_lon, np.array([c.lon for c in cand])]),
        fac_lat=np.concatenate([ex_lat, np.array([c.lat for c in cand])]),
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
            np.concatenate([ex_lon, np.array([c.lon for c in cand])]),
            np.concatenate([ex_lat, np.array([c.lat for c in cand])]),
            max_time=matrix_time,
        )
        ctx.dist = dist
        ctx.basis = basis
    if diagnosis is None:
        diag_row = client.query_one(
            "SELECT * FROM diagnostic.street_diagnostics_v2 "
            "WHERE street_name=%s AND facility_type=%s", [street, facility_type])
        diag = dict(diag_row) if diag_row else {}
    else:
        diag = diagnosis
    baseline_travel = ctx.evaluate([]).avg_travel_time_min
    if radius_ctx:
        radius_ctx["unmet_now"] = ctx.evaluate([]).unmet_radius
    constraints = merge_approved_rule_constraints(
        client, facility_type, street, diag,
        baseline_travel_min=min(baseline_travel, 1e9),
        vulnerable_metric=vul_metric,
    )
    common_constraints = copy.deepcopy(constraints)

    # -- 四维协商（SYNPLAN_NEGOTIATION_ROUNDS>0 启用；0=单轮最严格界，与 W4 同解）--
    neg_log: list[dict] = []
    value_audit: list[dict] = []
    if config.NEGOTIATION_ROUNDS > 0:
        from ..agents4d import run_negotiation
        from ..optimization.greedy import greedy_select
        from .after_action_review import memories_for_negotiation

        probe_sel, _tr, _st = greedy_select(ctx, cap_s, None)
        probe = ctx.evaluate(probe_sel)
        external_proposals = None
        if config.LLM_IN_LOOP:
            from ..agents4d.llm_proposer import propose_constraints, validate_proposals
            from ..knowledge.clause_retrieval import build_proposal_context

            proposal_context = build_proposal_context(client, facility_type, {
                "street": street, "facility_type": facility_type,
                "diagnosis": diag,
                "probe": {"coverage": probe.coverage,
                          "gini": probe.accessibility_gini,
                          "vulnerable": probe.vulnerable_coverage,
                          "unmet_radius": probe.unmet_radius},
                "radius": radius_ctx,
                "rule_soft_constraints": constraints.rule_soft_constraints,
                "negotiable": {
                    "coverage": [constraints.min_coverage * 0.85,
                                 constraints.rule_soft_constraints.get("min_coverage")],
                    "accessibility_gini": [constraints.rule_soft_constraints.get("max_gini"),
                                            constraints.max_gini * 1.10],
                    "vulnerable": [constraints.min_vulnerable * 0.85,
                                   constraints.rule_soft_constraints.get("min_vulnerable")],
                },
            })
            from .after_action_review import recall_memory
            proposal_context["agent_memory"] = (
                memory_snapshot if memory_snapshot is not None else recall_memory(
                    client, street, facility_type,
                    scenario=str(diag.get("scenario_type") or "")))
            if config.AGENT_REASONING:
                from ..agents4d.reasoning import run_value_council
                try:
                    raw, value_audit = run_value_council(proposal_context)
                except Exception:
                    if config.LLM_REQUIRED:
                        raise
                    raw = []
            else:
                raw = propose_constraints(proposal_context, required=config.LLM_REQUIRED)
            known = {str(c.get("rule_id")) for c in
                     proposal_context.get("clause_pack", []) if c.get("rule_id")}
            external_proposals, rejected = validate_proposals(
                raw, constraints, vulnerable_metric=vul_metric,
                known_rule_ids=known)
            value_audit.append({"accepted": external_proposals, "rejected": rejected})
        neg = run_negotiation(constraints, probe,
                              vulnerable_metric=vul_metric, diag=diag,
                              radius_ctx=radius_ctx,
                              external_proposals=external_proposals,
                              memories=(memory_snapshot if memory_snapshot is not None else
                                        memories_for_negotiation(
                                            client, street, facility_type,
                                            scenario=str(diag.get("scenario_type") or ""))) or None)
        constraints = neg.constraints
        neg_log = neg.rounds

    from ..simulation.facility_agent import resolve_existing_capacity
    existing_capacity_records = [resolve_existing_capacity(facility_type, f) for f in supply]
    existing_capacities = np.asarray([x[0] for x in existing_capacity_records], dtype=float)
    capacity_sources = [x[1] for x in existing_capacity_records]
    scenario = diag.get("scenario_type") or classify_morphology(meta.get("isf"))
    # policy 模式：新增医疗点分型容量（农村=村卫生室 1000 / 城镇=站 8000；方法学假设）
    new_subtype = None
    if facility_type in config.MEDICAL_TYPES and config.N_NEW_CAP_MODE == "policy":
        new_subtype = ("village_clinic" if scenario in ("rural", "low_built", "far_built")
                       else "station")
    cap = resolve_capacity_per_facility(facility_type, new_subtype)
    rounds: list[LoopRound] = []
    round_inputs = {}
    cand_all: list[Candidate] = list(cand)      # 逐步累积（R2 追加 rebound 点）

    def _record(rid: str, method: str, sel: list[int], ctx_cur: EvalContext,
                cand_cur: list[Candidate], note: str) -> LoopRound:
        res = ctx_cur.evaluate(sel)
        sim = _sim_on(ctx_cur, sel, cap, existing_capacities)
        sim_res = sim.simulate()
        pair, loss = resilience_metrics(ctx_cur, sel)
        rule_violation = constraints.violation(
            res.coverage, res.accessibility_gini, res.vulnerable_coverage,
            res.unmet_radius, res.avg_travel_time_min)
        values = {"coverage": res.coverage, "accessibility_gini": res.accessibility_gini,
                  vul_metric: res.vulnerable_coverage}
        mandatory_violation = sum(
            max(0.0, bound["value"] - values[metric]) if bound["direction"] == "lower"
            else max(0.0, values[metric] - bound["value"])
            for metric, bound in common_constraints.mandatory_bounds.items())
        if common_constraints.travel_time_hard:
            mandatory_violation += max(0.0, res.avg_travel_time_min - common_constraints.max_avg_travel_time)
        sat_n = sum(1 for load, capacity in zip(sim_res.loads, sim_res.capacities)
                    if capacity > 0 and load > capacity)
        rnd = LoopRound(
            round_id=rid, method=method,
            selected=[{"cand_id": cand_cur[i].cand_id, "lon": round(cand_cur[i].lon, 6),
                       "lat": round(cand_cur[i].lat, 6), "source": cand_cur[i].source}
                      for i in sel],
            n_new=len(sel),
            coverage=round(res.coverage, 4),
            effective_coverage=round(sim_res.effective_coverage, 4),
            overflow_ratio=round(sim_res.overflow_ratio, 4),
            accessibility_gini=round(res.accessibility_gini, 4),
            vulnerable_coverage=round(res.vulnerable_coverage, 4),
            travel_min=round(min(res.avg_travel_time_min, 999), 2),
            fitness=round(_sim_fitness(res, sim_res, constraints), 4),
            rule_violation=round(rule_violation, 6),
            rule_feasible=rule_violation <= 1e-9,
            unmet_radius=res.unmet_radius,
            common_rule_violation=common_constraints.violation(
                res.coverage, res.accessibility_gini, res.vulnerable_coverage,
                res.unmet_radius, res.avg_travel_time_min),
            mandatory_rule_violation=mandatory_violation,
            resilience_pair_share=round(pair, 4),
            single_point_max_loss=round(loss, 4),
            n_candidates=ctx_cur.n_candidates,
            n_saturated=sat_n, note=note,
        )
        rounds.append(rnd)
        round_inputs[rid] = (ctx_cur, list(sel), list(cand_cur))
        return rnd

    # -- R0：规则基线（policy 模式街道上限 cap_s；fixed8 模式与 W3 同解） -------
    sel0, _res0, _f0 = nsga2_select(ctx, cap_s, constraints)
    r0 = _record("R0", "rules_nsga2", sel0, ctx, cand, "规则基线（与 W3 结果同口径）")

    # -- R1：仿真修正适应度（有效覆盖目标 + λ·溢出惩罚） ---------------------
    sel1, note1 = _nsga2_with_sim(ctx, cap_s, constraints, cap, "sim_nsga2",
                                  existing_capacities)
    r1 = _record("R1", "sim_nsga2", sel1, ctx, cand, note1)

    subject_audit: list[dict] = []
    subject_action = {"expand": False,
                      "n_cap": (cap_s if config.N_NEW_CAP_MODE == "policy"
                                else config.LOOP_N_NEW_CAP_R2),
                      "priority_cells": [], "priority_facilities": []}
    if config.LLM_IN_LOOP and config.AGENT_REASONING:
        from ..simulation.reasoning import run_subject_council

        cols1 = list(range(ctx.n_exist)) + [ctx.n_exist + c for c in sel1]
        sim_r1 = _sim_on(ctx, sel1, cap, existing_capacities).simulate()
        try:
            from .after_action_review import recall_memory
            past = (memory_snapshot if memory_snapshot is not None else
                    recall_memory(client, street, facility_type, scenario=str(scenario)))
            subject_action = run_subject_council(
                ctx, sel1, sim_r1, r0, r1, constraints, candidate_capacity=cap, memories=past)
            subject_audit = subject_action.pop("audit")
        except Exception:
            if config.LLM_REQUIRED:
                raise

    # -- R2：约束反馈（超载盲区补候选 + n_cap 上调） --------------------------
    if r1.overflow_ratio > config.LOOP_OVERFLOW_TRIGGER or subject_action["expand"]:
        cols1 = list(range(ctx.n_exist)) + [ctx.n_exist + c for c in sel1]
        sim_r1 = _sim_on(ctx, sel1, cap, existing_capacities).simulate()
        # SimResult is an immutable output record; saturation is derived from
        # its load/capacity vectors (the simulator owns saturated_facilities()).
        sat_local = [j for j, (load, facility_cap) in enumerate(
            zip(sim_r1.loads, sim_r1.capacities))
            if facility_cap > 0 and load > facility_cap]
        sat_local = list(dict.fromkeys(sat_local + subject_action["priority_facilities"]))
        extra: list[Candidate] = []
        seen = {(round(c.lon, 6), round(c.lat, 6)) for c in cand}
        for j_local in sat_local:
            j = cols1[j_local]
            cell_idx = overflow_cells(ctx.dist, ctx.catchment_m, j)
            if cell_idx.size == 0:
                continue
            rebound_pts, _ex = synthesize_candidates(
                cells["lon"][cell_idx], cells["lat"][cell_idx], demand[cell_idx],
                ex_lon, ex_lat, catchment_m, n_target=2, boundary_geom=boundary_geom,
                dist_to_existing=dist_exist[cell_idx] if dist_exist is not None else None,
                min_demand=(config.NEWFAC_MIN_DEMAND.get(facility_type, 0.0)
                            if config.N_NEW_CAP_MODE == "policy" else 0.0),
            )
            for p in rebound_pts:
                key = (round(p.lon, 6), round(p.lat, 6))
                if key not in seen:
                    seen.add(key)
                    extra.append(Candidate(f"x{len(extra):03d}_rebound",
                                           p.lon, p.lat, "r2_rebound", p.weight))
        priority_cells = subject_action["priority_cells"]
        if priority_cells:
            rebound_pts, _ex = synthesize_candidates(
                cells["lon"][priority_cells], cells["lat"][priority_cells],
                demand[priority_cells], ex_lon, ex_lat, catchment_m,
                n_target=2, boundary_geom=boundary_geom,
                dist_to_existing=dist_exist[priority_cells]
                if dist_exist is not None else None,
                min_demand=(config.NEWFAC_MIN_DEMAND.get(facility_type, 0.0)
                            if config.N_NEW_CAP_MODE == "policy" else 0.0))
            for p in rebound_pts:
                key = (round(p.lon, 6), round(p.lat, 6))
                if key not in seen:
                    seen.add(key)
                    extra.append(Candidate(f"x{len(extra):03d}_resident",
                                           p.lon, p.lat, "resident_priority", p.weight))
        if extra:
            cand2 = cand_all + extra
            cand2, spatial_audit_r2 = screen_candidates(
                client, cand2, facility_type=facility_type)
            ctx2 = EvalContext(
                cell_lon=cells["lon"], cell_lat=cells["lat"],
                fac_lon=np.concatenate([ex_lon, np.array([c.lon for c in cand2])]),
                fac_lat=np.concatenate([ex_lat, np.array([c.lat for c in cand2])]),
                pop=demand, vulnerable=loaders.baseline_vulnerable_weights(
                    facility_type, demand, dist_exist, catchment_m,
                    np.asarray(cells[vulnerable_col], dtype=float)),
                catchment_m=catchment_m, n_exist=len(supply),
                radius_m=radius_ctx["R_m"] if radius_ctx else None,
            )
            if engine is not None:
                dist2, _b2 = network_distance_matrix(
                    engine, boundary_geom, street,
                    np.asarray(cells["lon"], dtype=float), np.asarray(cells["lat"], dtype=float),
                    np.concatenate([ex_lon, np.array([c.lon for c in cand2])]),
                    np.concatenate([ex_lat, np.array([c.lat for c in cand2])]),
                    max_time=matrix_time,
                )
                ctx2.dist = dist2
                ctx2.basis = basis
            r2_cap = (cap_s if config.N_NEW_CAP_MODE == "policy"
                      else subject_action["n_cap"])
            sel2, note2 = _nsga2_with_sim(ctx2, r2_cap, constraints,
                                          cap, "sim_nsga2_expanded", existing_capacities)
            r2_note = (f"{note2}；超载设施 {len(sat_local)} 个，盲区补候选 {len(extra)} 个，"
                       f"换点制数量守恒 n_cap={r2_cap}"
                       if config.N_NEW_CAP_MODE == "policy"
                       else f"{note2}；超载设施 {len(sat_local)} 个，盲区补候选 {len(extra)} 个，"
                            f"n_cap 上调至 {r2_cap}")
            _record("R2", "sim_nsga2_expanded", sel2, ctx2, cand2, r2_note)
            cand_all = cand2
            spatial_audit.extend(spatial_audit_r2)
        else:
            _record("R2", "sim_nsga2_expanded", sel1, ctx, cand,
                    f"超载设施 {len(sat_local)} 个但盲区无可补候选，维持 R1 解")
    else:
        _record("R2", "converged", sel1, ctx, cand,
                f"R1 overflow {r1.overflow_ratio:.4f} ≤ 触发阈值 {config.LOOP_OVERFLOW_TRIGGER}，闭环收敛")

    def final_rank(r):
        return (r.mandatory_rule_violation > 1e-9, r.mandatory_rule_violation,
                r.common_rule_violation > 1e-9, r.common_rule_violation,
                -r.effective_coverage, r.accessibility_gini, r.n_new, r.travel_min)

    final_round = min(rounds, key=final_rank)
    final_round.final_selection = True
    final_ctx, final_indices, final_candidates = round_inputs[final_round.round_id]
    final_metrics = final_ctx.evaluate(final_indices)
    final_sim = _sim_on(final_ctx, final_indices, cap, existing_capacities).simulate()
    final_points, final_screen = screen_candidates(
        client, [final_candidates[i] for i in final_indices], facility_type=facility_type)
    if len(final_points) != len(final_indices):
        raise RuntimeError("终选点位复核发现空间底线冲突")
    independent_review = {
        "coverage": final_metrics.coverage,
        "gini": final_metrics.accessibility_gini,
        "vulnerable_coverage": final_metrics.vulnerable_coverage,
        "travel_min": final_metrics.avg_travel_time_min,
        "unmet_radius": final_metrics.unmet_radius,
        "effective_coverage": final_sim.effective_coverage,
        "overflow_ratio": final_sim.overflow_ratio,
        "common_rule_violation": common_constraints.violation(
            final_metrics.coverage, final_metrics.accessibility_gini,
            final_metrics.vulnerable_coverage, final_metrics.unmet_radius,
            final_metrics.avg_travel_time_min),
        "spatial_screen": final_screen,
    }
    # policy 模式：终选点位的增量覆盖格网（市级整理的数据基础，与 optimizer 同构）
    selection_increment_final = None
    if config.N_NEW_CAP_MODE == "policy" and final_indices:
        from ..optimization.optimizer import _selection_increment

        selection_increment_final = _selection_increment(
            final_ctx, final_indices, final_candidates, cells, demand_col, catchment_m)

    result = {
        "street_name": street,
        "facility_type": facility_type,
        "scenario_type": scenario,
        "rounds": rounds,
        "constraints": constraints,        # 规划者排序用（不入 JSON 导出）
        "demand_total": float(demand.sum()),
        "audit": {
            "rule_audit": constraints.audit,
            "negotiation_rounds": neg_log,
            "value_agent_reasoning": value_audit,
            "candidate_excluded": excluded,
            "spatial_screen": spatial_audit,
            "capacity_per_facility": cap,
            "new_facility_subtype": new_subtype,
            "existing_capacity_sources": capacity_sources,
            "existing_capacity_from_data": sum(
                source == "data_facilities_edu.capacity_seats" for source in capacity_sources),
            "existing_capacity_method_default": sum(
                source != "data_facilities_edu.capacity_seats" for source in capacity_sources),
            "n_candidates_final": len(cand_all),
            "metric_basis": ctx.basis,
            "demand_col": demand_col,
            "demand_pop": float(demand.sum()),
            "vulnerable_col": vulnerable_col,
            "vulnerable_metric": vul_metric,
            "radius_rule": radius_ctx,
            "subject_agent_reasoning": subject_audit,
            "subject_agent_action": subject_action,
            "initial_memory_snapshot": memory_snapshot,
            "final_round_id": final_round.round_id,
            "final_selection_feasible": final_round.rule_feasible,
            "final_selection_rule_violation": final_round.rule_violation,
            "final_independent_review": independent_review,
            "common_rule_violations": {r.round_id: r.common_rule_violation for r in rounds},
            **({"policy_gate": policy_audit, "street_cap": cap_s,
                "selection_increment_final": selection_increment_final}
               if config.N_NEW_CAP_MODE == "policy" else {}),
        },
    }

    # -- 复盘式反思（AAR）：预测 vs 仿真实测 → 归因 → agent_memory（只记不改，可复现）--
    if config.AFTER_ACTION_REVIEW:
        from .after_action_review import recall_memory, review_round, write_memory

        try:
            review = review_round(result)
            if review:
                result["memory"] = {
                    **review,
                    "related_lessons": (recall_memory(client, street, facility_type,
                                                       scenario=scenario)
                                        if persist_memory else memory_snapshot or []),
                }
                if persist_memory:
                    write_memory(client, review)
        except Exception:  # noqa: BLE001  复盘失败不阻断闭环
            pass
    return result


def _nsga2_with_sim(ctx: EvalContext, n_cap: int, constraints, cap: float,
                    method: str, existing_capacities: np.ndarray | None = None) -> tuple[list[int], str]:
    """带仿真的 NSGA-II 变体：目标=有效覆盖四目标，核解=sim 适应度最高可行解。

    复用 nsga2 模块的排序/算子实现，仅替换评估与选核。
    """
    pool = ctx.n_candidates
    rng = np.random.default_rng(config.RANDOM_SEED)

    def decode(g):
        return [int(i) for i in np.where(g)[0]]

    def full_eval(sel):
        res = ctx.evaluate(sel)
        sim = _sim_on(ctx, sel, cap, existing_capacities)
        return res, sim.simulate()

    def evaluate_pop(genomes):
        objs, viols, keys, ress = [], [], [], []
        for g in genomes:
            sel = decode(g)
            res, sim_res = full_eval(sel)
            objs.append(_objectives_sim(res, sim_res))
            viols.append(constraints.violation(res.coverage, res.accessibility_gini,
                                               res.vulnerable_coverage, res.unmet_radius,
                                               res.avg_travel_time_min)
                         if constraints.has_rules else 0.0)
            keys.append(_sim_fitness(res, sim_res, constraints))
            ress.append((res, sim_res))
        return objs, viols, keys, ress

    ps, gens = config.NSGA2_POP_SIZE, config.NSGA2_GENERATIONS
    pop = []
    for _ in range(ps - 1):
        g = np.zeros(pool, dtype=bool)
        k = int(rng.integers(1, min(n_cap, pool) + 1))
        g[rng.choice(pool, size=k, replace=False)] = True
        pop.append(g)
    seed = np.zeros(pool, dtype=bool)
    seed_idxs, _trace, _stop = _greedy_seed(ctx, n_cap, constraints)
    seed[seed_idxs] = True
    pop.append(seed)

    objs, viols, keys, ress = evaluate_pop(pop)
    for _gen in range(gens):
        fronts = _nondominated_sort(objs, viols)
        chosen: list[int] = []
        for front in fronts:
            cd = _crowding_distance(front, objs)
            if len(chosen) + len(front) <= ps:
                chosen.extend(front)
            else:
                chosen.extend(sorted(front, key=lambda i: -cd[i])[: ps - len(chosen)])
                break
        parents = _tournament(objs, viols, fronts, ps, rng)
        offspring = []
        while len(offspring) < ps - ps // 2:
            p1 = parents[int(rng.integers(0, len(parents)))]
            p2 = parents[int(rng.integers(0, len(parents)))]
            mask = rng.random(pool) < 0.5
            child = np.where(mask, pop[p1], pop[p2])
            mut = rng.random(pool) < (1.0 / max(pool, 1))
            child = child ^ mut
            if not child.any():
                child[int(rng.integers(0, pool))] = True
            offspring.append(_repair(child, n_cap, rng))
        c_objs, c_viol, c_keys, c_ress = evaluate_pop(offspring)
        all_pop = [pop[i] for i in chosen] + offspring
        all_objs = [objs[i] for i in chosen] + c_objs
        all_viol = [viols[i] for i in chosen] + c_viol
        all_keys = [keys[i] for i in chosen] + c_keys
        all_ress = [ress[i] for i in chosen] + c_ress
        fronts2 = _nondominated_sort(all_objs, all_viol)
        new_idx: list[int] = []
        for front in fronts2:
            cd = _crowding_distance(front, all_objs)
            if len(new_idx) + len(front) <= ps:
                new_idx.extend(front)
            else:
                new_idx.extend(sorted(front, key=lambda i: -cd[i])[: ps - len(new_idx)])
                break
        pop = [all_pop[i] for i in new_idx]
        objs = [all_objs[i] for i in new_idx]
        viols = [all_viol[i] for i in new_idx]
        keys = [all_keys[i] for i in new_idx]
        ress = [all_ress[i] for i in new_idx]

    fronts = _nondominated_sort(objs, viols)
    front0 = fronts[0] if fronts else []
    feasible = [i for i in front0 if viols[i] <= 1e-9] if constraints.has_rules else list(front0)
    cand_pool = feasible or front0 or [0]
    best = max(cand_pool, key=lambda i: keys[i])
    return decode(pop[best]), f"{method}(|F0|={len(front0)})"


def persist(loop_results: list[dict], client: PostGISClient) -> int:
    client.execute(DDL)
    n = 0
    for res in loop_results:
        for rnd in res["rounds"]:
            row = asdict(rnd)
            row["street_name"] = res["street_name"]
            row["facility_type"] = res["facility_type"]
            row["selected_json"] = json.dumps(rnd.selected, ensure_ascii=False)
            client.execute(UPSERT, row)
            n += 1
    return n


def export_compare_csv(loop_results: list[dict]) -> Path:
    """闭环 vs 非闭环对比表（W4 验收物）。"""
    out_dir = config.OUTPUT_DIR / "loop"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "closed_loop_compare.csv"
    fields = ["street_name", "facility_type", "round_id", "method", "n_new",
              "coverage", "effective_coverage", "overflow_ratio",
              "accessibility_gini", "vulnerable_coverage", "travel_min",
              "fitness", "rule_violation", "rule_feasible",
              "resilience_pair_share", "single_point_max_loss",
              "n_candidates", "n_saturated", "note"]
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for res in loop_results:
            for rnd in res["rounds"]:
                writer.writerow(asdict(rnd) | {"street_name": res["street_name"],
                                               "facility_type": res["facility_type"]})
    return out


def export_audit_json(loop_results: list[dict]) -> Path:
    out_dir = config.OUTPUT_DIR / "loop"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "loop_audit.json"
    payload = [{
        "street_name": res["street_name"],
        "facility_type": res["facility_type"],
        "scenario_type": res.get("scenario_type"),
        "rounds": [asdict(r) for r in res["rounds"]],
        "audit": res["audit"],
    } for res in loop_results]
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out
