"""多标准消歧决策表（计划 §6）。

同指标多标准并存（如小学服务半径 7 条 300~1000m）时的序贯消歧：
  1) 表达式唯一 → unique
  2) authority_level 位阶最高：national > provincial > local > unknown
  3) legal_effect：mandatory > recommended
  4) severity：hard > soft
  5) source_effective_date 新者优先
  6) 仍并列 → 最严格者胜出（下界型取最大下界 / 上界型取最小有限上界）
  7) 语义冲突（同层并列且区间不重叠）→ ambiguous_manual 标注，暂用最严格值继续运行
全程候选留痕，供 knowledge.disambiguation_audit 写入。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .expressions import NumericRange, parse_range
from .dimensions import metric_direction

AUTHORITY_ORDER = {"national": 4, "provincial": 3, "local": 2, "unknown": 1}
LEGAL_ORDER = {"mandatory": 2, "recommended": 1}
SEVERITY_ORDER = {"hard": 2, "soft": 1}


class DisambiguationStrategy:
    UNIQUE = "unique"
    AUTHORITY = "authority_precedence"
    LEGAL = "legal_effect"
    SEVERITY = "severity"
    DATE = "effective_date"
    STRICTEST = "strictest_wins"
    MANUAL = "ambiguous_manual"


@dataclass
class RuleCandidate:
    """一个待消歧候选（来自 rules_runtime_bindings JOIN 源规则）。"""

    rule_id: str
    rule_name: str = ""
    requirement_kind: str = "interval"
    requirement_expr: str = ""
    unit: str = ""
    authority_level: str = "unknown"
    legal_effect: str = "recommended"
    severity: str = "soft"
    effective_date: date | None = None
    source_title: str = ""
    source_clause_id: str = ""
    metric_name: str = ""
    stage: str = ""
    facility_types: tuple = ()
    extra: dict = field(default_factory=dict)

    @property
    def range(self) -> NumericRange | None:
        if self.requirement_kind != "interval":
            return None
        try:
            return parse_range(self.requirement_expr)
        except Exception:
            return None


@dataclass
class DisambiguationResult:
    chosen: RuleCandidate | None
    strategy: str
    remaining: list[RuleCandidate]           # 每一步过滤后的候选集快照
    conflict: bool = False                   # true = ambiguous_manual（仍给出最严格值）
    notes: str = ""


def _rep_value(cand: RuleCandidate, direction: str) -> float | None:
    """候选的代表性数值（严格性比较用）。区间取"严侧"边界；非区间取首个数字。"""
    rng = cand.range
    if rng is not None:
        if direction == "upper":
            return rng.upper                      # 上界型：最小有限上界最严（None=无上界=最松）
        return rng.lower                          # 下界型：最大有限下界最严
    # 非区间（boolean/category/increment）→ 不可比，返回 None（不参与严格性竞争）
    return None


def _interval_stricter(a: RuleCandidate, b: RuleCandidate, direction: str) -> int:
    """比较两候选严格性：1=a 更严 / -1=b 更严 / 0=不可比或等价。"""
    va, vb = _rep_value(a, direction), _rep_value(b, direction)
    if va is None and vb is None:
        return 0
    if va is None:                                # 无界 = 最松
        return -1
    if vb is None:
        return 1
    if direction == "upper":
        return 1 if va < vb else (-1 if va > vb else 0)
    return 1 if va > vb else (-1 if va < vb else 0)


def _has_conflict(candidates: list[RuleCandidate]) -> bool:
    """并列候选间是否存在区间不重叠（语义冲突信号）。"""
    intervals = [c.range for c in candidates if c.range is not None]
    if len(intervals) < 2:
        return False
    for i in range(len(intervals)):
        for j in range(i + 1, len(intervals)):
            a, b = intervals[i], intervals[j]
            a_hi = a.upper if a.upper is not None else float("inf")
            b_hi = b.upper if b.upper is not None else float("inf")
            a_lo = a.lower if a.lower is not None else float("-inf")
            b_lo = b.lower if b.lower is not None else float("-inf")
            if a_lo > b_hi or b_lo > a_hi:
                return True
    return False


def resolve_candidates(
    candidates: list[RuleCandidate],
    metric_name: str = "",
    stage: str = "",
) -> DisambiguationResult:
    """序贯消歧（计划 §6 决策表）。调用前已完成 stage/metric/scope 过滤。"""
    if not candidates:
        return DisambiguationResult(None, DisambiguationStrategy.MANUAL, [], notes="无候选")

    working = list(candidates)
    snapshots: list[tuple[str, list[RuleCandidate]]] = [("input", list(working))]

    # 1) 表达式唯一
    exprs = {(c.requirement_kind, c.requirement_expr) for c in working}
    if len(exprs) == 1:
        return DisambiguationResult(working[0], DisambiguationStrategy.UNIQUE, snapshots)

    def narrow(key, label, reverse=True, value_of=None):
        nonlocal working
        if value_of is None:
            value_of = key
        best = max((value_of(c) for c in working), default=None)
        if best is None:
            return False
        subset = [c for c in working if value_of(c) == best]
        if len(subset) < len(working) and subset:
            working = subset
            snapshots.append((label, list(working)))
            return True
        return False

    # 2) authority_level
    if narrow(
        None,
        DisambiguationStrategy.AUTHORITY,
        value_of=lambda c: AUTHORITY_ORDER.get((c.authority_level or "unknown").lower(), 1),
    ):
        if len({(c.requirement_kind, c.requirement_expr) for c in working}) == 1:
            return DisambiguationResult(working[0], DisambiguationStrategy.AUTHORITY, snapshots)

    # 3) legal_effect
    if narrow(
        None,
        DisambiguationStrategy.LEGAL,
        value_of=lambda c: LEGAL_ORDER.get((c.legal_effect or "recommended").lower(), 1),
    ):
        if len({(c.requirement_kind, c.requirement_expr) for c in working}) == 1:
            return DisambiguationResult(working[0], DisambiguationStrategy.LEGAL, snapshots)

    # 4) severity
    if narrow(
        None,
        DisambiguationStrategy.SEVERITY,
        value_of=lambda c: SEVERITY_ORDER.get((c.severity or "soft").lower(), 1),
    ):
        if len({(c.requirement_kind, c.requirement_expr) for c in working}) == 1:
            return DisambiguationResult(working[0], DisambiguationStrategy.SEVERITY, snapshots)

    # 5) 发布日期新者优先（存在多个不同日期时才启用）
    dated = [c for c in working if c.effective_date is not None]
    dates = {c.effective_date for c in dated}
    if len(dates) > 1:
        newest = max(dates)
        subset = [c for c in working if c.effective_date == newest]
        if 0 < len(subset) < len(working):
            working = subset
            snapshots.append((DisambiguationStrategy.DATE, list(working)))
            if len({(c.requirement_kind, c.requirement_expr) for c in working}) == 1:
                return DisambiguationResult(working[0], DisambiguationStrategy.DATE, snapshots)

    # 6) 最严格者胜出（按指标方向）；同层候选区间不重叠 → 语义冲突标注
    direction = metric_direction(metric_name)
    best = None
    for c in working:
        if best is None or _interval_stricter(c, best, direction) == 1:
            best = c
    conflict = _has_conflict(working)
    strategy = DisambiguationStrategy.MANUAL if conflict else DisambiguationStrategy.STRICTEST
    peers = [
        c
        for c in working
        if _interval_stricter(c, best, direction) == 0
        and _interval_stricter(best, c, direction) == 0
    ]
    snapshots.append((strategy, peers))
    notes = f"direction={direction}; 最严格={best.requirement_expr}; 同层候选 {len(working)} 条; 冲突={conflict}"
    return DisambiguationResult(best, strategy, snapshots, conflict=conflict, notes=notes)
