"""Shared state for optimization and negotiation loops."""
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from trade_off.legacy_four_agent.agents.action_schema import AgentAction


@dataclass
class DecisionBlackboard:
    task: Any = None
    status_quo: Dict[str, Any] = field(default_factory=dict)
    approved_rules: List[Any] = field(default_factory=list)
    pareto_scenarios: List[Dict[str, Any]] = field(default_factory=list)
    evaluation_results: Dict[str, Any] = field(default_factory=dict)
    stakeholder_preferences: Dict[str, Dict[str, float]] = field(default_factory=dict)
    agent_actions: List[AgentAction] = field(default_factory=list)
    negotiation_history: List[Dict[str, Any]] = field(default_factory=list)
    marl_state_records: List[Dict[str, Any]] = field(default_factory=list)
    # P4: 黑板=任务记忆——工具证据、可达边界缓存与事件索引
    tool_results: List[Dict[str, Any]] = field(default_factory=list)   # 原始工具事件（压缩只摘要不删除）
    achievable_bounds_cache: Dict[str, Dict[str, float]] = field(default_factory=dict)  # (district,n_new)→bounds
    event_index: Dict[str, int] = field(default_factory=dict)          # 证据ID→negotiation_history 下标

    def record_action(self, action: AgentAction):
        self.agent_actions.append(action)

    def record_round(self, round_data: Dict[str, Any]):
        self.negotiation_history.append(round_data)

    def record_tool_result(self, agent: str, tool: str, arguments: Any, result_summary: str) -> str:
        """P4: 记录一次工具调用证据，返回可引用的证据ID（evt_N，供动作/反思引用）。"""
        self.negotiation_history.append({
            "kind": "tool_result", "agent": agent, "tool": tool,
            "arguments": arguments, "result_summary": result_summary,
        })
        event_id = f"evt_{len(self.negotiation_history) - 1}"
        self.event_index[event_id] = len(self.negotiation_history) - 1
        self.tool_results.append({
            "event_id": event_id, "agent": agent, "tool": tool,
            "arguments": arguments, "result_summary": result_summary,
        })
        return event_id

    def evidence(self, event_id: str) -> Optional[Dict[str, Any]]:
        """按证据ID取原始事件（校验动作 evidence_id 时用）。"""
        idx = self.event_index.get(event_id)
        if idx is None or idx >= len(self.negotiation_history):
            return None
        return self.negotiation_history[idx]

    def compact_summary(self, max_digest: int = 20) -> Dict[str, Any]:
        """上下文压缩摘要：保留原始事件计数与证据索引，不删除任何记录。"""
        return {
            "total_events": len(self.negotiation_history),
            "tool_results": len(self.tool_results),
            "actions": len(self.agent_actions),
            "event_index": dict(self.event_index),
            "digest": [str(r.get("result_summary", ""))[:120] for r in self.tool_results[-max_digest:]],
        }
