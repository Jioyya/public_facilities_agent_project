"""
CaseEvaluationContext —— 候选点网络贡献预计算 + 毫秒级组合评价器。

动机（性能瓶颈修复）
--------------------
run_5 方法链路验证暴露的结构性问题：同一个案例、同一批候选方案被多层
重复做真实路网评价（一次 search_pareto ≈ 5 个 greedy × 450 次 + NSGA-II 300
次 ≈ 2550 次 Dijkstra；MultiAgent 3 迭代 × 3 变体 × 独立 engine 全冷启动）。

数学前提（E2SFCA 线性可加）
--------------------------
在机会等权（capacity=1.0）口径下，E2SFCA 的每个设施供给比只依赖其自身
catchment 内人口：
    supply_ratio_j = capacity_j / Σ_k pop_k·decay(d_kj)
    accessibility_k = Σ_j supply_ratio_j·decay(d_kj)
新增设施不改变已有设施的 reach/demand，因此
    accessibility' = accessibility_baseline + Σ_新设施 贡献（线性可加）
    nearest_time'  = min(nearest_baseline, 各新设施时间)（逐点 min）
任意候选组合的指标可由预计算数组快速合成，无需重复 Dijkstra。

口径保证
--------
- 网络距离、decay、出行时间公式与 NetworkAccessibilityEngine.calculate_metrics
  逐位一致（复刻 _distance_decay / _travel_minutes / _max_distance_m）；
- 最终入选方案仍由统一精确评价器（evaluate_config_full）重算审计，形成闭环；
- 人口加权 Gini 使用 O(n log n) 排序公式，与 O(n²) 协方差公式数值一致
  （见 _weighted_gini_sorted 注释与对账验证）。

使用方式
--------
    ctx = CaseEvaluationContext(engine, boundary, population, existing,
                                candidates, facility_type, max_time=15)
    metrics = ctx.metrics_for([0, 3, 7])     # 毫秒级
    ok      = ctx.is_separated([0, 3, 7])    # 候选点间距约束
    sites   = ctx.sites_for([0, 3, 7], facility_type)  # 供规则评估器使用
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np

from trade_off.legacy_four_agent.shared.common.config import (
    DECAY_FUNCTION,
    DEFAULT_MAX_TIME,
    DEFAULT_MODE,
    MIN_FACILITY_SEPARATION_KM,
)
from trade_off.legacy_four_agent.shared.common.core_types import Metrics
from trade_off.legacy_four_agent.backend.spatial_metrics import GiniCalculator
from trade_off.data.postgis_client import FacilityData, PopulationData


def _decay(dist_m: np.ndarray, max_dist_m: float) -> np.ndarray:
    """与 NetworkAccessibilityEngine._distance_decay 逐位一致的向量化版本。"""
    if max_dist_m <= 0:
        return np.zeros_like(dist_m, dtype=float)
    ratio = np.clip(dist_m / max_dist_m, 0.0, 1.0)
    if DECAY_FUNCTION == "linear":
        return np.maximum(0.0, 1.0 - ratio)
    if DECAY_FUNCTION == "step":
        out = np.full_like(ratio, 0.22)
        out[ratio <= 1 / 3] = 1.0
        out[(ratio > 1 / 3) & (ratio <= 2 / 3)] = 0.68
        return out
    return np.exp(-2.0 * ratio * ratio)


def _weighted_gini_sorted(values: List[float], weights: List[float]) -> float:
    """人口加权 Gini，O(n log n) 排序公式。

    与 GiniCalculator._weighted_gini 的 O(n²) 协方差公式数值一致：
        按 y 升序，W_i = Σ_{j≤i} w_j（累积人口，含自身）
        S_pair = Σ_i w_i·y_i·(2·W_i - w_i - W)
        G = S_pair / (W²·μ)
    推导：Σ_{i<j} w_i·w_j·(y_j - y_i) = Σ_i w_i·y_i·(2·W_i - w_i - W) = S_pair，
    而 G = Σ_iΣ_j w_i·w_j·|y_i-y_j| / (2·W²·μ) = S_pair / (W²·μ)。
    """
    n = len(values)
    if n < 2:
        return 0.0
    arr = np.asarray(values, dtype=float)
    wt = np.asarray(weights, dtype=float)
    if len(wt) != n:
        raise ValueError("values 与 population_weights 长度必须一致")
    if wt.sum() <= 0:
        return 0.0
    order = np.argsort(arr, kind="mergesort")
    y = arr[order]
    w = wt[order]
    W = float(w.sum())
    mu = float(np.dot(y, w)) / W
    if mu == 0:
        return 0.0
    cum_w = np.cumsum(w)
    s_pair = float(np.dot(y * w, 2.0 * cum_w - w - W))
    return s_pair / (W * W * mu)


class CaseEvaluationContext:
    """单个案例的网络贡献预计算上下文。"""

    def __init__(
        self,
        engine: Any,
        boundary: Any,
        population: List[PopulationData],
        existing_facilities: List[FacilityData],
        candidates: List[Dict[str, Any]],
        facility_type: str,
        max_time: int = DEFAULT_MAX_TIME,
        mode: str = DEFAULT_MODE,
        min_separation_km: Optional[float] = None,
    ):
        self.engine = engine
        self.ne = engine.network_engine
        self.boundary = boundary
        self.population = population
        self.candidates = candidates
        self.facility_type = facility_type
        self.max_time = max_time
        self.mode = mode
        self.min_separation_km = (float(min_separation_km) if min_separation_km is not None
                                  else float(MIN_FACILITY_SEPARATION_KM))
        self.n_pop = len(population)
        self.max_dist_m = float(self.ne._max_distance_m(max_time, mode))
        self.graph = self.ne._load_graph(boundary, mode)

        # 人口 / 老年人口向量（一次构建，后续复用）
        self._pop = np.array([float(c.population) for c in population], dtype=np.float32)
        self._elderly = np.array([float(c.elderly_pop) for c in population], dtype=np.float32)

        # baseline：现有设施
        self.existing_facilities = existing_facilities or []
        self.base_access = np.zeros(self.n_pop, dtype=np.float32)
        self.base_nearest = np.full(self.n_pop, float(max_time), dtype=np.float32)
        if existing_facilities:
            self._accumulate(existing_facilities, self.base_access, self.base_nearest)

        # 每个候选点的贡献向量
        self.cand_access: List[np.ndarray] = []
        self.cand_nearest: List[np.ndarray] = []
        for cand in candidates:
            fac = self._make_facility(cand)
            acc = np.zeros(self.n_pop, dtype=np.float32)
            nrst = np.full(self.n_pop, float("inf"), dtype=np.float32)
            self._accumulate([fac], acc, nrst)
            self.cand_access.append(acc)
            self.cand_nearest.append(nrst)

        # 候选点间网络距离分离矩阵（True=满足最小间距）
        self.sep_matrix = self._build_separation_matrix()

    # ------------------------------------------------------------------
    # 内部构造
    # ------------------------------------------------------------------
    def _make_facility(self, candidate: Dict[str, Any]) -> FacilityData:
        """与 SpatialOptimizer._facility_from_candidate 等价（机会等权 capacity=1）。"""
        cell = candidate["cell"]
        ft = self.facility_type or ""
        if any(k in ft for k in ("社区", "基层", "诊所")):
            beds, staff_count = 0, 5
        else:
            beds, staff_count = 30, 25
        return FacilityData(
            facility_id=f"new_{candidate['idx']}",
            name="proposed_facility",
            lon=float(cell.lon),
            lat=float(cell.lat),
            facility_type=self.facility_type,
            capacity=1.0,
            beds=beds,
            staff_count=staff_count,
            established_year=2024,
        )

    def _accumulate(
        self,
        facilities: List[FacilityData],
        access_arr: np.ndarray,
        nearest_arr: np.ndarray,
    ) -> None:
        """把一组设施的 E2SFCA 贡献累加到 access_arr / nearest_arr（向量化）。"""
        reaches = self.ne._facility_reaches(self.graph, facilities, self.population, self.max_dist_m)
        for reach in reaches:
            pop_indices = list(reach.pop_distances_m.keys())
            if not pop_indices:
                continue
            dists = np.array([reach.pop_distances_m[i] for i in pop_indices], dtype=float)
            decay = _decay(dists, self.max_dist_m)
            demand = float(np.dot(self._pop[pop_indices], decay))
            ratio = reach.facility.capacity / max(demand, 1.0)
            access_arr[pop_indices] += ratio * decay
            travel = self._travel_minutes(dists)
            nearest_arr[pop_indices] = np.minimum(nearest_arr[pop_indices], travel)

    def _travel_minutes(self, dist_m: np.ndarray) -> np.ndarray:
        """与 NetworkAccessibilityEngine._travel_minutes 逐位一致（walk 5km/h）。"""
        from trade_off.legacy_four_agent.backend.network_accessibility import SPEED_KMH
        speed = SPEED_KMH.get(self.mode, SPEED_KMH.get(DEFAULT_MODE, 5.0))
        return dist_m / (speed * 1000.0 / 60.0)

    def _build_separation_matrix(self) -> np.ndarray:
        """候选点两两间距矩阵。v4.2-fix: 硬约束统一使用物理 haversine 距离，
        与 spacing_audit 保持一致，避免“网络距离≥threshold 但直线距离<threshold”的漏判。
        """
        n = len(self.candidates)
        mat = np.ones((n, n), dtype=bool)
        if n < 2:
            return mat
        points = [(c["cell"].lon, c["cell"].lat) for c in self.candidates]
        R = 6371.0
        for i in range(n):
            lon1, lat1 = points[i]
            rad_lat1 = math.radians(lat1)
            for j in range(i + 1, n):
                lon2, lat2 = points[j]
                dlat = math.radians(lat2 - lat1)
                dlon = math.radians(lon2 - lon1)
                a = math.sin(dlat / 2) ** 2 + math.cos(rad_lat1) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
                phys_km = R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
                ok = phys_km + 1e-9 >= self.min_separation_km
                mat[i, j] = ok
                mat[j, i] = ok
        return mat

    # ------------------------------------------------------------------
    # 对外接口
    # ------------------------------------------------------------------
    def is_separated(self, candidate_ids: List[int]) -> bool:
        ids = list(candidate_ids)
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                if not bool(self.sep_matrix[ids[i], ids[j]]):
                    return False
        # v4.2-fix: 同时检查候选点与已有设施的间距（new-to-existing）
        if self.existing_facilities:
            R = 6371.0
            for cid in ids:
                cand = self.candidates[cid]
                lon1, lat1 = float(cand["cell"].lon), float(cand["cell"].lat)
                rad_lat1 = math.radians(lat1)
                rad_lon1 = math.radians(lon1)
                for ex in self.existing_facilities:
                    lon2, lat2 = float(ex.lon), float(ex.lat)
                    dlat = math.radians(lat2 - lat1)
                    dlon = math.radians(lon2 - lon1)
                    a = math.sin(dlat / 2) ** 2 + math.cos(rad_lat1) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
                    phys_km = R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
                    if phys_km + 1e-9 < self.min_separation_km:
                        return False
        return True

    def metrics_for(self, candidate_ids: List[int]) -> Metrics:
        """毫秒级组合指标（覆盖/老年覆盖/平均出行/两套人口加权 Gini）。"""
        access = self.base_access.copy()
        nearest = self.base_nearest.copy()
        for cid in candidate_ids:
            access = access + self.cand_access[cid]
            nearest = np.minimum(nearest, self.cand_nearest[cid])
        return self._aggregate(access, nearest)

    def sites_for(self, candidate_ids: List[int], facility_type: Optional[str] = None) -> List[FacilityData]:
        """构造站点列表（供规则评估器/最终方案使用）。"""
        return [self._make_facility(self.candidates[cid]) for cid in candidate_ids]

    def _aggregate(self, access: np.ndarray, nearest: np.ndarray) -> Metrics:
        pop = self._pop
        elderly = self._elderly
        cov_mask = access > 0
        total_pop = float(pop.sum())
        elderly_total = float(elderly.sum())
        coverage = float(np.dot(cov_mask, pop)) / total_pop if total_pop else 0.0
        elderly_cov = float(np.dot(cov_mask, elderly)) / elderly_total if elderly_total else 0.0
        # travel_time_gini 数组：与精确引擎 is-not-None 语义一致（0 距离保留 0）
        travel = np.where(cov_mask, nearest, float(self.max_time))
        # avg_travel_time：与精确引擎 `(nearest or max_time)` 语义逐位一致——
        # 设施与人口点重合（nearest=0）时精确引擎按 max_time 计入（Python or 语义），
        # 此处复刻以保证快速/精确对账与优化-验证闭环一致。
        travel_avg = np.where(cov_mask & (nearest > 0), nearest, float(self.max_time))
        avg_travel = float(np.dot(travel_avg, pop)) / total_pop if total_pop else 0.0
        access_gini = _weighted_gini_sorted(access.tolist(), pop.tolist())
        travel_gini = _weighted_gini_sorted(travel.tolist(), pop.tolist())
        return Metrics(
            coverage=coverage,
            gini=access_gini,
            accessibility_gini=access_gini,
            travel_time_gini=travel_gini,
            elderly_coverage=elderly_cov,
            avg_travel_time=avg_travel,
        )
