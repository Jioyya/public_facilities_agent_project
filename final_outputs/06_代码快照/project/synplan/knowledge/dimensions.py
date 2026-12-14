"""四维指标注册表：每条运行时指标 → 维度 → 方向。

组织轴 = 项目书四维指标体系（底线管控—规模总量—支撑能力—空间品质），
同一注册表服务：诊断报告分维、四维价值智能体提案、优化目标/约束分层。

匹配策略：精确名 → 词干包含 → 未归类（审计清单，不进运行时）。
"""
from __future__ import annotations

from dataclasses import dataclass


class DIMENSION:
    BOTTOMLINE = "底线管控"   # 一票否决 / 硬约束
    SCALE = "规模总量"        # 千人指标 / 总量缺口
    ACCESS = "支撑能力"       # 可达性 / 覆盖
    QUALITY = "空间品质"      # 均衡 / 脆弱群体 / 韧性
    UNMAPPED = "未归类"


@dataclass(frozen=True)
class MetricSpec:
    dimension: str
    direction: str            # "lower"=越大越达标（越严=下界更高）；"upper"=越小越达标（越严=上界更低）
    note: str = ""


# 精确注册（runtime_metric_name → 规格）
METRIC_SPECS: dict[str, MetricSpec] = {
    # -- 支撑能力 -----------------------------------------------------------
    "coverage": MetricSpec(DIMENSION.ACCESS, "lower", "覆盖率下限"),
    "access_time": MetricSpec(DIMENSION.ACCESS, "upper", "可达时间上限（分钟）"),
    "avg_travel_time": MetricSpec(DIMENSION.ACCESS, "upper", "平均出行时间上限（分钟）"),
    "max_travel_time_min": MetricSpec(DIMENSION.ACCESS, "upper", "最大出行时间（分钟）"),
    "service_radius": MetricSpec(DIMENSION.ACCESS, "upper", "服务半径上限（米）"),
    "catchment_m": MetricSpec(DIMENSION.ACCESS, "upper", "覆盖半径（米）"),
    # -- 规模总量 -----------------------------------------------------------
    "capacity_population_ratio": MetricSpec(DIMENSION.SCALE, "lower", "千人学位/床位下限"),
    "student_seats_per_1000": MetricSpec(DIMENSION.SCALE, "lower", "千人学位"),
    "beds_per_1000": MetricSpec(DIMENSION.SCALE, "lower", "千人床位"),
    "doctors_per_1000": MetricSpec(DIMENSION.SCALE, "lower", "千人医生"),
    "nurses_per_1000": MetricSpec(DIMENSION.SCALE, "lower", "千人护理"),
    "facility_density_per_1k": MetricSpec(DIMENSION.SCALE, "lower", "千人设施密度"),
    "facility_count": MetricSpec(DIMENSION.SCALE, "lower", "设施配建数量下限"),
    "service_population": MetricSpec(DIMENSION.SCALE, "upper", "单设施服务人口上限"),
    "class_size": MetricSpec(DIMENSION.SCALE, "upper", "班额（人/班）"),
    "capacity": MetricSpec(DIMENSION.SCALE, "upper", "设施容量上限（床/班）"),
    "building_area": MetricSpec(DIMENSION.SCALE, "lower", "建筑面积区间"),
    "site_area": MetricSpec(DIMENSION.SCALE, "lower", "用地面积区间"),
    "per_capita_area": MetricSpec(DIMENSION.SCALE, "lower", "生均/人均面积下限"),
    "building_area_per_student": MetricSpec(DIMENSION.SCALE, "lower", "生均建筑面积"),
    "building_area_per_bed": MetricSpec(DIMENSION.SCALE, "lower", "床均建筑面积"),
    "floor_area_ratio": MetricSpec(DIMENSION.SCALE, "upper", "容积率上限"),
    # -- 空间品质 -----------------------------------------------------------
    "accessibility_gini": MetricSpec(DIMENSION.QUALITY, "upper", "可达性基尼上限"),
    "gini_threshold": MetricSpec(DIMENSION.QUALITY, "upper", "基尼阈值"),
    "elderly_coverage": MetricSpec(DIMENSION.QUALITY, "lower", "老年覆盖下限"),
    "child_coverage": MetricSpec(DIMENSION.QUALITY, "lower", "儿童覆盖下限"),
    "elderly_coverage_standard": MetricSpec(DIMENSION.QUALITY, "lower", "老年覆盖标准"),
    # -- 底线管控（rules_constraints 专用表达式字段，不在 runtime_metric_name 常规集内）
    "min_separation_km": MetricSpec(DIMENSION.BOTTOMLINE, "lower", "最小间距下限（公里）"),
    "facility_spacing": MetricSpec(DIMENSION.BOTTOMLINE, "lower", "设施间距下限"),
}

# 词干包含匹配（精确名未命中时，从长到短尝试）
_STEM_RULES: list[tuple[str, MetricSpec]] = [
    ("coverage", MetricSpec(DIMENSION.ACCESS, "lower", "覆盖类（词干）")),
    ("travel_time", MetricSpec(DIMENSION.ACCESS, "upper", "出行时间类（词干）")),
    ("access_time", MetricSpec(DIMENSION.ACCESS, "upper", "可达时间类（词干）")),
    ("radius", MetricSpec(DIMENSION.ACCESS, "upper", "半径类（词干）")),
    ("per_1000", MetricSpec(DIMENSION.SCALE, "lower", "千人指标类（词干）")),
    ("per_1k", MetricSpec(DIMENSION.SCALE, "lower", "千人指标类（词干）")),
    ("gini", MetricSpec(DIMENSION.QUALITY, "upper", "基尼类（词干）")),
    ("elderly", MetricSpec(DIMENSION.QUALITY, "lower", "老年类（词干）")),
    ("child", MetricSpec(DIMENSION.QUALITY, "lower", "儿童类（词干）")),
    ("spacing", MetricSpec(DIMENSION.BOTTOMLINE, "lower", "间距类（词干）")),
    ("distance_to_", MetricSpec(DIMENSION.BOTTOMLINE, "lower", "安全距离类（词干）")),
    ("area", MetricSpec(DIMENSION.SCALE, "lower", "面积类（词干）")),
]


def metric_dimension(metric_name: str) -> tuple[str, str]:
    """返回 (维度, 匹配方式)。匹配方式 ∈ exact/stem/unmapped。"""
    name = (metric_name or "").strip()
    if name in METRIC_SPECS:
        return METRIC_SPECS[name].dimension, "exact"
    low = name.lower()
    for stem, spec in _STEM_RULES:
        if stem in low:
            return spec.dimension, "stem"
    return DIMENSION.UNMAPPED, "unmapped"


def metric_direction(metric_name: str) -> str:
    """返回指标方向 lower/upper（未注册默认 upper：取最小有限上界为最严）。"""
    name = (metric_name or "").strip()
    if name in METRIC_SPECS:
        return METRIC_SPECS[name].direction
    low = name.lower()
    for stem, spec in _STEM_RULES:
        if stem in low:
            return spec.direction
    return "upper"


FOUR_DIMENSIONS = [DIMENSION.BOTTOMLINE, DIMENSION.SCALE, DIMENSION.ACCESS, DIMENSION.QUALITY]
