"""agents/negotiation.py — P5 结构化协商（PLAN.md §P5）。

用确定性流程替换旧 gap-ratio 启发式与逐指标中位数聚合：
1. validate_actions: 校验证据、参数范围、方案版本、硬约束边界；非法动作拒绝并留痕；
2. build_adjustment_packages: 相容动作合并，冲突动作分别形成有限数量调整包；
3. evaluate_packages: 各调整包在同一方案档案上重排（或受预算约束试算），
   先排除硬约束违规，再比较各方接受情况；并列用冻结任务效用+稳定方案标识排序。

边界纪律：
- Agent 不能修改新增数量、永久删除合法候选全集、放松政策硬约束（FORBIDDEN_OPERATIONS）；
- 保存未采纳动作及原因（rejections），不用中位数掩盖冲突；
- 政策目标与搜索发现的可达水平分别保存（policy_baselines / reachable_levels）。
"""
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from trade_off.legacy_four_agent.agents.action_schema import FORBIDDEN_OPERATIONS, StructuredAction, StructuredActionType

NEGOTIATION_PROTOCOL_VERSION = "v2.0-structured"

# 知名指标方向：True=下界指标（>=），False=上界指标（<=）
_METRIC_IS_LOWER = {
    "coverage": True,
    "elderly_coverage": True,
    "gini": False,
    "avg_travel_time": False,
}

_MAX_PACKAGES = 4  # 单轮调整包上限（冲突动作不无限枚举）


@dataclass
class ValidationContext:
    """动作校验上下文（由协议层构造）。"""
    current_version: int = 0
    policy_baselines: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    # {metric: {"operator": ">="|"<=", "value": float}}——政策硬基线，动作不得放松
    blackboard: Any = None                       # 证据检索（evidence 方法）
    spatial_search_remaining: int = 0            # 受控搜索剩余预算
    n_new: int = 0                               # 新增设施数（动作不得修改）


@dataclass
class ActionRejection:
    """被拒绝动作留痕。"""
    action: Dict[str, Any]
    reason: str

    def to_dict(self) -> Dict[str, Any]:
        return {"action": self.action, "reason": self.reason}


@dataclass
class AdjustmentPackage:
    """调整包：一组相容动作合并成的候选调整方案。"""
    package_id: str
    actions: List[StructuredAction] = field(default_factory=list)
    description: str = ""
    merged_weights: Dict[str, float] = field(default_factory=dict)
    merged_soft_targets: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    site_replacement: Dict[str, Any] = field(default_factory=dict)
    request_reoptimization: bool = False
    # 评估结果
    hard_feasible: Optional[bool] = None
    acceptance: Dict[str, str] = field(default_factory=dict)   # agent_id → accept/reject
    utility: Optional[float] = None
    rank: Optional[int] = None
    # 评估中被跳过的未评价方案（缺评价 ≠ 合规——不参与包评估，如实留痕）
    skipped_unverified_plans: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "package_id": self.package_id,
            "actions": [a.to_dict() for a in self.actions],
            "description": self.description,
            "merged_weights": self.merged_weights,
            "merged_soft_targets": self.merged_soft_targets,
            "site_replacement": self.site_replacement,
            "request_reoptimization": self.request_reoptimization,
            "hard_feasible": self.hard_feasible,
            "acceptance": self.acceptance,
            "utility": self.utility,
            "rank": self.rank,
            "skipped_unverified_plans": list(self.skipped_unverified_plans),
        }


# ===== 1. 动作校验 =====

def validate_actions(actions: List[StructuredAction], ctx: ValidationContext) -> Tuple[List[StructuredAction], List[ActionRejection]]:
    """校验全部动作，返回 (合法动作, 拒绝留痕)。非法动作不影响其他动作。"""
    valid: List[StructuredAction] = []
    rejections: List[ActionRejection] = []
    for action in actions:
        reason = _validate_one(action, ctx)
        if reason:
            rejections.append(ActionRejection(action=action.to_dict(), reason=reason))
        else:
            valid.append(action)
    return valid, rejections


def _validate_one(action: StructuredAction, ctx: ValidationContext) -> Optional[str]:
    if not isinstance(action.action_type, StructuredActionType) or not action.agent_id:
        return "动作类型未知或缺少 agent_id"
    # 证据校验：动作必须引用黑板中存在的证据（弃权/纯文本不参与约束更新）
    if action.action_type != StructuredActionType.ACCEPT and ctx.blackboard is not None:
        if not action.evidence_id:
            return "缺少证据引用（evidence_id）——普通文本表态不参与约束更新"
        if ctx.blackboard.evidence(action.evidence_id) is None:
            return f"证据不存在或已失效: {action.evidence_id}"
    # 版本校验：针对过期方案版本的动作拒绝（要求重新提交）
    if action.version != ctx.current_version:
        return f"方案版本过期: 动作针对 v{action.version}，当前 v{ctx.current_version}"

    if action.action_type == StructuredActionType.MODIFY_SOFT_TARGET:
        return _validate_soft_target(action.soft_target, ctx)
    if action.action_type == StructuredActionType.MODIFY_PREFERENCE:
        return _validate_weights(action.preference_weights)
    if action.action_type == StructuredActionType.SUGGEST_SITE_REPLACEMENT:
        return _validate_site_replacement(action.site_replacement, ctx)
    if action.action_type == StructuredActionType.REQUEST_REOPTIMIZATION:
        if ctx.spatial_search_remaining <= 0:
            return "受控空间搜索预算已耗尽——请求重新优化被拒（可改为重排已有方案）"
    return None


def _validate_soft_target(soft_target: Dict[str, Any], ctx: ValidationContext) -> Optional[str]:
    if not soft_target:
        return "modify_soft_target 缺少 soft_target 内容"
    for metric, spec in soft_target.items():
        if metric not in _METRIC_IS_LOWER:
            return f"未知指标: {metric}"
        op = str((spec or {}).get("operator", ""))
        if op not in (">=", "<="):
            return f"软目标 {metric} 操作符非法: {op!r}（仅 >= / <=）"
        try:
            value = float((spec or {}).get("value"))
        except (TypeError, ValueError):
            return f"软目标 {metric} 值非法: {spec.get('value')!r}"
        # 硬约束边界：软目标不得放松政策硬基线（FORBIDDEN: relax_hard_constraint）
        baseline = (ctx.policy_baselines or {}).get(metric)
        if baseline:
            b_op, b_val = baseline.get("operator"), float(baseline.get("value"))
            if b_op == ">=" and value < b_val:
                return f"软目标 {metric}>={value} 放松了政策硬基线 >={b_val}（禁止）"
            if b_op == "<=" and value > b_val:
                return f"软目标 {metric}<={value} 放松了政策硬基线 <={b_val}（禁止）"
        # 比率类范围
        if metric in ("coverage", "elderly_coverage", "gini") and not (0.0 <= value <= 1.0):
            return f"软目标 {metric}={value} 超出 [0,1]"
        if metric == "avg_travel_time" and value <= 0:
            return f"软目标 avg_travel_time={value} 必须 > 0"
    return None


def _validate_weights(weights: Dict[str, Any]) -> Optional[str]:
    if not weights:
        return "modify_preference 缺少 preference_weights"
    clean: Dict[str, float] = {}
    for k, v in weights.items():
        if k not in ("coverage", "elderly_coverage", "gini"):
            return f"未知权重维度: {k}"
        try:
            fv = float(v)
        except (TypeError, ValueError):
            return f"权重 {k}={v!r} 不是数值"
        if fv < 0 or fv != fv or fv in (float("inf"), float("-inf")):
            return f"权重 {k}={fv} 非法（须非负有限）"
        clean[k] = fv
    if sum(clean.values()) <= 0:
        return "权重之和必须 > 0"
    return None


def _validate_site_replacement(replacement: Dict[str, Any], ctx: ValidationContext) -> Optional[str]:
    if not replacement:
        return "suggest_site_replacement 缺少 site_replacement"
    if "remove_index" not in replacement or "add_site" not in replacement:
        return "位置替换必须 1:1（remove_index + add_site）——不允许修改新增数量"
    add = replacement.get("add_site") or {}
    try:
        lon, lat = float(add.get("lon")), float(add.get("lat"))
    except (TypeError, ValueError):
        return f"add_site 坐标非法: {add!r}"
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        return f"add_site 坐标超出经纬度范围: ({lon}, {lat})"
    try:
        idx = int(replacement.get("remove_index"))
    except (TypeError, ValueError):
        return f"remove_index 非法: {replacement.get('remove_index')!r}"
    if idx < 0:
        return f"remove_index 非法: {idx}"
    return None


# ===== 2. 调整包构建 =====

def build_adjustment_packages(valid_actions: List[StructuredAction]) -> List[AdjustmentPackage]:
    """相容动作合并；冲突动作分别成包。

    - ACCEPT 动作不产生调整（记录进 consensus 侧）；
    - 同指标同方向的修改相容（取更严格值）；不同指标之间相容可合并；
    - 同指标冲突方向 / 不同的位置替换 → 分属不同包；
    - 包数量上限 _MAX_PACKAGES（超出按 agent 顺序截断，留痕在 rejections 之外由调用方记录）。
    """
    packages: List[AdjustmentPackage] = []
    modifiable = [a for a in valid_actions
                  if a.action_type in (StructuredActionType.MODIFY_SOFT_TARGET,
                                       StructuredActionType.MODIFY_PREFERENCE,
                                       StructuredActionType.SUGGEST_SITE_REPLACEMENT,
                                       StructuredActionType.REQUEST_REOPTIMIZATION)]
    if not modifiable:
        return packages

    # 贪心相容分组：按 agent 顺序，把与现有组无冲突的动作并入该组，冲突则新开组
    groups: List[List[StructuredAction]] = []
    for action in modifiable:
        placed = False
        for group in groups:
            if _compatible_with_group(action, group):
                group.append(action)
                placed = True
                break
        if not placed:
            groups.append([action])
        if len(groups) >= _MAX_PACKAGES:
            break

    for i, group in enumerate(groups, 1):
        packages.append(_merge_group(group, f"pkg_{i}"))
    return packages


def _conflict(a: StructuredAction, b: StructuredAction) -> bool:
    """两个修改动作是否冲突（不可并入同一包）。"""
    if a.action_type == StructuredActionType.REQUEST_REOPTIMIZATION or \
       b.action_type == StructuredActionType.REQUEST_REOPTIMIZATION:
        # 重新优化请求与其余调整相互排斥（预算敏感，各自独立试算）
        return a.action_type != b.action_type
    if a.action_type == StructuredActionType.SUGGEST_SITE_REPLACEMENT or \
       b.action_type == StructuredActionType.SUGGEST_SITE_REPLACEMENT:
        if a.action_type != b.action_type:
            return True  # 位置替换不与其他调整合并（一个包一个布局）
        # 两个不同的位置替换互斥（同一布局槽位只有一个胜者，不中位数调和）
        return a.site_replacement != b.site_replacement
    if a.action_type == StructuredActionType.MODIFY_SOFT_TARGET and \
       b.action_type == StructuredActionType.MODIFY_SOFT_TARGET:
        for metric in set(a.soft_target) & set(b.soft_target):
            dir_a = str(a.soft_target[metric].get("operator"))
            dir_b = str(b.soft_target[metric].get("operator"))
            if dir_a != dir_b:
                return True  # 同指标相反方向=真冲突（不中位数调和）
    if a.action_type == StructuredActionType.MODIFY_PREFERENCE and \
       b.action_type == StructuredActionType.MODIFY_PREFERENCE:
        return False  # 权重差异不冲突——由评估排序裁决（多包并行亦可）
    return False


def _compatible_with_group(action: StructuredAction, group: List[StructuredAction]) -> bool:
    return all(not _conflict(action, member) for member in group)


def _merge_group(group: List[StructuredAction], package_id: str) -> AdjustmentPackage:
    """把相容动作组合并为一个调整包（同指标取更严格值，权重归一化取平均偏置方向）。"""
    from trade_off.legacy_four_agent.shared.common.decision import normalized_weights
    merged_targets: Dict[str, Dict[str, Any]] = {}
    weight_signals: Dict[str, List[float]] = {}
    replacement: Dict[str, Any] = {}
    reopt = False
    for action in group:
        if action.action_type == StructuredActionType.MODIFY_SOFT_TARGET:
            for metric, spec in action.soft_target.items():
                op, value = str(spec.get("operator")), float(spec.get("value"))
                if metric in merged_targets:
                    old = float(merged_targets[metric]["value"])
                    value = max(old, value) if op == ">=" else min(old, value)  # 更严格者生效
                merged_targets[metric] = {"operator": op, "value": value}
        elif action.action_type == StructuredActionType.MODIFY_PREFERENCE:
            for k, v in action.preference_weights.items():
                weight_signals.setdefault(k, []).append(float(v))
        elif action.action_type == StructuredActionType.SUGGEST_SITE_REPLACEMENT:
            replacement = dict(action.site_replacement)
        elif action.action_type == StructuredActionType.REQUEST_REOPTIMIZATION:
            reopt = True
    merged_weights = {}
    if weight_signals:
        raw = {k: sum(v) / len(v) for k, v in weight_signals.items()}  # 同向偏好取均值（非冲突）
        merged_weights = normalized_weights(raw)
    agent_ids = "、".join(dict.fromkeys(a.agent_id for a in group))
    return AdjustmentPackage(
        package_id=package_id,
        actions=list(group),
        description=f"调整包 {package_id}（{agent_ids}）",
        merged_weights=merged_weights,
        merged_soft_targets=merged_targets,
        site_replacement=replacement,
        request_reoptimization=reopt,
    )


# ===== 3. 调整包评估 =====

def evaluate_packages(
    packages: List[AdjustmentPackage],
    archive_plans: List[Dict[str, Any]],
    frozen_weights: Dict[str, float],
    acceptance_fn: Optional[Callable[[AdjustmentPackage, Dict[str, Any]], Dict[str, str]]] = None,
) -> List[AdjustmentPackage]:
    """在同一方案档案上评估各调整包，返回排序后的包列表（rank 字段）。

    - archive_plans: [{"plan_id", "metrics": {coverage,gini,elderly_coverage}, "evaluation": {...}}]
      （评估结果必须来自真实评价，方案档案按 plan_id 稳定排序作并列裁决）；
    - frozen_weights: 冻结任务效用权重（评估开始前固定，不随包内偏好漂移）；
    - acceptance_fn: 可选回调——模拟各方对新包的接受情况（真实运行由协议层用 Agent 评价填充）。

    排序：先排除硬约束违规；再按接受数、冻结效用降序；并列用稳定 plan 标识。
    """
    from trade_off.legacy_four_agent.shared.common.decision import weighted_utility
    from trade_off.legacy_four_agent.shared.common.core_types import Metrics

    for pkg in packages:
        # 硬约束可行性与效用：在档案 plan 上按包的软目标/权重过滤后取最优
        best: Optional[Tuple[float, str, Dict[str, Any]]] = None
        hard_feasible_found = False
        skipped_unverified: List[str] = []
        for plan in sorted(archive_plans, key=lambda p: str(p.get("plan_id"))):
            evaluation = plan.get("evaluation") or {}
            if "hard_violation_count" not in evaluation:
                # P3：缺评价 ≠ 合规——未评价方案不参与包评估（缺失应暴露，
                # 不把违规数量默认成 0 掩盖；也不现场补评价花引擎成本掩盖登记缺陷）
                skipped_unverified.append(str(plan.get("plan_id")))
                continue
            hard = int(evaluation.get("hard_violation_count") or 0)
            metrics = plan.get("metrics") or {}
            if not metrics:
                continue
            m = Metrics(
                coverage=float(metrics.get("coverage", 0.0)),
                accessibility_gini=float(metrics.get("gini", 0.0)),
                elderly_coverage=float(metrics.get("elderly_coverage", 0.0)),
                avg_travel_time=float(metrics.get("avg_travel_time", 0.0)),
            )
            u = float(weighted_utility(m, frozen_weights))
            soft_ok = _satisfies_soft_targets(m, pkg.merged_soft_targets)
            if hard == 0 and soft_ok:
                hard_feasible_found = True
                if best is None or u > best[0]:
                    best = (u, str(plan.get("plan_id")), plan)
        pkg.hard_feasible = hard_feasible_found
        pkg.utility = None if best is None else round(best[0], 6)
        pkg.skipped_unverified_plans = skipped_unverified
        if acceptance_fn is not None:
            pkg.acceptance = dict(acceptance_fn(pkg, best[2] if best else {}))

    def _sort_key(pkg: AdjustmentPackage):
        accepts = sum(1 for v in pkg.acceptance.values() if v == "accept")
        # 硬可行优先 → 接受数 → 冻结效用 → 稳定标识
        return (0 if pkg.hard_feasible else 1,
                -accepts,
                -(pkg.utility if pkg.utility is not None else float("-inf")),
                pkg.package_id)

    ranked = sorted(packages, key=_sort_key)
    for i, pkg in enumerate(ranked, 1):
        pkg.rank = i
    return ranked


def _satisfies_soft_targets(metrics: Any, soft_targets: Dict[str, Dict[str, Any]]) -> bool:
    for metric, spec in (soft_targets or {}).items():
        value = getattr(metrics, metric, None)
        if value is None:
            return False
        value = float(value)
        if str(spec.get("operator")) == ">=" and value < float(spec.get("value")) - 1e-9:
            return False
        if str(spec.get("operator")) == "<=" and value > float(spec.get("value")) + 1e-9:
            return False
    return True


def termination_check(
    round_index: int,
    max_rounds: int,
    all_accepted: bool,
    no_effective_change_streak: int,
) -> Tuple[bool, str]:
    """终止条件：全部接受 ∨ 连续两轮无有效变化 ∨ 预算耗尽（轮数上限）。"""
    if all_accepted:
        return True, "全部接受（共识）"
    if no_effective_change_streak >= 2:
        return True, f"连续 {no_effective_change_streak} 轮无有效变化"
    if round_index >= max_rounds:
        return True, "预算耗尽（轮数上限）"
    return False, ""
