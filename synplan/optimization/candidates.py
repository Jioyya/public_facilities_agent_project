"""候选点合成（data_parcels 空表替代方案，W3 决策）。

三个来源（逐一带来源标签进入候选池，供审计）：
1. blind_zone_grid（主）：未覆盖需求单元按 500m 网格聚合 → 人口加权质心
2. kmedoids_gravity：人口加权 k-medoids 重心（PAM 简化：k-medoids++ 初始化 + 交替迭代）
3. poi_anchor：POI 密集处锚点（仅教育且 POI 足量时；医疗 data_poi 无基层医疗记录）

口径（2026-11-11 重构）：
- 盲区判定支持传入路网距离切片 dist_to_existing（optimizer 注入，与评估同源同口径）；
  缺省 haversine（回退口径仍可产出候选池，不阻塞流程）；
- k-medoids 与最小间距过滤**保持直线**：前者 O(n²) 路网代价不可接受，后者规则
  原文即欧氏间距（min_separation_km）；docstring 与 audit 均按此口径解释。

过滤器：距现有设施 ≥ min_separation_km；彼此间距 ≥ min_separation_km；
街道边界内；池上限 CANDIDATE_POOL_SIZE=30（超按时按源均衡截断）。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .. import config
from ..metrics.kernels import haversine_matrix


@dataclass
class Candidate:
    cand_id: str
    lon: float
    lat: float
    source: str          # blind_zone_grid | kmedoids_gravity | poi_anchor
    weight: float        # 来源内权重（审计用）


def _min_separation_m() -> float:
    return config.METHOD_DEFAULTS["min_separation_km"] * 1000.0


def blind_zone_candidates(
    cell_lon: np.ndarray,
    cell_lat: np.ndarray,
    cell_pop: np.ndarray,
    existing_lon: np.ndarray,
    existing_lat: np.ndarray,
    catchment_m: float,
    grid_m: float = 500.0,
    dist_to_existing: np.ndarray | None = None,
) -> list[Candidate]:
    """未覆盖需求单元 → 网格聚合加权质心。

    dist_to_existing：(n_cells, n_exist) 路网米距矩阵切片（np.inf=超截止）；
    传入则盲区按路网口径判定（与优化评估同源），缺省 haversine 直线。
    """
    if cell_lon.size == 0:
        return []
    if existing_lon.size:
        if dist_to_existing is not None and dist_to_existing.shape[0] == cell_lon.size:
            min_dist = np.where(np.isfinite(dist_to_existing), dist_to_existing, np.inf)
            uncovered = min_dist.min(axis=1) > catchment_m
        else:
            dist = haversine_matrix(cell_lon, cell_lat, existing_lon, existing_lat)
            uncovered = dist.min(axis=1) > catchment_m
    else:
        uncovered = np.ones(cell_lon.size, dtype=bool)
    if not uncovered.any():
        return []

    lon_u, lat_u, pop_u = cell_lon[uncovered], cell_lat[uncovered], cell_pop[uncovered]
    # 经纬度网格键（500m ≈ 0.0045°纬度；经度按 cos(lat) 校正）
    lat_step = grid_m / 111_320.0
    keys = np.stack([
        np.floor(lat_u / lat_step),
        np.floor(lon_u / (lat_step / np.maximum(np.cos(np.radians(lat_u)), 0.2))),
    ], axis=1)
    out: dict[tuple, list[int]] = {}
    for i, k in enumerate(map(tuple, keys)):
        out.setdefault(k, []).append(i)

    cands = []
    for idxs in out.values():
        idxs = np.array(idxs)
        w = pop_u[idxs]
        if w.sum() <= 0:
            continue
        cands.append(Candidate(
            cand_id="", lon=float((lon_u[idxs] * w).sum() / w.sum()),
            lat=float((lat_u[idxs] * w).sum() / w.sum()),
            source="blind_zone_grid", weight=float(w.sum()),
        ))
    return cands


def kmedoids_candidates(
    cell_lon: np.ndarray,
    cell_lat: np.ndarray,
    cell_pop: np.ndarray,
    k: int,
    max_iter: int = 8,
    max_cells: int = 3000,
) -> list[Candidate]:
    """人口加权 k-medoids 重心（简化 PAM；需求单元过多时按权重抽样）。"""
    n = cell_lon.size
    if n == 0 or k <= 0:
        return []
    rng = np.random.default_rng(config.RANDOM_SEED)
    # 零人口单元不参与 medoid 计算（无需求贡献；抽样概率也不可为零权重）
    pos = cell_pop > 0
    if pos.sum() > max_cells:
        p = cell_pop[pos] / cell_pop[pos].sum()
        idx = rng.choice(np.where(pos)[0], size=max_cells, replace=False, p=p)
        lon, lat, w = cell_lon[idx], cell_lat[idx], cell_pop[idx]
    else:
        lon, lat, w = cell_lon[pos], cell_lat[pos], cell_pop[pos]
    n = lon.size
    if n <= k:
        return [Candidate("", float(lon[i]), float(lat[i]), "kmedoids_gravity", float(w[i]))
                for i in range(n)]

    dist = haversine_matrix(lon, lat, lon, lat)          # (n, n)
    # k-medoids++ 初始化
    first = int(np.argmax(w))
    medoids = [first]
    d_near = dist[:, first].copy()
    for _ in range(k - 1):
        score = np.where(np.isfinite(d_near), d_near, 1e12) * w
        nxt = int(np.argmax(score))
        medoids.append(nxt)
        d_near = np.minimum(d_near, dist[:, nxt])
    # 交替迭代：指派 → 加权 medoid 更新
    for _ in range(max_iter):
        assign = np.argmin(dist[:, medoids], axis=1)
        new_medoids = []
        for c in range(len(medoids)):
            members = np.where(assign == c)[0]
            if members.size == 0:
                new_medoids.append(medoids[c])
                continue
            cost = (dist[np.ix_(members, members)] * w[members][None, :]).sum(axis=1)
            new_medoids.append(int(members[int(np.argmin(cost))]))
        if new_medoids == medoids:
            break
        medoids = new_medoids
    return [Candidate("", float(lon[m]), float(lat[m]), "kmedoids_gravity", float(w[m]))
            for m in medoids]


def poi_anchor_candidates(
    poi_lon: np.ndarray, poi_lat: np.ndarray, grid_m: float = 500.0, min_per_cell: int = 3
) -> list[Candidate]:
    """POI 网格锚点：≥min_per_cell 个 POI 的网格取均值中心（数据不足时返回空并留审计）。"""
    if poi_lon.size < min_per_cell:
        return []
    lat_step = grid_m / 111_320.0
    keys = np.stack([
        np.floor(poi_lat / lat_step),
        np.floor(poi_lon / (lat_step / np.maximum(np.cos(np.radians(poi_lat)), 0.2))),
    ], axis=1)
    out: dict[tuple, list[int]] = {}
    for i, k in enumerate(map(tuple, keys)):
        out.setdefault(k, []).append(i)
    cands = []
    for idxs in out.values():
        if len(idxs) < min_per_cell:
            continue
        idxs = np.array(idxs)
        cands.append(Candidate(
            "", float(poi_lon[idxs].mean()), float(poi_lat[idxs].mean()),
            "poi_anchor", float(len(idxs)),
        ))
    return cands


def _apply_filters(
    cands: list[Candidate],
    existing_lon: np.ndarray,
    existing_lat: np.ndarray,
    boundary_geom,
    pool_size: int,
) -> tuple[list[Candidate], list[str]]:
    """间距/边界过滤（顺序：现有设施最小间距 → 彼此最小间距 → 边界内 → 池截断）。"""
    from shapely.geometry import Point
    from shapely.ops import unary_union

    sep = _min_separation_m()
    excluded: list[str] = []
    kept: list[Candidate] = []
    for c in cands:
        reason = ""
        if existing_lon.size:
            from ..metrics.kernels import haversine_matrix as _hm

            d = _hm(np.array([c.lat]), np.array([c.lon]), existing_lat, existing_lon)
            if d.size and float(d.min()) < sep:
                reason = "min_separation_existing"
        if not reason:
            if boundary_geom is not None and not boundary_geom.contains(Point(c.lon, c.lat)):
                reason = "outside_boundary"
        if reason:
            excluded.append(reason)
            continue
        # 与已保留候选的间距
        if kept:
            ks_lon = np.array([k.lon for k in kept])
            ks_lat = np.array([k.lat for k in kept])
            d = haversine_matrix(np.array([c.lat]), np.array([c.lon]), ks_lat, ks_lon)
            if float(d.min()) < sep:
                excluded.append("min_separation_peer")
                continue
        kept.append(c)

    # 池截断：按来源均衡（round-robin 保来源多样性），再按权重降序补
    if len(kept) > pool_size:
        by_source: dict[str, list[Candidate]] = {}
        for c in kept:
            by_source.setdefault(c.source, []).append(c)
        for lst in by_source.values():
            lst.sort(key=lambda x: -x.weight)
        balanced: list[Candidate] = []
        round_i = 0
        while len(balanced) < pool_size:
            added = False
            for lst in by_source.values():
                if round_i < len(lst):
                    balanced.append(lst[round_i])
                    added = True
                    if len(balanced) >= pool_size:
                        break
            if not added:
                break
            round_i += 1
        excluded.extend(["pool_truncated"] * (len(kept) - len(balanced)))
        kept = balanced
    return kept, excluded


def synthesize_candidates(
    cell_lon: np.ndarray,
    cell_lat: np.ndarray,
    cell_pop: np.ndarray,
    existing_lon: np.ndarray,
    existing_lat: np.ndarray,
    catchment_m: float,
    n_target: int,
    boundary_geom=None,
    poi_lon: np.ndarray | None = None,
    poi_lat: np.ndarray | None = None,
    dist_to_existing: np.ndarray | None = None,
    min_demand: float = 0.0,
) -> tuple[list[Candidate], list[str]]:
    """三源合成 + 过滤 → (候选池[≤30], excluded 审计标签列表)。

    dist_to_existing 透传 blind_zone_candidates（路网盲区口径；缺省直线）。
    min_demand>0 时剔除需求人口低于阈值的候选（policy 模式防微格网锚点；
    poi_anchor 的 weight 为 POI 计数非需求人口，不受此门槛约束）。
    """
    cands: list[Candidate] = []
    cands += blind_zone_candidates(cell_lon, cell_lat, cell_pop, existing_lon, existing_lat,
                                   catchment_m, dist_to_existing=dist_to_existing)
    cands += kmedoids_candidates(cell_lon, cell_lat, cell_pop, k=min(n_target, 8))
    if poi_lon is not None and poi_lat is not None and poi_lon.size:
        cands += poi_anchor_candidates(poi_lon, poi_lat)
    excluded_min_demand: list[str] = []
    if min_demand > 0:
        kept_demand = []
        for c in cands:
            if c.source != "poi_anchor" and c.weight < min_demand:
                excluded_min_demand.append(c.source)
                continue
            kept_demand.append(c)
        cands = kept_demand

    # 候选 ID
    for i, c in enumerate(cands):
        c.cand_id = f"c{i:03d}_{c.source}"
    kept, excluded = _apply_filters(cands, existing_lon, existing_lat, boundary_geom,
                                    config.CANDIDATE_POOL_SIZE)
    excluded.extend(excluded_min_demand)
    for i, c in enumerate(kept):
        c.cand_id = f"c{i:03d}_{c.source}"
    return kept, excluded
