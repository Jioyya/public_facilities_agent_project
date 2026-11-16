"""规则知识层：bindings 运行时消费、多标准消歧、四维指标注册。"""

from .runtime_provider import ResolvedMetric, RuntimeRuleProvider
from .disambiguation import DisambiguationStrategy, resolve_candidates
from .dimensions import DIMENSION, metric_dimension

__all__ = [
    "ResolvedMetric",
    "RuntimeRuleProvider",
    "DisambiguationStrategy",
    "resolve_candidates",
    "DIMENSION",
    "metric_dimension",
]
