"""Spatial optimization strategies for facility siting."""
import math
import os
import random
from typing import Any, Callable, Dict, List, Optional

from trade_off.legacy_four_agent.shared.common.config import DEFAULT_MODE, NSGA2_MAX_EVALS
from trade_off.legacy_four_agent.shared.common.core_types import Metrics
from trade_off.data.postgis_client import DataValidationError, FacilityData, PopulationData


MetricEvaluator = Callable[[Any, List[FacilityData], List[PopulationData]], Metrics]


def _json_dumps_constraints(constraints: Optional[Dict[str, Any]]) -> str:
    """约束 dict → 稳定字符串键（与 _ensure_spatial_params 的缓存键同口径）。"""
    import json as _json
    return _json.dumps(constraints or {}, sort_keys=True, ensure_ascii=False, default=str)


class SpatialOptimizer:
    """Pluggable spatial optimization algorithms.

    The optimizer does not load data and does not know about PostGIS. It receives
    candidate sites plus a metric evaluator from SpatialEngine, which makes the
    algorithm layer easier to replace or extend.
    """

    def __init__(self, network_engine, metric_evaluator: MetricEvaluator, data_client=None):
        self.network_engine = network_engine
        self.metric_evaluator = metric_evaluator
        self.data_client = data_client  # 可选：复用引擎的数据客户端做参数解析
        self.last_nsga2_evals = 0  # P2-9: 最近一次 NSGA-II 实际评价次数

    @staticmethod
    def _accessibility_gini_limit(constraints: Dict[str, Any]):
        return constraints.get("max_accessibility_gini", constraints.get("max_gini"))

    def _ensure_spatial_params(self, constraints: Dict[str, Any]) -> None:
        """P2c：解析完整 SpatialParams 并按约束键缓存（任务配置 → 规则 → env → 默认）。

        缓存按 json(constraints) 键控——同一优化器实例上不同任务的配置互不污染
        （不再"首次解析永久复用"）；同键重复调用直接命中缓存，不重复连库。
        """
        cache_key = _json_dumps_constraints(constraints)
        cache = getattr(self, "_spatial_params_cache", None)
        if not isinstance(cache, dict):
            cache = {}
            self._spatial_params_cache = cache
        if cache_key in cache:
            return
        from trade_off.legacy_four_agent.shared.common.param_registry import resolve_spatial_params
        client = self.data_client
        owns_client = False
        if client is None:
            try:
                from trade_off.data.postgis_client import PostGISClient
                client = PostGISClient()
                owns_client = True
            except Exception:
                client = None  # 无 DB 时退化为 env/默认（解析层本身可空客户端运行）
        try:
            cache[cache_key] = resolve_spatial_params(
                client, task_config=constraints
            )
        finally:
            if owns_client and client is not None:
                client.close()

    def spatial_params(self, constraints: Optional[Dict[str, Any]] = None):
        """返回与给定约束对应的缓存 SpatialParams（未缓存时解析）。"""
        self._ensure_spatial_params(constraints or {})
        cache_key = _json_dumps_constraints(constraints or {})
        return self._spatial_params_cache[cache_key]

    def resolve_soft_lambda(self, constraints: Dict[str, Any]) -> float:
        """P2c：rule_soft_lambda 经统一参数解析层取值（任务配置 → 规则 → env → 默认）。"""
        self._ensure_spatial_params(constraints)
        cache_key = _json_dumps_constraints(constraints)
        return self._spatial_params_cache[cache_key].rule_soft_lambda

    def optimize(
        self,
        algorithm: str,
        boundary,
        candidates: List[Dict[str, Any]],
        existing_facilities: List[FacilityData],
        population: List[PopulationData],
        n_new: int,
        objective: str,
        constraints: Dict[str, Any],
        facility_type: str,
        fast_evaluator=None,
    ) -> List[FacilityData]:
        # P2c：入口用真实任务配置解析一次 SpatialParams（间距/软罚系数等统一口径）
        self._ensure_spatial_params(constraints)
        if algorithm == "genetic":
            return self._optimize_genetic(
                boundary, candidates, existing_facilities, population, n_new, objective, constraints, facility_type
            )
        if algorithm in ["pareto", "simplified_nsga2"]:
            return self._optimize_pareto_genetic(
                boundary, candidates, existing_facilities, population, n_new, constraints, facility_type
            )
        if algorithm in ["nsga2", "constrained_nsga2", "rules_nsga2"]:
            return self._optimize_standard_nsga2(
                boundary, candidates, existing_facilities, population, n_new, objective, constraints, facility_type,
                fast_evaluator=fast_evaluator,
            )
        if fast_evaluator is not None:
            # 快速路径：候选点网络贡献已预计算，组合评价毫秒级。
            return self._optimize_greedy_local_fast(
                fast_evaluator, n_new, objective, constraints, facility_type
            )
        return self._optimize_greedy_local(
            boundary, candidates, existing_facilities, population, n_new, objective, constraints, facility_type
        )

    def score_metrics(self, metrics: Metrics, objective: str, constraints: Dict[str, Any]) -> float:
        # 主公平目标统一为人口加权机会可达性 Gini。
        pos_coverage = float(metrics.coverage)
        pos_elderly = float(metrics.elderly_coverage)
        pos_gini = 1.0 - float(metrics.accessibility_gini)

        weights = dict({
            "coverage": {"coverage": 1.0, "elderly_coverage": 0.0, "gini": 0.0},
            "equity": {"coverage": 0.0, "elderly_coverage": 0.0, "gini": 1.0},
            # v4.6-fix: elderly objective 加入公平性权重（老年人口更脆弱，更关注资源分配公平）
            # 原 1.0 elderly_coverage 改为 0.7 elderly + 0.3 gini，提高与 Greedy-Coverage 的差异化
            "elderly": {"coverage": 0.0, "elderly_coverage": 0.7, "gini": 0.3},
            "balanced": {"coverage": 0.40, "elderly_coverage": 0.25, "gini": 0.35},
            "constraint": {"coverage": 0.20, "elderly_coverage": 0.40, "gini": 0.40},  # 修复3: 拉大与balanced的差异，偏向公平+老年
        }.get(objective, {"coverage": 0.40, "elderly_coverage": 0.25, "gini": 0.35}))
        override = constraints.get("objective_weights") if isinstance(constraints, dict) else None
        if override:
            weights["coverage"] = float(override.get("coverage", weights["coverage"]))
            weights["elderly_coverage"] = float(override.get("elderly_coverage", weights["elderly_coverage"]))
            weights["gini"] = float(override.get("gini", weights["gini"]))
        weights = {name: max(value, 0.0) for name, value in weights.items()}
        weight_sum = sum(weights.values()) or 1.0
        weights = {name: value / weight_sum for name, value in weights.items()}

        score = (
            weights["coverage"] * pos_coverage
            + weights["elderly_coverage"] * pos_elderly
            + weights["gini"] * pos_gini
        )

        if "min_coverage" in constraints:
            score -= max(0, constraints["min_coverage"] - metrics.coverage) * 3.0
        gini_limit = self._accessibility_gini_limit(constraints)
        if gini_limit is not None:
            score -= max(0, metrics.accessibility_gini - gini_limit) * 3.0
        if "min_elderly_coverage" in constraints:
            score -= max(0, constraints["min_elderly_coverage"] - metrics.elderly_coverage) * 3.0
        # v4.6-fix: elderly objective 对出行时间额外敏感（老年人口步行能力有限）
        if objective == "elderly":
            score -= max(0, float(metrics.avg_travel_time) - 10.0) * 0.05
        if "max_avg_travel_time" in constraints:
            score -= max(0, metrics.avg_travel_time - constraints["max_avg_travel_time"]) * 0.1
        return score

    @staticmethod
    def candidate_suitability_score(sites: List[FacilityData], candidates: List[Dict[str, Any]]) -> float:
        by_coord = {
            (round(item["cell"].lon, 8), round(item["cell"].lat, 8)): float(item.get("suitability", 1.0))
            for item in candidates
        }
        if not sites:
            return 0.0
        return sum(by_coord.get((round(site.lon, 8), round(site.lat, 8)), 1.0) for site in sites) / len(sites)

    def _optimize_greedy_local(
        self,
        boundary,
        candidates: List[Dict[str, Any]],
        existing_facilities: List[FacilityData],
        population: List[PopulationData],
        n_new: int,
        objective: str,
        constraints: Dict[str, Any],
        facility_type: str,
    ) -> List[FacilityData]:
        selected = []
        remaining = candidates[:]
        while len(selected) < n_new:
            best_site = None
            best_candidate = None
            best_score = float("-inf")
            for candidate in remaining:
                site = self._facility_from_candidate(candidate, len(selected), facility_type)
                if not self._is_separated(boundary, site, selected, existing_facilities):
                    continue
                metrics = self.metric_evaluator(boundary, existing_facilities + selected + [site], population)
                # v4.6-fix: 降低 suitability 加成（从0.1降到0.02），突出 objective 维度差异
                score = self.score_metrics(metrics, objective, constraints) + 0.02 * float(candidate.get("suitability", 1.0))
                if score > best_score:
                    best_score = score
                    best_site = site
                    best_candidate = candidate
            if best_site is None:
                # 0-1: 无满足间距的候选点，不回退到违规点，返回空列表标记 infeasible。
                return []
            selected.append(best_site)
            remaining.remove(best_candidate)

        if len(selected) < n_new:
            return []
        if constraints.get("skip_swap", os.environ.get("RUN5_VALIDATION_MODE") == "1"):
            # smoke 模式：跳过交换改进
            return selected
        return self._improve_by_swaps(
            boundary, selected, candidates, existing_facilities, population, objective, constraints, facility_type
        )

    def _optimize_genetic(
        self,
        boundary,
        candidates: List[Dict[str, Any]],
        existing_facilities: List[FacilityData],
        population: List[PopulationData],
        n_new: int,
        objective: str,
        constraints: Dict[str, Any],
        facility_type: str,
    ) -> List[FacilityData]:
        rng = random.Random(int(constraints.get("random_seed", 42)))
        population_size = min(40, max(12, len(candidates) // 2))
        generations = 30

        def make_chromosome():
            return rng.sample(range(len(candidates)), n_new)

        def decode(chromosome):
            sites = [
                self._facility_from_candidate(candidates[idx], i, facility_type)
                for i, idx in enumerate(chromosome)
            ]
            return sites if self._all_separated(boundary, sites, existing_facilities) else []

        def fitness(chromosome):
            sites = decode(chromosome)
            if len(sites) != n_new:
                return float("-inf")
            metrics = self.metric_evaluator(boundary, existing_facilities + sites, population)
            return self.score_metrics(metrics, objective, constraints) + 0.1 * self.candidate_suitability_score(sites, candidates)

        chromosomes = [make_chromosome() for _ in range(population_size)]
        # v4.2.1-fix: 注入贪心可行解，避免候选池空间集中时NSGA-II找不到可行解
        self._inject_greedy_feasible(chromosomes, candidates, existing_facilities, n_new, rng)
        for _ in range(generations):
            ranked = sorted(chromosomes, key=fitness, reverse=True)
            survivors = ranked[: max(4, population_size // 4)]
            next_generation = survivors[:]
            while len(next_generation) < population_size:
                p1, p2 = rng.sample(survivors, 2)
                split = rng.randint(1, n_new - 1) if n_new > 1 else 1
                child = p1[:split] + [idx for idx in p2 if idx not in p1[:split]]
                while len(child) < n_new:
                    idx = rng.randrange(len(candidates))
                    if idx not in child:
                        child.append(idx)
                if rng.random() < 0.25:
                    replace_at = rng.randrange(n_new)
                    idx = rng.randrange(len(candidates))
                    if idx not in child:
                        child[replace_at] = idx
                next_generation.append(child[:n_new])
            chromosomes = next_generation

        best = max(chromosomes, key=fitness)
        sites = decode(best)
        if len(sites) != n_new:
            # 0-1: 遗传算法找不到可行解，不回退，返回空列表标记 infeasible。
            return []
        return sites

    def _optimize_pareto_genetic(
        self,
        boundary,
        candidates: List[Dict[str, Any]],
        existing_facilities: List[FacilityData],
        population: List[PopulationData],
        n_new: int,
        constraints: Dict[str, Any],
        facility_type: str,
    ) -> List[FacilityData]:
        rng = random.Random(int(constraints.get("random_seed", 42)))
        population_size = min(60, max(16, len(candidates) // 2))
        generations = 35

        def make_chromosome():
            return rng.sample(range(len(candidates)), n_new)

        def decode(chromosome):
            sites = [
                self._facility_from_candidate(candidates[idx], i, facility_type)
                for i, idx in enumerate(chromosome)
            ]
            return sites if self._all_separated(boundary, sites, existing_facilities) else []

        def metrics_for(chromosome):
            sites = decode(chromosome)
            if len(sites) != n_new:
                return None
            return self.metric_evaluator(boundary, existing_facilities + sites, population)

        def dominates(left: Metrics, right: Metrics) -> bool:
            left_values = [
                left.coverage, left.elderly_coverage,
                -left.accessibility_gini, -left.avg_travel_time,
            ]
            right_values = [
                right.coverage, right.elderly_coverage,
                -right.accessibility_gini, -right.avg_travel_time,
            ]
            return all(a >= b for a, b in zip(left_values, right_values)) and any(
                a > b for a, b in zip(left_values, right_values)
            )

        def rank_population(chromosomes):
            evaluated = []
            for chromosome in chromosomes:
                metrics = metrics_for(chromosome)
                if metrics is not None:
                    evaluated.append((chromosome, metrics))
            ranks = []
            remaining = evaluated
            rank = 0
            while remaining:
                front = []
                for item, metrics in remaining:
                    if not any(dominates(other_metrics, metrics) for _, other_metrics in remaining):
                        front.append((item, metrics))
                for chromosome, metrics in front:
                    ranks.append((chromosome, metrics, rank))
                remaining = [item for item in remaining if item not in front]
                rank += 1
            return ranks

        chromosomes = [make_chromosome() for _ in range(population_size)]
        # v4.2.1-fix: 注入贪心可行解，避免候选池空间集中时NSGA-II找不到可行解
        self._inject_greedy_feasible(chromosomes, candidates, existing_facilities, n_new, rng)
        for _ in range(generations):
            ranked = rank_population(chromosomes)
            if not ranked:
                break
            ranked.sort(key=lambda item: (item[2], -self.score_metrics(item[1], "balanced", constraints)))
            survivors = [item[0] for item in ranked[: max(4, population_size // 4)]]
            next_generation = survivors[:]
            while len(next_generation) < population_size:
                p1, p2 = rng.sample(survivors, 2)
                split = rng.randint(1, n_new - 1) if n_new > 1 else 1
                child = p1[:split] + [idx for idx in p2 if idx not in p1[:split]]
                while len(child) < n_new:
                    idx = rng.randrange(len(candidates))
                    if idx not in child:
                        child.append(idx)
                if rng.random() < 0.30:
                    replace_at = rng.randrange(n_new)
                    idx = rng.randrange(len(candidates))
                    if idx not in child:
                        child[replace_at] = idx
                next_generation.append(child[:n_new])
            chromosomes = next_generation

        ranked = rank_population(chromosomes)
        if not ranked:
            # 0-1: 无可行解，不回退，返回空列表标记 infeasible。
            return []
        ranked.sort(key=lambda item: (item[2], -self.score_metrics(item[1], "balanced", constraints)))
        best_sites = decode(ranked[0][0])
        if len(best_sites) != n_new:
            # 0-1: 最优解不满足间距，不回退，返回空列表标记 infeasible。
            return []
        return best_sites


    def _inject_greedy_feasible(self, chromosomes, candidates, existing_facilities, n_new, rng):
        """v4.2.1-fix: 注入贪心构造的可行解，避免候选池空间集中时NSGA-II随机搜索找不到可行解。"""
        import math as _m
        _R = 6371.0
        # P2c：间距阈值从统一参数解析层取（已由 optimize 入口用任务配置解析）
        _min_sep_km = self.spatial_params().min_separation_km
        def _hav(_lon1, _lat1, _lon2, _lat2):
            _dlat = _m.radians(_lat2 - _lat1)
            _dlon = _m.radians(_lon2 - _lon1)
            _a = _m.sin(_dlat/2)**2 + _m.cos(_m.radians(_lat1))*_m.cos(_m.radians(_lat2))*_m.sin(_dlon/2)**2
            return _R * 2 * _m.atan2(_m.sqrt(_a), _m.sqrt(1-_a))
        try:
            _sorted_cands = sorted(range(len(candidates)), key=lambda i: candidates[i].get('pre_score', 0), reverse=True)
            _greedy_selected = []
            for _idx in _sorted_cands:
                _cell = candidates[_idx].get('cell')
                if _cell is None:
                    continue
                _lon, _lat = float(_cell.lon), float(_cell.lat)
                _ok = True
                for _sidx in _greedy_selected:
                    _scell = candidates[_sidx]['cell']
                    if _hav(_lon, _lat, float(_scell.lon), float(_scell.lat)) < _min_sep_km - 1e-9:
                        _ok = False
                        break
                if _ok:
                    for _f in existing_facilities:
                        if _hav(_lon, _lat, float(_f.lon), float(_f.lat)) < _min_sep_km - 1e-9:
                            _ok = False
                            break
                if _ok:
                    _greedy_selected.append(_idx)
                    if len(_greedy_selected) >= n_new:
                        break
            if len(_greedy_selected) == n_new:
                _greedy_chromosome = tuple(sorted(_greedy_selected))
                chromosomes[0] = _greedy_chromosome
                for _k in range(1, min(3, len(chromosomes))):
                    _mut = list(_greedy_chromosome)
                    _n_mut = rng.randint(1, min(2, n_new))
                    for _ in range(_n_mut):
                        _pos = rng.randrange(n_new)
                        _new_idx = rng.randrange(len(candidates))
                        if _new_idx not in _mut:
                            _mut[_pos] = _new_idx
                    chromosomes[_k] = tuple(sorted(_mut[:n_new]))
        except Exception:
            pass

    def _optimize_standard_nsga2(
        self,
        boundary,
        candidates: List[Dict[str, Any]],
        existing_facilities: List[FacilityData],
        population: List[PopulationData],
        n_new: int,
        objective: str,
        constraints: Dict[str, Any],
        facility_type: str,
        fast_evaluator=None,
    ) -> List[FacilityData]:
        rng = random.Random(int(constraints.get("random_seed", 42)))
        population_size = min(50, max(24, len(candidates) // 2))  # 风险应对: 下限16->24，提升遗传多样性（内存影响可忽略）
        generations = 40

        # v4.6-fix: 小候选池时改用穷举搜索，避免 NSGA-II 因搜索空间小而提前收敛，
        # 导致规则软约束差异被掩盖（如 uc_T 候选池21点+n_new=1 只评估6次）
        from itertools import combinations
        max_evals = int(constraints.get("nsga2_max_evals", NSGA2_MAX_EVALS))
        try:
            total_combos = __import__("math").comb(len(candidates), n_new)
        except Exception:
            total_combos = float("inf")
        if total_combos <= max_evals and total_combos <= 5000:
            # 穷举所有组合，使用与 NSGA-II 完全一致的 evaluate 函数（含间距检查、规则软约束惩罚）
            # 先定义 evaluate 函数（与下方 NSGA-II 的 evaluate 一致）
            eval_cache_exhaustive = {}
            def evaluate_exhaustive(chromosome):
                chromosome = tuple(sorted(chromosome))
                if chromosome in eval_cache_exhaustive:
                    return eval_cache_exhaustive[chromosome]
                if fast_evaluator is not None:
                    if not fast_evaluator.is_separated(chromosome):
                        value = {"feasible": False, "objectives": (-1e9, -1e9, -1e9, -1e9), "score": -1e9}
                        eval_cache_exhaustive[chromosome] = value
                        return value
                    metrics = fast_evaluator.metrics_for(chromosome)
                    sites = fast_evaluator.sites_for(chromosome, facility_type)
                else:
                    sites = [self._facility_from_candidate(candidates[idx], i, facility_type) for i, idx in enumerate(chromosome)]
                    if not self._all_separated(boundary, sites, existing_facilities):
                        value = {"feasible": False, "objectives": (-1e9, -1e9, -1e9, -1e9), "score": -1e9}
                        eval_cache_exhaustive[chromosome] = value
                        return value
                    metrics = self.metric_evaluator(boundary, existing_facilities + sites, population)
                suitability = self.candidate_suitability_score(sites, candidates)
                soft_penalty = 0.0
                rule_soft = constraints.get("rule_soft_constraints", {})
                if rule_soft:
                    _lambda_soft = self.resolve_soft_lambda(constraints)
                    if "coverage_min" in rule_soft and metrics.coverage < rule_soft["coverage_min"]:
                        soft_penalty += _lambda_soft * (rule_soft["coverage_min"] - metrics.coverage)
                    if "gini_max" in rule_soft and metrics.accessibility_gini > rule_soft["gini_max"]:
                        soft_penalty += _lambda_soft * (metrics.accessibility_gini - rule_soft["gini_max"])
                    if "elderly_min" in rule_soft and metrics.elderly_coverage < rule_soft["elderly_min"]:
                        soft_penalty += _lambda_soft * (rule_soft["elderly_min"] - metrics.elderly_coverage)
                value = {
                    "feasible": True,
                    "objectives": (metrics.coverage - soft_penalty, metrics.elderly_coverage - soft_penalty, -metrics.accessibility_gini - soft_penalty, -metrics.avg_travel_time / 60.0 + 0.02 * suitability),
                    "score": self.score_metrics(metrics, objective, constraints) + 0.02 * suitability - soft_penalty,
                }
                eval_cache_exhaustive[chromosome] = value
                return value
            # 穷举所有组合
            best_chromosome = None
            best_score = float("-inf")
            eval_count = 0
            feasible_count = 0
            for combo in combinations(range(len(candidates)), n_new):
                chromosome = tuple(sorted(combo))
                result = evaluate_exhaustive(chromosome)
                eval_count += 1
                if result["feasible"]:
                    feasible_count += 1
                    if result["score"] > best_score:
                        best_score = result["score"]
                        best_chromosome = chromosome
            if best_chromosome is not None:
                print(f"      [INFO] 穷举搜索: 评估 {eval_count} 组合，可行 {feasible_count} 个（候选池小，避免NSGA-II提前收敛）", flush=True)
                # P1-1: 穷举搜索分支也设置 last_nsga2_evals
                self.last_nsga2_evals = eval_count
                if fast_evaluator is not None:
                    return fast_evaluator.sites_for(best_chromosome, facility_type)
                return [self._facility_from_candidate(candidates[idx], i, facility_type) for i, idx in enumerate(best_chromosome)]
            # 穷举无可行解，回退到 NSGA-II

        def make_chromosome():
            return tuple(sorted(rng.sample(range(len(candidates)), n_new)))

        def repair(chromosome):
            unique = list(dict.fromkeys(chromosome))
            while len(unique) < n_new:
                idx = rng.randrange(len(candidates))
                if idx not in unique:
                    unique.append(idx)
            return tuple(sorted(unique[:n_new]))

        def decode(chromosome):
            sites = [
                self._facility_from_candidate(candidates[idx], i, facility_type)
                for i, idx in enumerate(chromosome)
            ]
            return sites if self._all_separated(boundary, sites, existing_facilities) else []

        eval_cache = {}
        max_evals = int(constraints.get("nsga2_max_evals", NSGA2_MAX_EVALS))
        eval_count = {"n": 0}
        stop_flag = {"stop": False}

        def evaluate(chromosome):
            chromosome = repair(chromosome)
            if chromosome in eval_cache:
                return eval_cache[chromosome]
            if fast_evaluator is not None:
                if not fast_evaluator.is_separated(chromosome):
                    value = {"feasible": False, "objectives": (-1e9, -1e9, -1e9, -1e9), "score": -1e9}
                    eval_cache[chromosome] = value
                    return value
                metrics = fast_evaluator.metrics_for(chromosome)
                sites = fast_evaluator.sites_for(chromosome, facility_type)
            else:
                sites = decode(chromosome)
                if len(sites) != n_new:
                    value = {"feasible": False, "objectives": (-1e9, -1e9, -1e9, -1e9), "score": -1e9}
                    eval_cache[chromosome] = value
                    return value
                metrics = self.metric_evaluator(boundary, existing_facilities + sites, population)
            eval_count["n"] += 1
            if eval_count["n"] % 50 == 0:
                print(
                    f"      [NSGA-II] 已评估 {eval_count['n']} 次（上限 {max_evals}）",
                    flush=True,
                )
            if eval_count["n"] >= max_evals:
                stop_flag["stop"] = True
            suitability = self.candidate_suitability_score(sites, candidates)
            # P0-fix: 分离空间硬约束与规则硬违反。
            # spatial_hard_penalty 影响 feasible（空间上不可行的方案不应被选中）；
            # rule_hard_penalty 只影响 score（政策规则违反不应使方案在空间上不可行）。
            spatial_hard_penalty = 0.0
            rule_hard_penalty = 0.0
            soft_penalty = 0.0
            rule_evaluator = constraints.get("_rule_evaluator")
            if callable(rule_evaluator):
                rule_result = rule_evaluator(
                    boundary, existing_facilities + sites, population, metrics, facility_type
                )
                rule_hard_penalty = float(len(rule_result.hard_violations))
                soft_penalty += float(rule_result.penalty)
                # RDI 埋点：累计搜索过程中规则评估器触发与硬约束违反分布
                stats = constraints.setdefault(
                    "_rule_stats",
                    {
                        "evals": 0,
                        "hard_violations_total": 0,
                        "soft_penalty_total": 0.0,
                        "violation_rules": {},
                    },
                )
                stats["evals"] += 1
                stats["hard_violations_total"] += int(rule_hard_penalty)
                stats["soft_penalty_total"] += float(rule_result.penalty)
                for violation in rule_result.hard_violations:
                    name = getattr(violation, "rule_name", "") or str(violation)[:40]
                    stats["violation_rules"][name] = stats["violation_rules"].get(name, 0) + 1
            if "min_coverage" in constraints and metrics.coverage < constraints["min_coverage"]:
                soft_penalty += constraints["min_coverage"] - metrics.coverage
            gini_limit = self._accessibility_gini_limit(constraints)
            if gini_limit is not None and metrics.accessibility_gini > gini_limit:
                soft_penalty += metrics.accessibility_gini - gini_limit
            # v4.6: 规则软约束惩罚项（coverage/gini/elderly 的规则绑定，不硬过滤）；
            # P2c：系数经统一参数解析层取值
            rule_soft = constraints.get("rule_soft_constraints", {}) or {}
            if rule_soft:
                _lambda_soft = self.resolve_soft_lambda(constraints)
                if "coverage_min" in rule_soft and metrics.coverage < rule_soft["coverage_min"]:
                    soft_penalty += _lambda_soft * (rule_soft["coverage_min"] - metrics.coverage)
                if "gini_max" in rule_soft and metrics.accessibility_gini > rule_soft["gini_max"]:
                    soft_penalty += _lambda_soft * (metrics.accessibility_gini - rule_soft["gini_max"])
                if "elderly_min" in rule_soft and metrics.elderly_coverage < rule_soft["elderly_min"]:
                    soft_penalty += _lambda_soft * (rule_soft["elderly_min"] - metrics.elderly_coverage)
            # Travel is a negotiated policy target, not spatial infeasibility.
            if "min_elderly_coverage" in constraints:
                soft_penalty += max(0., constraints["min_elderly_coverage"] - metrics.elderly_coverage)
            if "max_avg_travel_time" in constraints:
                soft_penalty += max(0., metrics.avg_travel_time - constraints["max_avg_travel_time"]) / 30.
            objectives = (
                metrics.coverage - soft_penalty,
                metrics.elderly_coverage - soft_penalty,
                -metrics.accessibility_gini - soft_penalty,
                -metrics.avg_travel_time / 60.0 + 0.02 * suitability - rule_hard_penalty,
            )
            value = {
                "feasible": spatial_hard_penalty == 0.0,
                "objectives": objectives,
                "score": self.score_metrics(metrics, objective, constraints) + 0.02 * suitability - soft_penalty - rule_hard_penalty,
            }
            eval_cache[chromosome] = value
            return value

        def dominates(left, right):
            left_eval = evaluate(left)
            right_eval = evaluate(right)
            if left_eval["feasible"] != right_eval["feasible"]:
                return left_eval["feasible"]
            left_obj = left_eval["objectives"]
            right_obj = right_eval["objectives"]
            return all(a >= b for a, b in zip(left_obj, right_obj)) and any(a > b for a, b in zip(left_obj, right_obj))

        def fronts(chromosomes):
            remaining = list(dict.fromkeys(chromosomes))
            ranked_fronts = []
            while remaining:
                front = [item for item in remaining if not any(dominates(other, item) for other in remaining if other != item)]
                ranked_fronts.append(front)
                remaining = [item for item in remaining if item not in front]
            return ranked_fronts

        def crowding(front):
            distances = {item: 0.0 for item in front}
            if len(front) <= 2:
                return {item: float("inf") for item in front}
            objective_count = len(evaluate(front[0])["objectives"])
            for obj_idx in range(objective_count):
                ordered = sorted(front, key=lambda item: evaluate(item)["objectives"][obj_idx])
                distances[ordered[0]] = distances[ordered[-1]] = float("inf")
                lo = evaluate(ordered[0])["objectives"][obj_idx]
                hi = evaluate(ordered[-1])["objectives"][obj_idx]
                span = hi - lo or 1.0
                for i in range(1, len(ordered) - 1):
                    prev_v = evaluate(ordered[i - 1])["objectives"][obj_idx]
                    next_v = evaluate(ordered[i + 1])["objectives"][obj_idx]
                    distances[ordered[i]] += (next_v - prev_v) / span
            return distances

        def rank_info(chromosomes):
            info = {}
            for rank, front in enumerate(fronts(chromosomes)):
                distances = crowding(front)
                for item in front:
                    info[item] = (rank, distances[item])
            return info

        def tournament(chromosomes, info):
            left, right = rng.sample(chromosomes, 2)
            l_rank, l_dist = info[left]
            r_rank, r_dist = info[right]
            if l_rank != r_rank:
                return left if l_rank < r_rank else right
            return left if l_dist >= r_dist else right

        def crossover(left, right):
            child = list(left[: max(1, n_new // 2)])
            child.extend(idx for idx in right if idx not in child)
            return repair(child)

        def mutate(chromosome):
            if rng.random() >= 0.25:
                return chromosome
            mutated = list(chromosome)
            mutated[rng.randrange(n_new)] = rng.randrange(len(candidates))
            return repair(mutated)

        chromosomes = [make_chromosome() for _ in range(population_size)]
        # v4.2.1-fix: 注入贪心可行解，避免候选池空间集中时NSGA-II找不到可行解
        self._inject_greedy_feasible(chromosomes, candidates, existing_facilities, n_new, rng)
        for _ in range(generations):
            if stop_flag["stop"]:
                break
            # v4.7-fix: 每代只计算一次 rank_info，避免 tournament 内部 O(N^3) 重算 fronts
            info = rank_info(chromosomes)
            offspring = []
            while len(offspring) < population_size:
                p1 = tournament(chromosomes, info)
                p2 = tournament(chromosomes, info)
                offspring.append(mutate(crossover(p1, p2)))
            combined = list(dict.fromkeys(chromosomes + offspring))
            next_generation = []
            for front in fronts(combined):
                if len(next_generation) + len(front) <= population_size:
                    next_generation.extend(front)
                else:
                    distances = crowding(front)
                    next_generation.extend(sorted(front, key=lambda item: distances[item], reverse=True)[: population_size - len(next_generation)])
                    break
            chromosomes = next_generation

        feasible_chromosomes = [
            item for item in chromosomes if evaluate(item)["feasible"]
        ]
        # 只要末代中存在满足硬约束的方案，最终权重排序就不得重新选回不可行解。
        # 全部不可行时保留最高分方案，交由统一审计器显式记录不可行性。
        final_pool = feasible_chromosomes or chromosomes
        best = max(final_pool, key=lambda item: evaluate(item)["score"])
        sites = decode(best)
        self.last_nsga2_evals = eval_count["n"]  # P2-9: 记录实际评价次数
        # v4.5: 低 eval 数警告（候选池充足但搜索空间几乎耗尽）
        if eval_count["n"] < 10 and len(candidates) > 15:
            print(
                f"      [WARN] NSGA-II 仅评估 {eval_count['n']} 次（候选池 {len(candidates)} 点），"
                f"可行搜索空间近乎耗尽，规则差异可能被掩盖",
                flush=True,
            )
        if len(sites) != n_new:
            # 0-1: NSGA-II 找不到满足硬约束的可行解，不回退到 greedy，返回空列表标记 infeasible。
            return []
        return sites

    def _optimize_greedy_local_fast(
        self,
        fast_evaluator,
        n_new: int,
        objective: str,
        constraints: Dict[str, Any],
        facility_type: str,
    ) -> List[FacilityData]:
        """快速贪心：候选点网络贡献预计算，逐点组合毫秒级评价。"""
        selected_ids: List[int] = []
        remaining_ids = list(range(len(fast_evaluator.candidates)))
        while len(selected_ids) < n_new:
            best_id = None
            best_score = float("-inf")
            for cid in remaining_ids:
                trial = selected_ids + [cid]
                if not fast_evaluator.is_separated(trial):
                    continue
                metrics = fast_evaluator.metrics_for(trial)
                candidate = fast_evaluator.candidates[cid]
                # v4.6-fix: 降低 suitability 加成（从0.1降到0.02），突出 objective 维度差异
                score = self.score_metrics(metrics, objective, constraints) + 0.02 * float(
                    candidate.get("suitability", 1.0)
                )
                if score > best_score:
                    best_score = score
                    best_id = cid
            if best_id is None:
                # 0-1: 无满足间距的候选点，不回退，break 后返回空列表标记 infeasible。
                break
            selected_ids.append(best_id)
            remaining_ids.remove(best_id)

        if len(selected_ids) < n_new:
            return []
        if constraints.get("skip_swap", os.environ.get("RUN5_VALIDATION_MODE") == "1"):
            # smoke 模式：跳过交换改进，仅验证链路可用
            return fast_evaluator.sites_for(selected_ids, facility_type)
        return self._improve_by_swaps_fast(
            fast_evaluator, selected_ids, objective, constraints, facility_type
        )

    def _improve_by_swaps_fast(
        self,
        fast_evaluator,
        selected_ids: List[int],
        objective: str,
        constraints: Dict[str, Any],
        facility_type: str,
    ) -> List[FacilityData]:
        """快速交换改进：组合评价毫秒级，完整遍历候选替换。"""
        current = selected_ids[:]
        current_metrics = fast_evaluator.metrics_for(current)
        current_score = self.score_metrics(current_metrics, objective, constraints)

        for pos in range(len(current)):
            for cid in range(len(fast_evaluator.candidates)):
                if cid in current:
                    continue
                trial = current[:pos] + [cid] + current[pos + 1:]
                if not fast_evaluator.is_separated(trial):
                    continue
                metrics = fast_evaluator.metrics_for(trial)
                score = self.score_metrics(metrics, objective, constraints)
                if score > current_score + 1e-9:
                    current = trial
                    current_score = score
        return fast_evaluator.sites_for(current, facility_type)

    def _improve_by_swaps(
        self,
        boundary,
        selected: List[FacilityData],
        candidates: List[Dict[str, Any]],
        existing_facilities: List[FacilityData],
        population: List[PopulationData],
        objective: str,
        constraints: Dict[str, Any],
        facility_type: str,
    ) -> List[FacilityData]:
        current = selected[:]
        current_metrics = self.metric_evaluator(boundary, existing_facilities + current, population)
        current_score = self.score_metrics(current_metrics, objective, constraints)

        for pos in range(len(current)):
            for candidate in candidates:
                site = self._facility_from_candidate(candidate, pos, facility_type)
                trial = current[:pos] + [site] + current[pos + 1:]
                if not self._all_separated(boundary, trial, existing_facilities):
                    continue
                metrics = self.metric_evaluator(boundary, existing_facilities + trial, population)
                score = self.score_metrics(metrics, objective, constraints)
                if score > current_score + 1e-9:
                    current = trial
                    current_score = score
        return current

    def _facility_from_candidate(self, candidate: Dict[str, Any], position: int, facility_type: str) -> FacilityData:
        """按设施类型设置床位/人员（政策对齐：基层/诊所不设床位）。"""
        cell = candidate["cell"]
        ft = facility_type or ""
        if any(k in ft for k in ("社区", "基层", "诊所")):
            beds, staff_count = 0, 5
        else:
            beds, staff_count = 30, 25
        return FacilityData(
            facility_id=f"new_{candidate['idx']}",
            name=f"proposed_facility_{position + 1}",
            lon=cell.lon,
            lat=cell.lat,
            facility_type=facility_type,
            capacity=1.0,  # 机会等值：与诊断口径一致，新增设施不引入床位容量
            beds=beds,
            staff_count=staff_count,
            established_year=2024,
        )

    def _is_separated(self, boundary, site: FacilityData, selected: List[FacilityData], existing: List[FacilityData] = None) -> bool:
        # v4.2-fix: 硬约束统一使用物理 haversine 距离（与 spacing_audit 保持一致）。
        # 网络距离可能因道路绕行而大于直线距离，若仅以网络距离判定，
        # 会出现“网络距离≥threshold 但直线距离<threshold”的漏判。
        # 因此改为：先以 haversine 做硬性筛查，全部通过后再可选地检查网络距离（诊断用途）。
        all_others = selected + (existing or [])
        R = 6371.0
        lat1, lon1 = math.radians(site.lat), math.radians(site.lon)
        for other in all_others:
            lat2, lon2 = math.radians(other.lat), math.radians(other.lon)
            dlat = lat2 - lat1
            dlon = lon2 - lon1
            a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
            phys_km = R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
            if phys_km + 1e-9 < self.spatial_params().min_separation_km:
                return False
        return True

    def _all_separated(self, boundary, sites: List[FacilityData], existing: List[FacilityData] = None) -> bool:
        for i, site in enumerate(sites):
            if not self._is_separated(boundary, site, sites[:i] + sites[i + 1:], existing):
                return False
        return True
