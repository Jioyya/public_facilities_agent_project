"""优化评估器：预计算需求×(现有+候选) 距离矩阵，逐解向量化评估。

指标口径与诊断内核完全一致（矩阵化增量形式）：覆盖=最小距离≤catchment；
E2SFCA 高斯衰减 exp(-2r²)、S_j=1/max(需求衰减和,1)、容量权重 1.0；
基尼=Mussard 人口加权。

距离矩阵来源（2026-11-11 重构）：
- 传入 dist=（路网米距矩阵，np.inf=超截止）→ 主口径路网，basis 随之透传；
- 缺省 → haversine 直线（basis="straightline"），兼容旧测试与对拍口径。
inf-aware：inf > catchment 自动判未覆盖、衰减为 0，evaluate 逻辑零改动。

evaluate(selected) 评估「现有设施 + 选中的候选」合并供给；selected=[] 即现状基线。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..metrics.kernels import haversine_matrix, weighted_gini


@dataclass
class EvalResult:
    coverage: float
    accessibility_gini: float
    vulnerable_coverage: float
    avg_travel_time_min: float
    covered_pop: float
    n_new: int
    violation: float = 0.0   # 约束违反量（正值=违反；由 RuleConstraints.violation 填入）


class EvalContext:
    """单街道 × 单设施类型评估上下文。"""

    def __init__(
        self,
        cell_lon: np.ndarray,
        cell_lat: np.ndarray,
        fac_lon: np.ndarray,
        fac_lat: np.ndarray,
        pop: np.ndarray,
        vulnerable: np.ndarray,
        catchment_m: float,
        n_exist: int,
        walk_speed_kmh: float = 5.0,
        dist: np.ndarray | None = None,
        basis: str = "straightline",
    ):
        self.pop = np.asarray(pop, dtype=float)
        self.vulnerable = np.asarray(vulnerable, dtype=float)
        self.total_pop = float(self.pop.sum())
        self.total_vulnerable = float(self.vulnerable.sum())
        self.catchment_m = float(catchment_m)
        self.speed = walk_speed_kmh * 1000.0 / 60.0
        # dist 列布局：[:n_exist]=现有供给（跨界缓冲），[n_exist:]=候选池
        # （closed_loop._sim_on / resilience / R2 依赖此布局，不可变更）
        if dist is not None:
            self.dist = np.asarray(dist, dtype=float)
            self.basis = basis
        else:
            self.dist = haversine_matrix(cell_lon, cell_lat, fac_lon, fac_lat)
            self.basis = "straightline"
        self.n_exist = int(n_exist)
        self.n_candidates = int(self.dist.shape[1] - n_exist)

    def evaluate(self, selected: list[int] | np.ndarray) -> EvalResult:
        """评估「现有 + selected（候选池索引）」的合并供给指标。"""
        sel = [int(c) for c in selected]
        cols = list(range(self.n_exist)) + [self.n_exist + c for c in sel]
        if not cols:
            d = np.full((self.dist.shape[0], 1), np.inf)
        else:
            d = self.dist[:, cols]
        within = d <= self.catchment_m
        covered_mask = within.any(axis=1)
        covered_pop = float(self.pop[covered_mask].sum())
        vul_covered = float(self.vulnerable[covered_mask].sum())
        coverage = covered_pop / self.total_pop if self.total_pop > 0 else 0.0
        vul_cov = vul_covered / self.total_vulnerable if self.total_vulnerable > 0 else 0.0

        if covered_mask.any():
            min_dist = np.where(covered_mask, d.min(axis=1), np.nan)
            finite = ~np.isnan(min_dist)
            avg_travel = (
                float((min_dist[finite] / self.speed * self.pop[finite]).sum()) / self.total_pop
            )
        else:
            avg_travel = float("inf")

        # E2SFCA（现有+新增合并供给，高斯衰减）
        ratio = np.where(within, d / self.catchment_m, np.inf)
        decay = np.where(np.isfinite(ratio), np.exp(-2.0 * ratio * ratio), 0.0)
        demand_j = (decay * self.pop[:, None]).sum(axis=0)
        supply_ratio = 1.0 / np.maximum(demand_j, 1.0)
        access_i = decay @ supply_ratio
        gini = weighted_gini(access_i, np.maximum(self.pop, 0.0))

        return EvalResult(
            coverage=float(coverage),
            accessibility_gini=float(gini),
            vulnerable_coverage=float(vul_cov),
            avg_travel_time_min=float(avg_travel),
            covered_pop=covered_pop,
            n_new=len(sel),
        )
