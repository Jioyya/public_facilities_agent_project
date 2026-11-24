"""NSGA-II（四目标：max coverage / min gini / max vulnerable / min travel）。

- 约束处理：Deb 约束占优（可行解支配不可行解；双方不可行比违反量）
- Rules+NSGA-II：constraints.has_rules 时启用约束占优 + 规则加权分选核；
  无规则（基线 NSGA-II）仅按目标占优
- 修复算子：超出 n_cap 时按权重随机删除
"""
from __future__ import annotations

import numpy as np

from .. import config
from .evaluator import EvalContext, EvalResult
from .rule_constraints import RuleConstraints, rule_weighted_score


def _objectives(res: EvalResult) -> tuple[float, ...]:
    return (res.coverage, -res.accessibility_gini, res.vulnerable_coverage,
            -res.avg_travel_time_min)


def _dominates(objs_a, viol_a: float, objs_b, viol_b: float) -> bool:
    """Deb 约束占优 +帕累托占优。"""
    if viol_a > 1e-9 or viol_b > 1e-9:
        if viol_a < viol_b - 1e-12:
            return True
        if viol_b < viol_a - 1e-12:
            return False
    better_eq = all(a >= b - 1e-12 for a, b in zip(objs_a, objs_b))
    strictly = any(a > b + 1e-12 for a, b in zip(objs_a, objs_b))
    return better_eq and strictly


def _nondominated_sort(pop_objs, pop_viol) -> list[list[int]]:
    n = len(pop_objs)
    fronts: list[list[int]] = [[]]
    dom_count = [0] * n
    dom_set: list[list[int]] = [[] for _ in range(n)]
    for p in range(n):
        for q in range(p + 1, n):
            if _dominates(pop_objs[p], pop_viol[p], pop_objs[q], pop_viol[q]):
                dom_set[p].append(q)
                dom_count[q] += 1
            elif _dominates(pop_objs[q], pop_viol[q], pop_objs[p], pop_viol[p]):
                dom_set[q].append(p)
                dom_count[p] += 1
    for i in range(n):
        if dom_count[i] == 0:
            fronts[0].append(i)
    f = 0
    while fronts[f]:
        nxt: list[int] = []
        for p in fronts[f]:
            for q in dom_set[p]:
                dom_count[q] -= 1
                if dom_count[q] == 0:
                    nxt.append(q)
        f += 1
        fronts.append(nxt)
    fronts.pop()
    return fronts


def _crowding_distance(front: list[int], pop_objs) -> dict[int, float]:
    m = len(front)
    dist = {i: 0.0 for i in front}
    if m == 0:
        return dist
    n_obj = len(pop_objs[front[0]])
    for k in range(n_obj):
        order = sorted(front, key=lambda i: pop_objs[i][k])
        span = pop_objs[order[-1]][k] - pop_objs[order[0]][k]
        dist[order[0]] = dist[order[-1]] = float("inf")
        if span <= 1e-12:
            continue
        for j in range(1, m - 1):
            dist[order[j]] += (pop_objs[order[j + 1]][k] - pop_objs[order[j - 1]][k]) / span
    return dist


def _repair(genome: np.ndarray, n_cap: int, rng) -> np.ndarray:
    idx = np.where(genome)[0]
    if idx.size > n_cap:
        drop = rng.choice(idx, size=idx.size - n_cap, replace=False)
        genome = genome.copy()
        genome[drop] = False
    return genome


def nsga2_select(
    ctx: EvalContext,
    n_cap: int,
    constraints: RuleConstraints | None = None,
    pop_size: int = config.NSGA2_POP_SIZE,
    generations: int = config.NSGA2_GENERATIONS,
) -> tuple[list[int], EvalResult, list[EvalResult]]:
    """运行 NSGA-II，返回 (选中候选索引, 核解, Pareto 前沿解列表)。

    核解：有规则约束时取规则加权分最高的可行解；无约束取第一前沿拥挤距离加权核。
    """
    pool = ctx.n_candidates
    rng = np.random.default_rng(config.RANDOM_SEED)

    def decode(genome: np.ndarray) -> list[int]:
        return [int(i) for i in np.where(genome)[0]]

    def evaluate_pop(pop: list[np.ndarray]) -> tuple[list, list[float], list[EvalResult]]:
        objs, viols, ress = [], [], []
        for g in pop:
            res = ctx.evaluate(decode(g))
            viol = constraints.violation(res.coverage, res.accessibility_gini,
                                         res.vulnerable_coverage, res.unmet_radius,
                                         res.avg_travel_time_min) \
                if (constraints is not None and constraints.has_rules) else 0.0
            objs.append(_objectives(res))
            viols.append(viol)
            ress.append(res)
        return objs, viols, ress

    # 初始化：随机个体（密度 1~3）+ 1 个贪心种子（可行域热启动）
    pop: list[np.ndarray] = []
    for _ in range(pop_size - 1):
        g = np.zeros(pool, dtype=bool)
        k = int(rng.integers(1, min(n_cap, pool) + 1))
        g[rng.choice(pool, size=k, replace=False)] = True
        pop.append(g)
    seed = np.zeros(pool, dtype=bool)
    seed_idxs, _trace, _stop = _greedy_seed(ctx, n_cap, constraints)
    seed[seed_idxs] = True
    pop.append(seed)

    objs, viols, ress = evaluate_pop(pop)
    for _gen in range(generations):
        fronts = _nondominated_sort(objs, viols)
        # 环境选择：按前沿+拥挤距离截断
        chosen: list[int] = []
        for front in fronts:
            cd = _crowding_distance(front, objs)
            if len(chosen) + len(front) <= pop_size:
                chosen.extend(front)
            else:
                rest = sorted(front, key=lambda i: -cd[i])[: pop_size - len(chosen)]
                chosen.extend(rest)
                break
        parents = _tournament(objs, viols, fronts, pop_size, rng)
        offspring = []
        while len(offspring) < pop_size - pop_size // 2:
            p1, p2 = parents[int(rng.integers(0, len(parents)))], parents[int(rng.integers(0, len(parents)))]
            mask = rng.random(pool) < 0.5
            child = np.where(mask, pop[p1], pop[p2])
            mut = rng.random(pool) < (1.0 / max(pool, 1))
            child = child ^ mut
            if not child.any():
                child[int(rng.integers(0, pool))] = True
            offspring.append(_repair(child, n_cap, rng))
        child_objs, child_viol, child_res = evaluate_pop(offspring)
        # 合并父+子，环境选择
        all_pop = [pop[i] for i in chosen] + offspring
        all_objs = [objs[i] for i in chosen] + child_objs
        all_viol = [viols[i] for i in chosen] + child_viol
        all_res = [ress[i] for i in chosen] + child_res
        fronts2 = _nondominated_sort(all_objs, all_viol)
        new_idx: list[int] = []
        for front in fronts2:
            cd = _crowding_distance(front, all_objs)
            if len(new_idx) + len(front) <= pop_size:
                new_idx.extend(front)
            else:
                new_idx.extend(sorted(front, key=lambda i: -cd[i])[: pop_size - len(new_idx)])
                break
        pop = [all_pop[i] for i in new_idx]
        objs = [all_objs[i] for i in new_idx]
        viols = [all_viol[i] for i in new_idx]
        ress = [all_res[i] for i in new_idx]

    fronts = _nondominated_sort(objs, viols)
    front0 = fronts[0] if fronts else []
    pareto = [ress[i] for i in front0]
    if constraints is not None and constraints.has_rules:
        feasible = [i for i in front0 if viols[i] <= 1e-9]
        pool_cand = feasible if feasible else front0
        best = max(pool_cand, key=lambda i: rule_weighted_score(ress[i], constraints)) \
            if pool_cand else None
    else:
        best = None
        if front0:
            # 核解：归一化目标距理想点最近
            f0_objs = np.array([objs[i] for i in front0])
            lo, hi = f0_objs.min(axis=0), f0_objs.max(axis=0)
            span = np.where(hi - lo < 1e-12, 1.0, hi - lo)
            ideal = np.array([1.0, 0.0, 1.0, 0.0])
            norm = (f0_objs - ideal) / span
            best = front0[int(np.argmin(np.linalg.norm(norm, axis=1)))]
    if best is None:
        best = 0
    return decode(pop[best]), ress[best], pareto


def _greedy_seed(ctx: EvalContext, n_cap: int, constraints):
    from .greedy import greedy_select

    return greedy_select(ctx, n_cap, constraints)


def _tournament(objs, viols, fronts, n_parents: int, rng) -> list[int]:
    """按前沿等级+拥挤距离的锦标赛选择，返回父代索引池。"""
    rank = {}
    for fi, front in enumerate(fronts):
        cd = _crowding_distance(front, objs)
        for i in front:
            rank[i] = (fi, cd.get(i, 0.0))
    parents = []
    n = len(objs)
    for _ in range(n_parents):
        a, b = int(rng.integers(0, n)), int(rng.integers(0, n))
        ra, rb = rank[a], rank[b]
        if (ra[0] < rb[0]) or (ra[0] == rb[0] and ra[1] >= rb[1]):
            parents.append(a)
        else:
            parents.append(b)
    return parents
