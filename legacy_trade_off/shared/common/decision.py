"""Pure decision contracts shared by negotiation, search and reporting (v5.8)."""
import math
import os
from dataclasses import asdict

SEMANTICS_VERSION = "v5.9-v19-integrated-report-enhanced"
WEIGHT_KEYS = ("coverage", "elderly_coverage", "gini")
DEFAULT_WEIGHTS = {"coverage": .34, "elderly_coverage": .33, "gini": .33}
# P2c 兼容性标记：PROFILE_WEIGHTS 是**明确标记的兼容配置**（旧算法预设），
# 不是规则库内容。新实验的方案目标权重应经 rules_priorities
# （optimization_effect='objective_weight'）审核后注入；无适用规则时才回退到这里。
PROFILE_WEIGHTS_COMPAT = True
PROFILE_WEIGHTS = {
    "coverage": {"coverage": 1., "elderly_coverage": 0., "gini": 0.},
    "equity": {"coverage": 0., "elderly_coverage": 0., "gini": 1.},
    "elderly": {"coverage": 0., "elderly_coverage": .7, "gini": .3},
    "balanced": {"coverage": .40, "elderly_coverage": .25, "gini": .35},
    "constraint": {"coverage": .20, "elderly_coverage": .40, "gini": .40},
}


def normalized_weights(weights, default=None):
    fallback = DEFAULT_WEIGHTS if default is None else default
    raw = {k: float((weights or {}).get(k, fallback.get(k, 0))) for k in WEIGHT_KEYS}
    if any(not math.isfinite(v) or v < 0 for v in raw.values()) or sum(raw.values()) <= 0:
        raise ValueError("Objective weights must be finite, non-negative and have a positive sum")
    total = sum(raw.values())
    return {k: v / total for k, v in raw.items()}


def runtime_config():
    smoke = os.environ.get("RUN5_VALIDATION_MODE") == "1"
    config = {
        "validation_mode": smoke,
        "optimization_iterations": 1 if smoke else int(os.environ.get("OPTIMIZATION_ITERATIONS", "3")),
        "nsga2_max_evals": 60 if smoke else int(os.environ.get("NSGA2_MAX_EVALS", "500")),
        "skip_swap": smoke,
        "space_factor_mode": os.environ.get("RUN5_SPACE_FACTOR_MODE", "legacy"),
    }
    if min(config["optimization_iterations"], config["nsga2_max_evals"]) < 1:
        raise ValueError("Optimization budgets must be positive")
    if config["space_factor_mode"] not in {"legacy", "sqrt"}:
        raise ValueError("RUN5_SPACE_FACTOR_MODE must be legacy or sqrt")
    return config


def metric_name(name):
    return "gini" if name == "accessibility_gini" else name


def constraint_snapshot(constraints):
    merged = {}
    for c in constraints.constraints:
        key = (metric_name(c.metric), c.operator)
        val = float(c.value)
        if key in merged:
            val = max(merged[key], val) if c.operator in (">", ">=") else min(merged[key], val)
        merged[key] = val
    return {"constraints": [(m, op, v) for (m, op), v in sorted(merged.items())],
            "weights": normalized_weights(constraints.objective_weights)}


def snapshot_changed(before, after, tolerance=1e-9):
    if before is None:
        return True
    a = {(m, op): v for m, op, v in before["constraints"]}
    b = {(m, op): v for m, op, v in after["constraints"]}
    return (a.keys() != b.keys() or any(abs(a[k] - b[k]) > tolerance for k in a)
            or any(abs(before["weights"][k] - after["weights"][k]) > tolerance for k in WEIGHT_KEYS))


def target_violations(constraints, metrics):
    violations = []
    for c in constraints.constraints:
        name = metric_name(c.metric)
        # P0-fix: Metrics类不支持的指标(如min_accessibility/elderly_walk_time)跳过，避免AttributeError
        actual = getattr(metrics, "accessibility_gini" if name == "gini" else name, None)
        if actual is None:
            continue
        actual = float(actual)
        gap = c.value - actual if c.operator in (">=", ">") else actual - c.value
        strict_equal = c.operator in (">", "<") and abs(gap) <= 1e-9
        if gap > 1e-9 or strict_equal:
            violations.append({"metric": name, "operator": c.operator, "target": c.value,
                               "actual": actual, "gap": max(gap, 1e-9 if strict_equal else 0),
                               "source": c.rationale, "sources": list(getattr(c, "sources", [])),
                               "hardened_by_critique": c.hardened_by_critique})
    return violations


def target_penalty(violations):
    return sum(v["gap"] * (.1 if v["metric"] == "avg_travel_time" else 3.) for v in violations)


def target_violation_detail(constraints, metrics, reachable_bounds=None):
    """v5.9: 返回每个目标的详细违反情况（连续值），不只是二值满足率。

    返回列表，每项包含：
    - metric: 指标名
    - operator: 约束方向
    - target: 目标值
    - actual: 实际值
    - gap: 缺口（>=0，0表示满足）
    - satisfied: 是否满足
    - reachable: 是否在可达边界内（如果提供reachable_bounds）
    - source: 约束来源
    - hardened_by_critique: 是否被批评硬化
    """
    details = []
    for c in constraints.constraints:
        name = metric_name(c.metric)
        if name not in POLICY_ENVELOPE_METRICS:
            details.append({
                "metric": name, "operator": c.operator, "target": round(c.value, 4),
                "actual": None, "gap": 0.0, "satisfied": None,
                "reachable": None, "not_evaluated_in_policy_envelope": True,
                "source": c.rationale, "sources": list(getattr(c, "sources", [])),
                "hardened_by_critique": c.hardened_by_critique,
            })
            continue
        actual = getattr(metrics, "accessibility_gini" if name == "gini" else name, None)
        if actual is None:
            continue
        actual = float(actual)
        gap = c.value - actual if c.operator in (">=", ">") else actual - c.value
        strict_equal = c.operator in (">", "<") and abs(gap) <= 1e-9
        gap = max(gap, 1e-9 if strict_equal else 0)
        satisfied = gap <= 1e-9
        # 可达性判断（v5.9-v4: 支持{"min","max"}字典格式）
        reachable = None
        if reachable_bounds and name in reachable_bounds:
            bound = reachable_bounds[name]
            if isinstance(bound, dict):
                if c.operator in (">=", ">"):
                    reachable = c.value <= float(bound.get("max", 1.0))
                else:
                    reachable = c.value >= float(bound.get("min", 0.0))
            else:
                if c.operator in (">=", ">"):
                    reachable = c.value <= float(bound)
                else:
                    reachable = c.value >= float(bound)
        details.append({
            "metric": name,
            "operator": c.operator,
            "target": round(c.value, 4),
            "actual": round(actual, 4),
            "gap": round(gap, 4),
            "satisfied": satisfied,
            "reachable": reachable,
            "source": c.rationale,
            "sources": list(getattr(c, "sources", [])),
            "hardened_by_critique": c.hardened_by_critique,
        })
    return details


def target_violation_score(details):
    """v5.9: 连续目标违反总分（加权缺口和），越小越好。"""
    return sum(d["gap"] * (.1 if d["metric"] == "avg_travel_time" else 3.) for d in details)


def compute_reachable_bounds(scenarios):
    """v5.9-v3: 从候选方案集计算可达边界（保存min/max范围，用于标准化）。

    返回:
    - reachable_bounds: {coverage: {min, max}, gini: {min, max}, ...}
    - feasible_envelope: 每个方案的指标摘要（用于联合可行性判断）
    """
    if not scenarios:
        return {}, []
    valid = [s for s in scenarios if s.metrics]
    if not valid:
        return {}, []
    bounds = {
        "coverage": {"min": min(s.metrics.coverage for s in valid), "max": max(s.metrics.coverage for s in valid)},
        "elderly_coverage": {"min": min(s.metrics.elderly_coverage for s in valid), "max": max(s.metrics.elderly_coverage for s in valid)},
        "gini": {"min": min(s.metrics.gini for s in valid), "max": max(s.metrics.gini for s in valid)},
        "avg_travel_time": {"min": min(s.metrics.avg_travel_time for s in valid), "max": max(s.metrics.avg_travel_time for s in valid)},
    }
    envelope = []
    for s in valid:
        # v5.9-v4: 内部envelope保存原始浮点数，写入报告时再舍入
        envelope.append({
            "site_hash": _site_hash_str(s.facilities),
            "coverage": float(s.metrics.coverage),
            "gini": float(s.metrics.gini),
            "elderly_coverage": float(s.metrics.elderly_coverage),
            "avg_travel_time": float(s.metrics.avg_travel_time),
        })
    return bounds, envelope


# v5.9-v5: 联合可行性只评价支持的4个政策指标，其他指标标记为不在policy envelope内评价
POLICY_ENVELOPE_METRICS = ("coverage", "gini", "elderly_coverage", "avg_travel_time")


def ensure_aspirational_travel_target(constraints):
    """v5.9-v10: aspirational愿景层只保留一条最严格travel目标，聚合来源审计。

    规范化规则：
    - 无travel：补≤15
    - 只有≤19等宽松目标：删除宽松，写入≤15
    - 已有≤12、≤14等多个严格目标：只保留最严格≤12
    - 同时聚合所有原travel约束的sources、hardened_by_critique和原始目标值
    避免同一指标重复累计违约，保留Agent提案来源审计。
    """
    from trade_off.legacy_four_agent.shared.common.core_types import Constraint
    travel_upper_indices = [
        i for i, c in enumerate(constraints.constraints)
        if metric_name(c.metric) == "avg_travel_time" and c.operator in ("<=", "<")
    ]
    if not travel_upper_indices:
        constraints.constraints.append(Constraint(
            metric="avg_travel_time", operator="<=", value=15.0,
            rationale="15分钟规范政策目标",
            sources=["normative_policy"],
        ))
        return constraints
    # 收集所有原travel约束的审计信息
    travel_upper_values = [float(constraints.constraints[i].value) for i in travel_upper_indices]
    all_sources = sorted({
        s for idx in travel_upper_indices
        for s in (getattr(constraints.constraints[idx], "sources", []) or [])
    })
    any_hardened = any(
        getattr(constraints.constraints[idx], "hardened_by_critique", False)
        for idx in travel_upper_indices
    )
    original_values = [round(v, 4) for v in travel_upper_values]
    # 只保留最严格值（min），与15取min确保不宽于政策标准
    aspirational_value = min(min(travel_upper_values), 15.0)
    # 删除所有原travel约束
    for i in reversed(travel_upper_indices):
        constraints.constraints.pop(i)
    # 写入唯一一条规范约束，携带聚合来源
    constraints.constraints.append(Constraint(
        metric="avg_travel_time", operator="<=", value=aspirational_value,
        rationale=("15分钟规范政策目标" if aspirational_value >= 15.0 - 1e-9
                   else f"Agent愿景目标≤{aspirational_value:.2f}min") +
                  f" [原始目标={original_values}]",
        hardened_by_critique=any_hardened,
        sources=sorted(set(all_sources + ["normative_policy"])),
    ))
    return constraints


def ensure_normative_hard_constraints(constraints):
    """v5.9-v17: 确保effective搜索约束中travel存在15分钟政策愿景目标。

    设计变更：15分钟从硬约束改为政策愿景目标。
    - 保留Agent提出的travel约束（不强制统一为15）
    - 如果Agent没有提出travel约束，添加15分钟愿景目标作为搜索引导
    - 最终硬审计由runner.py负责，检查"比baseline缩短"（adaptive_improvement）
    - 15分钟只作为优化方向引导，不是硬通过标准
    """
    from trade_off.legacy_four_agent.shared.common.core_types import Constraint
    travel_indices = []
    travel_values = []
    for i, c in enumerate(constraints.constraints):
        name = metric_name(c.metric)
        if name == "avg_travel_time" and c.operator in ("<=", "<"):
            travel_indices.append(i)
            travel_values.append(float(c.value))
    if travel_values:
        # v5.9-v17: 保留Agent提出的最严格travel约束，不强制统一为15
        # 取最小值（最严格）作为搜索引导，15分钟作为愿景下限
        effective_value = min(min(travel_values), 15.0)
        # 聚合所有原travel约束的sources和hardened标记（保留审计链）
        _all_sources = sorted({
            s for idx in travel_indices
            for s in (getattr(constraints.constraints[idx], "sources", []) or [])
        })
        _any_hardened = any(
            getattr(constraints.constraints[idx], "hardened_by_critique", False)
            for idx in travel_indices
        )
        _original_values = [round(v, 4) for v in travel_values]
        # 删除所有travel约束
        for i in reversed(travel_indices):
            constraints.constraints.pop(i)
        # 保留一条愿景约束，携带聚合来源和原始目标记录
        constraints.constraints.append(Constraint(
            metric="avg_travel_time", operator="<=", value=effective_value,
            rationale=f"出行时间政策愿景目标(15min) [Agent原始目标={_original_values}，取最严格值作为搜索引导]",
            hardened_by_critique=_any_hardened,
            sources=sorted(set(_all_sources + ["normative_policy_vision"])),
        ))
    else:
        constraints.constraints.append(Constraint(
            metric="avg_travel_time", operator="<=", value=15.0,
            rationale="出行时间政策愿景目标(15min)，非硬约束",
            sources=["normative_policy_vision"],
        ))
    return constraints


def jointly_feasible(envelope, constraints):
    """v5.9-v5: 检查是否存在一个方案同时满足全部约束（联合可行性）。

    仅评价 POLICY_ENVELOPE_METRICS 内的指标；其他指标不参与联合可行性判断
    （在最终报告中标记为 not_evaluated_in_policy_envelope）。
    """
    if not envelope or not constraints.constraints:
        return True
    for row in envelope:
        satisfied = True
        for c in constraints.constraints:
            name = metric_name(c.metric)
            if name not in POLICY_ENVELOPE_METRICS:
                continue
            actual = row.get(name)
            if actual is None:
                continue
            if c.operator in (">=", ">") and actual < c.value:
                satisfied = False
                break
            elif c.operator in ("<=", "<") and actual > c.value:
                satisfied = False
                break
        if satisfied:
            return True
    return False


def project_to_reachable(constraints, reachable_bounds):
    """v5.9-v7: 将Agent目标投影到可达范围，生成effective_feasible_targets。

    下界不超过可达max，上界不低于可达min。
    P0修复：avg_travel_time的15分钟是政策硬约束——
    - 原目标≤15：若archive最短>15，保留15并标记硬约束不可行，不放松
    - 原目标更严（如≤12）：若archive最短>12，投影到min(可达min, 15)
    """
    import copy
    effective = copy.deepcopy(constraints)
    for c in effective.constraints:
        name = metric_name(c.metric)
        if name not in reachable_bounds:
            continue
        r = reachable_bounds[name]
        if name == "avg_travel_time" and c.operator in ("<=", "<"):
            # P0-v8: 15分钟硬约束保护——所有宽于15的目标先收紧到15
            reachable_min = float(r["min"])
            if c.value > 15.0 + 1e-9:
                c.value = 15.0
                c.rationale = (c.rationale or "") + " [收紧至15分钟规范硬上限]"
            # 比15更严格但当前不可达时，可以放松，但不能超过15
            if c.value < reachable_min - 1e-9:
                if reachable_min <= 15.0 + 1e-9:
                    c.value = reachable_min
                    c.rationale = (c.rationale or "") + f" [travel投影到可达{reachable_min:.2f}min]"
                else:
                    # 当前archive不能满足15分钟，保留15并记录不可达
                    c.rationale = (c.rationale or "") + (
                        f" [当前archive最优{reachable_min:.2f}min，仍未达到15min硬约束，保留15]")
            continue
        if c.operator in (">=", ">"):
            # 下界不超过可达max
            if c.value > r["max"]:
                c.value = r["max"]
                c.rationale = (c.rationale or "") + f" [投影到可达上限{r['max']:.3f}]"
        elif c.operator in ("<=", "<"):
            # 上界不低于可达min
            if c.value < r["min"]:
                c.value = r["min"]
                c.rationale = (c.rationale or "") + f" [投影到可达下限{r['min']:.3f}]"
    return effective


def spearman_rank_correlation(rank1_hashes, rank2_hashes):
    """v5.9-v4: 真正的Spearman秩相关系数（对共同元素重新压缩排名）。"""
    common = set(rank1_hashes) & set(rank2_hashes)
    if len(common) < 2:
        return 0.0
    # 对共同元素重新压缩排名（1至n连续秩）
    ordered1 = [h for h in rank1_hashes if h in common]
    ordered2 = [h for h in rank2_hashes if h in common]
    r1 = {h: i + 1 for i, h in enumerate(ordered1)}
    r2 = {h: i + 1 for i, h in enumerate(ordered2)}
    n = len(common)
    d_sq_sum = sum((r1[h] - r2[h]) ** 2 for h in common)
    return round(1 - 6 * d_sq_sum / (n * (n * n - 1)), 4)


def _site_hash_str(facilities):
    """辅助函数：生成站点集合hash字符串。"""
    coords = []
    for s in (facilities or []):
        if isinstance(s, dict):
            lon = float(s.get("lon", s.get("longitude", 0)))
            lat = float(s.get("lat", s.get("latitude", 0)))
        else:
            lon = float(getattr(s, "lon", 0))
            lat = float(getattr(s, "lat", 0))
        coords.append((round(lon, 6), round(lat, 6)))
    return str(sorted(coords))


def normalized_target_penalty(violations, reachable_bounds, weights=None):
    """v5.9-v4: 标准化目标违反程度（相对可达范围的缺口，按协商权重加权）。

    reachable_bounds 使用 compute_reachable_bounds 的 {"min","max"} 字典格式
    （兼容旧的扁平数值格式）。替代 travel_gap*0.1 / gap*3 的人为固定换算：
    每个指标的缺口按其在可达空间中的占比归一化，再按权重加权求和。
    """
    if not violations or not reachable_bounds:
        return 0.0
    if not weights or sum(float(w) for w in weights.values()) <= 0:
        weights = DEFAULT_WEIGHTS
    total = 0.0
    for v in violations:
        metric = v["metric"]
        bound = reachable_bounds.get(metric)
        if isinstance(bound, dict):
            span = float(bound.get("max", 0.0)) - float(bound.get("min", 0.0))
        elif metric == "gini":
            span = 1.0 - (float(bound) if isinstance(bound, (int, float)) else 0.3)
        elif metric == "avg_travel_time":
            span = 15.0 - (float(bound) if isinstance(bound, (int, float)) else 5.0)
        else:
            span = 1.0
        span = max(0.01, span)
        total += float(weights.get(metric, 0.33)) * (v["gap"] / span)
    return total


def relax_to_joint_feasible(envelope, constraints, weights=None, reachable_bounds=None):
    """v5.9-v5: 投影后仍联合不可行时，按权重放宽低优先级软目标。

    以加权违反（可达空间标准化）最小的包络行为锚点，把仍不满足的目标放宽到
    该行的实际值，使锚点方案成为联合可行解。

    重要变更：hardened_by_critique 不再视为绝对不可放松的空间硬约束。
    批评强化的政策目标（coverage/gini/elderly/travel）属于"政策目标"层级，
    为了生成联合可行的 effective_feasible_targets，必要时仍可投影或放松；
    但放松动作会记录在 relaxed_metrics 中，且决策轨迹保留原 aspirational
    目标，便于论文解释"目标未完全达成"。

    返回 (constraints, relaxed_metrics, anchor_hash)。
    """
    if not envelope or jointly_feasible(envelope, constraints):
        return constraints, [], None
    if not weights or sum(float(w) for w in weights.values()) <= 0:
        weights = DEFAULT_WEIGHTS

    def norm_span(metric):
        if reachable_bounds and metric in reachable_bounds:
            b = reachable_bounds[metric]
            if isinstance(b, dict):
                return max(1e-6, float(b.get("max", 1.0)) - float(b.get("min", 0.0)))
            return max(1e-6, 1.0)
        return 1.0

    def row_penalty(row, targets):
        """标准化缺口加权：每个指标的缺口除以可达范围，避免单位混合。"""
        p = 0.0
        for c in targets:
            name = metric_name(c.metric)
            actual = row.get(name)
            if actual is None:
                continue
            gap = c.value - actual if c.operator in (">=", ">") else actual - c.value
            if gap > 1e-9:
                p += float(weights.get(name, 0.33)) * (gap / norm_span(name))
        return p

    # v5.9-v6: 批评硬化目标不再视为绝对硬约束，但15分钟出行标准保留为真正的
    # 政策硬约束（不可放松超过15分钟，只能放松回15分钟）。
    # 排序依据：标准化加权缺口最小者作为锚点（最接近目标的真实方案）。
    anchor = min(envelope, key=lambda row: row_penalty(row, constraints.constraints))
    relaxed = []
    # 按权重升序逐个放松（低优先级先妥协），每放松一个后检查联合可行，一旦可行立即停止
    ordered = sorted(constraints.constraints,
                     key=lambda c: float(weights.get(metric_name(c.metric), 0.33)))
    for c in ordered:
        name = metric_name(c.metric)
        actual = anchor.get(name)
        if actual is None:
            continue
        gap = c.value - actual if c.operator in (">=", ">") else actual - c.value
        if gap > 1e-9:
            # 15分钟硬约束保护：travel上界只能放松回15分钟，不能超过
            # P0修复：上界放松=数值增大，判断用 new_value > c.value（原代码写反）
            if name == "avg_travel_time" and c.operator in ("<=", "<"):
                new_value = min(max(actual, c.value), 15.0)
                if new_value > c.value + 1e-9:
                    c.value = new_value
                    c.rationale = (c.rationale or "") + f" [travel硬约束保护，仅放松回15分钟]"
                    relaxed.append(name)
            else:
                c.value = actual
                c.rationale = (c.rationale or "") + f" [联合可行放宽至{actual:.4f}]"
                relaxed.append(name)
            # 一旦联合可行立即停止
            if jointly_feasible(envelope, constraints):
                break
    return constraints, relaxed, anchor["site_hash"]


def hard_policy_target_audit(envelope, constraints=None, baseline_avg_travel_time=None):
    """v5.9-v17: 审计出行时间改善硬约束是否可满足。

    设计变更：15分钟从硬约束改为政策愿景目标。硬约束改为"必须比baseline缩短"。
    - 若提供baseline：自适应上限 = max(15.0, baseline * 0.95)，检查archive最优是否<=自适应上限
    - 若未提供baseline：回退到15分钟标准（向后兼容）

    返回:
    - hard_policy_target_feasible: 是否存在方案满足出行时间改善硬约束
    - hard_policy_target_violations: 未满足的硬目标详情
    """
    if not envelope:
        return None, [{
            "metric": "avg_travel_time",
            "target": 15.0,
            "reason": "no_feasible_scenario_in_archive",
        }]
    reachable_best = min((row.get("avg_travel_time") for row in envelope
                          if row.get("avg_travel_time") is not None), default=None)
    if reachable_best is None:
        return None, [{
            "metric": "avg_travel_time",
            "target": 15.0,
            "reason": "no_travel_metric_in_archive",
        }]
    # v5.9-v17: 自适应上限——baseline>15时要求缩短5%，baseline<=15时维持15分钟标准
    if baseline_avg_travel_time is not None and baseline_avg_travel_time > 15.0:
        adaptive_limit = max(15.0, float(baseline_avg_travel_time) * 0.95)
        target_desc = f"adaptive_limit={adaptive_limit:.2f}min (baseline={baseline_avg_travel_time:.2f}min)"
    else:
        adaptive_limit = 15.0
        target_desc = "normative_15min"
    feasible = reachable_best <= adaptive_limit + 1e-9
    if feasible:
        return True, []
    return False, [{
        "metric": "avg_travel_time",
        "target": adaptive_limit,
        "target_desc": target_desc,
        "reachable_best": round(reachable_best, 2),
        "baseline_avg_travel_time": baseline_avg_travel_time,
        "normative_15min_vision": 15.0,
    }]


def counterfactual_ranking(archive, constraints_before, constraints_after, reachable_bounds=None):
    """v5.9-v3: 反事实排序审计——在同一archive上用批评前后的约束/权重分别排序。

    返回字典，包含:
    - pre_lead_hash, post_lead_hash
    - lead_changed: Top-1是否改变
    - top10_jaccard: 前10名集合重合率
    - spearman_rank_correlation: 真正的Spearman秩相关系数
    - top1_vs_top2_violation_margin: 违反惩罚差距
    - top1_vs_top2_utility_margin: 效用差距
    - selection_reason: Top-1胜出原因
    """
    if not archive:
        return {}

    def rank_with(constraints):
        def rank_key(sc):
            violations = target_violations(constraints, sc.metrics)
            penalty = normalized_target_penalty(violations, reachable_bounds, constraints.objective_weights) if reachable_bounds else target_penalty(violations)
            # 站点hash作为末位tiebreak，保证排序确定性与_resort_archive一致
            return (bool(violations), penalty,
                    -weighted_utility(sc.metrics, constraints.objective_weights),
                    _site_hash_str(sc.facilities))
        return sorted((s for s in archive if s.metrics), key=rank_key)

    pre_ranked = rank_with(constraints_before)
    post_ranked = rank_with(constraints_after)

    pre_lead = pre_ranked[0] if pre_ranked else None
    post_lead = post_ranked[0] if post_ranked else None
    pre_hash = _site_hash_str(pre_lead.facilities) if pre_lead else None
    post_hash = _site_hash_str(post_lead.facilities) if post_lead else None

    lead_changed = pre_hash != post_hash

    # 前10名Jaccard重合率
    pre_top10 = [_site_hash_str(s.facilities) for s in pre_ranked[:10]]
    post_top10 = [_site_hash_str(s.facilities) for s in post_ranked[:10]]
    pre_set, post_set = set(pre_top10), set(post_top10)
    top10_jaccard = len(pre_set & post_set) / max(1, len(pre_set | post_set))

    # 真正的Spearman秩相关系数
    spearman = spearman_rank_correlation(pre_top10, post_top10)

    # Top1 vs Top2差距（v5.9-v4: 使用与排序一致的normalized_target_penalty）
    violation_margin = 0.0
    utility_margin = 0.0
    selection_reason = "feasible_only"
    if len(post_ranked) >= 2:
        v1 = normalized_target_penalty(target_violations(constraints_after, post_ranked[0].metrics), reachable_bounds, constraints_after.objective_weights) if reachable_bounds else target_penalty(target_violations(constraints_after, post_ranked[0].metrics))
        v2 = normalized_target_penalty(target_violations(constraints_after, post_ranked[1].metrics), reachable_bounds, constraints_after.objective_weights) if reachable_bounds else target_penalty(target_violations(constraints_after, post_ranked[1].metrics))
        violation_margin = round(v2 - v1, 4)
        u1 = weighted_utility(post_ranked[0].metrics, constraints_after.objective_weights)
        u2 = weighted_utility(post_ranked[1].metrics, constraints_after.objective_weights)
        utility_margin = round(u1 - u2, 4)
        v1_viol = bool(target_violations(constraints_after, post_ranked[0].metrics))
        v2_viol = bool(target_violations(constraints_after, post_ranked[1].metrics))
        if not v1_viol and v2_viol:
            selection_reason = "feasible_only"
        elif v1 < v2:
            selection_reason = "lower_normalized_violation"
        elif u1 > u2:
            selection_reason = "higher_weighted_utility"
        else:
            selection_reason = "deterministic_tiebreak"

    return {
        "pre_critique_lead_hash": pre_hash,
        "post_critique_lead_hash": post_hash,
        "lead_changed_by_critique": lead_changed,
        "top10_jaccard": round(top10_jaccard, 4),
        "spearman_rank_correlation": spearman,
        "top1_vs_top2_violation_margin": violation_margin,
        "top1_vs_top2_utility_margin": utility_margin,
        "selection_reason": selection_reason,
    }


def weighted_utility(metrics, weights):
    weights = normalized_weights(weights)
    return (weights["coverage"] * metrics.coverage + weights["elderly_coverage"] * metrics.elderly_coverage
            + weights["gini"] * (1 - metrics.accessibility_gini))


def serialize_constraints(constraints):
    return [asdict(c) for c in constraints.constraints]
