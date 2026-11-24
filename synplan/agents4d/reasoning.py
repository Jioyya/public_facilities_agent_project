"""四类价值角色在共享工具注册表上多步核查并提出受约束建议。"""
from __future__ import annotations

import math

from .. import config
from ..agent_runtime import AgentCycle, project_tool_registry
from ..nl.llm_client import chat_tool_turn

_ROLES = (
    ("底线管控", "核查硬规则及不可让步风险；action 固定为 {proposal:null}，仅给审查意见"),
    ("规模总量", "核查数量/容量规则；action 固定为 {proposal:null}，仅给审查意见"),
    ("支撑能力", "核查覆盖与可达性。只有能从工具结果逐字复制真实 rule_id，且 value 在 negotiable.coverage 区间内时，才给 {proposal:{metric:coverage,value:数值,rule_id:真实编号}}；否则 action 必须为 {proposal:null}。"),
    ("空间品质", "核查均衡与脆弱群体。只有能从工具结果逐字复制真实 rule_id，且 value 在对应 negotiable 区间内时，才提出 accessibility_gini 或 vulnerable 指标；否则 action 必须为 {proposal:null}。"),
)


def run_value_council(context: dict, *, model=None) -> tuple[list[dict], list[dict]]:
    """每角色可连续调用工具；提案需再次通过既有规则校验器。"""
    if model is None:
        def model(messages: list[dict], tools: list[dict]) -> dict:
            return chat_tool_turn(messages, tools, config.LLM_PROPOSER,
                                  base_url=config.LLM_BASE_URL, model=config.LLM_MODEL,
                                  api_key=config.LLM_API_KEY)

    clauses = context.get("clause_pack") or []
    known_ids = {str(c.get("rule_id")) for c in clauses if c.get("rule_id")}
    known_ids.update(str(v) for v in (context.get("available_rule_ids") or {}).values())
    tool_context = {**context, "known_rule_ids": sorted(known_ids)}
    registry = project_tool_registry(tool_context)
    audit: list[dict] = []
    proposals: list[dict] = []

    for role, task in _ROLES:
        allowed = {"inspect_rules", "inspect_probe"}

        def accept_final(final: dict) -> tuple[bool, str]:
            proposal = final["action"].get("proposal")
            if proposal is None:
                return True, ""
            if role in {"底线管控", "规模总量"}:
                return False, "该角色只能给审查意见，不能修改数值界"
            if not isinstance(proposal, dict):
                return False, "proposal 必须是对象"
            permitted = ({"coverage"} if role == "支撑能力"
                         else {"accessibility_gini", "vulnerable",
                               "elderly_coverage", "child_coverage"})
            if proposal.get("metric") not in permitted:
                return False, "角色越权提出指标"
            if str(proposal.get("rule_id")) not in known_ids:
                return False, "规则编号不在本次条款依据包中"
            metric = str(proposal["metric"])
            key = ("vulnerable" if metric in {"elderly_coverage", "child_coverage"}
                   else metric)
            interval = (context.get("negotiable") or {}).get(key)
            try:
                value = float(proposal.get("value"))
                lo, hi = sorted(float(x) for x in interval)
            except (TypeError, ValueError):
                return False, "缺少可核验的数值区间或提案数值"
            if not math.isfinite(value) or not lo <= value <= hi:
                return False, f"提案超出可谈区间 [{lo}, {hi}]"
            return True, ""

        decision = AgentCycle(model, registry,
                              max_turns=config.AGENT_MAX_TURNS,
                              max_tool_calls=config.AGENT_MAX_TOOL_CALLS).run(
            role, task, tool_context, memories=context.get("agent_memory") or [],
            allowed_tools=allowed, accept_final=accept_final)
        audit.append({"role": role, "events": decision.events})
        proposal = decision.action.get("proposal")
        if isinstance(proposal, dict) and decision.reflection["assessment"] != "contradicted":
            proposals.append(proposal)
    return proposals, audit
