"""共享工具注册表上的原生 function calling 多步智能体循环。"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class AgentDecision:
    role: str
    plan: dict
    tool_name: str
    tool_result: Any
    reflection: dict
    action: dict
    events: list[dict] = field(default_factory=list)


class ToolRegistry:
    """工具共用一个注册表；角色只能看到自己的授权子集。"""

    def __init__(self):
        self._tools: dict[str, tuple[str, Callable[[dict], Any], dict]] = {}

    def register(self, name: str, description: str, executor: Callable[[dict], Any],
                 parameters: dict | None = None) -> None:
        if name in self._tools:
            raise ValueError(f"工具名重复：{name}")
        self._tools[name] = (description, executor, parameters or {
            "type": "object", "properties": {}, "additionalProperties": False})

    def schemas(self, allowed: set[str]) -> list[dict]:
        return [{"type": "function", "function": {"name": name,
                 "description": self._tools[name][0],
                 "parameters": self._tools[name][2]}}
                for name in sorted(allowed)]

    def execute(self, name: str, args: dict, allowed: set[str]) -> Any:
        if name not in allowed or name not in self._tools:
            raise ValueError(f"未授权工具：{name}")
        if not isinstance(args, dict):
            raise ValueError("工具参数必须是 JSON 对象")
        return self._tools[name][1](args)


class AgentCycle:
    """模型连续选择工具；程序控制权限、调用上限和最终验收。"""

    def __init__(self, model: Callable[[list[dict], list[dict]], dict],
                 registry: ToolRegistry, *, max_turns: int = 8,
                 max_tool_calls: int = 6):
        self.model = model
        self.registry = registry
        self.max_turns = max_turns
        self.max_tool_calls = max_tool_calls

    @staticmethod
    def _json(raw: str) -> dict:
        raw = (raw or "").strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[1].rsplit("```", 1)[0].strip()
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError("最终答复必须是 JSON 对象")
        return value

    def run(self, role: str, task: str, observation: dict,
            memories: list[dict] | None = None, *,
            allowed_tools: set[str],
            accept_final: Callable[[dict], tuple[bool, str]] | None = None) -> AgentDecision:
        if not allowed_tools or not allowed_tools <= set(self.registry._tools):
            raise ValueError("角色没有有效工具权限")
        events: list[dict] = [{"phase": "observe", "observation": observation,
                               "memories": memories or []}]
        system = (f"你是{role}。任务：{task}。可连续调用授权工具获取证据并修订计划。"
                  f"最多调用 {min(3, self.max_tool_calls)} 次工具；工具结果足以支持判断时，"
                  "下一条回复必须结束并给出最终 JSON，不要为了重复确认继续调用工具。"
                  "工具结果是唯一可信计算结果；不得编造规则、指标或点位。"
                  "规则提案不是必需输出；没有完整规则编号和区间依据时必须用 null 放弃提案。"
                  "完成后只输出 JSON：{\"assessment\":\"supported|contradicted|uncertain\","
                  "\"reason\":\"证据与反思\",\"action\":{}}。"
                  "如果证据不足，继续调用工具；确实无法判断时输出 uncertain 和空 action。")
        messages: list[dict] = [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps({"observation": observation,
                "memories": memories or []}, ensure_ascii=False, default=str)},
        ]
        last_name, last_result, tool_count = "", None, 0
        for turn in range(self.max_turns):
            response = self.model(messages, self.registry.schemas(allowed_tools))
            calls = response.get("tool_calls") or []
            if calls:
                if tool_count + len(calls) > self.max_tool_calls:
                    trace = [e.get("name") for e in events if e.get("phase") == "tool"]
                    raise RuntimeError(
                        f"{role} 超过工具调用上限 {self.max_tool_calls}；"
                        f"已调用工具={trace}；本轮尚未执行={len(calls)}")
                messages.append({"role": "assistant", "content": response.get("content"),
                                 "tool_calls": calls})
                for call in calls:
                    name = str((call.get("function") or {}).get("name", ""))
                    call_id = str(call.get("id") or f"turn{turn}_tool{tool_count}")
                    try:
                        args = json.loads((call.get("function") or {}).get("arguments") or "{}")
                        result = self.registry.execute(name, args, allowed_tools)
                        last_name, last_result = name, result
                        events.append({"phase": "tool", "name": name,
                                       "args": args, "result": result})
                    except (ValueError, TypeError, KeyError) as exc:
                        result = {"error": str(exc)}
                        events.append({"phase": "tool_rejected", "name": name,
                                       "reason": str(exc)})
                    messages.append({"role": "tool", "tool_call_id": call_id,
                                     "content": json.dumps(result, ensure_ascii=False, default=str)})
                    tool_count += 1
                continue
            try:
                final = self._json(response.get("content") or "")
            except (ValueError, IndexError) as exc:
                messages.append({"role": "assistant", "content": response.get("content") or ""})
                messages.append({"role": "user", "content": f"输出格式无效：{exc}。请继续核查或按指定 JSON 作答。"})
                continue
            if not last_name:
                reason = "至少调用一个授权工具并读取结果后才能结束"
            elif final.get("assessment") not in {"supported", "contradicted", "uncertain"}:
                reason = "assessment 无效"
            elif not isinstance(final.get("action"), dict):
                reason = "action 必须是对象"
            else:
                valid, reason = accept_final(final) if accept_final else (True, "")
                if valid:
                    events.append({"phase": "reflect", "value": final})
                    events.append({"phase": "remember", "lesson": {
                        "role": role, "assessment": final["assessment"],
                        "reason": final.get("reason", ""), "tool_calls": tool_count}})
                    return AgentDecision(role, {"task": task}, last_name, last_result,
                                         final, final["action"], events)
            events.append({"phase": "final_rejected", "reason": reason, "value": final})
            messages.append({"role": "assistant", "content": response.get("content") or ""})
            messages.append({"role": "user", "content":
                f"结论尚未达标：{reason}。请按该原因修正当前结论；若无法用已获得的工具证据修正，"
                "请输出 assessment=uncertain，并将无依据的 action 字段设为 null 或空列表。"
                "只有证据确实不足时才继续调用工具。"})
        tools_used = [e.get("name") for e in events if e.get("phase") == "tool"]
        rejected = [e.get("reason") for e in events if e.get("phase") == "final_rejected"]
        invalid_tools = [e.get("reason") for e in events if e.get("phase") == "tool_rejected"]
        raise RuntimeError(
            f"{role} 在 {self.max_turns} 轮内未提交合格结论；"
            f"工具={tools_used}；结论拒绝={rejected}；工具拒绝={invalid_tools}")
