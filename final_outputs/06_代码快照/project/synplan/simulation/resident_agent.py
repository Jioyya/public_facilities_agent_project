"""居民智能体（项目书仿真层）：多项选择 + 高斯衰减分配 → 有效覆盖/溢出率/实际出行。

与直线评估器（optimization.evaluator）共用预计算距离矩阵；区别：
- 直线评估：覆盖=任一设施进入 catchment 即计 1（容量无关）
- 居民智能体：需求按衰减权重分配到 catchment 内多个设施（多项选择），
  设施按容量配给（rationing）→ 单元有效服务份额 ≤1，
  溢出 = 分配负荷超出设施容量的部分
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class SimResult:
    """居民智能体一轮分配的仿真输出。"""

    effective_coverage: float            # 容量配给后的有效覆盖（≤直线覆盖）
    overflow_ratio: float                # 溢出率 = Σ max(0,负荷−容量) / Σ 需求
    avg_assigned_travel_min: float       # 被服务人口的加权实际出行（未被服务计 max_time）
    served_share: np.ndarray = field(default_factory=lambda: np.array([]))  # 每单元有效服务份额
    loads: np.ndarray = field(default_factory=lambda: np.array([]))         # 每设施分配负荷
    capacities: np.ndarray = field(default_factory=lambda: np.array([]))    # 每设施容量
    n_unserved_cells: int = 0


class ResidentSimulator:
    """居民多项选择分配仿真（纯计算，无 DB）。"""

    def __init__(self, dist: np.ndarray, pop: np.ndarray, catchment_m: float,
                 capacities: np.ndarray, walk_speed_kmh: float = 5.0):
        """dist: (n_cells, n_facs) 预计算距离矩阵；capacities: (n_facs,) 人数容量。"""
        self.dist = np.asarray(dist, dtype=float)
        self.pop = np.asarray(pop, dtype=float)
        self.catchment_m = float(catchment_m)
        self.capacities = np.asarray(capacities, dtype=float)
        self.speed = walk_speed_kmh * 1000.0 / 60.0   # m/min
        self.total_demand = float(self.pop.sum())
        self.max_time_min = self.catchment_m / self.speed

    def simulate(self) -> SimResult:
        """全量需求分配一轮（现有+新增合并供给）。"""
        pop = self.pop
        n_cells = pop.size
        total_demand = self.total_demand
        if total_demand <= 0 or self.dist.size == 0:
            return SimResult(0.0, 0.0, self.max_time_min, capacities=self.capacities,
                             n_unserved_cells=int(n_cells))

        ratio = np.where(self.dist <= self.catchment_m, self.dist / self.catchment_m, np.inf)
        decay = np.where(np.isfinite(ratio), np.exp(-2.0 * ratio * ratio), 0.0)
        w_sum = decay.sum(axis=1)                                   # 每单元可选权重和

        served_mask = w_sum > 0
        # 多项选择分配概率（行归一化）
        p = np.zeros_like(decay)
        if served_mask.any():
            p[served_mask] = decay[served_mask] / w_sum[served_mask, None]

        loads = (pop[:, None] * p).sum(axis=0)                      # 每设施分配负荷
        # 容量配给：份额 = min(1, cap/load)；负荷 0 时份额 1
        share_j = np.where(loads > 0, np.minimum(1.0, self.capacities / np.maximum(loads, 1e-9)), 1.0)
        # 单元有效服务份额 = Σ_j p_ij × share_j（容量折损后的期望满足率）
        served_share = p @ share_j

        overflow = np.maximum(0.0, loads - self.capacities).sum()
        overflow_ratio = float(overflow / total_demand)

        # 有效覆盖 = Σ pop × served_share / 总需求（≤ 直线覆盖）
        effective_cov = float((pop * np.minimum(served_share, 1.0)).sum() / total_demand)

        # 实际出行：分配期望距离 × 服务份额；未被服务人口计 max_time
        exp_dist = np.where(np.isfinite(ratio), self.dist, 0.0)     # 仅可达列参与
        assigned_dist = (p * exp_dist).sum(axis=1)                  # 每单元期望出行距离
        served_pop = float((pop * np.minimum(served_share, 1.0)).sum())
        if served_pop > 1e-9:
            travel = (pop * np.minimum(served_share, 1.0) * assigned_dist).sum() \
                / (served_pop * self.speed) \
                + self.max_time_min * (total_demand - served_pop) / served_pop
        else:
            travel = float(self.max_time_min)

        return SimResult(
            effective_coverage=effective_cov,
            overflow_ratio=overflow_ratio,
            avg_assigned_travel_min=float(travel),
            served_share=np.minimum(served_share, 1.0),
            loads=loads,
            capacities=self.capacities,
            n_unserved_cells=int((~served_mask).sum()),
        )

    def saturated_facilities(self) -> list[int]:
        """超出容量的设施索引（R2 约束反馈用）。"""
        res = self.simulate()
        return [j for j, (load, cap) in enumerate(zip(res.loads, res.capacities))
                if cap > 0 and load > cap]
