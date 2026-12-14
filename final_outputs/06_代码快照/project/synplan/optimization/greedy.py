"""Greedy-Coverage 基线：逐点选择边际覆盖增益最大者（可选规则约束停止条件）。"""
from __future__ import annotations

from .. import config
from .evaluator import EvalContext, EvalResult
from .rule_constraints import RuleConstraints, rule_weighted_score


def greedy_select(
    ctx: EvalContext,
    n_cap: int,
    constraints: RuleConstraints | None = None,
) -> tuple[list[int], list[EvalResult], str]:
    """贪心选择候选索引。返回 (选中索引, 每步评估轨迹, 停止原因)。

    无约束：边际 coverage 增益最大，增益 < GREEDY_TARGET_GAIN 即停；
    有规则约束（Rules+Greedy 变体）：目标改为规则加权分最大，且可行（violation=0）
    后继续到 n_cap 或加权分不再提升为止 —— 保证与 Rules+NSGA-II 同一目标语义。
    """
    pool = ctx.n_candidates
    selected: list[int] = []
    trace: list[EvalResult] = []
    stop = "n_cap"
    best_score = -float("inf")

    for _ in range(n_cap):
        remaining = [c for c in range(pool) if c not in selected]
        if not remaining:
            stop = "pool_exhausted"
            break
        best_idx, best_key, best_res = None, -float("inf"), None
        for c in remaining:
            res = ctx.evaluate(selected + [c])
            if constraints is not None and constraints.has_rules:
                key = rule_weighted_score(res, constraints)
            else:
                key = res.coverage
            if key > best_key:
                best_idx, best_key, best_res = c, key, res
        if best_idx is None or best_res is None:
            stop = "no_improvement"
            break
        selected.append(best_idx)
        trace.append(best_res)
        score = rule_weighted_score(best_res, constraints) if constraints else best_res.coverage
        if constraints is None:
            gain = best_res.coverage - (trace[-2].coverage if len(trace) > 1 else 0.0)
            if gain < config.GREEDY_TARGET_GAIN:
                stop = "marginal_gain"
                break
        else:
            if score <= best_score + 1e-6:
                selected.pop()
                trace.pop()
                stop = "no_score_gain"
                break
            best_score = score
    return selected, trace, stop
