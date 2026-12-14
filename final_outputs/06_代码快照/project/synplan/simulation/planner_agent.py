"""规划者智能体（项目书仿真层）：四维效益评估 + 方案排序 + 规则引用理由。

输入：闭环三轮（R0/R1/R2）或 W3 三方法方案 + 规则约束审计。
评估：底线管控（硬界违反）/规模总量（n_new 与容量合规）/支撑能力（有效覆盖·出行增益）/
空间品质（基尼·脆弱群体增益）→ 加权综合分（沿用 CDI 权重结构 0.5/0.3/0.2 映射支撑/品质）。
输出：排序 top-3，每条含规则引用（rule_id/条款）与确定性模板理由（LLM 可选增强，mock 保底）。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .. import config
from ..optimization.rule_constraints import RuleConstraints
from .facility_agent import facility_statuses


@dataclass
class PlanAssessment:
    plan_id: str                       # R0 | R1 | R2 | greedy | nsga2 | rules_nsga2
    method: str
    n_new: int
    dim_bottomline: dict = field(default_factory=dict)    # 底线管控
    dim_scale: dict = field(default_factory=dict)         # 规模总量
    dim_support: dict = field(default_factory=dict)       # 支撑能力
    dim_quality: dict = field(default_factory=dict)       # 空间品质
    composite: float = 0.0
    rank: int = 0
    rule_citations: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)


def assess_plan(plan_id: str, method: str, rnd, constraints: RuleConstraints,
                demand_total: float) -> PlanAssessment:
    """对单轮方案做四维效益评估（rnd: LoopRound 或含同名字段的 dict）。"""
    get = rnd.get if isinstance(rnd, dict) else (lambda k, d=None: getattr(rnd, k, d))

    eff_cov = float(get("effective_coverage", 0.0))
    cov = float(get("coverage", 0.0))
    gini = float(get("accessibility_gini", 1.0))
    vul = float(get("vulnerable_coverage", 0.0))
    travel = float(get("travel_min", 999.0))
    overflow = float(get("overflow_ratio", 0.0))
    n_new = int(get("n_new", 0))

    # 底线管控：硬出行界违反 + 约束违反（violation 由优化端写进 fitness 前的检查）
    hard_violation = max(0.0, travel - constraints.max_avg_travel_time) \
        if constraints.travel_time_hard else 0.0
    constraint_violation = constraints.violation(cov, gini, vul,
                                                 avg_travel_time=travel)
    bottomline_ok = hard_violation <= 1e-9 and constraint_violation <= 1e-9

    # 规模总量：容量合规（溢出率反向）+ n_new 相对规模缺口密度
    capacity_compliance = 1.0 - min(overflow, 1.0)

    # 加权综合分（支撑 0.5 / 品质 0.3 / 规模 0.2；底线一票否决）
    support_score = eff_cov * 0.7 + max(0.0, 1.0 - travel / max(constraints.max_avg_travel_time, 1e-9)) * 0.3
    quality_score = (1.0 - min(gini, 1.0)) * 0.5 + vul * 0.5
    scale_score = capacity_compliance
    composite = 0.5 * support_score + 0.3 * quality_score + 0.2 * scale_score
    if not bottomline_ok:
        composite -= 1.0

    # 规则引用（来自约束合并审计）
    citations: list[str] = []
    for a in constraints.audit:
        rid = a.get("rule_id")
        if rid:
            citations.append(f"{a.get('metric')}={a.get('value')}@{rid}")

    reasons: list[str] = []
    reasons.append(
        f"有效覆盖 {eff_cov:.3f}（直线覆盖 {cov:.3f}），溢出率 {overflow:.3f}")
    reasons.append(
        f"可达基尼 {gini:.3f}（阈值 {constraints.max_gini:.2f}）、脆弱群体覆盖 {vul:.3f}")
    if not bottomline_ok:
        reasons.append(
            f"底线违反：出行硬界超 {hard_violation:.2f}min 或规则约束违反 {constraint_violation:.3f}")
    if overflow > config.LOOP_OVERFLOW_TRIGGER:
        reasons.append(
            f"规模维缺口：容量合规率 {capacity_compliance:.3f}（千人标准容量口径）")

    return PlanAssessment(
        plan_id=plan_id, method=method, n_new=n_new,
        dim_bottomline={"hard_travel_violation": round(hard_violation, 4),
                        "constraint_violation": round(constraint_violation, 4),
                        "pass": bottomline_ok},
        dim_scale={"capacity_compliance": round(capacity_compliance, 4),
                   "demand_total": round(demand_total, 1)},
        dim_support={"effective_coverage": round(eff_cov, 4),
                     "coverage_straight": round(cov, 4),
                     "travel_min": round(travel, 2),
                     "support_score": round(support_score, 4)},
        dim_quality={"gini": round(gini, 4),
                     "vulnerable_coverage": round(vul, 4),
                     "quality_score": round(quality_score, 4)},
        composite=round(composite, 4),
        rule_citations=citations,
        reasons=reasons,
    )


def rank_plans(loop_result: dict, constraints: RuleConstraints,
               demand_total: float, top_k: int = 3) -> list[PlanAssessment]:
    """对闭环三轮方案排序（规划者智能体输出）。"""
    assessments: list[PlanAssessment] = []
    for rnd in loop_result["rounds"]:
        assessments.append(assess_plan(rnd.round_id, rnd.method, rnd,
                                       constraints, demand_total))
    # 底线可行优先，其后按综合分
    assessments.sort(key=lambda a: (not a.dim_bottomline["pass"], -a.composite))
    for i, a in enumerate(assessments[:top_k], 1):
        a.rank = i
    return assessments[:top_k]


def planner_report(assessments: list[PlanAssessment]) -> str:
    """确定性模板报告（NL 模板层保底；LLM 增强仅组织语言不改数字）。

    标题由调用方提供（CLI 已含街道/类型行），此处仅输出方案条目。
    """
    lines: list[str] = []
    for a in assessments:
        lines.append(f"### Top{a.rank} {a.plan_id}（{a.method}，新增 {a.n_new} 处）")
        lines.append(f"- 综合效益分：{a.composite:.4f}（支撑 0.5 / 品质 0.3 / 规模 0.2，底线一票否决）")
        for r in a.reasons:
            lines.append(f"- {r}")
        if a.rule_citations:
            lines.append(f"- 规则引用：{'；'.join(a.rule_citations[:4])}")
        lines.append("")
    return "\n".join(lines)


def facility_status_summary(loads, capacities) -> list[dict]:
    """设施智能体状态汇总（open/crowded/saturated 计数 + 明细）。"""
    statuses = facility_statuses(loads, capacities)
    by = {"open": 0, "crowded": 0, "saturated": 0}
    for s in statuses:
        by[s["status"]] = by.get(s["status"], 0) + 1
    return [{"summary": by, "detail": statuses}]


def to_dict(a: PlanAssessment) -> dict:
    return asdict(a)
