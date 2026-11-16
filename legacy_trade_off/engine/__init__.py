"""Legacy street diagnosis and evaluation engine.

This package is intentionally not imported by the new siting workflow. It is
kept here so the original diagnostic and four-agent benchmark experiments can
be reproduced without mixing their scene/evaluation semantics into the new
six-indicator task contract.
"""

__all__ = ["DiagnosticEngine", "RuleStandardResolver"]


def __getattr__(name):
    """Lazy compatibility exports; avoid importing the legacy stack at package import time."""
    if name == "DiagnosticEngine":
        from trade_off.legacy_four_agent.engine.diagnostic_engine import DiagnosticEngine
        return DiagnosticEngine
    if name == "RuleStandardResolver":
        from trade_off.legacy_four_agent.engine.rule_standard_resolver import RuleStandardResolver
        return RuleStandardResolver
    raise AttributeError(name)
