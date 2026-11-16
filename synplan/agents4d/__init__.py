"""四维价值智能体协商层（升级版）。

- negotiation.py：底线管控/规模总量/支撑能力/空间品质 四智能体多轮提案-让步，
  Mediator 确定性合成（一票否决不变，其余维按张力倒数让步，收敛判据 ε）。
- llm_proposer.py：LLM 只允许"提案"约束组合，输出强制 JSON schema，
  全部提案过规则校验器后才可进入协商——LLM 换了，可行约束空间不变。

可复现性契约：NegotiationResult 与 run 全程确定性（无随机、无时钟依赖），
每轮让步量、张力、外部提案采纳情况全部写入 rounds 日志供审计。
"""
from .negotiation import DimensionAgent, Mediator, run_negotiation, NegotiationResult
from .llm_proposer import propose_constraints, validate_proposals

__all__ = [
    "DimensionAgent", "Mediator", "run_negotiation", "NegotiationResult",
    "propose_constraints", "validate_proposals",
]
