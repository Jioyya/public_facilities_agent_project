"""
trade_off/types.py - 核心数据结构定义
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Literal
from enum import Enum

class ValuePosition(str, Enum):
    EFFICIENCY = "efficiency"
    EQUITY = "equity"
    VULNERABLE = "vulnerable"
    NORMATIVE = "normative"
    MEDIATOR = "mediator"

class ScenarioType(str, Enum):
    URBAN_CORE = "urban_core"
    AGING = "aging"
    PERI_URBAN = "peri_urban"
    HIGH_DENSITY = "high_density"

@dataclass
class Facility:
    name: str; lon: float; lat: float; ftype: str = "community_health"

@dataclass
class Constraint:
    metric: str; operator: str; value: float; rationale: str = ""
    # P1: 批评硬化标记——被交叉批评驱动调整的约束，在R4放松时不参与放松
    hardened_by_critique: bool = False
    sources: list = field(default_factory=list)

@dataclass
class ConstraintSet:
    constraints: list = field(default_factory=list)
    priority_areas: list = field(default_factory=list)
    objective_weights: dict = field(default_factory=dict)
    guidance_metadata: dict = field(default_factory=dict)
    random_seed: Optional[int] = None
    # P0-4: 控制 engine 是否执行规则库候选池过滤 / 完整规则合并
    use_approved_rules: bool = False
    skip_rule_merge: bool = False
    objective_weights_final: bool = False
    runtime_options: dict = field(default_factory=dict)
    applied_critique_ids: list = field(default_factory=list)

@dataclass
class Metrics:
    coverage: float = 0.0; gini: float = 0.0
    elderly_coverage: float = 0.0; avg_travel_time: float = 0.0
    accessibility_gini: Optional[float] = None
    travel_time_gini: Optional[float] = None

    def __post_init__(self):
        """旧 gini 字段兼容映射到主公平指标 accessibility_gini。"""
        if self.accessibility_gini is None:
            self.accessibility_gini = float(self.gini)
        else:
            self.gini = float(self.accessibility_gini)
        if self.travel_time_gini is None:
            self.travel_time_gini = 0.0

@dataclass
class Proposal:
    agent_name: str; constraints: ConstraintSet = field(default_factory=ConstraintSet)
    expected_metrics: Metrics = field(default_factory=Metrics); rationale: str = ""
    adjustment_response: dict = field(default_factory=dict)

@dataclass 
class Evidence:
    metric_name: str; metric_value: float; reference_value: float = 0.0
    description: str = ""

@dataclass
class Critique:
    source: str; target: str; content: str
    evidence: Evidence = None; severity: str = "medium"
    reasoning: str = ""
    # v5.8: LLM自判定的批评类型和目标指标（优先于关键词匹配和启发式推断）
    auto_classification: str = None  # value_neglect / constraint_tighten / other
    auto_target_metric: str = None  # coverage / gini / elderly_coverage / avg_travel_time

@dataclass
class Scenario:
    name: str; facilities: list = field(default_factory=list)
    metrics: Metrics = field(default_factory=Metrics); value_tradeoff: str = ""

@dataclass
class NegotiationRound:
    round_num: int; round_type: str
    proposals: dict = field(default_factory=dict)
    critiques: list = field(default_factory=list)

@dataclass
class TaskConfig:
    task_id: str; district: str; facility_type: str; n_new: int
    scenario: str = "urban_core"; existing_facilities: int = 0
    coverage_rate: float = 0.5; gini: float = 0.4; elderly_ratio: float = 0.2
    selection_role: str = ""; cluster_id: int = 0
    selection_version: str = ""; n_new_basis: str = "demand_matched"
    random_seed: int = 42
    # v5.7: 场景自适应所需字段
    marginal_coverage_reference: float = 0.1  # 单站点边际覆盖率
    candidate_count: int = 30  # 候选池预期数量


# ==================== v5.9-v13r: 统一Proposal序列化/反序列化 ====================
# 确保Critique与NoCritique共享完全一致的R1初始提案（包含所有元数据）

def serialize_constraint(c: Constraint) -> dict:
    """序列化单个Constraint，包含所有元数据字段，value和sources使用JSON安全转换。"""
    return {
        "metric": c.metric,
        "operator": c.operator,
        "value": _json_safe(c.value, strict=True),
        "rationale": c.rationale,
        "hardened_by_critique": c.hardened_by_critique,
        "sources": _json_safe(list(c.sources or []), strict=True),
    }


def _safe_number(value):
    """v5.9-v13t: 安全数值转换，保持原有数值类型（int保持int，float保持float），避免hash不一致。
    bool不转换（bool是int子类，但语义不同）。字符串尝试转float。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value  # 保持原有类型，不强制转float
    if isinstance(value, str):
        try:
            return float(value)
        except (ValueError, TypeError):
            return value
    return value


def _required_finite_float(value, field, min_val=None, max_val=None):
    """v5.9-v14: 必需指标严格验证，非有限或越界抛出异常，不静默转0。"""
    import math
    if value is None:
        raise ValueError(f"{field} is required, got None")
    try:
        result = float(value)
    except (TypeError, ValueError) as e:
        raise ValueError(f"{field} must be numeric, got {value!r}: {e}")
    if not math.isfinite(result):
        raise ValueError(f"{field} must be finite, got {value}")
    if min_val is not None and result < min_val:
        raise ValueError(f"{field}={result} below min {min_val}")
    if max_val is not None and result > max_val:
        raise ValueError(f"{field}={result} above max {max_val}")
    return result


def _optional_finite_float(value, default=None):
    """v5.9-v14: 可选指标安全转换，None/非有限返回default。"""
    import math
    if value is None:
        return default
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(result):
        return default
    return result


def _json_safe(value, *, strict=False):
    """v5.9-v13u: 递归转换为JSON可序列化类型。strict模式下未知类型抛出TypeError。"""
    import datetime
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        import math
        if not math.isfinite(value):
            if strict:
                raise ValueError(f"non-finite value in proposal serialization: {value}")
            return None
        return value
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return [_json_safe(v, strict=strict) for v in value]
    if isinstance(value, dict):
        # v5.9-v14: strict模式下要求键原本就是字符串，避免1和"1"碰撞
        if strict and any(not isinstance(k, str) for k in value):
            raise TypeError(f"dict keys must be strings in strict mode, got types: {[type(k).__name__ for k in value]}")
        return {str(k): _json_safe(v, strict=strict) for k, v in value.items()}
    # NumPy标量/数组：递归处理，确保非有限值被strict模式捕获
    try:
        import numpy as np
        if isinstance(value, np.generic):
            return _json_safe(value.item(), strict=strict)
        if isinstance(value, np.ndarray):
            return _json_safe(value.tolist(), strict=strict)
    except ImportError:
        pass
    # datetime
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    # strict模式：未知类型抛出异常，避免"hash通过但对象语义变化"
    if strict:
        raise TypeError(f"unsupported proposal metadata type: {type(value).__name__}")
    # 非strict模式：尝试转换为字符串
    try:
        return str(value)
    except Exception:
        return repr(value)


def deserialize_constraint(d: dict) -> Constraint:
    """从字典反序列化Constraint，value使用安全转换。"""
    return Constraint(
        metric=d["metric"],
        operator=d["operator"],
        value=_safe_number(d["value"]),
        rationale=d.get("rationale", ""),
        hardened_by_critique=bool(d.get("hardened_by_critique", False)),
        sources=list(d.get("sources", []) or []),
    )


def serialize_constraint_set(cs: ConstraintSet) -> dict:
    """序列化ConstraintSet，包含JSON规范化后的完整元数据，复杂字段使用JSON安全转换。"""
    return {
        "constraints": [serialize_constraint(c) for c in cs.constraints],
        "priority_areas": _json_safe(list(cs.priority_areas or []), strict=True),
        "objective_weights": _json_safe(dict(cs.objective_weights or {}), strict=True),
        "guidance_metadata": _json_safe(dict(cs.guidance_metadata or {}), strict=True),
        "random_seed": cs.random_seed,
        "use_approved_rules": bool(cs.use_approved_rules),
        "skip_rule_merge": bool(cs.skip_rule_merge),
        "objective_weights_final": bool(cs.objective_weights_final),
        "runtime_options": _json_safe(dict(cs.runtime_options or {}), strict=True),
        "applied_critique_ids": _json_safe(list(cs.applied_critique_ids or []), strict=True),
    }


def deserialize_constraint_set(d: dict) -> ConstraintSet:
    """从字典反序列化ConstraintSet。"""
    return ConstraintSet(
        constraints=[deserialize_constraint(c) for c in d.get("constraints", [])],
        priority_areas=list(d.get("priority_areas", []) or []),
        objective_weights=dict(d.get("objective_weights", {}) or {}),
        guidance_metadata=dict(d.get("guidance_metadata", {}) or {}),
        random_seed=d.get("random_seed"),
        use_approved_rules=bool(d.get("use_approved_rules", False)),
        skip_rule_merge=bool(d.get("skip_rule_merge", False)),
        objective_weights_final=bool(d.get("objective_weights_final", False)),
        runtime_options=dict(d.get("runtime_options", {}) or {}),
        applied_critique_ids=list(d.get("applied_critique_ids", []) or []),
    )


def serialize_metrics(m: Metrics) -> dict:
    """v5.9-v15: 序列化Metrics，必需指标严格验证（不静默转0），可选指标验证范围。"""
    return {
        "coverage": _required_finite_float(m.coverage, "coverage", 0.0, 1.0),
        "gini": _required_finite_float(m.gini, "gini", 0.0, 1.0),
        "elderly_coverage": _required_finite_float(m.elderly_coverage, "elderly_coverage", 0.0, 1.0),
        "avg_travel_time": _required_finite_float(m.avg_travel_time, "avg_travel_time", 0.0),
        "accessibility_gini": _optional_finite_float(m.accessibility_gini, default=None),
        "travel_time_gini": _optional_finite_float(m.travel_time_gini, default=None),
    }


def deserialize_metrics(d: dict) -> Metrics:
    """v5.9-v16: 从字典反序列化Metrics，必需指标严格验证，Gini一致性校验。
    accessibility_gini为主指标，gini为兼容别名；两者都存在时必须一致。
    """
    _cov = _required_finite_float(d.get("coverage"), "coverage", 0.0, 1.0)
    _raw_gini = _required_finite_float(d.get("gini"), "gini", 0.0, 1.0)
    _elderly = _required_finite_float(d.get("elderly_coverage"), "elderly_coverage", 0.0, 1.0)
    _travel = _required_finite_float(d.get("avg_travel_time"), "avg_travel_time", 0.0)
    _raw_access = d.get("accessibility_gini")
    if _raw_access is None:
        _access_gini = _raw_gini
    else:
        _access_gini = _required_finite_float(_raw_access, "accessibility_gini", 0.0, 1.0)
        if abs(_access_gini - _raw_gini) > 1e-9:
            raise ValueError(
                f"gini ({_raw_gini}) and accessibility_gini ({_access_gini}) are inconsistent"
            )
    _raw_travel_gini = d.get("travel_time_gini")
    _travel_gini = None if _raw_travel_gini is None else _required_finite_float(
        _raw_travel_gini, "travel_time_gini", 0.0, 1.0
    )
    return Metrics(
        coverage=_cov,
        gini=_access_gini,
        elderly_coverage=_elderly,
        avg_travel_time=_travel,
        accessibility_gini=_access_gini,
        travel_time_gini=_travel_gini,
    )


def serialize_proposal(p: Proposal) -> dict:
    """序列化完整Proposal（JSON规范化后的完整元数据），用于配对消融审计和hash计算。"""
    return {
        "agent_name": p.agent_name,
        "constraints": serialize_constraint_set(p.constraints),
        "expected_metrics": serialize_metrics(p.expected_metrics),
        "rationale": p.rationale,
        "adjustment_response": _json_safe(dict(p.adjustment_response or {}), strict=True),
    }


def deserialize_proposal(d: dict) -> Proposal:
    """从字典反序列化完整Proposal。"""
    return Proposal(
        agent_name=d["agent_name"],
        constraints=deserialize_constraint_set(d.get("constraints", {})),
        expected_metrics=deserialize_metrics(d.get("expected_metrics", {})),
        rationale=d.get("rationale", ""),
        adjustment_response=dict(d.get("adjustment_response", {}) or {}),
    )


def proposal_bundle_hash(proposals: dict) -> str:
    """计算提案包的稳定hash，基于完整序列化结果。"""
    import hashlib
    import json
    payload = {
        name: serialize_proposal(p)
        for name, p in sorted(proposals.items())
    }
    bundle_str = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(bundle_str.encode()).hexdigest()
