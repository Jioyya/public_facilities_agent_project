"""P4 结构化反思（PLAN.md §P4）：替代旧的单行文本反思。

五字段结构：预期变化、实际变化、证据引用、失败原因、下一次调整。
反思对象为一次动作（提案/工具轮/协商动作）与其评价结果，全部字段必须落到
具体证据（工具事件 / EvaluationResult），拿不到证据就如实写"缺失"，不编造。
"""
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


@dataclass
class StructuredReflection:
    """一次动作后的结构化反思记录。"""
    expected_change: str                 # 预期变化（动作提交时的预期指标/状态）
    actual_change: str                   # 实际变化（评价结果中观测到的变化）
    evidence_refs: List[str] = field(default_factory=list)   # 证据引用（工具事件/违规 rule_id/指标名）
    failure_reason: Optional[str] = None                     # 失败原因（无失败则 None）
    next_adjustment: str = ""            # 下一次调整（可执行的方向，不是空话）

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def reflect_on_evaluation(result: Any) -> str:
    """兼容旧签名：EvaluationResult → 单行反思文本（旧调用方仍可用）。"""
    hard = getattr(result, "hard_violations", None) or []
    soft = getattr(result, "soft_violations", None) or []
    if hard:
        return f"hard constraints violated: {len(hard)}; request reoptimization"
    if soft:
        return f"soft constraints violated: {len(soft)}; adjust weights or thresholds"
    return "scenario satisfies approved constraints; compare stakeholder preferences"


def build_structured_reflection(
    expected: Optional[Dict[str, float]] = None,
    actual: Optional[Dict[str, float]] = None,
    evaluation: Any = None,
    tool_events: Optional[List[Dict[str, Any]]] = None,
    agent_name: str = "",
) -> StructuredReflection:
    """从动作预期与评价结果构建五字段反思。

    - expected/actual: {metric: value}（预期 vs 实际指标，缺失即"未提供"）；
    - evaluation: EvaluationResult（硬/软违规作为证据与失败原因）；
    - tool_events: run_with_tools 的工具事件（引用工具名与参数摘要作证据）。
    """
    expected = expected or {}
    actual = actual or {}
    evidence: List[str] = []
    failure_reason: Optional[str] = None

    for ev in (tool_events or []):
        evidence.append(f"tool:{ev.get('tool', '')}({str(ev.get('arguments', ''))[:80]})")

    hard = getattr(evaluation, "hard_violations", None) or []
    soft = getattr(evaluation, "soft_violations", None) or []
    for v in hard:
        evidence.append(f"hard_violation:{getattr(v, 'rule_id', '?')}")
    for v in soft:
        evidence.append(f"soft_violation:{getattr(v, 'rule_id', '?')}")

    if hard:
        failure_reason = f"硬约束违规 {len(hard)} 项（{', '.join(evidence[-len(hard):])}）——方案不可接受，需重新选址或收缩诉求"
    elif soft:
        registry = getattr(evaluation, "soft_penalty_registry", {}) or {}
        failure_reason = (
            f"软约束违规 {len(soft)} 项（罚项 {registry}）——方向可接受但代价待协商"
        )

    # 预期 vs 实际的逐指标对比（共同指标才可比，缺失如实标注）
    diff_lines = []
    for metric in sorted(set(expected) | set(actual)):
        e = expected.get(metric)
        a = actual.get(metric)
        if e is None:
            diff_lines.append(f"{metric}: 预期未提供, 实际={a}")
        elif a is None:
            diff_lines.append(f"{metric}: 预期={e}, 实际未评（数据不足，不作对比）")
        else:
            arrow = "达标" if _is_ok(metric, e, a) else "未达"
            diff_lines.append(f"{metric}: 预期={e} 实际={a} ({arrow})")
    actual_text = "; ".join(diff_lines) if diff_lines else "未提供可对比指标"

    next_adjustment = _derive_next_adjustment(hard, soft, expected, actual, agent_name)

    return StructuredReflection(
        expected_change="; ".join(f"{k}→{v}" for k, v in sorted(expected.items())) or "未声明预期",
        actual_change=actual_text,
        evidence_refs=evidence,
        failure_reason=failure_reason,
        next_adjustment=next_adjustment,
    )


def _is_ok(metric: str, expected: float, actual: float) -> bool:
    """指标方向：gini/avg_travel_time 越低越好，其余越高越好；达标=实际不劣于预期。"""
    if metric in ("gini", "avg_travel_time"):
        return actual <= expected + 1e-9
    return actual >= expected - 1e-9


def _derive_next_adjustment(
    hard: List[Any],
    soft: List[Any],
    expected: Dict[str, float],
    actual: Dict[str, float],
    agent_name: str,
) -> str:
    """根据失败模式推导下一次调整方向（确定性规则，不诉诸 LLM 猜测）。"""
    if hard:
        return "放弃当前选址组合：提交调整动作（建议位置替换或请求受控空间搜索），保持硬约束边界不变"
    if soft:
        return "保留方案方向，就软违规项（罚项对应规则）进入协商：让步幅度需附带证据"
    gaps = [m for m, e in expected.items() if m in actual and not _is_ok(m, e, actual[m])]
    if gaps:
        return f"指标 {gaps} 未达预期：下次提案围绕这些指标收紧权重或追加约束，引用本次评价作证据"
    return "当前方案各方证据充分：可进入比较/重排或接受"
