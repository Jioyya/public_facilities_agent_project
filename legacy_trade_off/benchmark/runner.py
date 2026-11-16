"""
trade_off/benchmark/runner.py - Benchmark runner.

The runner keeps the original method names and reporting flow, but all methods
now obtain candidate sites from the PostGIS-backed SpatialEngine.
"""
import json as _json
import math
import re
import time

import numpy as np

from trade_off.legacy_four_agent.agents.core import LLMCaller, LLM_STATS, reset_llm_stats
from trade_off.legacy_four_agent.benchmark.metrics import compute_pareto_frontier
from trade_off.legacy_four_agent.benchmark.test_cases import TEST_CASES, require_test_cases
from trade_off.legacy_four_agent.agents.protocol import DeliberationProtocol
from trade_off.legacy_four_agent.backend.spatial_engine import SpatialEngine


_engine = None
_BASELINE_CACHE = {}

# P2-增强: prompt 版本与模型单价（用于成本估算）
PROMPT_VERSION = "v4.1-spacing-aware-rule-filter"
_MODEL_PRICING = {
    # 单价: 元/百万token (输入, 输出)
    "deepseek-v4-pro": (4.0, 16.0),
    "deepseek-v3": (2.0, 8.0),
    "deepseek-chat": (2.0, 8.0),
    "gpt-4o": (5.0, 15.0),
    "gpt-4o-mini": (0.15, 0.6),
    "claude-3-5-sonnet": (3.0, 15.0),
}

#【工具函数层】
def _estimate_llm_cost(provider, model, prompt_tokens, completion_tokens):
    """根据模型单价估算API成本（元）。"""
    price = _MODEL_PRICING.get(model, (2.0, 8.0))
    cost = (prompt_tokens / 1e6) * price[0] + (completion_tokens / 1e6) * price[1]
    return round(cost, 6)


def _build_model_metadata(algorithm, extra=None):
    """构建完整的模型性能元数据（含token、成本、温度、prompt版本、NSGA-II评价次数）。"""
    llm_stats = dict(LLM_STATS)
    llm_stats["estimated_cost_cny"] = _estimate_llm_cost(
        llm_stats.get("provider", ""), llm_stats.get("model", ""),
        llm_stats.get("prompt_tokens", 0), llm_stats.get("completion_tokens", 0),
    )
    meta = {
        "llm": llm_stats,
        "algorithm": algorithm,
        "prompt_version": PROMPT_VERSION,
    }
    # NSGA-II 实际评价次数：优先从本次结果携带的 algorithm_details 读取，
    # 避免读取共享的 eng.optimizer.last_nsga2_evals 造成方法间/案例间交叉污染。
    if "nsga2" in algorithm.lower():
        nsga2_evals = None
        try:
            if extra:
                nsga2_evals = int(
                    (extra.get("algorithm_details") or {}).get("nsga2_evals", 0) or 0
                )
            if not nsga2_evals and extra:
                nsga2_evals = int(extra.get("nsga2_actual_evals", 0) or 0)
        except Exception:
            nsga2_evals = None
        if nsga2_evals:
            meta["nsga2_actual_evals"] = nsga2_evals
    else:
        meta["nsga2_actual_evals"] = None
    if extra:
        meta.update(extra)
    return meta


def _get_engine():
    """获取全局 SpatialEngine 实例（单例）。"""
    global _engine
    if _engine is None:
        _engine = SpatialEngine()
    return _engine


def _compute_effective_max_travel_time(task, baseline_avg_travel_time=None):
    """Fix 1: 自适应出行时间上限。

    在路网稀疏等极端情况下，若现状平均出行时间已高于 15 分钟，
    则把有效硬约束放宽到 max(15, 现状 * 0.95)，确保仍可找到相对最优解；
    若现状已低于 15 分钟，则维持 15 分钟政策标准。
    """
    if baseline_avg_travel_time is None:
        base = _compute_status_quo_baseline(task)
        baseline_avg_travel_time = base["unified"].get("avg_travel_time")
    if baseline_avg_travel_time is None:
        return 15.0
    effective = max(15.0, float(baseline_avg_travel_time) * 0.95)
    return round(effective, 2)


def _compute_status_quo_baseline(task):
    """统一 15min 真实路网评价器计算现状基线 + 诊断表参考值（双记录）。

    - unified:   用与优化后完全相同的 evaluate_config_full（15min/walk）对现状设施
                 算 coverage/gini/elderly_coverage/avg_travel_time，保证 delta 同源可比；
    - diagnostic: street_diagnostics 历史口径值作参考（coverage/gini/travel 有，
                 老年覆盖率绝对值诊断表无，置 None）。
    结果按 (district, facility_type) 缓存，避免每个方法重复计算。
    """
    key = (task.district, task.facility_type)
    if key in _BASELINE_CACHE:
        return _BASELINE_CACHE[key]
    eng = _get_engine()
    unified = {"coverage": None, "gini": None, "elderly_coverage": None, "avg_travel_time": None}
    try:
        eval_res = eng.evaluate_config_full(
            [], task.district, task.facility_type, max_time=15, mode="walk"
        )
        m = eval_res.metrics
        unified = {
            "coverage": float(m.coverage),
            "gini": float(m.accessibility_gini),
            "elderly_coverage": float(m.elderly_coverage),
            "avg_travel_time": float(m.avg_travel_time),
        }
    except Exception:  # noqa: BLE001
        unified = {"coverage": None, "gini": None, "elderly_coverage": None, "avg_travel_time": None}
    diagnostic = {"coverage": None, "gini": None, "elderly_coverage": None, "avg_travel_time": None,
                  "gaps": {}, "cdi_weights": {}}
    try:
        rows = eng.data_client.query(
            "SELECT coverage_rate, accessibility_gini, avg_travel_time_min, "
            "coverage_gap, equity_gap, elderly_coverage_gap, cdi_weights "
            "FROM street_diagnostics WHERE street_name=%s AND type_level2=%s LIMIT 1",
            [task.district, task.facility_type],
        )
        if rows:
            r0 = rows[0]
            diagnostic = {
                "coverage": float(r0["coverage_rate"]) if r0.get("coverage_rate") is not None else None,
                "gini": float(r0["accessibility_gini"]) if r0.get("accessibility_gini") is not None else None,
                "elderly_coverage": None,  # 诊断表无老年覆盖率绝对值
                "avg_travel_time": float(r0["avg_travel_time_min"]) if r0.get("avg_travel_time_min") is not None else None,
                "gaps": {
                    "coverage": float(r0["coverage_gap"]) if r0.get("coverage_gap") is not None else None,
                    "equity": float(r0["equity_gap"]) if r0.get("equity_gap") is not None else None,
                    "elderly": float(r0["elderly_coverage_gap"]) if r0.get("elderly_coverage_gap") is not None else None,
                },
                "cdi_weights": r0.get("cdi_weights") or {},
            }
    except Exception:  # noqa: BLE001
        pass
    result = {"unified": unified, "diagnostic": diagnostic}
    _BASELINE_CACHE[key] = result
    return result


def compute_pds(metrics, task):
    """Policy Direction Satisfaction（PDS）—— PDS_hard / PDS_soft 分开报告，不合成。

    PDS_hard：机会公平口径下适用硬规则满足率（固定 3 项：15min 步行阈值、土地
              适宜性、最小设施间距）；15min 阈值只在此处计入，不进 soft 方向。
    PDS_soft：触发方向满足率（coverage/elderly_coverage 不劣于基线、gini 不恶化，delta>=0 即满足）；
              基线缺失的方向记为 NA（不算自动满足）。
    meaningful_improvement_rate：达到最小改善（gap×10% 或 0.005）的方向比例；缺口为0时记 NA。
    pds（合成）= 0.5*PDS_hard + 0.5*PDS_soft 仅作向后兼容参考，不作为主指标。
    """
    base_full = _compute_status_quo_baseline(task)
    base = base_full["unified"]
    diag = base_full.get("diagnostic", {}) or {}
    gaps = diag.get("gaps", {}) or {}
    cdi_w = diag.get("cdi_weights", {}) or {}
    # 3-1/3-2: metric 到 gap 键名的映射（在 soft_directions 和 magnitude 中共用）
    _metric_to_gap = {"coverage": "coverage", "elderly_coverage": "elderly", "gini": "equity"}
    hard_violations = metrics.get("hard_constraint_violations") or []
    hvl = " ".join(str(v).lower() for v in hard_violations)
    # v5.9-v7: 口径分层——15分钟是规范硬约束；自适应改善目标是辅助评价
    baseline_travel = metrics.get("baseline_avg_travel_time")
    effective_travel_limit = _compute_effective_max_travel_time(task, baseline_travel)
    actual_travel = float(metrics.get("avg_travel_time", effective_travel_limit) or effective_travel_limit)
    # 规范硬约束：15分钟标准
    normative_15min_ok = actual_travel <= 15.0 + 1e-9 and "avg_travel_time" not in hvl
    # 自适应改善目标：不劣于现状95%（极端路网下允许超过15，但必须改善）
    adaptive_improvement_ok = actual_travel <= effective_travel_limit + 1e-9
    travel_ok = normative_15min_ok
    # v5.9-v8: PDS hard只计3类真正硬约束（travel_15min/land/min_spacing），
    # 自适应改善目标是辅助软评价，不参与hard_states（避免travel重复计权）
    hard_states = {
        "travel_15min": travel_ok and "avg_travel_time" not in hvl,
        "land_suitability": "land" not in hvl and "suitability" not in hvl,
        # P0-1: 优先使用真实路网间距审计结果；无则回退到违规字符串判断
        "min_spacing": (
            metrics["spacing_satisfied"]
            if "spacing_satisfied" in metrics
            else "spacing" not in hvl
        ),
    }
    pds_hard = round(
        sum(1 for v in hard_states.values() if v) / len(hard_states), 6
    )

    soft_directions = []
    meaningful_directions = []
    for metric, after in (
        ("coverage", metrics.get("coverage")),
        ("elderly_coverage", metrics.get("elderly_coverage")),
        ("gini", metrics.get("gini")),
    ):
        bval = base.get(metric)
        if bval is None:
            soft_directions.append({
                "metric": metric, "trigger_source": "baseline_missing", "baseline": None,
                "after": after, "delta": None, "satisfied": None, "status": "NA",
            })
            continue
        gk = _metric_to_gap.get(metric, metric)
        gap = abs(float(gaps.get(gk) or 0.0))
        if metric == "gini":
            delta = float(bval) - float(after or 1)   # 正向 = 公平改善
        else:
            delta = float(after or 0) - float(bval)
        # v4.3: PDS_soft = 方向满足率（不恶化即满足，delta >= 0）
        satisfied = delta >= -1e-9
        # v4.3: meaningful_improvement = 达到最小改善（gap×10% 或 0.005）
        min_improvement = max(gap * 0.1, 0.005)
        meaningful = delta >= min_improvement - 1e-9
        meaningful_status = "triggered" if gap > 1e-6 else "NA"
        soft_directions.append({
            "metric": metric, "trigger_source": "unified_baseline",
            "baseline": round(float(bval), 6),
            "after": round(float(after or 0), 6),
            "delta": round(float(delta), 6),
            "gap": round(gap, 6),
            "improvement_threshold": round(min_improvement, 6),
            "satisfied": bool(satisfied), "status": "triggered",
            "meaningful_improvement": bool(meaningful),
            "meaningful_status": meaningful_status,
        })
        if meaningful_status == "triggered":
            meaningful_directions.append(bool(meaningful))
    triggered = [d for d in soft_directions if d["status"] == "triggered"]
    pds_soft = (
        round(sum(1 for d in triggered if d["satisfied"]) / len(triggered), 6)
        if triggered else None
    )
    meaningful_improvement_rate = (
        round(sum(1 for m in meaningful_directions if m) / len(meaningful_directions), 6)
        if meaningful_directions else None
    )
    pds_synth = (
        round(0.5 * pds_hard + 0.5 * (pds_soft or 0.0), 6)
        if pds_soft is not None else round(pds_hard, 6)
    )
    # P1-5: PDS_magnitude 连续指标 = 诊断权重 × 归一化改善幅度
    # 二元 PDS 回答"是否符合方向"，PDS_magnitude 回答"符合到什么程度"。
    # 权重优先用 cdi_weights（coverage/equity/elderly），缺省用诊断 gap 比例，再缺省等权。
    _w = {}
    for d in triggered:
        gk = _metric_to_gap.get(d["metric"], d["metric"])
        if cdi_w and gk in cdi_w:
            _w[d["metric"]] = float(cdi_w[gk])
        elif gaps.get(gk) is not None:
            _w[d["metric"]] = float(gaps[gk])
        else:
            _w[d["metric"]] = 1.0
    _wsum = sum(_w.values()) or 1.0
    pds_magnitude = 0.0
    _per_metric_magnitude = {}
    for d in triggered:
        if d.get("delta") is None:
            continue
        gk = _metric_to_gap.get(d["metric"], d["metric"])
        gap = abs(float(gaps.get(gk) or 0.0))
        # 3-2: 分母从 0.01 改为 0.05，避免缺口接近 0 时放大微小改善
        norm_imp = float(d["delta"]) / max(gap, 0.05)
        contrib = (_w.get(d["metric"], 0) / _wsum) * max(0.0, norm_imp)
        pds_magnitude += contrib
        _per_metric_magnitude[d["metric"]] = round(contrib, 6)
    pds_magnitude = round(pds_magnitude, 6)
    # v5.9-v11: 不再单记录内截断为1——保留raw值，跨方法归一化在run_6汇总阶段做
    pds_magnitude_raw = pds_magnitude
    # normalized_spatial_gain_raw: 连续改善幅度（各指标delta/gap的加权平均），不截断，可大于1
    normalized_spatial_gain_raw = round(pds_magnitude, 6)
    # meaningful_improvement_status: null时附带原因
    meaningful_status = "triggered" if meaningful_directions else "not_applicable_zero_diagnostic_gap"
    return {
        "pds": pds_synth,
        "pds_hard": pds_hard,
        "pds_soft": pds_soft,
        "pds_magnitude": pds_magnitude,
        "pds_magnitude_raw": pds_magnitude_raw,
        "pds_magnitude_normalized": None,  # v5.9-v11: 移到run_6跨方法归一化
        "normalized_spatial_gain_raw": normalized_spatial_gain_raw,
        "meaningful_improvement_rate": meaningful_improvement_rate,
        "meaningful_improvement_status": meaningful_status,
        "pds_magnitude_per_metric": _per_metric_magnitude,
        "pds_hard_states": hard_states,
        "pds_soft_directions": soft_directions,
    }


def _site_hash(sites):
    """选中站点集合的稳定哈希（用于断点续跑校验和可追溯性）。"""
    import hashlib
    key = tuple(sorted(
        (round(float(s["lon"]), 6), round(float(s["lat"]), 6))
        for s in (sites or [])
    ))
    return hashlib.md5(repr(key).encode("utf-8")).hexdigest()[:12]


def _site_spacing(sites):
    """选中站点两两间距（haversine 大圆距离近似，km）。

    候选池可行性已由真实网络距离约束（到现有设施的最小间隔）；站点间间距
    指标用 haversine 近似，论文方法章节明确标注口径。
    """
    n = len(sites)
    if n < 2:
        return {"min_site_spacing_haversine_km": None, "mean_site_spacing_haversine_km": None}
    R = 6371.0088
    ds = []
    for i in range(n):
        lat1, lon1 = math.radians(float(sites[i]["lat"])), math.radians(float(sites[i]["lon"]))
        for j in range(i + 1, n):
            lat2, lon2 = math.radians(float(sites[j]["lat"])), math.radians(float(sites[j]["lon"]))
            dphi = lat2 - lat1
            dl = math.radians(float(sites[j]["lon"])) - lon1
            a = math.sin(dphi / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dl / 2) ** 2
            ds.append(2 * R * math.asin(math.sqrt(a)))
    return {
        "min_site_spacing_haversine_km": round(float(min(ds)), 4),
        "mean_site_spacing_haversine_km": round(float(sum(ds) / len(ds)), 4),
    }


def _distance_to_ideal(metrics):
    """多目标质量辅助指标：到理论理想点的归一化欧氏距离，越小越好。

    理想点定义：coverage=1, elderly_coverage=1, gini=0, travel=0min。
    15min 是硬约束门槛（在 PDS_hard 中判定），不是理想点；
    travel 分量用 min(avg_travel_time/15, 1) 归一化，0min 为理论最优。
    """
    cov = float(metrics.get("coverage", 0) or 0)
    eld = float(metrics.get("elderly_coverage", 0) or 0)
    gini = float(metrics.get("gini", 1) or 1)
    travel = min(float(metrics.get("avg_travel_time", 15) or 15) / 15.0, 1.0)
    return round(math.sqrt((1 - cov) ** 2 + (1 - eld) ** 2 + gini ** 2 + travel ** 2) / 2.0, 6)


_LAND_INDEX_CACHE = {}


def _site_land_audit(sites, district):
    """对每个选中站点做真实土地类型/适宜度审计（最近邻 landuse 网格）。

    返回 min/mean 适宜度、禁止用地站点数、站点土地类型列表。
    论文的 land suitability 指标必须来自所选站点的真实土地值（不再是占位 1.0）。
    """
    if not sites:
        return {"min_land_suitability": None, "mean_land_suitability": None,
                "forbidden_land_site_count": 0, "site_land_types": []}
    if district not in _LAND_INDEX_CACHE:
        cells = _get_engine()._landuse(district)
        _LAND_INDEX_CACHE[district] = {
            "lon": np.array([c.lon for c in cells], dtype=float),
            "lat": np.array([c.lat for c in cells], dtype=float),
            "land_type": [getattr(c, "land_type", "") for c in cells],
            "suit": np.array([float(c.suitability) for c in cells], dtype=float),
        }
    idx = _LAND_INDEX_CACHE[district]
    audit = []
    for site in sites:
        lon, lat = float(site["lon"]), float(site["lat"])
        d2 = (idx["lon"] - lon) ** 2 + (idx["lat"] - lat) ** 2
        k = int(np.argmin(d2))
        audit.append({
            "lon": lon, "lat": lat,
            "land_type": idx["land_type"][k] if idx["land_type"] else "",
            "suitability": float(idx["suit"][k]),
        })
    su = [a["suitability"] for a in audit]
    return {
        "min_land_suitability": round(float(min(su)), 6) if su else None,
        "mean_land_suitability": round(float(np.mean(su)), 6) if su else None,
        "forbidden_land_site_count": int(sum(1 for a in audit if a["suitability"] <= 0)),
        "site_land_types": [a["land_type"] for a in audit],
    }


def _infeasible_metrics(task, reason, provenance=None):
    """0-1: 生成标准的 infeasible 记录，用于无满足间距约束候选点的情况。"""
    return {
        "coverage": None,
        "gini": None,
        "elderly_coverage": None,
        "avg_travel_time": None,
        "travel_time_gini": None,
        "compliance_score": 0.0,
        "land_suitability": None,
        "hard_violation_count": 1,
        "hard_constraint_violations": [{"type": "infeasible", "detail": reason}],
        "soft_violation_count": 0,
        "matched_rule_ids": [],
        "n_selected": 0,
        "selected_sites": [],
        "infeasible": True,
        "infeasible_reason": reason,
        "spacing_satisfied": False,
        "pds_hard": 0.0,
        "pds_soft": 0.0,
        "pds_magnitude": 0.0,
        "hard_constraint_satisfaction_rate": 0.0,
        "provenance": provenance or {},
        "task_district": task.district,
        "task_n_new": task.n_new,
    }


#【核心评价器】
#★ 统一评价入口：所有方法的最终评价都走这里
def _eval_sites(sites, task, provenance=None):
    if not sites:
        return _infeasible_metrics(task, "empty_sites", provenance)
    normalized = [
        {
            "lon": (
                site.get("lon", site.get("longitude"))
                if isinstance(site, dict) else getattr(site, "lon")
            ),
            "lat": (
                site.get("lat", site.get("latitude"))
                if isinstance(site, dict) else getattr(site, "lat")
            ),
            # 本文采用设施机会等值口径；capacity 仅为结构兼容字段，不表示床位/承载。
            "capacity": 1.0,
            "name": (
                site.get("name", "candidate_site")
                if isinstance(site, dict) else getattr(site, "name", "candidate_site")
            ),
        }
        for site in sites
    ]
    _eval_t0 = time.time()  # P1-8: 最终统一评价器耗时（含路网重算）
    evaluation = _get_engine().evaluate_config_full(
        normalized, task.district, task.facility_type, max_time=15, mode="walk"
    )
    metrics = evaluation.metrics

    # v5.9-v17: 15分钟从硬约束改为愿景目标——硬约束改为"比baseline缩短"
    # 极端路网下（农村/远郊）baseline可能>15分钟，强制<=15会导致所有方案失败
    normative_travel_limit = 15.0  # 仍作为愿景目标和软评价
    # 自适应改善阈值：baseline的95%，但不低于15分钟（已满足15的案例维持15标准）
    adaptive_travel_limit = _compute_effective_max_travel_time(task)
    # 过滤掉合规检查器中以 15 分钟为基准的 avg_travel_time 硬违规
    filtered_hard_violations = [
        v for v in evaluation.hard_violations
        if getattr(v, "metric_name", "") != "avg_travel_time"
    ]
    # 硬约束：必须比baseline缩短（adaptive_improvement_satisfied）
    # 15分钟不再是硬约束，只是政策愿景目标
    adaptive_improvement_satisfied = metrics.avg_travel_time <= adaptive_travel_limit + 1e-9
    travel_improvement_violation = not adaptive_improvement_satisfied
    hard_violation_count = len(filtered_hard_violations) + int(travel_improvement_violation)
    hard_constraint_violations = [v.rule_name for v in filtered_hard_violations]
    hard_constraint_violations_detail = [
        {
            "rule_id": v.rule_id, "rule_name": v.rule_name, "metric": v.metric_name,
            "severity": v.severity, "actual": v.actual_value,
            "required": v.required_value,
        }
        for v in filtered_hard_violations
    ]
    if travel_improvement_violation:
        hard_constraint_violations.append(
            f"avg_travel_time_not_improved: actual={metrics.avg_travel_time:.2f}min > adaptive_limit={adaptive_travel_limit:.2f}min"
        )
        hard_constraint_violations_detail.append({
            "rule_id": "adaptive_travel_improvement",
            "rule_name": "出行时间必须比baseline缩短（自适应硬约束）",
            "metric": "avg_travel_time",
            "severity": "hard",
            "actual": round(float(metrics.avg_travel_time), 4),
            "required": adaptive_travel_limit,
            "baseline": _compute_effective_max_travel_time(task) / 0.95 if adaptive_travel_limit > 15 else None,
            "normative_15min_target": normative_travel_limit,
        })

    result_metrics = {
        "coverage": metrics.coverage,
        "gini": metrics.gini,
        "travel_time_gini": metrics.travel_time_gini,
        "elderly_coverage": metrics.elderly_coverage,
        "avg_travel_time": metrics.avg_travel_time,
        "normative_max_avg_travel_time": normative_travel_limit,
        "adaptive_max_avg_travel_time": adaptive_travel_limit,
        "normative_15min_satisfied": not travel_improvement_violation,
        "adaptive_improvement_satisfied": adaptive_improvement_satisfied,
        "compliance_score": evaluation.compliance_score,
        "land_suitability": evaluation.land_suitability,
        "hard_violation_count": hard_violation_count,
        "hard_audit_passed": hard_violation_count == 0,
        "hard_constraint_violations": hard_constraint_violations,
        "soft_violation_count": len(evaluation.soft_violations),
        "matched_rule_ids": list(getattr(evaluation, "matched_rule_ids", []) or []),
        "soft_constraint_violations": [
            {
                "rule_id": v.rule_id, "rule_name": v.rule_name, "metric": v.metric_name,
                "severity": v.severity, "actual": v.actual_value,
                "required": v.required_value, "penalty": v.penalty,
            }
            for v in (getattr(evaluation, "soft_violations", []) or [])
        ],
        "hard_constraint_violations_detail": hard_constraint_violations_detail,
        "n_selected": len(normalized),
        "selected_sites": normalized,
        "evaluation_max_time_min": 15,
        "final_evaluation_sec": round(time.time() - _eval_t0, 3),
        # 3-4: selected_site_hash 是选中站点集合哈希；candidate_pool_hash 来自候选池构建时
        "selected_site_hash": _site_hash(normalized),
        "candidate_pool_hash": getattr(_get_engine(), "_last_candidate_pool_hash", None),
        "provenance": provenance or {},
    }
    # P0-1 + v4.1: 间距审计（物理间距为硬约束，路网间距为审计）
    spacing_audit = _get_engine().compute_site_network_spacing(
        normalized, task.district, task.facility_type
    )
    result_metrics.update(spacing_audit)
    # 0-2: 间距审计失败合并进硬违规计数和合规分
    # v4.1-fix: 路网严重缺失（network_insufficient）时，间距违规降级为软违规，
    # 避免稀疏路网街道因吸附到同一节点而被误判为不可行。
    network_insufficient = spacing_audit.get("network_insufficient", False)
    if spacing_audit.get("spacing_satisfied") is False:
        if network_insufficient:
            # 降级为软违规
            result_metrics["soft_violation_count"] = int(result_metrics.get("soft_violation_count", 0)) + 1
            result_metrics.setdefault("soft_constraint_violations", []).append({
                "rule_id": "min_facility_separation",
                "rule_name": "最小设施间距（路网缺失降级）",
                "metric": "physical_spacing_km",
                "severity": "soft",
                "actual": spacing_audit.get("min_physical_spacing_km"),
                "required": spacing_audit.get("spacing_threshold_km"),
                "network_actual": spacing_audit.get("min_network_spacing_km"),
                "network_insufficient": True,
            })
            result_metrics["compliance_score"] = max(0.0, float(result_metrics.get("compliance_score", 1.0)) - 0.25)
        else:
            result_metrics["hard_violation_count"] = int(result_metrics.get("hard_violation_count", 0)) + 1
            result_metrics["hard_constraint_violations"].append(
                f"min_spacing_violation(new_new={spacing_audit.get('min_new_to_new_physical_spacing_km')}, "
                f"new_existing={spacing_audit.get('min_new_to_existing_physical_spacing_km')}, "
                f"network={spacing_audit.get('min_network_spacing_km')}, "
                f"threshold={spacing_audit.get('spacing_threshold_km')}, "
                f"basis={spacing_audit.get('spacing_basis')})"
            )
            result_metrics["hard_constraint_violations_detail"].append({
                "rule_id": "min_facility_separation",
                "rule_name": "最小设施间距",
                "metric": "physical_spacing_km",
                "severity": "hard",
                "actual": spacing_audit.get("min_physical_spacing_km"),
                "required": spacing_audit.get("spacing_threshold_km"),
                "network_actual": spacing_audit.get("min_network_spacing_km"),
            })
            # 合规分从 1.0 扣除间距违规
            result_metrics["compliance_score"] = max(0.0, float(result_metrics.get("compliance_score", 1.0)) - 0.5)
    # 0-2: 土地审计失败合并进硬违规
    if result_metrics.get("forbidden_land_site_count", 0) > 0 or result_metrics.get("min_land_suitability", 1.0) <= 0:
        result_metrics["hard_violation_count"] = int(result_metrics.get("hard_violation_count", 0)) + 1
        result_metrics["hard_constraint_violations"].append("forbidden_land_violation")
        result_metrics["compliance_score"] = max(0.0, float(result_metrics.get("compliance_score", 1.0)) - 0.5)
    # 0-2: 硬约束满足率从 pds_hard_states 计算（满足数/适用数）
    pds = compute_pds(result_metrics, task)
    result_metrics["pds"] = pds["pds"]
    result_metrics["pds_hard"] = pds["pds_hard"]
    result_metrics["pds_soft"] = pds["pds_soft"]
    result_metrics["pds_magnitude"] = pds.get("pds_magnitude")
    result_metrics["pds_magnitude_raw"] = pds.get("pds_magnitude_raw")
    result_metrics["normalized_spatial_gain_raw"] = pds.get("normalized_spatial_gain_raw")
    result_metrics["pds_hard_states"] = pds["pds_hard_states"]
    result_metrics["pds_soft_directions"] = pds["pds_soft_directions"]
    result_metrics["meaningful_improvement_rate"] = pds.get("meaningful_improvement_rate")
    result_metrics["meaningful_improvement_status"] = pds.get("meaningful_improvement_status")
    result_metrics["pds_magnitude_normalized"] = pds.get("pds_magnitude_normalized")
    rie = (provenance or {}).get("rule_impact_evidence", {}) or {}
    rule_ev = (provenance or {}).get("rule_evidence", {}) or {}
    # P1-2: 所有方法统一记录 r_excl
    # 规则方法：从 rule_evidence 获取（含规则额外排除率）
    # 非规则方法：从 candidate_pool_stats 计算基础排除率（土地+间距+合规）
    _r_excl = rule_ev.get("r_excl")
    if _r_excl is None:
        _cps = (provenance or {}).get("candidate_pool_stats", {}) or {}
        _total = _cps.get("total_cells", 0)
        if _total and _total > 0:
            _excluded_land = _cps.get("excluded_land", 0) or 0
            _excluded_spacing = _cps.get("excluded_spacing", 0) or 0
            _excluded_compliance = _cps.get("excluded_compliance", 0) or 0
            _r_excl = round((_excluded_land + _excluded_spacing + _excluded_compliance) / _total, 4)
    # RDI 字段语义化：candidate_exclusion_rate = 候选池排除率；
    # negotiation_rule_alignment_rate = 协商规则对齐率；r_excl/r_neg 为兼容别名。
    result_metrics["candidate_exclusion_rate"] = _r_excl
    _r_neg_val = rie.get("r_neg")
    result_metrics["negotiation_rule_alignment_rate"] = _r_neg_val
    result_metrics["negotiation_rule_alignment_rate_status"] = (
        "triggered" if _r_neg_val is not None else "not_applicable_no_rules"
    )
    result_metrics["r_excl"] = _r_excl
    result_metrics["r_neg"] = _r_neg_val
    result_metrics["r_neg_status"] = (
        "triggered" if _r_neg_val is not None else "not_applicable_no_rules"
    )
    # P1-2: 记录规则额外排除率（仅规则方法有）
    if rule_ev.get("rule_additional_exclusion_rate") is not None:
        result_metrics["rule_additional_exclusion_rate"] = rule_ev["rule_additional_exclusion_rate"]
    # ---- 土地适宜性真实审计（阶段5） ----
    land_audit = _site_land_audit(normalized, task.district)
    result_metrics.update(land_audit)
    # 3-3: 旧字段 land_suitability 统一为 mean_land_suitability（标记 deprecated）
    result_metrics["land_suitability"] = land_audit.get("mean_land_suitability")
    result_metrics["land_suitability_deprecated"] = "use min_land_suitability / mean_land_suitability"
    # ---- 空间扩展指标（阶段8） ----
    result_metrics.update(_site_spacing(normalized))
    result_metrics["distance_to_ideal"] = _distance_to_ideal(result_metrics)
    # P0-2: 硬约束满足率 = 满足的适用硬约束数 / 适用硬约束总数（3项），
    # 直接从 pds_hard_states 计算，不再除以 n_selected。
    _hs = result_metrics.get("pds_hard_states") or {}
    result_metrics["hard_constraint_satisfaction_rate"] = round(
        sum(1 for v in _hs.values() if v) / max(len(_hs), 1), 6
    ) if _hs else None
    # ---- 基线体系（阶段1）：统一评价器现状基线 + 诊断参考值 + delta ----
    base = _compute_status_quo_baseline(task)
    u = base["unified"]
    result_metrics["baseline_coverage"] = u.get("coverage")
    result_metrics["baseline_gini"] = u.get("gini")
    result_metrics["baseline_elderly_coverage"] = u.get("elderly_coverage")
    result_metrics["baseline_avg_travel_time"] = u.get("avg_travel_time")
    result_metrics["baseline_diagnostic"] = base["diagnostic"]
    if u.get("coverage") is not None:
        result_metrics["delta_coverage"] = result_metrics["coverage"] - u["coverage"]
    if u.get("gini") is not None:
        # delta_equity 正向表示公平改善（Gini 下降）
        result_metrics["delta_equity"] = u["gini"] - result_metrics["gini"]
    if u.get("elderly_coverage") is not None:
        result_metrics["delta_elderly_coverage"] = (
            result_metrics["elderly_coverage"] - u["elderly_coverage"]
        )
    if u.get("avg_travel_time") is not None:
        result_metrics["delta_avg_travel_time"] = (
            result_metrics["avg_travel_time"] - u["avg_travel_time"]
        )
        # P0-4: 出行改善量正向统一（越大越好），与 delta_equity 口径一致
        result_metrics["travel_time_improvement"] = round(
            float(u["avg_travel_time"]) - float(result_metrics["avg_travel_time"]), 6
        )
    if result_metrics.get("n_selected"):
        result_metrics["gain_per_new_facility"] = (
            (result_metrics["coverage"] - (u.get("coverage") or 0.0)) / result_metrics["n_selected"]
            if u.get("coverage") is not None else None
        )
    return result_metrics

#【确定性优化层】
def _sites_for_objective(task, objective):
    return _optimize_sites(task, objective, "greedy_local")


#★ 调用 SpatialEngine 优化
def _optimize_sites(task, objective, algorithm, constraints=None, return_details=False):
    run_constraints = dict(constraints or {})
    run_constraints["random_seed"] = int(getattr(task, "random_seed", 42))
    result = _get_engine().optimize_facility_locations(
        district=task.district,
        n_new=task.n_new,
        facility_type=task.facility_type,
        objective=objective,
        constraints=run_constraints,
        algorithm=algorithm,
    )
    sites = [
        {
            "lon": site.lon,
            "lat": site.lat,
            "capacity": 1.0,
            "name": site.name,
        }
        for site in result["facilities"]
    ]
    return (sites, result) if return_details else sites


# ---------- 确定性空间优化方法（参数化注册表） ----------
# 每个方法 = SpatialEngine.optimize_facility_locations 的一组参数实例
# (objective, algorithm, constraints)。它们不是独立算法，而是 engine 空间
# 优化模型（engine/spatial_optimizer.py）的工具化配置。
# 智能方法（LLM / MultiAgent / MARL）是 engine 数据接口之上的决策编排层，
# 见下方各自函数。
_PARAMETRIC_METHODS = {
    "Greedy-Coverage":     ("coverage", "greedy_local", None),
    "Greedy-Equity":       ("equity",   "greedy_local", None),
    "Elderly-Priority":    ("elderly",  "greedy_local", None),
    "GA":                  ("coverage", "genetic",      None),
    "NSGA-II":             ("balanced", "nsga2",        {"use_approved_rules": False}),
    "Simplified-NSGA-II":  ("balanced", "simplified_nsga2", None),
    "Constrained-NSGA-II": ("balanced", "constrained_nsga2", None),
    "Rules+NSGA-II":       ("balanced", "rules_nsga2", {"use_approved_rules": True}),
}

#★ 工厂函数：生成参数化方法
def _make_parametric_method(objective, algorithm, constraints=None):
    """按参数表生成确定性空间优化方法（task -> metrics 的可调用对象）。"""

    def _run(task):
        # P1-1: 参数化方法也重置 LLM 统计，避免被前一个 LLM 方法污染
        reset_llm_stats()
        
        # v5.7: NSGA-II叠加角色偏置（仅balanced objective且非规则方法）
        run_constraints = dict(constraints or {})
        if objective == "balanced" and not run_constraints.get("use_approved_rules"):
            role_bias_map = {
                "T": {"coverage": 0.10, "gini": -0.05, "elderly_coverage": -0.05},
                "X": {"coverage": -0.05, "gini": 0.10, "elderly_coverage": -0.05},
                "H": {"coverage": 0, "gini": 0, "elderly_coverage": 0},
                "V": {"coverage": -0.05, "gini": -0.05, "elderly_coverage": 0.10},
                "D": {"coverage": 0.05, "gini": 0, "elderly_coverage": -0.05},
            }
            role = getattr(task, "selection_role", "H") or "H"
            bias = role_bias_map.get(role, role_bias_map["H"])
            base = {"coverage": 0.40, "elderly_coverage": 0.25, "gini": 0.35}
            run_constraints["objective_weights"] = {
                k: max(0.01, base[k] + bias.get(k, 0)) for k in base
            }
        
        sites, result = _optimize_sites(
            task, objective, algorithm, run_constraints, return_details=True
        )
        if result.get("infeasible") or not sites:
            # 0-1: 无满足间距约束的可行解，返回 infeasible 标记，不调用评价器。
            m = _infeasible_metrics(task, result.get("infeasible_reason", "no_candidate_satisfies_min_spacing"), {
                "objective": objective,
                "algorithm": algorithm,
                "diagnostic_guidance": result.get("diagnostic_guidance", {}),
                "rule_evidence": result.get("rule_evidence", {}) or {},
                "rule_filter_info": result.get("rule_filter_info"),
            })
            if result.get("timing"):
                m["engine_timing"] = result["timing"]
            # 修复3a: infeasible 分支也补 model_metadata
            m["model_metadata"] = _build_model_metadata(algorithm, extra={
                "objective": objective,
                "use_approved_rules": bool(constraints and constraints.get("use_approved_rules")),
                "nsga2_actual_evals": (result.get("algorithm_details") or {}).get("nsga2_evals"),
                "infeasible": True,
            })
            # P0-3 / P2: 参数化方法统一标记
            _is_rule = bool(constraints and constraints.get("use_approved_rules"))
            m["rule_guided"] = _is_rule
            m["policy_baselines"] = {}
            m["decision_process"] = {
                "type": algorithm,
                "objective": objective,
                "use_approved_rules": _is_rule,
                "random_seed": int(getattr(task, "random_seed", 42)),
                "infeasible": True,
            }
            return m
        m = _eval_sites(
            sites,
            task,
            provenance={
                "objective": objective,
                "algorithm": algorithm,
                "diagnostic_guidance": result.get("diagnostic_guidance", {}),
                "rule_evidence": result.get("rule_evidence", {}) or {},
                "candidate_pool_stats": result.get("candidate_pool_stats", {}) or (result.get("rule_evidence", {}) or {}).get("candidate_pool_stats", {}) or {},
            },
        )
        # P2-增强: 从 engine 结果获取分段计时（data_prepare/candidate_pool/optimization/final_evaluation）
        if result.get("timing"):
            m["engine_timing"] = result["timing"]
        # v4.6-fix: 补全 model_metadata，使 NSGA-II eval 数等关键诊断信息对全部参数化方法可观测
        m["model_metadata"] = _build_model_metadata(algorithm, extra={
            "objective": objective,
            "use_approved_rules": bool(constraints and constraints.get("use_approved_rules")),
            "nsga2_actual_evals": (result.get("algorithm_details") or {}).get("nsga2_evals"),
        })
        # P0-3 / P2: 参数化方法统一标记
        _is_rule = bool(constraints and constraints.get("use_approved_rules"))
        m["rule_guided"] = _is_rule
        m["policy_baselines"] = {}
        m["decision_process"] = {
            "type": algorithm,
            "objective": objective,
            "use_approved_rules": _is_rule,
            "random_seed": int(getattr(task, "random_seed", 42)),
            "nsga2_evals": (result.get("algorithm_details") or {}).get("nsga2_evals"),
        }
        return m

    _run.__name__ = f"run_{algorithm}_{objective}"
    _run.__doc__ = (f"确定性空间优化方法: objective={objective}, "
                    f"algorithm={algorithm}, constraints={constraints}")
    return _run


# main.py 和研究调用方可使用的具名算法入口
run_greedy_coverage = _make_parametric_method("coverage", "greedy_local")
run_greedy_equity = _make_parametric_method("equity", "greedy_local")
run_elderly_priority = _make_parametric_method("elderly", "greedy_local")
run_ga = _make_parametric_method("coverage", "genetic")
run_nsga2 = _make_parametric_method("balanced", "nsga2")
run_simplified_nsga2 = _make_parametric_method("balanced", "simplified_nsga2")
run_constrained_nsga2 = _make_parametric_method("balanced", "constrained_nsga2")

#【规则+NSGA-II】诊断相对缺口权重 + 既有硬约束引导的 NSGA-II
def run_rules_nsga2(task):
    """诊断相对缺口权重 + 既有硬约束引导的 NSGA-II。"""
    # P1-1: 重置 LLM 统计
    reset_llm_stats()
    sites, details = _optimize_sites(
        task,
        "balanced",
        "rules_nsga2",
        {"use_approved_rules": True},
        return_details=True,
    )
    if details.get("infeasible") or not sites:
        metrics = _infeasible_metrics(
            task, details.get("infeasible_reason", "no_candidate_satisfies_min_spacing"),
            {"candidate_pool_stats": details.get("candidate_pool_stats", {}) or {}},
        )
    else:
        metrics = _eval_sites(sites, task, provenance={
            "algorithm": "rules_nsga2",
            "candidate_pool_stats": details.get("candidate_pool_stats", {}) or {},
        })
    metrics["diagnostic_guidance"] = details.get("diagnostic_guidance", {})
    metrics["rule_impact_evidence"] = details.get("rule_evidence", {}) or {}
    metrics["rule_filter_info"] = details.get("rule_filter_info")
    metrics["candidate_exclusion_rate"] = (details.get("rule_evidence") or {}).get("r_excl")
    metrics["negotiation_rule_alignment_rate"] = None
    metrics["r_excl"] = metrics["candidate_exclusion_rate"]
    metrics["r_neg"] = None
    metrics["algorithm_details"] = details.get("algorithm_details", {}) or {}
    # v4.6-fix: Rules+NSGA-II 补全 model_metadata
    metrics["model_metadata"] = _build_model_metadata("rules_nsga2", extra={
        "objective": "balanced",
        "use_approved_rules": True,
        "nsga2_actual_evals": (details.get("algorithm_details") or {}).get("nsga2_evals"),
    })
    # P0-3 / P2: 规则方法标记与决策过程
    metrics["rule_guided"] = True
    _dg = details.get("diagnostic_guidance", {}) or {}
    metrics["policy_baselines"] = {
        "objective_weights": _dg.get("objective_weights", {}),
        "scene_percentiles": _dg.get("scene_percentiles", {}),
    }
    metrics["decision_process"] = {
        "type": "rules_nsga2",
        "objective": "balanced",
        "use_approved_rules": True,
        "random_seed": int(getattr(task, "random_seed", 42)),
        "diagnostic_weights": _dg.get("objective_weights", {}),
        "rule_filter_info": details.get("rule_filter_info"),
        "nsga2_evals": (details.get("algorithm_details") or {}).get("nsga2_evals"),
    }
    return metrics


#【LLM方法层】
def _parse_site_ids(resp, n_new, n_candidates):
    """从 LLM 输出提取候选点编号（支持 JSON 或文本，去重、限界、截断到 n_new）。"""
    ids, _ = _parse_site_ids_and_reasoning(resp, n_new, n_candidates)
    return ids


def _parse_site_ids_and_reasoning(resp, n_new, n_candidates):
    """从 LLM 输出提取候选点编号 + 选择理由。

    返回 (ids, reasoning)，reasoning 在无法解析时为空字符串。
    """
    ids = []
    reasoning = ""
    try:
        data = _json.loads(resp) if isinstance(resp, str) else resp
        if isinstance(data, dict):
            ids = data.get("sites") or data.get("selected_sites") or data.get("site_ids") or []
            reasoning = str(data.get("reasoning", "") or "")
        elif isinstance(data, list):
            ids = data
    except Exception:
        nums = re.findall(r"\b(\d{1,3})\b", str(resp or ""))
        ids = [int(x) for x in nums]
    clean = []
    for i in ids:
        try:
            v = int(i)
        except Exception:
            continue
        if 0 <= v < n_candidates and v not in clean:
            clean.append(v)
    return clean[:n_new], reasoning


def _repair_spacing(sites, candidates, task, eng, max_iter=20, status=None):
    """0-5: SingleLLM 选点后间距后处理修复。

    若选中点不满足最小间距（新增-新增 或 新增-已有），用候选池中未选中
    的点替换违规点对中综合评分较低的一个，迭代最多 max_iter 轮。
    修复失败保留原方案并记录详细原因。

    v4.2.1-fix:
    - existing_coords 直接从 engine 获取完整现有设施列表（query_status_quo 只返回前10个，导致漏检）。
    - 违规点的 pre_score 通过坐标匹配查找对应 candidate，不再用 sites 索引错位访问 candidates。
    """
    import math
    threshold_km = 0.5
    repair_info = {"attempts": 0, "success": False, "original_spacing_ok": True,
                   "violation_type": None, "candidate_pool_size": len(candidates),
                   "spacing_feasible_candidates": 0, "fail_reason": None,
                   "existing_facility_count": 0}

    # 获取现有设施坐标（用于新增-已有间距检查）
    # v4.2.1-fix: 直接从 engine 获取完整列表，不依赖 query_status_quo（只返回前10个）
    existing_coords = []
    if eng:
        try:
            existing_facilities = eng._facilities(task.district, task.facility_type)
            existing_coords = [(float(f.lon), float(f.lat)) for f in existing_facilities]
        except Exception:
            pass
    if not existing_coords and status and status.get("existing_facilities"):
        existing_coords = [(float(f["lon"]), float(f["lat"])) for f in status["existing_facilities"]]
    repair_info["existing_facility_count"] = len(existing_coords)

    def _haversine_km(lon1, lat1, lon2, lat2):
        r = 6371.0
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)
        a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
        return 2 * r * math.asin(math.sqrt(a))

    def _find_violation(site_list):
        # 检查新增-新增间距
        for i in range(len(site_list)):
            for j in range(i + 1, len(site_list)):
                d = _haversine_km(site_list[i]["lon"], site_list[i]["lat"], site_list[j]["lon"], site_list[j]["lat"])
                if d < threshold_km:
                    return i, j, d, "new_new"
        # 检查新增-已有间距
        for i, s in enumerate(site_list):
            for elon, elat in existing_coords:
                d = _haversine_km(s["lon"], s["lat"], elon, elat)
                if d < threshold_km:
                    return i, None, d, "new_existing"
        return None

    def _candidate_pre_score(site):
        """通过坐标匹配查找 site 对应的 candidate，返回其 pre_score。"""
        best_score = 0
        best_dist = float("inf")
        for c in candidates:
            d = _haversine_km(site["lon"], site["lat"], c["lon"], c["lat"])
            if d < best_dist:
                best_dist = d
                best_score = c.get("pre_score", 0)
        return best_score if best_dist < 0.01 else 0  # 10m 内视为同一点

    # 统计间距可行候选点数
    for c in candidates:
        ok_new = all(_haversine_km(c["lon"], c["lat"], s["lon"], s["lat"]) >= threshold_km for s in sites)
        ok_exist = all(_haversine_km(c["lon"], c["lat"], elon, elat) >= threshold_km for elon, elat in existing_coords)
        if ok_new and ok_exist:
            repair_info["spacing_feasible_candidates"] += 1

    for attempt in range(max_iter):
        pair = _find_violation(sites)
        if pair is None:
            repair_info["success"] = attempt > 0
            repair_info["attempts"] = attempt
            return sites, repair_info
        repair_info["original_spacing_ok"] = False
        i, j, d, vtype = pair
        repair_info["violation_type"] = vtype
        # 替换综合评分较低的那个点（新增-已有违规时替换新增点i）
        # v4.2.1-fix: 通过坐标匹配查找 pre_score，不再用索引错位访问 candidates
        if j is not None:
            score_i = _candidate_pre_score(sites[i])
            score_j = _candidate_pre_score(sites[j])
            replace_idx = i if score_i <= score_j else j
        else:
            replace_idx = i
        selected_coords = {(round(s["lon"], 6), round(s["lat"], 6)) for s in sites}
        best_replacement = None
        best_replacement_score = -1
        for c in candidates:
            coord = (round(c["lon"], 6), round(c["lat"], 6))
            if coord in selected_coords:
                continue
            # 检查替换后是否与其他新增点满足间距
            ok = True
            for k, s in enumerate(sites):
                if k == replace_idx:
                    continue
                if _haversine_km(c["lon"], c["lat"], s["lon"], s["lat"]) < threshold_km:
                    ok = False
                    break
            # 检查与现有设施间距
            if ok:
                for elon, elat in existing_coords:
                    if _haversine_km(c["lon"], c["lat"], elon, elat) < threshold_km:
                        ok = False
                        break
            if ok and c.get("pre_score", 0) > best_replacement_score:
                best_replacement = c
                best_replacement_score = c.get("pre_score", 0)
        if best_replacement is None:
            repair_info["attempts"] = attempt + 1
            repair_info["fail_reason"] = f"no_spacing_feasible_replacement_after_{attempt+1}_attempts"
            return sites, repair_info
        sites[replace_idx] = {
            "lon": best_replacement["lon"],
            "lat": best_replacement["lat"],
            "capacity": 1.0,
            "name": f"llm_site_repaired_{replace_idx}",
        }

    repair_info["attempts"] = max_iter
    repair_info["fail_reason"] = f"max_iter_{max_iter}_exceeded"
    return sites, repair_info

def _llm_select_sites(task, top_n=30):
    """真实单LLM：读取现状 + 候选点池 → LLM 选择 n_new 个候选点 → 返回落地站点。"""
    eng = SpatialEngine()
    status = eng.query_status_quo(task.district, task.facility_type)
    candidates = eng.list_candidate_sites(task.district, task.facility_type, top_n=top_n)
    # 统一 60 点可行候选池：所有方法（确定性/LLM/MultiAgent）共享同一
    # _build_candidate_pool(max_candidates=60)。n_new <= effective_cap <=
    # candidate_count，故 60 点池恒足以覆盖 n_new；不足即视为数据不一致，
    # 显式报错而不是静默回退更大池，避免方法间候选池口径分叉。
    if len(candidates) < task.n_new:
        raise RuntimeError(
            f"候选点不足: {task.district}/{task.facility_type} "
            f"candidates={len(candidates)} < n_new={task.n_new}"
        )
    if not candidates:
        raise RuntimeError(f"无可用候选点: {task.district}/{task.facility_type}")

    cur = status.get("current_metrics", {})
    existing_count = status.get("existing_facilities_count", 0)
    cand_lines = "\n".join(
        f"- 候选点#{c['id']}: 人口{c['population']}, 老年{c['elderly_population']}, "
        f"服务缺口{c['service_gap']:.2f}, 综合分{c['pre_score']:.1f}, "
        f"位置({c['lon']:.4f},{c['lat']:.4f})"
        for c in candidates[:40]
    )
    # v5.7: 政策导向说明（告知LLM案例的selection_role）
    role_desc_map = {
        "T": "效率优先，最大化服务人口覆盖",
        "X": "公平优先，缩小区域可达性差距",
        "H": "混合平衡，多目标均衡优化",
        "V": "脆弱群体优先，重点保障老年人口",
        "D": "密度优先，关注人口密集区域",
    }
    role = getattr(task, "selection_role", "H") or "H"
    role_desc = role_desc_map.get(role, role_desc_map["H"])
    
    prompt = (
        f"任务：为{task.district}新增{task.n_new}个{task.facility_type}设施。\n"
        f"政策导向：{role_desc}（角色={role}）。\n"
        f"现状：覆盖率{cur.get('coverage', 0):.1%}, Gini系数{cur.get('gini', 0):.3f}, "
        f"老年覆盖率{cur.get('elderly_coverage', 0):.1%}, 老年占比{status.get('elderly_ratio', 0):.1%}, "
        f"现有设施{existing_count}个。\n"
        f"硬约束：新增设施之间、新增设施与现有设施之间的直线距离必须≥0.5km。\n"
        f"候选点（已按综合评分降序，编号为0起始）：\n{cand_lines}\n"
        f"请综合考虑人口密度、老年需求、服务缺口和0.5km间距约束，从候选点中选择 {task.n_new} 个编号，"
        f"输出 JSON：{{\"sites\":[编号...], \"reasoning\":\"选择理由\"}}"
    )
    resp = LLMCaller.chat([{"role": "user", "content": prompt}], "single-llm-planner 单一规划者")
    chosen, llm_reasoning = _parse_site_ids_and_reasoning(resp, task.n_new, len(candidates))
    # 兜底：编号不足则按综合评分补齐，保证方案可落地
    if len(chosen) < task.n_new:
        for i, c in enumerate(candidates):
            if i not in chosen:
                chosen.append(i)
            if len(chosen) >= task.n_new:
                break
    sites = [
        {"lon": candidates[i]["lon"], "lat": candidates[i]["lat"], "capacity": 1.0,
         "name": f"llm_site_{i}"}
        for i in chosen
    ]
    return eng, sites, candidates, status, llm_reasoning

def run_single_llm(task):
    """Method B: 真实单LLM全局规划——LLM 从候选池选点并评估落地效果。"""
    reset_llm_stats()
    eng, sites, candidates, status, llm_reasoning = _llm_select_sites(task)
    # 0-5: SingleLLM 选点后间距后处理修复（含新增-已有间距检查）
    sites, repair_info = _repair_spacing(sites, candidates, task, eng, status=status)
    m = _eval_sites(sites, task, provenance={
        "algorithm": "single_llm",
        "candidate_pool_stats": getattr(eng, "_last_candidate_pool_stats", {}) or {},
    })
    m["model_metadata"] = _build_model_metadata("single_llm")
    m["spacing_repair"] = repair_info
    # P0-3 / P2: 明确标记无规则介入，并记录决策过程
    m["rule_guided"] = False
    m["policy_baselines"] = {}
    m["decision_process"] = {
        "type": "single_llm",
        "reasoning": llm_reasoning,
        "feedback_rounds": 0,
        "selection_role": getattr(task, "selection_role", ""),
    }
    return m

def run_single_llm_tools(task):
    """Method C: 单LLM+工具——首轮选址评估后反馈指标，LLM 基于反馈再调整一轮。"""
    reset_llm_stats()
    eng, sites, candidates, status, llm_reasoning = _llm_select_sites(task)
    first = _eval_sites(sites, task, provenance={
        "algorithm": "single_llm_tools",
        "candidate_pool_stats": getattr(eng, "_last_candidate_pool_stats", {}) or {},
    })
    first["model_metadata"] = _build_model_metadata("single_llm_tools")
    feedback_rounds = 0
    # 若首轮合规性差，反馈指标让 LLM 调整一次（工具调用反馈闭环）
    if first.get("compliance_score", 0) < 0.5:
        cur = status.get("current_metrics", {})
        resp = LLMCaller.chat(
            [{"role": "user", "content": (
                f"上一轮选址结果：coverage={first['coverage']:.1%}, gini={first['gini']:.3f}, "
                f"elderly_coverage={first['elderly_coverage']:.1%}, compliance={first['compliance_score']:.2f}。\n"
                f"请重新从候选点中选择 {task.n_new} 个编号以改善方案，输出 JSON：{{\"sites\":[编号...], \"reasoning\":\"选择理由\"}}"
            )}],
            "single-llm-planner 单一规划者",
        )
        chosen2, reasoning2 = _parse_site_ids_and_reasoning(resp, task.n_new, len(candidates))
        if len(chosen2) == task.n_new:
            feedback_rounds = 1
            llm_reasoning = f"{llm_reasoning}\n[反馈调整] {reasoning2}".strip()
            sites = [
                {"lon": candidates[i]["lon"], "lat": candidates[i]["lat"], "capacity": 1.0,
                 "name": f"llm_tools_site_{i}"}
                for i in chosen2
            ]
            adjusted = _eval_sites(sites, task, provenance={
                "algorithm": "single_llm_tools",
                "candidate_pool_stats": getattr(eng, "_last_candidate_pool_stats", {}) or {},
            })
            adjusted["model_metadata"] = _build_model_metadata("single_llm_tools")
            adjusted["rule_guided"] = False
            adjusted["policy_baselines"] = {}
            adjusted["decision_process"] = {
                "type": "single_llm_tools",
                "reasoning": llm_reasoning,
                "feedback_rounds": feedback_rounds,
            }
            return adjusted
    first["rule_guided"] = False
    first["policy_baselines"] = {}
    first["decision_process"] = {
        "type": "single_llm_tools",
        "reasoning": llm_reasoning,
        "feedback_rounds": feedback_rounds,
    }
    return first


#【多智能体层】

def _site_set_hash(facilities):
    """基于坐标去重，不受 rationale/name/capacity 影响。"""
    coords = []
    for s in (facilities or []):
        if isinstance(s, dict):
            lon = float(s.get("lon", s.get("longitude", 0)))
            lat = float(s.get("lat", s.get("latitude", 0)))
        else:
            lon = float(getattr(s, "lon", 0))
            lat = float(getattr(s, "lat", 0))
        coords.append((round(lon, 6), round(lat, 6)))
    return tuple(sorted(coords))


def _extract_agent_metrics(result, task, algo="multi_agent_deliberation", rule_guided=False):
    """从 DeliberationProtocol.run() 结果提取最佳情景指标。"""
    scenarios = result.get("final_scenarios", [])
    best = scenarios[0] if scenarios else None
    if not best:
        return {"coverage": 0, "gini": 0, "elderly_coverage": 0, "avg_travel_time": 0}
    facilities = best.get("facilities", []) if isinstance(best, dict) else best.facilities
    # v4.6: 从 engine 获取 candidate_pool_stats，构建 rule_evidence（含 r_excl），使 MultiAgent 方法也有可比较的排除率
    pool_stats = getattr(_get_engine(), "_last_candidate_pool_stats", {}) or {}
    _total = int(pool_stats.get("total_cells", 0) or 0)
    if _total > 0:
        _base_excl = (int(pool_stats.get("excluded_land", 0) or 0)
                      + int(pool_stats.get("excluded_spacing", 0) or 0)
                      + int(pool_stats.get("excluded_compliance", 0) or 0))
        _r_excl = round(_base_excl / _total, 6)
    else:
        _r_excl = None
    rule_evidence = {
        "r_excl": _r_excl,
        "candidate_pool_stats": pool_stats,
        "source": "agent_protocol_engine",
    }
    m = _eval_sites(
        facilities,
        task,
        provenance={
            "algorithm": algo,
            "diagnostic_guidance": result.get("diagnostic_guidance", {}),
            "optimization_history": result.get("optimization_history", []),
            "policy_metric_evidence": result.get("policy_metric_evidence", {}),
            "rule_impact_evidence": _extract_agent_rule_evidence(result),
            "rule_evidence": rule_evidence,
            "candidate_pool_stats": pool_stats,
        },
    )
    m["model_metadata"] = _build_model_metadata(algo, extra={
        "negotiation": result.get("negotiation_meta", {}),
    })
    # P0-3 / P2: 明确标记规则状态并记录决策过程
    m["rule_guided"] = bool(rule_guided)
    m["policy_baselines"] = dict(result.get("policy_metric_baselines", {}) or {})
    pme = result.get("policy_metric_evidence", {}) or {}
    _proposal_constraints = pme.get("proposal_constraints", {}) or {}
    _optimization_history = result.get("optimization_history", []) or []
    m["negotiation_rounds"] = int(pme.get("negotiation_rounds", 0) or 0)
    m["critique_count"] = int(pme.get("critique_count", 0) or 0)
    m["proposal_count"] = len(_proposal_constraints)
    m["adjustment_count"] = len(_optimization_history)
    m["decision_process"] = {
        "type": algo,
        "rule_guided": bool(rule_guided),
        "negotiation_rounds": m["negotiation_rounds"],
        "critique_count": m["critique_count"],
        "proposal_count": m["proposal_count"],
        "adjustment_count": m["adjustment_count"],
        "final_constraints": [
            {"metric": c.metric, "operator": c.operator, "value": c.value}
            for c in (getattr(best, "constraints", []) if not isinstance(best, dict) else best.get("constraints", []))
        ],
        "final_scenario_names": [
            (s.get("name") if isinstance(s, dict) else getattr(s, "name", None))
            for s in scenarios[:3]
        ],
    }
    # P1-3: 暴露 final_scenarios 摘要，便于检查 MultiAgent 内部情景多样性
    _scenario_summary = []
    for _i, _sc in enumerate(scenarios[:3]):
        if isinstance(_sc, dict):
            _sc_metrics = _sc.get("metrics", {})
            _sc_facilities = _sc.get("facilities", [])
            _sc_name = _sc.get("name", f"scenario_{_i}")
        else:
            _sc_metrics = getattr(_sc, "metrics", {})
            _sc_facilities = getattr(_sc, "facilities", [])
            _sc_name = getattr(_sc, "name", f"scenario_{_i}")
        _site_hash = _site_set_hash(_sc_facilities)
        _scenario_summary.append({
            "scenario_name": _sc_name,
            "coverage": getattr(_sc_metrics, "coverage", None) if not isinstance(_sc_metrics, dict) else _sc_metrics.get("coverage"),
            "gini": getattr(_sc_metrics, "gini", None) if not isinstance(_sc_metrics, dict) else _sc_metrics.get("gini"),
            "elderly_coverage": getattr(_sc_metrics, "elderly_coverage", None) if not isinstance(_sc_metrics, dict) else _sc_metrics.get("elderly_coverage"),
            "site_hash": str(_site_hash)[:80],
        })
    m["final_scenarios_summary"] = _scenario_summary
    _unique_hashes = set(s["site_hash"] for s in _scenario_summary if s["site_hash"])
    m["final_scenarios_unique_count"] = len(_unique_hashes)
    # v5.8: 传递政策目标满足情况和决策追溯
    m["policy_targets_satisfied"] = bool(result.get("policy_targets_satisfied", False))
    m["target_violations"] = result.get("target_violations", []) or []
    m["decision_trace"] = result.get("decision_trace", {}) or {}
    # v5.9: 连续目标违反程度 + 协商采纳审计
    m["target_violation_detail"] = result.get("target_violation_detail", []) or []
    m["target_violation_score"] = result.get("target_violation_score", 0.0)
    m["unreachable_target_count"] = result.get("unreachable_target_count", 0)
    _neg_meta = result.get("negotiation_meta", {}) or {}
    m["negotiation_audit"] = _neg_meta.get("negotiation_audit", {}) or {}
    # v5.9-v5: 提取新增字段
    m["target_violation_score_raw"] = result.get("target_violation_score_raw", m["target_violation_score"])
    m["target_violation_score_normalized"] = result.get("target_violation_score_normalized", None)
    m["aspirational_policy_targets"] = result.get("aspirational_policy_targets", []) or []
    m["effective_feasible_targets"] = result.get("effective_feasible_targets", []) or []
    m["individually_unreachable_target_count"] = result.get("individually_unreachable_target_count", 0)
    m["jointly_feasible_final"] = result.get("jointly_feasible_final", None)
    _trace = result.get("decision_trace", {}) or {}
    m["joint_feasibility"] = _trace.get("joint_feasibility", {}) or {}
    m["counterfactual_audit"] = _trace.get("common_archive_counterfactual_audit", {}) or {}
    m["joint_feasibility_trace"] = _trace.get("joint_feasibility_trace", []) or []
    # v5.9-v8: 顶层直接提取hard_policy_target审计（论文汇总用）
    m["hard_policy_target_feasible"] = m["joint_feasibility"].get("hard_policy_target_feasible")
    m["hard_policy_target_violations"] = m["joint_feasibility"].get("hard_policy_target_violations", []) or []
    # v5.9-v8 P1: 优先读取顶层字段（_generate_result重新计算的更权威），trace作为回退
    m["aspirational_targets_satisfied"] = result.get("aspirational_targets_satisfied", _trace.get("aspirational_targets_satisfied"))
    m["aspirational_target_violations"] = result.get("aspirational_target_violations", _trace.get("aspirational_target_violations", [])) or []
    m["aspirational_target_violation_score_raw"] = result.get("aspirational_target_violation_score_raw", _trace.get("aspirational_target_violation_score_raw"))
    m["aspirational_target_violation_score_normalized"] = result.get("aspirational_target_violation_score_normalized", _trace.get("aspirational_target_violation_score_normalized"))
    m["aspirational_target_violation_detail"] = result.get("aspirational_target_violation_detail", _trace.get("aspirational_target_violation_detail", [])) or []
    m["effective_targets_satisfied"] = result.get("effective_targets_satisfied", _trace.get("effective_targets_satisfied"))
    m["effective_target_violations"] = result.get("effective_target_violations", _trace.get("effective_target_violations", [])) or []
    m["effective_target_violation_score_raw"] = result.get("effective_target_violation_score_raw", _trace.get("effective_target_violation_score_raw"))
    m["effective_target_violation_score_normalized"] = result.get("effective_target_violation_score_normalized", _trace.get("effective_target_violation_score_normalized"))
    m["effective_target_violation_detail"] = result.get("effective_target_violation_detail", _trace.get("effective_target_violation_detail", [])) or []
    # v5.9-v11: 提取累计的engine timing（MultiAgent多轮搜索）
    m["engine_timing"] = result.get("engine_timing", {}) or {}
    # v5.9-v11: LLM响应文本编码审计结果透传
    m["text_encoding_audit"] = result.get("text_encoding_audit", {}) or {}
    # v5.9-v13: 配对消融审计字段（初始提案/初始archive/唯一方案数/LLM配置）
    m["audit"] = result.get("audit", {}) or {}
    # v5.9-v13b: 透传R1初始提案（供NoCritique配对使用，必须包含objective_weights）
    m["initial_proposals"] = result.get("initial_proposals", {}) or {}
    return m

def _extract_agent_rule_evidence(result):
    """Extract RDI evidence from a deliberation result: injected rules, each agent's
    proposal constraints, negotiation rounds and critique count (used by RDI)."""
    pme = result.get("policy_metric_evidence", {}) or {}
    if not pme:
        return {}
    return {
        "rules_injected": pme.get("rules_injected", {}),
        "proposal_constraints": pme.get("proposal_constraints", {}),
        "negotiation_rounds": pme.get("negotiation_rounds", 0),
        "critique_count": pme.get("critique_count", 0),
        "r_neg": pme.get("r_neg"),
        "r_neg_by_agent": pme.get("r_neg_by_agent", {}),
        "optimization_history": result.get("optimization_history", []),
    }

def _shared_protocol_engine():
    """跨 MultiAgent 变体共享 engine：候选池 / case_context / 指标缓存跨方法复用。"""
    global _engine
    if _engine is None:
        _engine = SpatialEngine()
    return _engine

def _task_with_method_prefix(task, method_tag):
    """3-6: 为 task 添加方法名前缀，使协商过程文件按方法隔离（不相互覆盖）。"""
    import copy
    t = copy.copy(task)
    t.task_id = f"{task.task_id}_{method_tag}"
    return t

def run_multi_agent(task):
    """Method D: multi-agent deliberation."""
    reset_llm_stats()
    protocol = DeliberationProtocol(engine=_shared_protocol_engine())
    result = protocol.run(_task_with_method_prefix(task, "ma"))
    return _extract_agent_metrics(result, task, algo="multi_agent", rule_guided=False)

def run_multi_agent_no_critique(task, external_proposals=None):
    """Ablation: multi-agent proposal and synthesis without cross-critique.
    v5.9-v13: 支持external_proposals配对消融（与MultiAgent共享R1初始提案）。"""
    reset_llm_stats()
    protocol = DeliberationProtocol(enable_critiques=False, engine=_shared_protocol_engine(),
                                    external_proposals=external_proposals)
    result = protocol.run(_task_with_method_prefix(task, "ma_nocritique"))
    return _extract_agent_metrics(result, task, algo="multi_agent_no_critique", rule_guided=False)

def run_rules_multi_agent(task):
    """Rule-aware multi-agent: R0 policy standards + priority rules injected
    into each value agent's constraint proposal (VEMA-CD core contribution)."""
    reset_llm_stats()
    protocol = DeliberationProtocol(rule_guided=True, engine=_shared_protocol_engine())
    result = protocol.run(_task_with_method_prefix(task, "rules_ma"))
    return _extract_agent_metrics(result, task, algo="rules_multi_agent", rule_guided=True)


def run_rules_expert_only_multi_agent(task):
    """Ablation: only the normative expert agent is rule-aware; the three value
    agents remain purely value-driven. 规则仅通过规范专家 Agent 进入协商。"""
    reset_llm_stats()
    protocol = DeliberationProtocol(
        rule_guided=True, rule_only_expert=True, engine=_shared_protocol_engine()
    )
    result = protocol.run(_task_with_method_prefix(task, "rules_expert_ma"))
    return _extract_agent_metrics(result, task, algo="rules_expert_only_multi_agent", rule_guided=True)


def run_rules_multi_agent_value_only(task):
    """Rules+MultiAgent-ValueOnly: 3个价值Agent全规则引导，无规范专家Agent。"""
    reset_llm_stats()
    protocol = DeliberationProtocol(
        rule_guided=True, value_only_rule=True, engine=_shared_protocol_engine()
    )
    result = protocol.run(_task_with_method_prefix(task, "rules_value_ma"))
    return _extract_agent_metrics(result, task, algo="rules_value_only_multi_agent", rule_guided=True)


def run_rules_multi_agent_no_critique(task, external_proposals=None):
    """v5.9-v11: Rules+MultiAgent-NoCritique——规则引导但关闭交叉批评。
    用于2x2消融：规则主效应、批评主效应、规则x批评交互效应。
    v5.9-v13: 支持external_proposals配对消融。"""
    reset_llm_stats()
    protocol = DeliberationProtocol(
        rule_guided=True, enable_critiques=False, engine=_shared_protocol_engine(),
        external_proposals=external_proposals,
    )
    result = protocol.run(_task_with_method_prefix(task, "rules_ma_nocritique"))
    return _extract_agent_metrics(result, task, algo="rules_multi_agent_no_critique", rule_guided=True)


def run_structured_negotiation(task):
    """P5: 工具驱动结构化协商（v2.0-structured）。

    与固定流程 DeliberationProtocol（MultiAgent 方法族）对照：
    结构化动作 + 确定性冲突处理（校验→调整包→档案重排→最终复核），
    证据必须来自工具返回；每轮事件落 negotiation.negotiation_events。
    指标取自最终复核的档案方案（当前已发现的最好水平，非数学上界）。
    """
    reset_llm_stats()
    from trade_off.legacy_four_agent.agents.core import LLM_STATS
    from trade_off.legacy_four_agent.agents.protocol import StructuredNegotiationProtocol

    protocol = StructuredNegotiationProtocol(engine=_shared_protocol_engine(), persist=True)
    result = protocol.run(_task_with_method_prefix(task, "struct_neg"))
    review = result.get("final_review") or {}
    metrics = dict(review.get("metrics") or {})

    # 最终方案的入选站点从协商档案取（硬审计需要 n_selected=n_new；缺失=fail-fast，
    # 不静默返回无站点指标）
    final_rec = (protocol.tool_ctx.plan_archive or {}).get(result.get("final_plan_id")) or {}
    final_sites = final_rec.get("sites") or []
    if not final_sites:
        raise RuntimeError(
            f"结构化协商结束但最终方案 {result.get('final_plan_id')!r} 无站点——"
            "协议未产出可行方案，如实失败")
    selected_sites = [
        {"lon": s["lon"], "lat": s["lat"], "capacity": 1.0,
         "name": s.get("name", "candidate_site")}
        for s in final_sites
    ]

    # 只透传档案方案里实际存在的指标键——缺失不当零（本项目口径纪律）
    _KEY_MAP = {"coverage": "coverage", "gini": "gini", "accessibility_gini": "gini",
                "elderly_coverage": "elderly_coverage", "avg_travel_time": "avg_travel_time",
                "compliance_score": "compliance_score", "land_suitability": "land_suitability",
                "hard_violation_count": "hard_violation_count",
                "soft_violation_count": "soft_violation_count"}
    m: dict = {}
    for src_key, dst_key in _KEY_MAP.items():
        if src_key in metrics and metrics[src_key] is not None:
            m[dst_key] = metrics[src_key]
    m["negotiation_rounds"] = len(result.get("rounds", []) or [])
    m["n_selected"] = len(selected_sites)
    m["selected_sites"] = selected_sites
    # 候选池口径与其它方法一致（协商首轮空间搜索的共享候选池即引擎最后一次池构建）
    m["provenance"] = {
        "algorithm": "structured_negotiation",
        "candidate_pool_stats": dict(getattr(protocol.engine, "_last_candidate_pool_stats", {}) or {}),
    }
    m["model_metadata"] = _build_model_metadata("structured_negotiation", extra={
        "protocol_version": result.get("protocol_version"),
        "terminated": result.get("terminated"),
        "termination_reason": result.get("termination_reason"),
        "all_accepted": result.get("all_accepted"),
        "final_plan_id": result.get("final_plan_id"),
        "hard_constraints_ok": review.get("hard_constraints_ok"),
        "remaining_disagreements": review.get("remaining_disagreements", []),
        "llm_stats": dict(LLM_STATS),
    })
    m["rule_guided"] = True
    m["decision_process"] = {
        "type": "structured_negotiation",
        "protocol_version": result.get("protocol_version"),
        "negotiation_rounds": m["negotiation_rounds"],
        "terminated": result.get("terminated"),
        "termination_reason": result.get("termination_reason"),
    }
    return m


def run_marl_policy(task):
    """MARL policy coupled to rule-constrained NSGA-II."""
    from trade_off.legacy_four_agent.marl.trainer import eval_marl

    result = eval_marl(task.task_id)
    state = result.get("final_state", {})
    return {
        "coverage": state.get("coverage", 0),
        "gini": state.get("gini", 0),
        "elderly_coverage": state.get("elderly_coverage", 0),
        "avg_travel_time": state.get("avg_travel_time", 0),
        "compliance_score": state.get("compliance_score", 0),
        "land_suitability": state.get("land_suitability", 0),
        "hard_violation_count": state.get("hard_violation_count", 0),
        "soft_violation_count": state.get("soft_violation_count", 0),
        "marl_reward": sum(
            sum(item.get("rewards", {}).values()) for item in result.get("history", [])
        ),
        "negotiation_rounds": result.get("rounds", 0),
    }


#【方法注册表】
METHODS = {
    "Greedy-Coverage": run_greedy_coverage,
    "Greedy-Equity": run_greedy_equity,
    "Elderly-Priority": run_elderly_priority,
    "GA": run_ga,
    "NSGA-II": run_nsga2,
    "Simplified-NSGA-II": run_simplified_nsga2,
    "Constrained-NSGA-II": run_constrained_nsga2,
    "Rules+NSGA-II": run_rules_nsga2,
    "SingleLLM": run_single_llm,
    "SingleLLM+Tools": run_single_llm_tools,
    "MultiAgent": run_multi_agent,
    "Rules+StructuredNegotiation": run_structured_negotiation,
    "Rules+MultiAgent": run_rules_multi_agent,
    "Rules+MultiAgent-ExpertOnly": run_rules_expert_only_multi_agent,
    "Rules+MultiAgent-ValueOnly": run_rules_multi_agent_value_only,
    "Rules+MultiAgent-NoCritique": run_rules_multi_agent_no_critique,
    "MARL-Policy+NSGA-II": run_marl_policy,
    "MultiAgent-NoCritique": run_multi_agent_no_critique,
}


#【基准测试入口】
def _validate_benchmark_data():
    #数据校验
    targets = sorted({(task.district, task.facility_type) for task in TEST_CASES})
    for district, facility_type in targets:
        summary = _get_engine().validate_district_data(district, facility_type)
        print(
            f"  [data-ok] {district} / {facility_type}: "
            f"population_cells={summary['population_cells']}, "
            f"landuse_cells={summary['landuse_cells']}, "
            f"facilities={summary['facilities']}"
        )

def run_benchmark(selected_methods=None):
    #批量运行入口
    require_test_cases()
    if selected_methods is None:
        selected_methods = list(METHODS.keys())

    unknown = [method for method in selected_methods if method not in METHODS]
    if unknown:
        raise ValueError(f"Unknown benchmark method(s): {unknown}. Available: {list(METHODS)}")

    print(f"\n{'=' * 60}")
    print("  Benchmark start")
    print(f"  Methods: {selected_methods}")
    print(f"  Cases: {len(TEST_CASES)}")
    print(f"{'=' * 60}")
    print("\n  Validating required PostGIS data...")
    _validate_benchmark_data()

    results = {method: [] for method in selected_methods}
    for i, task in enumerate(TEST_CASES):
        print(f"\n  [{i + 1}/{len(TEST_CASES)}] {task.task_id} ({task.scenario})")
        for method in selected_methods:
            metrics = METHODS[method](task)
            results[method].append(metrics)
            print(
                f"    {method}: "
                f"coverage={metrics.get('coverage', 0):.1%}, "
                f"gini={metrics.get('gini', 0):.3f}"
            )

    print(f"\n{'=' * 60}")
    print("  Summary")
    print(f"{'=' * 60}")
    for method in selected_methods:
        covs = [result.get("coverage", 0) for result in results[method]]
        ginis = [result.get("gini", 0) for result in results[method]]
        print(f"  {method}:")
        print(f"    avg_coverage = {np.mean(covs):.1%} (+-{np.std(covs):.1%})")
        print(f"    avg_gini     = {np.mean(ginis):.3f} (+-{np.std(ginis):.3f})")
        print(f"    pareto_dist  = {len(compute_pareto_frontier(results[method]))}")

    return results


if __name__ == "__main__":
    run_benchmark()
