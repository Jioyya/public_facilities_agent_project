"""空间指标内核（口径母本：backend/spatial_metrics.py，逐公式照抄 + numpy 向量化）。

- 覆盖率：逐需求单元最近 haversine 距离 ≤ catchment → 覆盖（coverage_rate = 覆盖人口/总人口）
- E2SFCA 可达性：S_j = capacity/max(需求加权衰减和,1)，A_i = Σ S_j·decay（高斯 exp(-2·r²)）
- 基尼：人口加权 Mussard 协方差公式（排序法 O(n log n)，与 O(n²) 定义逐比特等价）
- 密度：每千人设施数 n/(pop/1000)；平均间距 2√(area/n)
- 平均出行：人口加权 min_dist/速度（步行 5km/h = 83.33 m/min）
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .. import config

EARTH_R = 6_371_000.0
WALK_M_PER_MIN = 5_000.0 / 60.0


def haversine_matrix(cell_lon: np.ndarray, cell_lat: np.ndarray, fac_lon: np.ndarray, fac_lat: np.ndarray) -> np.ndarray:
    """(n_cells, n_fac) haversine 距离矩阵（米）。"""
    phi1 = np.radians(cell_lat)[:, None]
    phi2 = np.radians(fac_lat)[None, :]
    dphi = phi2 - phi1
    dlam = np.radians(fac_lon)[None, :] - np.radians(cell_lon)[:, None]
    a = np.sin(dphi / 2) ** 2 + np.cos(phi1) * np.cos(phi2) * np.sin(dlam / 2) ** 2
    return EARTH_R * 2 * np.arctan2(np.sqrt(a), np.sqrt(1 - a))


def distance_decay(distance_m: np.ndarray, max_distance_m: float) -> np.ndarray:
    """与网络引擎一致的衰减（冻结包 _distance_decay：超圈恒为 0，圈内高斯 exp(-2·r²)）。"""
    out = np.zeros_like(np.asarray(distance_m, dtype=float))
    if max_distance_m <= 0:
        return out
    inside = distance_m <= max_distance_m
    ratio = np.clip(distance_m[inside] / max_distance_m, 0.0, 1.0)
    out[inside] = np.exp(-2.0 * ratio * ratio)
    return out


@dataclass
class CoverageResult:
    coverage_rate: float = 0.0
    covered_pop: int = 0
    total_pop: int = 0
    elderly_covered: int = 0
    elderly_total: int = 0
    child_covered: int = 0
    child_total: int = 0
    avg_travel_time_min: float = 0.0
    accessibility_gini: float = 0.0
    travel_time_gini: float = 0.0
    accessibility_available: bool = False


def weighted_gini(values: np.ndarray, weights: np.ndarray) -> float:
    """人口加权基尼：Mussard 协方差公式的排序等价形式 O(n log n)。

    G_w = Σ_i Σ_j |y_i-y_j|·w_i·w_j / (2·W²·μ_w)
    排序恒等式：Σ_ij |y_i-y_j| w_i w_j = 2 Σ_k (y_k·W_{k-1} - YW_{k-1})，k 按值升序。
    """
    v = np.asarray(values, dtype=float)
    w = np.asarray(weights, dtype=float)
    n = v.size
    if n < 2 or w.size != n:
        return 0.0
    W = w.sum()
    if W <= 0:
        return 0.0
    mu = float((v * w).sum()) / W
    if mu == 0:
        return 0.0
    order = np.argsort(v, kind="stable")
    vs, ws = v[order], w[order]
    Wcum = np.concatenate([[0.0], np.cumsum(ws)[:-1]])          # W_{k-1}
    YWcum = np.concatenate([[0.0], np.cumsum(vs * ws)[:-1]])    # Σ_{j<k} y_j w_j
    cross = float((ws * (vs * Wcum - YWcum)).sum())             # Σ_k w_k(y_k·W_{k-1} − YW_{k-1})（单侧）
    gini = (2.0 * cross) / (2.0 * W * W * mu)
    return float(min(max(gini, 0.0), 1.0))


def compute_coverage_straight_line(
    cell_lon: np.ndarray,
    cell_lat: np.ndarray,
    cell_pop: np.ndarray,
    cell_elderly: np.ndarray,
    cell_child: np.ndarray,
    fac_lon: np.ndarray,
    fac_lat: np.ndarray,
    catchment_meters: float,
    walk_speed_kmh: float = config.WALK_SPEED_KMH,
) -> CoverageResult:
    """直线口径覆盖 + E2SFCA 基尼（冻结包 CoverageCalculator._compute_straight_line 等价）。"""
    total_pop = float(cell_pop.sum())
    elderly_total = float(cell_elderly.sum())
    child_total = float(cell_child.sum())
    if fac_lon.size == 0 or cell_lon.size == 0 or total_pop <= 0:
        return CoverageResult(
            total_pop=int(total_pop), elderly_total=int(elderly_total), child_total=int(child_total)
        )

    dist = haversine_matrix(cell_lon, cell_lat, fac_lon, fac_lat)   # (n_cells, n_fac)
    min_dist = dist.min(axis=1)                                     # (n_cells,)
    speed = walk_speed_kmh * 1000.0 / 60.0                          # m/min

    covered = min_dist <= catchment_meters
    covered_pop = float(cell_pop[covered].sum())
    elderly_covered = float(cell_elderly[covered].sum())
    child_covered = float(cell_child[covered].sum())
    coverage = covered_pop / total_pop
    avg_travel = float((min_dist / speed * cell_pop).sum()) / total_pop

    # E2SFCA：S_j = 1/max(Σ decay·pop, 1)；A_i = Σ_j S_j·decay_ij
    decay = distance_decay(dist, catchment_meters)
    demand_j = (decay * cell_pop[:, None]).sum(axis=0)
    supply_ratio = 1.0 / np.maximum(demand_j, 1.0)
    access_i = decay @ supply_ratio

    w = np.maximum(cell_pop, 0.0)
    acc_gini = weighted_gini(access_i, w)
    tt_gini = weighted_gini(min_dist / speed, w)

    return CoverageResult(
        coverage_rate=float(coverage),
        covered_pop=int(covered_pop),
        total_pop=int(total_pop),
        elderly_covered=int(elderly_covered),
        elderly_total=int(elderly_total),
        child_covered=int(child_covered),
        child_total=int(child_total),
        avg_travel_time_min=float(avg_travel),
        accessibility_gini=float(acc_gini),
        travel_time_gini=float(tt_gini),
        accessibility_available=coverage > 0.0,
    )


def density_metrics(facility_count: int, area_km2: float, total_pop: float) -> tuple[float, float | None]:
    """(每千人设施数, 平均间距 km=2√(area/n))（冻结包 FacilityDensityCalculator 口径）。"""
    if facility_count == 0 or area_km2 <= 0:
        return 0.0, None
    per_1k = facility_count / (total_pop / 1000.0) if total_pop > 0 else 0.0
    spacing = 2.0 * math.sqrt(area_km2 / facility_count)
    return per_1k, spacing
