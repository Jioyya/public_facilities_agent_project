"""
spatial_metrics.py — 标准化的空间指标计算工具

供诊断阶段（快速直线距离）和优化验证阶段（精确网络距离）复用。
所有计算均为纯函数，不依赖 PostGIS SQL，输入为 FacilityData / PopulationData 列表。

用法：
    from trade_off.legacy_four_agent.backend.spatial_metrics import (
        CoverageCalculator, GiniCalculator, FacilityDensityCalculator,
        CoverageResult, DensityResult, StreetDiagnosticMetrics
    )
"""

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from trade_off.legacy_four_agent.shared.common.config import DECAY_FUNCTION
from trade_off.data.postgis_client import FacilityData, PopulationData


# ---------------------------------------------------------------------------
# 数据类型定义
# ---------------------------------------------------------------------------

@dataclass
class CoverageResult:
    """覆盖率计算结果。"""

    coverage_rate: float = 0.0          # 覆盖人口 / 总人口
    covered_pop: int = 0                # 被覆盖的人口数
    total_pop: int = 0                  # 总人口数
    elderly_covered: int = 0            # 被覆盖的老年人口
    elderly_total: int = 0              # 总老年人口
    avg_distance_m: float = 0.0         # 平均到最近设施的距离（米）
    avg_travel_time_min: float = 0.0    # 平均出行时间（分钟，假设步行 5km/h）
    accessibility_gini: float = 0.0     # 人口加权机会可达性 Gini（主公平指标）
    travel_time_gini: float = 0.0       # 人口加权出行时间 Gini（辅助空间公平指标）
    accessibility_available: bool = False  # 是否存在至少一个可达服务机会；空设施/无机会时为 False


@dataclass
class DensityResult:
    """设施密度计算结果。"""

    facility_count: int = 0
    facility_density_per_1k: float = 0.0   # 每千人设施数
    facility_density_per_km2: float = 0.0  # 每平方公里设施数
    avg_spacing_km: Optional[float] = None  # 平均间距（公里）


@dataclass
class StreetDiagnosticMetrics:
    """街道级综合诊断指标（供诊断引擎和验证引擎复用）。"""

    street_name: str = ""
    district_name: str = ""
    total_pop: int = 0
    elderly_pop: int = 0
    child_pop: int = 0
    elderly_ratio: float = 0.0
    child_ratio: float = 0.0
    population_density: float = 0.0     # 人/km²
    area_km2: float = 0.0

    # 设施供给
    facility_count: int = 0
    facility_density_per_1k: float = 0.0
    avg_facility_spacing_km: Optional[float] = None

    # 可达性
    coverage_rate: float = 0.0
    avg_travel_time_min: float = 0.0
    accessibility_available: bool = True  # 是否存在至少一个可达服务机会
    accessibility_gini: Optional[float] = None  # 人口加权机会可达性 Gini（主公平指标）；不可达时为 None
    travel_time_gini: Optional[float] = None    # 人口加权出行时间 Gini（辅助）；不可达时为 None

    # 缺口（相对于标准）
    coverage_gap: float = 0.0
    equity_gap: Optional[float] = None  # 机会公平缺口；不可达时为 None
    elderly_coverage_gap: float = 0.0

    # 问题识别
    primary_issue: str = ""
    severity: str = "low"
    scenario_type: str = ""
    cdi_weights: Dict[str, float] = field(default_factory=dict)  # 动态 CDI 权重快照

    # 类型明细（每种 type_level2 的指标）
    type_breakdown: List[Dict] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 辅助函数
# ---------------------------------------------------------------------------

def _haversine_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """计算两点间的地球表面距离（米），使用 haversine 公式。"""
    R = 6_371_000  # 地球半径（米）
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c


def _walk_speed_m_per_min() -> float:
    """步行速度：5 km/h = 83.333 米/分钟。"""
    return 5_000.0 / 60.0


def _distance_decay(distance_m: float, max_distance_m: float) -> float:
    """与网络引擎一致的服务距离衰减。"""
    if max_distance_m <= 0 or distance_m > max_distance_m:
        return 0.0
    ratio = min(max(distance_m / max_distance_m, 0.0), 1.0)
    if DECAY_FUNCTION == "linear":
        return max(0.0, 1.0 - ratio)
    if DECAY_FUNCTION == "step":
        if ratio <= 1 / 3:
            return 1.0
        if ratio <= 2 / 3:
            return 0.68
        return 0.22
    return math.exp(-2.0 * ratio * ratio)


# ---------------------------------------------------------------------------
# Gini 计算器
# ---------------------------------------------------------------------------

class GiniCalculator:
    """
    人口加权 Gini 系数计算器。

    公式基于加权协方差形式：
      G_w = Σ_i Σ_j |y_i - y_j|·w_i·w_j / (2·W²·μ_w)
    其中 W = Σw_i, μ_w = Σy_i·w_i / W。
    """

    @staticmethod
    def compute(values: List[float], population_weights: List[float]) -> float:
        """
        计算人口加权 Gini 系数。

        参数：
            values: 各单元的指标值（如到最近设施的距离、可达性值）
            population_weights: 与 values 一一对应的人口数

        返回：
            0.0 ~ 1.0 的 Gini 系数
        """
        if len(values) != len(population_weights):
            raise ValueError("values 与 population_weights 长度必须一致")
        return GiniCalculator._weighted_gini(values, population_weights)

    @staticmethod
    def _weighted_gini(values: List[float], weights: List[float]) -> float:
        """
        加权 Gini（诊断阶段使用人口权重）。
        采用 Mussard (2006) 的协方差公式，时间复杂度 O(n²)。
        对于街道级诊断（n~20-50个村庄）性能可接受。
        """
        if len(values) < 2 or len(weights) < 2:
            return 0.0
        total_weight = sum(weights)
        if total_weight <= 0:
            return 0.0

        weighted_mean = sum(v * w for v, w in zip(values, weights)) / total_weight
        if weighted_mean == 0:
            return 0.0

        # Mussard 协方差公式：
        # G_w = Σ_i Σ_j |y_i - y_j| * w_i * w_j / (2 * W² * μ_w)
        cov = 0.0
        n = len(values)
        for i in range(n):
            for j in range(n):
                cov += abs(values[i] - values[j]) * weights[i] * weights[j]

        gini = cov / (2 * total_weight ** 2 * weighted_mean)
        return max(0.0, min(1.0, gini))


# ---------------------------------------------------------------------------
# 覆盖率计算器
# ---------------------------------------------------------------------------

class CoverageCalculator:
    """
    覆盖率计算器。
    支持两种模式：
    - straight_line: 欧几里得/haversine 直线距离（快，适合批量诊断）
    - network: 网络距离（精确，需传入 NetworkAccessibilityEngine）
    设计原则：
    1. 诊断阶段（150+街道）使用 straight_line 模式，总耗时 < 5 分钟
    2. 优化验证阶段（20案例）使用 network 模式，精度更高但耗时较长
    3. 两种模式返回统一的 CoverageResult 接口，供上层无感切换
    """

    @staticmethod
    def compute(
        facilities: List[FacilityData],
        population: List[PopulationData],
        mode: str = "straight_line",
        catchment_meters: int = 1250,
        network_engine=None,
        boundary=None,
        travel_mode: str = "walk",
        max_time: int = 15,
    ) -> CoverageResult:
        """
        计算覆盖率。

        参数：
            facilities: 设施列表
            population: 人口单元列表（村庄或栅格细胞）
            mode: 'straight_line' 或 'network'
            catchment_meters: 直线模式下的覆盖半径（米）。默认 1500m 对应步行 15 分钟
            network_engine: network 模式下必需的 NetworkAccessibilityEngine 实例
            boundary: network 模式下必需的边界数据
            travel_mode: network 模式下的出行方式
            max_time: network 模式下的最大出行时间（分钟）
        """
        if not facilities or not population:
            return CoverageResult()

        if mode == "network":
            if network_engine is None or boundary is None:
                raise ValueError("network 模式必须提供 network_engine 和 boundary")
            return CoverageCalculator._compute_network(
                facilities, population, network_engine, boundary, travel_mode, max_time
            )
        return CoverageCalculator._compute_straight_line(facilities, population, catchment_meters)

    @staticmethod
    def _compute_straight_line(
        facilities: List[FacilityData],
        population: List[PopulationData],
        catchment_meters: int,
    ) -> CoverageResult:
        """基于 haversine 直线距离计算覆盖率。"""
        total_pop = 0
        elderly_total = 0
        covered_pop = 0
        elderly_covered = 0
        distances = []
        weighted_travel_min = 0.0
        speed_m_per_min = _walk_speed_m_per_min()

        for cell in population:
            total_pop += cell.population
            elderly_total += cell.elderly_pop
            min_dist = float("inf")
            for fac in facilities:
                d = _haversine_m(cell.lon, cell.lat, fac.lon, fac.lat)
                if d < min_dist:
                    min_dist = d
            distances.append(min_dist)
            travel_min = min_dist / speed_m_per_min
            if min_dist <= catchment_meters:
                covered_pop += cell.population
                elderly_covered += cell.elderly_pop
            weighted_travel_min += travel_min * cell.population

        coverage = covered_pop / total_pop if total_pop > 0 else 0.0
        avg_dist = sum(distances) / len(distances) if distances else 0.0
        avg_travel = weighted_travel_min / total_pop if total_pop > 0 else 0.0
        # 与网络引擎相同的 E2SFCA 供需逻辑，仅将阻抗距离替换为直线距离。
        supply_ratios = []
        for facility in facilities:
            demand = 0.0
            for cell in population:
                distance = _haversine_m(cell.lon, cell.lat, facility.lon, facility.lat)
                demand += cell.population * _distance_decay(distance, catchment_meters)
            supply_ratios.append(facility.capacity / max(demand, 1.0))
        accessibility_values = []
        for cell in population:
            value = 0.0
            for facility, supply_ratio in zip(facilities, supply_ratios):
                distance = _haversine_m(cell.lon, cell.lat, facility.lon, facility.lat)
                value += supply_ratio * _distance_decay(distance, catchment_meters)
            accessibility_values.append(value)
        population_weights = [max(float(cell.population), 0.0) for cell in population]
        accessibility_gini = GiniCalculator.compute(accessibility_values, population_weights)
        travel_time_gini = GiniCalculator.compute(
            [distance / speed_m_per_min for distance in distances],
            population_weights,
        )

        return CoverageResult(
            coverage_rate=coverage,
            covered_pop=covered_pop,
            total_pop=total_pop,
            elderly_covered=elderly_covered,
            elderly_total=elderly_total,
            avg_distance_m=avg_dist,
            avg_travel_time_min=avg_travel,
            accessibility_gini=accessibility_gini,
            travel_time_gini=travel_time_gini,
            accessibility_available=coverage > 0.0,
        )

    @staticmethod
    def _compute_network(
        facilities: List[FacilityData],
        population: List[PopulationData],
        network_engine,
        boundary,
        travel_mode: str,
        max_time: int,
    ) -> CoverageResult:
        """基于 OSMnx 网络距离计算覆盖率（精确验证模式）。"""
        from trade_off.legacy_four_agent.backend.network_accessibility import NetworkAccessibilityEngine

        if not isinstance(network_engine, NetworkAccessibilityEngine):
            raise TypeError("network_engine 必须是 NetworkAccessibilityEngine 实例")

        metrics = network_engine.calculate_metrics(
            boundary=boundary,
            facilities=facilities,
            population=population,
            max_time=max_time,
            mode=travel_mode,
        )
        # 反推覆盖人口（metrics 中只有比例，需结合人口列表）
        total_pop = sum(p.population for p in population)
        elderly_total = sum(p.elderly_pop for p in population)
        covered_pop = int(metrics.coverage * total_pop)
        elderly_covered = int(metrics.elderly_coverage * elderly_total)

        # 网络距离下的平均距离：用 avg_travel_time 反推（假设匀速）
        speed_m_per_min = _walk_speed_m_per_min() if travel_mode == "walk" else (
            15_000.0 / 60.0 if travel_mode == "bike" else 30_000.0 / 60.0
        )
        avg_dist = metrics.avg_travel_time * speed_m_per_min

        return CoverageResult(
            coverage_rate=metrics.coverage,
            covered_pop=covered_pop,
            total_pop=total_pop,
            elderly_covered=elderly_covered,
            elderly_total=elderly_total,
            avg_distance_m=avg_dist,
            avg_travel_time_min=metrics.avg_travel_time,
            accessibility_gini=float(metrics.accessibility_gini),
            travel_time_gini=float(metrics.travel_time_gini),
            accessibility_available=metrics.coverage > 0.0,
        )


# ---------------------------------------------------------------------------
# 设施密度计算器
# ---------------------------------------------------------------------------

class FacilityDensityCalculator:
    """设施密度计算器，基于设施数量和区域面积。"""

    @staticmethod
    def compute(facilities: List[FacilityData], area_km2: float) -> DensityResult:
        """
        计算设施密度指标。

        参数：
            facilities: 设施列表
            area_km2: 区域面积（平方公里）

        返回：
            DensityResult
        """
        n = len(facilities)
        if n == 0 or area_km2 <= 0:
            return DensityResult(facility_count=0)

        per_1k = 0.0  # 需要外部传入人口才能计算每千人设施数
        per_km2 = n / area_km2
        avg_spacing = 2.0 * math.sqrt(area_km2 / n) if area_km2 > 0 else None

        return DensityResult(
            facility_count=n,
            facility_density_per_1k=per_1k,
            facility_density_per_km2=per_km2,
            avg_spacing_km=avg_spacing,
        )

    @staticmethod
    def compute_with_population(
        facilities: List[FacilityData], area_km2: float, total_pop: int
    ) -> DensityResult:
        """计算设施密度，包含每千人设施数。"""
        n = len(facilities)
        if n == 0 or area_km2 <= 0:
            return DensityResult(facility_count=0)

        per_1k = (n / (total_pop / 1000.0)) if total_pop > 0 else 0.0
        per_km2 = n / area_km2
        avg_spacing = 2.0 * math.sqrt(area_km2 / n)

        return DensityResult(
            facility_count=n,
            facility_density_per_1k=per_1k,
            facility_density_per_km2=per_km2,
            avg_spacing_km=avg_spacing,
        )
