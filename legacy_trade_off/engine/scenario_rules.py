"""P3 三层场景分类（PLAN.md §P3）——唯一事实源。

替代旧的嵌套五场景（urban_core ⊂ high_density 等）。三层各自独立保存：

- 层1 规划空间背景 planning_background：官方分区原样保存（及版本/组成比例），
  不做任何推断改写；缺图层 = "unknown"。
- 层2 建成形态 morphology：仅由外生特征 ISF（不透水面占比）决定，
  不使用 coverage/gini，不随优化结果改变。
  阈值（isf < 0.2 / < 0.5）为首版研究配置，冻结于 SCENARIO_VERSION；
  分布审计人工确认后如需调整必须升版本号。
- 层3 服务问题标签 problem_tags：可多选，由诊断缺口派生；
  缺口未计算（None）时不打该标签，并记入 missing_inputs——不猜不补。

人口密度、老年比等指标由调用方单独保存（street_scene_cache 已有列），
本模块不把高密度推断为"新城"之类的叙事标签。

失败纪律：classify_morphology 的 isf 必填——None 抛 ValueError（修复旧实现
isf 缺失默认 0.0 导致全城误判为低建成度的静默 bug）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

SCENARIO_VERSION = "v4.1-three-layer"

# 层2 建成形态（冻结阈值；调整必须升 SCENARIO_VERSION）
MORPHOLOGY_LOW_MAX = 0.2
MORPHOLOGY_MIXED_MAX = 0.5

MORPHOLOGY_LOW = "low_built"        # 低建成度
MORPHOLOGY_MIXED = "mixed_built"    # 混合建成度
MORPHOLOGY_HIGH = "high_built"      # 高建成度

# 层3 服务问题标签（gap > 0 表示未达标准缺口存在）
TAG_COVERAGE_GAP = "coverage_gap"                    # 覆盖不足
TAG_EQUITY_GAP = "equity_gap"                        # 公平不足
TAG_ELDERLY_GAP = "elderly_service_gap"              # 老年服务不足
TAG_MOBILITY = "mobility_difficulty"                 # 出行困难
TAG_LAND_CONSTRAINED = "candidate_land_constrained"  # 用地紧张（用地规则排除比例高）
TAG_SITE_INFEASIBLE = "site_selection_infeasible"    # 任务选址不可行（无可行候选点）

# 用地紧张程度：因用地规则被排除的格网占比 ≥ 该值时打标签
LAND_CONSTRAINED_RATIO_MIN = 0.5


class ScenarioClassificationError(ValueError):
    """分类输入缺失——fail-fast，不把缺失当 0。"""


def classify_morphology(*, isf: Optional[float]) -> str:
    """层2 建成形态：isf 必填（None/缺失 → raise，不当 0）。

    isf = 不透水面占比（street_isf.isf，CLCD 建成度指标，0~1）。
    """
    if isf is None:
        raise ScenarioClassificationError(
            "isf 缺失：建成形态分类需要不透水面占比（street_isf），"
            "不按 0 处理——请先补齐该街道的 ISF 数据"
        )
    value = float(isf)
    if value < 0 or value > 1:
        raise ScenarioClassificationError(f"isf 超出 [0,1]: {value}")
    if value < MORPHOLOGY_LOW_MAX:
        return MORPHOLOGY_LOW
    if value < MORPHOLOGY_MIXED_MAX:
        return MORPHOLOGY_MIXED
    return MORPHOLOGY_HIGH


def classify_problem_tags(
    *,
    coverage_gap: Optional[float] = None,
    equity_gap: Optional[float] = None,
    elderly_coverage_gap: Optional[float] = None,
    travel_time_excess_min: Optional[float] = None,
    excluded_land_ratio: Optional[float] = None,
    pool_infeasible: Optional[bool] = None,
) -> List[str]:
    """层3 服务问题标签（可多选）。

    各 gap 为"标准 - 实际"缺口（>0 即存在不足）；travel_time_excess_min 为
    平均出行时间超出标准的分钟数；excluded_land_ratio 为候选格网因用地规则
    被排除的占比（用地紧张程度）；pool_infeasible 为"任务选址不可行"
    （可行候选点为空，与用地紧张程度是两件事）。任何输入缺失（None）→
    不打对应标签——不猜不补；需要审计缺失项时用 classify_problem_tags_detail。
    """
    tags, _missing = _classify_problem_tags_impl(
        coverage_gap=coverage_gap,
        equity_gap=equity_gap,
        elderly_coverage_gap=elderly_coverage_gap,
        travel_time_excess_min=travel_time_excess_min,
        excluded_land_ratio=excluded_land_ratio,
        pool_infeasible=pool_infeasible,
    )
    return tags


def _classify_problem_tags_impl(
    *,
    coverage_gap, equity_gap, elderly_coverage_gap,
    travel_time_excess_min, excluded_land_ratio,
    pool_infeasible=None,
):
    """返回 (tags, missing_inputs)。"""
    tags: List[str] = []
    missing: List[str] = []
    if coverage_gap is None:
        missing.append("coverage_gap")
    elif coverage_gap > 0:
        tags.append(TAG_COVERAGE_GAP)
    if equity_gap is None:
        missing.append("equity_gap")
    elif equity_gap > 0:
        tags.append(TAG_EQUITY_GAP)
    if elderly_coverage_gap is None:
        missing.append("elderly_coverage_gap")
    elif elderly_coverage_gap > 0:
        tags.append(TAG_ELDERLY_GAP)
    if travel_time_excess_min is None:
        missing.append("travel_time_excess_min")
    elif travel_time_excess_min > 0:
        tags.append(TAG_MOBILITY)
    if excluded_land_ratio is not None and excluded_land_ratio >= LAND_CONSTRAINED_RATIO_MIN:
        tags.append(TAG_LAND_CONSTRAINED)
    if pool_infeasible:
        tags.append(TAG_SITE_INFEASIBLE)
    return tags, missing


@dataclass
class StreetScenario:
    """三层分类结果（各层独立保存，禁止互相推断）。"""
    planning_background: str            # 层1：官方分区名；缺 → "unknown"
    morphology: str                     # 层2：low_built / mixed_built / high_built
    problem_tags: List[str] = field(default_factory=list)  # 层3：可多选
    scenario_version: str = SCENARIO_VERSION
    missing_inputs: List[str] = field(default_factory=list)
    # 层1 的跨区组成（街道跨行政区时记录 {district: ratio}），单区街道可空
    district_composition: Dict[str, float] = field(default_factory=dict)


def classify_scenario(
    *,
    isf: Optional[float],
    official_district: str = "",
    coverage_gap: Optional[float] = None,
    equity_gap: Optional[float] = None,
    elderly_coverage_gap: Optional[float] = None,
    travel_time_excess_min: Optional[float] = None,
    excluded_land_ratio: Optional[float] = None,
    pool_infeasible: Optional[bool] = None,
    district_composition: Optional[Dict[str, float]] = None,
) -> StreetScenario:
    """三层分类唯一入口：层1 官方分区原样保存，层2/层3 见各函数说明。"""
    tags, missing = _classify_problem_tags_impl(
        coverage_gap=coverage_gap,
        equity_gap=equity_gap,
        elderly_coverage_gap=elderly_coverage_gap,
        travel_time_excess_min=travel_time_excess_min,
        excluded_land_ratio=excluded_land_ratio,
        pool_infeasible=pool_infeasible,
    )
    return StreetScenario(
        planning_background=official_district or "unknown",
        morphology=classify_morphology(isf=isf),
        problem_tags=tags,
        missing_inputs=missing,
        district_composition=dict(district_composition or {}),
    )
