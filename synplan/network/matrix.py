"""路网距离矩阵门面：磁盘缓存、直线回退留痕、覆盖内核（路网版）。

2026-11-11 重构：可达性主口径从 haversine 直线切换为步行路网（5km/h）。

- network_distance_matrix：NetworkAccessibilityEngine.distance_matrix_m 的门面——
  矩阵级磁盘缓存（key 含街道/图版本/点位集合 hash/截止时间）+ 直线回退。
  回退（basis="straightline_fallback"）与显式直线口径（basis="straightline"，
  config.ACCESSIBILITY_MODE 对拍开关）都必须把 basis 透传给调用方写入
  audit_json / 诊断 detail，绝不静默。
- compute_coverage_from_matrix：kernels.compute_coverage_straight_line 的
  矩阵化对应物——dist 由调用方预计算（路网或直线），覆盖/衰减/基尼/出行同式。

预筛安全性：路网距离 ≥ 直线距离（三角不等式 + snap 接驳非负），故
loaders.load_supply 的直线 ST_DWithin 缓冲预筛不会漏掉路网可达设施，
供给预筛逻辑无需随主口径切换修改。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

from .. import config
from ..metrics.kernels import CoverageResult, distance_decay, haversine_matrix, weighted_gini
from .accessibility import NetworkAccessibilityEngine


def _points_hash(lon: np.ndarray, lat: np.ndarray) -> str:
    """点位集合指纹：排序后 (lon,lat) 六位小数串的 md5（前 12 位）。

    候选合成由 config.RANDOM_SEED 驱动是确定性的，同街道同类型点位集合
    稳定 → 二次运行命中缓存；点位增删（如闭环 R2 rebound）自动落新 key。
    """
    # Matrix rows and columns follow input order, so order belongs in the key.
    pairs = list(zip(np.round(lon, 6), np.round(lat, 6)))
    blob = ";".join(f"{a:.6f},{b:.6f}" for a, b in pairs).encode("utf-8")
    return hashlib.md5(b"ordered-v2;" + blob).hexdigest()[:12]


def _cache_path(street: str, mode: str, fac_hash: str, dem_hash: str, max_time: int) -> Path:
    safe = street.replace("/", "_").replace("\\", "_")
    name = (f"{safe}_{mode}_{config.NETWORK_GRAPH_CACHE_VERSION}"
            f"_{dem_hash}_{fac_hash}_{int(max_time)}.npy")
    return config.MATRIX_CACHE_DIR / name


def network_distance_matrix(
    engine: NetworkAccessibilityEngine,
    boundary_geom,
    street: str,
    demand_lon: np.ndarray,
    demand_lat: np.ndarray,
    fac_lon: np.ndarray,
    fac_lat: np.ndarray,
    max_time: int = config.DEFAULT_MAX_TIME_MIN,
    mode: str = config.NETWORK_TYPE,
    use_cache: bool = True,
) -> tuple[np.ndarray, str]:
    """路网距离矩阵（米）+ 口径 basis ∈ {"network","straightline","straightline_fallback"}。

    basis 含义：
    - network：主口径，路网 Dijkstra 矩阵；
    - straightline：config.ACCESSIBILITY_MODE="straightline" 显式对拍口径（非回退）；
    - straightline_fallback：路网不可用（PBF 缺失 / 空图 / 构图失败）时的回退，
      调用方必须将 basis 写入审计/诊断留痕。
    """
    dem_hash, fac_hash = _points_hash(demand_lon, demand_lat), _points_hash(fac_lon, fac_lat)
    path = _cache_path(street, mode, fac_hash, dem_hash, max_time)
    if config.ACCESSIBILITY_MODE == "network":
        if use_cache and path.exists():
            try:
                return np.load(path), "network"
            except Exception:  # noqa: BLE001 缓存损坏则重算
                pass
        try:
            dist = engine.distance_matrix_m(
                street, boundary_geom, demand_lon, demand_lat, fac_lon, fac_lat,
                max_time=max_time, mode=mode,
            )
        except (FileNotFoundError, ValueError, ImportError):
            dist = haversine_matrix(demand_lon, demand_lat, fac_lon, fac_lat)
            return dist, "straightline_fallback"
        if use_cache:
            path.parent.mkdir(parents=True, exist_ok=True)
            np.save(path, dist)
        return dist, "network"

    # 显式直线对拍口径
    dist = haversine_matrix(demand_lon, demand_lat, fac_lon, fac_lat)
    return dist, "straightline"


def compute_coverage_from_matrix(
    dist: np.ndarray,
    cell_pop: np.ndarray,
    cell_vulnerable: np.ndarray,
    catchment_m: float,
    walk_speed_kmh: float = config.WALK_SPEED_KMH,
) -> CoverageResult:
    """路网版覆盖内核：kernels.compute_coverage_straight_line 的矩阵化对应物。

    - dist：(n_cells, n_fac) 米距矩阵，np.inf=路网超截止（判未覆盖、衰减 0）；
    - 覆盖 = min 距离 ≤ catchment；E2SFCA 衰减/供给比/基尼与直线内核同式；
    - avg_travel：覆盖人口按 min_dist/speed，未覆盖人口按 catchment/speed
      （对齐 accessibility.calculate_metrics 的 max_time 惩罚语义；
      与直线内核"未覆盖仍计实际直线距离"不同——路网 inf 需替代值）；
    - CoverageResult.elderly_* 通道承载脆弱群体（医疗=<10+65+，教育=1-14 整组），
      child_* 通道不再填充（v2 旧口径遗留字段，保留结构兼容）。
    """
    total_pop = float(cell_pop.sum())
    vul_total = float(cell_vulnerable.sum())
    n_fac = dist.shape[1] if dist.ndim == 2 else 0
    if n_fac == 0 or dist.shape[0] == 0 or total_pop <= 0:
        return CoverageResult(total_pop=int(total_pop), elderly_total=int(vul_total))

    finite = np.isfinite(dist)
    dist_f = np.where(finite, dist, np.inf)
    min_dist = dist_f.min(axis=1)

    speed = walk_speed_kmh * 1000.0 / 60.0  # m/min
    covered = min_dist <= catchment_m
    covered_pop = float(cell_pop[covered].sum())
    vul_covered = float(cell_vulnerable[covered].sum())
    coverage = covered_pop / total_pop

    travel = np.where(covered, min_dist, catchment_m)
    avg_travel = float((travel / speed * cell_pop).sum()) / total_pop

    # E2SFCA：S_j = 1/max(Σ decay·pop, 1)；A_i = Σ_j S_j·decay_ij（inf → 衰减 0）
    decay = distance_decay(dist_f, catchment_m)
    demand_j = (decay * cell_pop[:, None]).sum(axis=0)
    supply_ratio = 1.0 / np.maximum(demand_j, 1.0)
    access_i = decay @ supply_ratio

    w = np.maximum(cell_pop, 0.0)
    acc_gini = weighted_gini(access_i, w)
    tt_gini = weighted_gini(np.where(covered, min_dist, catchment_m) / speed, w)

    return CoverageResult(
        coverage_rate=float(coverage),
        covered_pop=int(covered_pop),
        total_pop=int(total_pop),
        elderly_covered=int(vul_covered),
        elderly_total=int(vul_total),
        avg_travel_time_min=float(avg_travel),
        accessibility_gini=float(acc_gini),
        travel_time_gini=float(tt_gini),
        accessibility_available=coverage > 0.0,
    )
