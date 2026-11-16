"""P2 候选评分（从 spatial_engine._build_candidate_pool 抽出，PLAN.md §P2d）。

与旧实现的差异（边界纪律）：
- **删除规划常识加分**：_LAND_TYPE_PLANNING_BONUS（居住/商业…加减分）与
  "3km 内距现有设施越近越好"加成不是规则库内容——同类偏好应由
  rules_priorities（optimization_effect='candidate_bonus'）经审核后生效；
- **删除 except:pass**：rules_candidate_scoring 读取失败直接抛错，不静默按 0 分继续；
- 评分归因：soft罚项与规则评分各自返回，供 decision_trace 记录来源。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

# rules_candidate_scoring.score_dimension → 候选点属性
_DIMENSION_FIELDS = {
    "population_density": "density",
    "elderly_density": "elderly_ratio",
    "service_gap": "service_gap",
    "land_suitability": "land_suitability",
    "distance_to_transit": "dist_transit_m",
}


class CandidateScoringError(RuntimeError):
    """候选评分规则读取/应用失败——fail-fast，不静默降级。"""


def load_candidate_scoring_rules(client, scenario: str = "") -> List[Dict[str, Any]]:
    """按场景加载已启用的候选评分规则。

    scenario 取 morphology 四值（""/low_built/mixed_built/high_built）；
    applicable_scenario 为空/"all"/NULL 的规则视为通用规则恒适用。
    """
    rows = client.query(
        "SELECT score_dimension, score_weight, score_direction, applicable_scenario "
        "FROM rules_candidate_scoring WHERE active = TRUE "
        "AND (applicable_scenario IN ('', 'all', %s) OR applicable_scenario IS NULL)",
        (scenario,),
    )
    return list(rows or [])


def rule_score(candidate: Dict[str, Any], scoring_rules: List[Dict[str, Any]]) -> float:
    """按已启用评分规则累计。

    距离类维度（distance_to_transit 等）先换算成接近度 1/(1+d/1000) ∈ (0,1]，
    接近度本身已内建"越小越好"方向，**恒按加法累计**，不再二次受
    score_direction 减法影响（否则越近罚分越重，方向反转）；score_direction
    对距离维度仅作展示。其余维度沿用声明方向直接累加原始值。

    距离类因子缺失时抛错（不按 0 分继续）——因子缺失应走适宜性
    "未完成规则评价"路径，而不是伪装成中性值。
    """
    score = 0.0
    for sr in scoring_rules:
        dim = sr["score_dimension"]
        field = _DIMENSION_FIELDS.get(dim)
        if field is None:
            continue
        if field not in candidate or candidate[field] is None:
            raise CandidateScoringError(
                f"评分维度 {dim} 缺少候选点字段 {field}——请先完成适宜性因子提取"
            )
        weight = float(sr["score_weight"] or 0)
        value = float(candidate[field])
        if field.endswith("_m") or dim == "distance_to_transit":
            # 距离类：换算接近度后恒加（方向已内建，见 docstring）
            value = 1.0 / (1.0 + value / 1000.0)
            score += value * weight
        elif (sr["score_direction"] or "higher_better") == "higher_better":
            score += value * weight
        else:
            score -= value * weight
    return score


def pre_score(
    *,
    density: float,
    elderly_ratio: float,
    min_dist_km: float,
    service_gap: float,
    land_suitability: float,
    compliance_penalty: float,
    priority_bonus: float,
    soft_rule_score: float,
    soft_rule_weight: float = 0.1,
) -> float:
    """候选预排序分（口径与 v4.x 一致；规划常识加分已删除，由规则库承担）。

    soft_rule_weight 固定 0.1（规则评分占 10%，避免过度影响预排序）。
    """
    return (
        density
        * (1 + elderly_ratio)
        * (1 + min_dist_km / 10)
        * (1 + service_gap)
        * land_suitability
        - compliance_penalty
        + priority_bonus
        + soft_rule_score * soft_rule_weight
    )
