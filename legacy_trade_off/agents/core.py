"""
trade_off/agents/core.py - 价值Agent实现 v2.0

基于详细系统提示词的多智能体协商实现。
支持mock模式和真实LLM API调用。

每个Agent都有明确的价值立场、行为规则和输出格式要求。
"""
import json
from typing import Dict, List, Optional, Any
from dataclasses import asdict

# 导入核心类型
from trade_off.legacy_four_agent.shared.common.core_types import (
    ValuePosition, Constraint, ConstraintSet, Metrics,
    Proposal, Evidence, Critique, TaskConfig
)

# 导入配置
from trade_off.legacy_four_agent.shared.common.config import (
    LLM_PROVIDER, LLM_API_KEY, LLM_MODEL, LLM_BASE_URL,
    LLM_TEMPERATURE, LLM_MAX_TOKENS, LLM_TIMEOUT, LLM_MAX_RETRIES,
    EVIDENCE_REQUIRED, HARD_CONSTRAINTS
)

# 导入提示词
try:
    from trade_off.legacy_four_agent.agents.prompts import AgentPrompts
except ImportError:
    AgentPrompts = None


# ===== P0-fix: LLM 输出数值/操作符清洗工具 =====
def _safe_float(val, default: float = 0.0) -> float:
    """清洗 LLM 返回的带符号数值字符串，如 '≥0.65'、'<=0.35'、'约0.8'、'65%'。"""
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    has_percent = '%' in s or '％' in s
    for ch in ['≥', '≤', '>', '<', '=', '约', '大约', '~', '％', '%', ' ', '\t', '\n']:
        s = s.replace(ch, '')
    s = s.strip()
    try:
        v = float(s)
        if has_percent and v > 1.0:
            v = v / 100.0
        return v
    except (ValueError, TypeError):
        return default


def _validate_constraint_value(metric: str, value: float) -> float:
    """修复2: Agent提案约束值合法性校验，避免 coverage>1.0 等不合理值。"""
    metric_lower = metric.lower() if metric else ""
    # 比率类指标：coverage, elderly_coverage, gini 等必须在 [0, 1]
    if any(k in metric_lower for k in ("coverage", "gini", "ratio", "rate", "proportion")):
        if value < 0:
            return 0.0
        if value > 1:
            return 1.0
    # 出行时间必须 > 0
    if "travel" in metric_lower or "time" in metric_lower:
        if value <= 0:
            return 15.0
    return value


def _safe_operator(op) -> str:
    """清洗 LLM 返回的操作符，如 '≥' → '>='、'≤' → '<='。"""
    if not isinstance(op, str):
        return ">="
    s = op.strip()
    mapping = {'≥': '>=', '≤': '<=', '＞': '>', '＜': '<', '＝': '=', '不低于': '>=', '不高于': '<='}
    for k, v in mapping.items():
        if k in s:
            return v
    return s if s in ('>=', '<=', '>', '<', '==', '=') else '>='


# ===== LLM 调用统计（模型性能指标，阶段7 + P2-9） =====
LLM_STATS = {
    "api_calls": 0, "failures": 0, "timeouts": 0, "retries": 0,
    "json_parse_failures": 0, "provider": LLM_PROVIDER, "model": LLM_MODEL,
    "total_llm_sec": 0.0, "prompt_tokens": 0, "completion_tokens": 0,
    "temperature": LLM_TEMPERATURE, "max_tokens": LLM_MAX_TOKENS,
}


def reset_llm_stats() -> None:
    """每次 (case, method) 运行前清零 LLM 调用统计。"""
    for _k in ("api_calls", "failures", "timeouts", "retries", "json_parse_failures",
               "total_llm_sec", "prompt_tokens", "completion_tokens"):
        LLM_STATS[_k] = 0


# ===== LLM调用封装 =====

class LLMResponse:
    """P4: 统一 LLM 响应对象——content（文本）与 tool_calls（function calling）并存。

    旧代码路径（chat()）只消费 content；工具循环（run_with_tools）消费 tool_calls。
    """

    def __init__(self, content: str = "", tool_calls: Optional[List[Dict]] = None):
        self.content = content or ""
        self.tool_calls = tool_calls or []

    @property
    def has_tool_calls(self) -> bool:
        return bool(self.tool_calls)

    def to_dict(self) -> Dict[str, Any]:
        return {"content": self.content, "tool_calls": self.tool_calls}


class LLMCaller:
    """LLM调用封装，支持mock和真实API"""

    @staticmethod
    def chat(
        messages: List[Dict],
        system_prompt: str = "",
        require_json: bool = True,
        max_tokens: Optional[int] = None,
        thinking: Optional[bool] = None,
    ) -> str:
        """统一LLM调用接口（旧签名兼容：只返回文本 content）"""
        LLM_STATS["api_calls"] += 1
        if LLM_PROVIDER == "mock":
            return LLMCaller._mock_response(messages, system_prompt)
        response = LLMCaller._real_call(
            messages,
            system_prompt,
            require_json,
            max_tokens=max_tokens,
            thinking=thinking,
        )
        return response.content

    @staticmethod
    def chat_with_tools(
        messages: List[Dict],
        system_prompt: str = "",
        tools: Optional[List[Dict]] = None,
        tool_choice: str = "auto",
        max_tokens: Optional[int] = None,
    ) -> LLMResponse:
        """P4: 原生 function calling 调用接口（DeepSeek 兼容 OpenAI tools 协议）。

        mock 模式返回无 tool_calls 的预设响应（工具循环离线测试用）。
        """
        LLM_STATS["api_calls"] += 1
        if LLM_PROVIDER == "mock":
            return LLMResponse(content=LLMCaller._mock_response(messages, system_prompt), tool_calls=[])
        return LLMCaller._real_call(
            messages, system_prompt, require_json=False,
            max_tokens=max_tokens, tools=tools, tool_choice=tool_choice,
        )

    @staticmethod
    def _mock_response(messages: List[Dict], system_prompt: str = "") -> str:
        """Mock模式：返回预设响应"""
        # 从system_prompt识别Agent类型（使用更精确的关键词）
        # 注意：要检查特定的提示词内容，而不是其他Agent对某Agent的引用
        prompt_text = system_prompt.lower()

        # 根据Agent类型返回不同的mock响应
        # 使用 "效率优先" 而非 "效率" 以避免误判（其他Agent的提示词可能提到"效率Agent"）
        if "效率优先" in prompt_text or "efficiency-first" in prompt_text:
            return json.dumps({
                "reasoning": "作为效率Agent，我的首要目标是最大化服务覆盖人口。根据查询到的现状数据，当前区域覆盖率为65%，低于理想的80%水平。人口分布数据显示，中心区域人口密度高但现有设施分布不均，边缘社区服务空白较大。因此，我提出以提高覆盖率为首要目标，确保至少75%的人口能在15分钟步行圈内获得服务。",
                "evidence": {
                    "data_source": "空间计算引擎 - 现状查询",
                    "key_metrics": {"current_coverage": 0.65, "target_coverage": 0.80},
                    "calculation_method": "2SFCA可达性分析"
                },
                "proposal": {
                    "constraints": [
                        {"metric": "coverage", "operator": ">=", "value": 0.75, "priority": "high"}
                    ],
                    "expected_outcome": {"coverage": 0.78, "gini": 0.35},
                    "trade_offs": "可能需要在公平性上做出一定妥协，接受Gini系数最高0.35"
                },
                "confidence": 0.85
            }, ensure_ascii=False)

        elif "公平优先" in prompt_text or "equity-first" in prompt_text:
            return json.dumps({
                "reasoning": "作为公平Agent，我关注的是资源分配的空间公平性。当前区域Gini系数为0.35，意味着可达性存在明显不平等。人口数据显示，部分边缘社区的可及性仅为中心区域的40%。我主张优先在服务能力薄弱区域配置资源，即使这可能略微降低整体覆盖率。",
                "evidence": {
                    "data_source": "空间计算引擎 - 现状评估",
                    "key_metrics": {"current_gini": 0.35, "min_accessibility": 0.3, "max_accessibility": 0.85},
                    "calculation_method": "Gini系数 + 可达性分布分析"
                },
                "proposal": {
                    "constraints": [
                        {"metric": "gini", "operator": "<=", "value": 0.28, "priority": "high"}
                    ],
                    "expected_outcome": {"coverage": 0.68, "gini": 0.26},
                    "trade_offs": "覆盖率可能降至65-70%，但确保所有社区获得基本均等的服务"
                },
                "confidence": 0.80
            }, ensure_ascii=False)

        elif "弱势群体保护" in prompt_text or "vulnerable group" in prompt_text:
            return json.dumps({
                "reasoning": "作为弱势关怀Agent，我优先关注老年人口的医疗需求。数据显示该区域老年人口占比28%，但现有设施对老年人的可达性明显不足。考虑到老年人行动不便、慢性病患病率高等特点，我必须坚持步行10分钟可达的标准，优先在老龄化程度高的社区配置资源。",
                "evidence": {
                    "data_source": "人口栅格数据",
                    "key_metrics": {"elderly_ratio": 0.28, "elderly_current_coverage": 0.55},
                    "calculation_method": "老年人口加权可达性分析"
                },
                "proposal": {
                    "constraints": [
                        {"metric": "elderly_coverage", "operator": ">=", "value": 0.70, "priority": "high"}
                    ],
                    "expected_outcome": {"coverage": 0.70, "gini": 0.32, "elderly_coverage": 0.72},
                    "trade_offs": "可能需要增加设施数量，适度降低单点服务效率"
                },
                "confidence": 0.88
            }, ensure_ascii=False)

        elif (
            "规范遵循" in prompt_text
            or "规范与标准" in prompt_text
            or "normative-first" in prompt_text
            or "normative standards" in prompt_text
        ):
            return json.dumps({
                "reasoning": "作为规范专家，我首先考虑的是方案的合法合规性。根据《城市居住区规划设计标准》GB50180-2018和《社区卫生服务中心基本标准》，社区医疗卫生设施应满足15分钟生活圈覆盖要求，服务半径不宜大于1000米。同时，设施配置应符合武汉市医疗卫生设施专项规划的相关要求。",
                "evidence": {
                    "data_source": "国家标准与地方规范",
                    "key_metrics": {"std_coverage_requirement": 0.80, "std_service_radius": 1000},
                    "calculation_method": "规范符合性检查"
                },
                "proposal": {
                    "constraints": [
                        {"metric": "coverage", "operator": ">=", "value": 0.80, "priority": "high"}
                    ],
                    "expected_outcome": {"coverage": 0.82, "gini": 0.30},
                    "trade_offs": "在符合标准的前提下，尽量平衡各方诉求"
                },
                "confidence": 0.90
            }, ensure_ascii=False)

        elif "single-llm-planner" in prompt_text or "single llm" in prompt_text:
            # 单LLM选址：输出候选点编号（供 runner 解析落地）
            return json.dumps({
                "reasoning": "作为单一规划者，我基于现状数据选择人口密度高、服务缺口大的候选点以最大化覆盖率。",
                "sites": [0, 1, 3],
                "constraints": {"coverage": 0.75},
                "confidence": 0.8
            }, ensure_ascii=False)

        # 默认响应
        return json.dumps({
            "reasoning": "基于数据分析和价值立场，提出上述提案",
            "evidence": {"data_source": "引擎查询", "key_metrics": {}},
            "proposal": {"constraints": [], "expected_outcome": {}, "trade_offs": ""},
            "confidence": 0.70
        }, ensure_ascii=False)

    @staticmethod
    def _real_call(
        messages: List[Dict],
        system_prompt: str = "",
        require_json: bool = True,
        max_tokens: Optional[int] = None,
        thinking: Optional[bool] = None,
        tools: Optional[List[Dict]] = None,
        tool_choice: str = "auto",
    ) -> "LLMResponse":
        """真实LLM调用。P4: tools/tool_choice 透传，返回 LLMResponse（content + tool_calls）。"""
        import time as _time
        _t0 = _time.time()
        try:
            import openai

            client = openai.OpenAI(
                api_key=LLM_API_KEY,
                base_url=LLM_BASE_URL,
                timeout=LLM_TIMEOUT,
                max_retries=LLM_MAX_RETRIES,
            )

            full_messages = [{"role": "system", "content": system_prompt}]
            full_messages.extend(messages)

            # 如果要求JSON输出，添加提示（与 tools 模式互斥——JSON mode 下模型不再发起工具调用）
            if require_json and not tools:
                full_messages.append({
                    "role": "system",
                    "content": "你必须以JSON格式输出，确保输出是有效的JSON。"
                })

            request_kwargs = {
                "model": LLM_MODEL,
                "messages": full_messages,
                "temperature": LLM_TEMPERATURE,
                "max_tokens": max_tokens or LLM_MAX_TOKENS,
                "response_format": ({"type": "json_object"} if require_json and not tools else None),
            }
            if thinking is not None:
                request_kwargs["extra_body"] = {
                    "thinking": {"type": "enabled" if thinking else "disabled"}
                }
            # P4: 原生 function calling——工具注册表原样透传（之前提示词虚构工具、请求未带 tools）
            if tools:
                request_kwargs["tools"] = tools
                request_kwargs["tool_choice"] = tool_choice

            response = client.chat.completions.create(
                **request_kwargs
            )

            message = response.choices[0].message
            content = message.content
            # P4: 解析 SDK 工具调用对象为纯 JSON（name/arguments/id），循环可直接 dispatch
            tool_calls_out: List[Dict] = []
            for tc in (getattr(message, "tool_calls", None) or []):
                try:
                    tool_calls_out.append({
                        "id": getattr(tc, "id", "") or f"call_{len(tool_calls_out)}",
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    })
                except AttributeError:
                    continue
            # P2-9: 累计 LLM 耗时与 token 用量
            LLM_STATS["total_llm_sec"] += _time.time() - _t0
            try:
                _usage = response.usage
                if _usage is not None:
                    LLM_STATS["prompt_tokens"] += int(getattr(_usage, "prompt_tokens", 0) or 0)
                    LLM_STATS["completion_tokens"] += int(getattr(_usage, "completion_tokens", 0) or 0)
            except Exception:
                pass
            return LLMResponse(content=content or "", tool_calls=tool_calls_out)

        except Exception as e:
            LLM_STATS["failures"] += 1
            try:
                import openai
                if isinstance(e, openai.APITimeoutError):
                    LLM_STATS["timeouts"] += 1
            except Exception:
                pass
            raise RuntimeError(f"LLM call failed for provider={LLM_PROVIDER}: {e}") from e


# ===== Agent基类 =====

class ValueAgent:
    """
    价值立场Agent基类

    每个Agent代表特定的价值立场，通过LLM推理和空间计算引擎数据支持决策。
    """

    def __init__(self, name: str, position: ValuePosition, spatial_engine, logger=None, rule_guided: bool = False):
        self.name = name
        self.position = position
        self.engine = spatial_engine
        self.logger = logger
        self.rule_guided = rule_guided
        self.chat_history = []
        # P4: 受控工具上下文（循环用）；ctx.blackboard 由协议层注入
        from trade_off.legacy_four_agent.agents.tools import ToolContext, TOOL_SPECS
        self.tool_ctx = ToolContext(engine=spatial_engine)
        self.tool_specs = TOOL_SPECS
        self.tool_ctx_max_calls = 4  # 每轮工具调用预算（PLAN.md §P4）

        # 获取系统提示词
        if AgentPrompts:
            self.system_prompt = AgentPrompts.get_system_prompt(position.value)
        else:
            self.system_prompt = self._generate_default_prompt()

    def run_with_tools(
        self,
        user_prompt: str,
        max_calls: Optional[int] = None,
        task: Optional[TaskConfig] = None,
        parse_json: bool = True,
    ) -> Dict[str, Any]:
        """P4 受控工具循环：LLM ↔ dispatch_tool（原生 function calling）。

        - 单次调用（=协商一轮）内最多 max_calls 次工具调用（默认 4，PLAN.md §P4 预算）；
        - 循环迭代上限 MAX_ROUNDS=5，防止工具→调用→工具无限往复；
        - 工具错误允许一次修正：同一工具连续失败 2 次后不再重试，记录无效动作；
        - 所有证据（工具返回）写入 chat_history 与 blackboard（若注入），
          上下文超预算时压缩为摘要但保留原始事件索引，不丢弃 tool_call 记录；
        - 循环结束返回 {"content": 最终文本, "parsed": JSON解析结果, "tool_events": [...], "budget_exhausted": bool}。
        """
        from trade_off.legacy_four_agent.agents.tools import MAX_ROUNDS, dispatch_tool
        budget = max_calls if max_calls is not None else self.tool_ctx_max_calls
        tool_events: List[Dict[str, Any]] = []
        failures: Dict[str, int] = {}
        budget_exhausted = False
        messages: List[Dict] = [{"role": "user", "content": user_prompt}]
        parsed: Dict[str, Any] = {}

        for _iteration in range(MAX_ROUNDS):
            response = LLMCaller.chat_with_tools(
                messages, system_prompt=self.system_prompt,
                tools=self.tool_specs, tool_choice="auto",
            )
            # 记录 assistant 轮次（含 tool_call 请求，永不丢弃）
            assistant_record = {"role": "assistant", "content": response.content,
                                "tool_calls": response.tool_calls}
            self.chat_history.append(assistant_record)

            if not response.has_tool_calls:
                if parse_json:
                    parsed = self._parse_json_response(response.content)
                else:
                    parsed = {"raw_response": response.content}
                break

            # 追加工具结果消息
            tool_messages = []
            for tc in response.tool_calls:
                if len(tool_events) >= budget:
                    budget_exhausted = True
                    break
                try:
                    args = json.loads(tc["arguments"]) if isinstance(tc.get("arguments"), str) else dict(tc.get("arguments") or {})
                except (json.JSONDecodeError, TypeError):
                    args = {}
                    result = {"error": f"工具参数不是合法 JSON: {tc.get('arguments')!r}"}
                else:
                    if failures.get(tc["name"], 0) >= 2:
                        result = {"error": f"工具 {tc['name']} 已连续失败 2 次，本次不再执行（记录无效动作）"}
                    else:
                        result = dispatch_tool(tc["name"], args, self.tool_ctx)
                        if isinstance(result, dict) and result.get("error"):
                            failures[tc["name"]] = failures.get(tc["name"], 0) + 1
                event = {"agent": self.name, "tool": tc["name"], "arguments": args,
                         "result_summary": str(result)[:500]}
                tool_events.append(event)
                if self.logger and hasattr(self.logger, "log_event"):
                    try:
                        self.logger.log_event("tool_call", **{k: event[k] for k in ("agent", "tool")})
                    except Exception:
                        pass
                tool_messages.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id", ""),
                    "content": json.dumps(result, ensure_ascii=False, default=str)[:4000],
                })
            if self.tool_ctx.blackboard is not None:
                # 黑板=任务记忆：逐条保存工具证据（原始事件，压缩时只摘要不删除）
                for ev in tool_events[-len(tool_messages):] if tool_messages else []:
                    self.tool_ctx.blackboard.record_tool_result(
                        ev["agent"], ev["tool"], ev["arguments"], ev["result_summary"]
                    )
            if budget_exhausted:
                break
            if not tool_messages:
                break
            # SDK 需要 assistant.tool_calls 为 OpenAI wire 格式——从内部精简格式转换
            assistant_wire = {
                "role": "assistant",
                "content": response.content or "",
                "tool_calls": [
                    {"id": tc["id"], "type": "function",
                     "function": {"name": tc["name"], "arguments": tc["arguments"]}}
                    for tc in response.tool_calls
                ],
            }
            messages = self._compact_context(messages) + [assistant_wire, *tool_messages]
        else:
            budget_exhausted = True

        # 最终无工具文本：若循环因预算退出且尚无解析结果，对最后 content 做解析
        if not parsed:
            last_content = next(
                (m.get("content", "") for m in reversed(self.chat_history) if m.get("role") == "assistant"),
                "",
            )
            parsed = self._parse_json_response(last_content) if parse_json else {"raw_response": last_content}

        return {"content": parsed.get("raw_response", "") if "raw_response" in parsed else json.dumps(parsed, ensure_ascii=False)[:2000],
                "parsed": parsed,
                "tool_events": tool_events, "budget_exhausted": budget_exhausted}

    def _compact_context(self, messages: List[Dict], keep_rounds: int = 2) -> List[Dict]:
        """P4: 上下文压缩——按完整"回合"（assistant+其 tool 结果）分组，仅保留最近 keep_rounds 个回合
        （加首个用户消息），更早内容折叠为摘要。保证不出现孤儿 tool 消息（API 强约束）；
        原始事件在 chat_history 与黑板中完整保留，压缩只影响再次发给 LLM 的上下文。"""
        if not messages:
            return messages
        first_user = messages[0] if messages[0].get("role") == "user" else None
        body = messages[1:] if first_user else messages
        # 按回合分组：assistant（可能带 tool_calls）与其后的 tool 消息为一个单元
        rounds: List[List[Dict]] = []
        current: List[Dict] = []
        for m in body:
            if m.get("role") == "assistant" and current:
                rounds.append(current)
                current = [m]
            else:
                current.append(m)
        if current:
            rounds.append(current)
        if len(rounds) <= keep_rounds:
            return messages
        dropped = [m for r in rounds[:-keep_rounds] for m in r]
        summary = json.dumps({"compacted": True, "dropped_rounds": len(rounds) - keep_rounds,
                              "digest": [str(m.get("content", ""))[:120] for m in dropped]},
                             ensure_ascii=False)
        kept = [m for r in rounds[-keep_rounds:] for m in r]
        result = []
        if first_user:
            result.append(first_user)
        result.insert(0 if not first_user else 1,
                      {"role": "system", "content": f"[历史压缩摘要] {summary}"})
        result.extend(kept)
        return result

    def _generate_default_prompt(self) -> str:
        """生成默认提示词（当prompts模块不可用时）"""
        return f"""你是{self.name}，代表{self.position.value}价值立场。

核心原则：
1. 每次决策前必须调用空间计算引擎获取数据证据
2. 提案必须明确具体，包含可量化的约束条件
3. 批评他人时必须附带数据支撑
4. 以JSON格式输出所有决策

输出格式：
{{
    "reasoning": "详细推理过程",
    "evidence": {{"数据来源和关键指标"}},
    "proposal": {{"约束条件、预期结果、权衡说明"}},
    "confidence": 0.0-1.0
}}"""

    # 指标语义名映射（用于把政策基线对齐到 LLM 使用的指标名）
    POLICY_METRIC_ALIAS = {
        "coverage": "coverage",
        "gini": "gini",
        "elderly_coverage": "elderly_coverage",
        "avg_travel_time": "avg_travel_time",
    }

    def _format_policy_context(self, policy_context: dict) -> str:
        """把规则库注入的政策上下文格式化为 prompt 文本。"""
        if not policy_context:
            return ""
        lines = []
        baselines = policy_context.get("baselines") or {}
        if baselines:
            lines.append("## 政策标准基线（硬性约束，提案不得弱于以下标准）")
            for metric, value in baselines.items():
                alias = self.POLICY_METRIC_ALIAS.get(metric, metric)
                lines.append(f"- {alias}: {value}")
        priorities = policy_context.get("priority_rules") or []
        if priorities:
            lines.append("\n## 政策优先级规则（规划导向，作为提案方向性指导）")
            for i, r in enumerate(priorities[:8], 1):
                name = r.get("rule_name", "")
                expr = str(r.get("priority_expr", ""))[:80]
                if expr and expr != "None":
                    lines.append(f"{i}. [{name}] {expr}")
            # v4.6-fix P1: 强制要求引用规则
            lines.append("\n**规则引用要求**：每条提案约束必须在 reasoning 中引用上述规则编号或名称，"
                         "并在约束对象中体现对应指标（如 elderly_coverage、gini、coverage 等）。"
                         "未引用规则的提案将被标记为低质量。")
        # v4.6: Agent立场专属规则
        pos_rules = policy_context.get("agent_position_rules") or []
        agent_role = policy_context.get("agent_role", "")
        if pos_rules and agent_role:
            role_name = {"efficiency": "效率", "equity": "公平", "vulnerable": "弱势关怀", "normative": "规范"}.get(agent_role, agent_role)
            lines.append(f"\n## 您的{role_name}立场专属规则（必须优先引用）")
            for i, r in enumerate(pos_rules, 1):
                name = r.get("rule_name", "")
                expr = str(r.get("priority_expr", ""))[:60]
                rationale = str(r.get("position_rationale", ""))[:80]
                lines.append(f"{i}. [{name}] {expr}")
                if rationale:
                    lines.append(f"   依据: {rationale}")

        guidance = policy_context.get("diagnostic_guidance") or {}
        if guidance:
            gaps = guidance.get("raw_gaps") or {}
            percentiles = guidance.get("scene_percentiles") or {}
            weights = guidance.get("objective_weights") or {}
            lines.append("\n## 本街道诊断缺口与场景相对优先级（不是固定达标阈值）")
            lines.append(
                "- coverage_gap={:.3f}（场景百分位{:.1%}）".format(
                    float(gaps.get("coverage_gap", 0)), float(percentiles.get("coverage_gap", 0))
                )
            )
            lines.append(
                "- accessibility_gini={:.3f}（场景百分位{:.1%}，仅相对比较）".format(
                    float(gaps.get("accessibility_gini", 0)),
                    float(percentiles.get("accessibility_gini", 0)),
                )
            )
            lines.append(
                "- elderly_coverage_gap={:.3f}（场景百分位{:.1%}）".format(
                    float(gaps.get("elderly_coverage_gap", 0)),
                    float(percentiles.get("elderly_coverage_gap", 0)),
                )
            )
            lines.append(f"- 优化目标权重={weights}")
        return "\n".join(lines)

    def _estimate_achievable_bounds(self, task: TaskConfig) -> Dict[str, float]:
        """
        Fix 2: 快速估算当前案例下 n_new 个设施可达的指标边界。

        P4: 经黑板缓存复用——同一 (district, n_new, facility_type) 只做一次
        coverage/equity 两次贪心（原先每个 Agent 各算两次，省 (agents-1)×2 次贪心）。
        """
        cache_key = f"{task.district}|{task.n_new}|{task.facility_type}"
        bb = getattr(self.tool_ctx, "blackboard", None)
        if bb is not None:
            cached = bb.achievable_bounds_cache.get(cache_key)
            if cached:
                return dict(cached)
        engine_cache = getattr(self.engine, "_achievable_bounds_cache", None)
        if engine_cache is None:
            engine_cache = self.engine._achievable_bounds_cache = {}
        if cache_key in engine_cache:
            bounds = dict(engine_cache[cache_key])
        else:
            bounds = self._compute_achievable_bounds(task)
            engine_cache[cache_key] = dict(bounds)
        if bb is not None:
            bb.achievable_bounds_cache[cache_key] = dict(bounds)
        return bounds

    def _compute_achievable_bounds(self, task: TaskConfig) -> Dict[str, float]:
        """真实计算可达边界：coverage/equity 两个单目标贪心。"""
        try:
            cov_result = self.engine.optimize_facility_locations(
                district=task.district,
                n_new=task.n_new,
                facility_type=task.facility_type,
                objective="coverage",
                algorithm="greedy_local",
            )
            cov_metrics = cov_result.get("metrics", {}) or {}

            eq_result = self.engine.optimize_facility_locations(
                district=task.district,
                n_new=task.n_new,
                facility_type=task.facility_type,
                objective="equity",
                algorithm="greedy_local",
            )
            eq_metrics = eq_result.get("metrics", {}) or {}

            bounds = {
                "coverage": float(getattr(cov_metrics, "coverage", 0.5) or 0.5),
                "elderly_coverage": float(getattr(cov_metrics, "elderly_coverage", 0.4) or 0.4),
                "gini": float(getattr(eq_metrics, "accessibility_gini", 0.5) or 0.5),
            }
            # 保证边界合理
            bounds["coverage"] = max(0.05, min(0.99, bounds["coverage"]))
            bounds["elderly_coverage"] = max(0.05, min(0.99, bounds["elderly_coverage"]))
            bounds["gini"] = max(0.01, min(0.99, bounds["gini"]))
            return bounds
        except Exception as exc:
            if self.logger and hasattr(self.logger, "log_event"):
                try:
                    self.logger.log_event("achievable_bounds_estimate_failed", error=str(exc))
                except Exception:
                    pass
            return {"coverage": 0.80, "elderly_coverage": 0.70, "gini": 0.40}

    def _sanitize_constraints_with_achievable(
        self,
        constraints: ConstraintSet,
        achievable: Dict[str, float],
    ) -> ConstraintSet:
        """
        Fix 2: 把 LLM 提出的约束裁剪到可达边界内。

        对 lower-bound 指标（coverage, elderly_coverage）不超过可达值的 95%，
        对 upper-bound 指标（gini, avg_travel_time）不低于可达值的 105%。
        """
        if not constraints.constraints:
            return constraints
        sanitized = ConstraintSet()
        for c in constraints.constraints:
            metric = c.metric
            op = c.operator
            value = float(c.value)
            original_value = value
            if metric == "coverage" and op in (">=", ">"):
                value = min(value, achievable.get("coverage", value) * 0.95)
            elif metric == "elderly_coverage" and op in (">=", ">"):
                value = min(value, achievable.get("elderly_coverage", value) * 0.95)
            elif metric == "gini" and op in ("<=", "<"):
                value = max(value, achievable.get("gini", value) * 1.05)
            elif metric == "avg_travel_time" and op in ("<=", "<"):
                value = max(value, 5.0)  # 平均出行时间下限 5 分钟
            if abs(value - original_value) > 1e-6:
                print(f"       [可达裁剪] {metric} {op} {original_value:.3f} -> {value:.3f}", flush=True)
            sanitized.constraints.append(Constraint(
                metric=metric, operator=op, value=value, rationale=c.rationale
            ))
        return sanitized

    def _primary_metric_for_position(self) -> Optional[str]:
        """返回当前价值立场最关注的核心指标。"""
        mapping = {
            ValuePosition.EFFICIENCY: "coverage",
            ValuePosition.EQUITY: "gini",
            ValuePosition.VULNERABLE: "elderly_coverage",
            ValuePosition.NORMATIVE: "avg_travel_time",
        }
        return mapping.get(self.position)

    def _compute_diagnostic_target(
        self,
        primary_metric: str,
        current_metrics: Dict[str, float],
        policy_context: Optional[dict],
    ) -> Optional[float]:
        """计算目标约束值。

        v5.6重设计：
        - 非规则模式：只返回现状值（不恶化基线），不推导改善目标。
          优化方向完全由权重决定，符合"只规定优化方向，不规定硬性约束值"的设计。
        - 规则模式：用诊断缺口推导一个可达的默认目标（规则库未命中时的fallback）。
        """
        cov = float(current_metrics.get("coverage", 0.0) or 0.0)
        gini = float(current_metrics.get("gini", 0.0) or 0.0)
        eld = float(current_metrics.get("elderly_coverage", 0.0) or 0.0)

        # v5.6: 非规则模式只返回现状值（不恶化），不推导改善目标
        if not getattr(self, "rule_guided", False):
            if primary_metric == "coverage":
                return round(cov, 4)
            if primary_metric == "gini":
                return round(gini, 4)
            if primary_metric == "elderly_coverage":
                return round(eld, 4)
            if primary_metric == "avg_travel_time":
                return 15.0
            return None

        # 规则模式：用诊断缺口推导目标（规则库未命中时的fallback）
        guidance = (policy_context or {}).get("diagnostic_guidance") or {}
        gaps = guidance.get("raw_gaps") or {}
        cov_gap = float(gaps.get("coverage_gap") or 0.0)
        gini_val = float(gaps.get("accessibility_gini") or gini or 0.5)
        eld_gap = float(gaps.get("elderly_coverage_gap") or 0.0)
        eld_rate = max(1.0 - eld_gap, eld)

        if primary_metric == "coverage":
            return round(max(cov + cov_gap * 0.2, cov + 0.02), 4)
        if primary_metric == "gini":
            return round(max(gini_val * 0.9, 0.3), 4)
        if primary_metric == "elderly_coverage":
            return round(max(eld_rate + eld_gap * 0.15, eld_rate + 0.02), 4)
        if primary_metric == "avg_travel_time":
            return 15.0
        return None

    def propose_initial_constraints(self, task: TaskConfig,
                                    policy_context: Optional[dict] = None) -> Proposal:
        """
        Round 1: 提出初始约束

        流程：
        1. 查询现状数据
        2. 基于价值立场与政策/诊断目标分析
        3. 提出具体约束条件
        （policy_context 提供时，规则库政策标准作为硬性约束注入提案；
         规则未命中时，使用诊断缺口推导目标；非规则模式同样使用诊断目标）
        """
        # 获取现状，engine是spatial_engine的实例，包含一些数据查询的函数
        status = self.engine.query_status_quo(task.district, task.facility_type)
        current_metrics = status.get("current_metrics", {})

        # Fix 2: 估算当前案例可达边界，防止提出不可行约束
        achievable_bounds = self._estimate_achievable_bounds(task)
        print(f"       [可达边界] coverage≤{achievable_bounds['coverage']:.3f} "
              f"elderly≤{achievable_bounds['elderly_coverage']:.3f} "
              f"gini≥{achievable_bounds['gini']:.3f}", flush=True)

        policy_text = self._format_policy_context(policy_context) if policy_context else ""

        # 确定本价值立场的主指标与目标值
        primary_metric = self._primary_metric_for_position()
        primary_target = None
        target_source = ""
        if primary_metric:
            # 1) 优先使用政策规则库命中到的真实阈值
            baselines = (policy_context or {}).get("baselines") or {}
            if primary_metric in baselines:
                primary_target = float(baselines[primary_metric])
                target_source = f"政策规则库标准: {primary_metric}"
            else:
                # 2) 规则未命中时，用诊断缺口推导目标（含规则库信息）
                primary_target = self._compute_diagnostic_target(
                    primary_metric, current_metrics, policy_context
                )
                target_source = f"诊断缺口推导目标: {primary_metric}"
            # v5.6: 目标裁剪逻辑
            # 规则模式：保证"比现状有改善"，再裁剪到可达边界内
            # 非规则模式：只保证"不恶化"（现状值），不强制改善，优化方向由权重决定
            if primary_target is not None:
                _is_rule = getattr(self, "rule_guided", False)
                if primary_metric in ("coverage", "elderly_coverage"):
                    if _is_rule:
                        primary_target = max(float(current_metrics.get(primary_metric, 0.0) or 0.0) + 0.01, primary_target)
                    primary_target = min(primary_target, achievable_bounds.get(primary_metric, primary_target) * 0.95)
                elif primary_metric == "gini":
                    if _is_rule:
                        primary_target = min(float(current_metrics.get("gini", 1.0) or 1.0) - 0.01, primary_target)
                    primary_target = max(primary_target, achievable_bounds.get("gini", primary_target) * 1.05)
                elif primary_metric == "avg_travel_time":
                    primary_target = min(primary_target, 15.0)
                primary_target = round(primary_target, 4)

        _target_instruction = ""
        if primary_metric and primary_target is not None:
            _op = "<=" if primary_metric == "gini" else ">="
            _is_rule = getattr(self, "rule_guided", False)
            if _is_rule:
                # 规则模式：提供具体目标值
                _target_instruction = (
                    f"\n【核心目标】你的主关切指标是 {primary_metric}，"
                    f"本次建议目标为 {primary_metric} {_op} {primary_target:.4f}（来源：{target_source}）。"
                    f"请优先围绕该目标提出约束，并在 reasoning 中说明依据。"
                    f"若你认为该目标仍过于激进或保守，可在该目标附近微调，但不要提出远超可达边界（coverage≤{achievable_bounds['coverage']:.3f}, "
                    f"elderly≤{achievable_bounds['elderly_coverage']:.3f}, gini≥{achievable_bounds['gini']:.3f}）的约束。"
                )
            else:
                # v5.6: 非规则模式：只说明优化方向，不提供具体目标值
                _direction = "越低越好" if primary_metric == "gini" else "越高越好"
                _target_instruction = (
                    f"\n【核心目标】你的主关切指标是 {primary_metric}，优化方向为\"{_direction}\"。"
                    f"约束为不恶化现状（{primary_metric} {_op} {primary_target:.4f}）。"
                    f"具体改善幅度由优化权重决定，不预设硬性目标值。"
                    f"请在 reasoning 中说明你为何关注该指标，以及预期的权衡方向。"
                    f"可达边界参考：coverage≤{achievable_bounds['coverage']:.3f}, "
                    f"elderly≤{achievable_bounds['elderly_coverage']:.3f}, gini≥{achievable_bounds['gini']:.3f}。"
                )

        # 构建提示
        prompt = f"""任务：为{task.district}规划{task.n_new}个{task.facility_type}设施。

区域现状：
- 总面积: {status.get('area_km2', 0):.1f} km²
- 总人口: {status.get('total_population', 0):,}
- 老年人口: {status.get('elderly_population', 0):,} ({status.get('elderly_ratio', 0):.1%})
- 现有设施: {status.get('existing_facilities_count', 0)}个
- 当前覆盖率: {current_metrics.get('coverage', 0):.1%}
- 当前Gini系数: {current_metrics.get('gini', 0):.3f}
- 当前老年覆盖率: {current_metrics.get('elderly_coverage', 0):.1%}

{policy_text}{_target_instruction}

请：
1. 分析现状数据，识别关键问题
2. 基于你的价值立场提出具体约束条件
3. 说明预期结果和可能的权衡

【重要】输出JSON时，"reasoning"字段必须包含基于上述街道数据的分析（不少于50字），不能为空。例如：
"reasoning": "当前覆盖率仅{current_metrics.get('coverage', 0):.1%}，远低于理想水平。作为{self.name}，我认为应优先关注..."
"""

        # 调用LLM
        response = LLMCaller.chat([{"role": "user", "content": prompt}], self.system_prompt)

        # 解析响应
        parsed = self._parse_json_response(response)

        # 提取约束（兼容多种字段名：proposal.constraints / constraints / requirements）
        constraints = ConstraintSet()
        proposal_data = parsed.get("proposal", {})
        if not isinstance(proposal_data, dict):
            proposal_data = {}
        if not proposal_data:
            for key in ("constraints", "requirements", "proposal_constraints"):
                if isinstance(parsed.get(key), list) and parsed.get(key):
                    proposal_data = {"constraints": parsed[key]}
                    break
        raw_constraints = proposal_data.get("constraints", []) or []
        # 提取理由（兼容多种字段名）
        raw_reasoning = (
            parsed.get("reasoning")
            or parsed.get("analysis")
            or parsed.get("justification")
            or parsed.get("explanation")
            or parsed.get("thought")
            or proposal_data.get("reasoning")
            or proposal_data.get("analysis")
            or ""
        )

        # 解析摘要（已禁用 DEBUG 打印，如需诊断请临时启用）

        # 新增：若 reasoning 为空或是模板化文本，用聚焦 prompt 重试一次
        _is_template_like = "价值立场" in str(raw_reasoning) or "默认提案" in str(raw_reasoning)
        if not raw_reasoning or len(str(raw_reasoning).strip()) < 10 or _is_template_like:
            retry_prompt = (
                f"你刚才为{task.district}提出了设施规划约束，但没有说明推理过程。"
                f"请用1-2句话解释：基于该街道现状（覆盖率{current_metrics.get('coverage', 0):.1%}、"
                f"Gini{current_metrics.get('gini', 0):.3f}、老年覆盖率{current_metrics.get('elderly_coverage', 0):.1%}），"
                f"作为{self.name}，你为什么提出这些约束？直接输出纯文本，不要JSON格式。"
            )
            try:
                retry_response = LLMCaller.chat(
                    [{"role": "user", "content": retry_prompt}],
                    self.system_prompt,
                    max_tokens=200,
                    require_json=False,  # 强制纯文本，避免JSON解析问题
                )
                raw_reasoning = retry_response.strip().replace("\n", " ")[:200]
            except Exception as e:
                pass

        for c in raw_constraints:
            if not isinstance(c, dict):
                continue
            _metric = c.get("metric", "")
            _raw_val = _safe_float(c.get("value"))
            _valid_val = _validate_constraint_value(_metric, _raw_val)
            if _valid_val != _raw_val:
                print(f"       [约束校验] {_metric} 值 {_raw_val} 非法，截断为 {_valid_val}", flush=True)
            constraints.constraints.append(Constraint(
                metric=_metric,
                operator=_safe_operator(c.get("operator", ">=")),
                value=_valid_val,
                rationale=c.get("rationale", str(raw_reasoning)[:100])
            ))

        # Fix 2: 将 LLM 提案裁剪到可达边界内，避免不可行约束
        constraints = self._sanitize_constraints_with_achievable(constraints, achievable_bounds)

        # Fix 4: 确保价值立场主指标约束存在且不低于政策/诊断目标。
        # 规则未命中时，诊断缺口目标同样作为方向性默认值；LLM 若提出更激进值，
        # 由 _sanitize_constraints_with_achievable 裁剪到可达边界内，避免不可行。
        if primary_metric and primary_target is not None:
            primary_op = "<=" if primary_metric == "gini" else ">="
            existing = [c for c in constraints.constraints if c.metric == primary_metric and primary_op in c.operator]
            if existing:
                old_val = existing[0].value
                if primary_metric == "gini":
                    new_val = min(existing[0].value, primary_target)
                else:
                    new_val = max(existing[0].value, primary_target)
                if abs(new_val - old_val) > 1e-9:
                    print(f"       [主指标对齐] {primary_metric} {primary_op} {old_val:.4f} -> {new_val:.4f} ({target_source})", flush=True)
                    existing[0].value = new_val
                    existing[0].rationale = f"{target_source}; {existing[0].rationale}"[:200]
            else:
                constraints.constraints.append(Constraint(
                    metric=primary_metric,
                    operator=primary_op,
                    value=primary_target,
                    rationale=f"{target_source}（价值立场主指标方向性约束）",
                ))

        # Fix 3: 如果 LLM 未返回约束，用诊断缺口/可达边界生成动态默认约束，
        # 不再使用硬编码立场阈值。
        if not constraints.constraints:
            base_cov = float(current_metrics.get("coverage", 0.15) or 0.15)
            base_gini = float(current_metrics.get("gini", 0.85) or 0.85)
            base_eld = float(current_metrics.get("elderly_coverage", 0.12) or 0.12)
            if self.position == ValuePosition.EFFICIENCY:
                target = primary_target if primary_target is not None else self._compute_diagnostic_target("coverage", current_metrics, policy_context)
                target = max(base_cov + 0.01, target)
                target = min(target, achievable_bounds["coverage"] * 0.95)
                target = max(0.05, min(0.99, target))
                constraints.constraints.append(Constraint(
                    metric="coverage", operator=">=", value=round(target, 4),
                    rationale=f"效率优先：现状覆盖率{base_cov:.1%}，诊断/可达目标{target:.1%}"
                ))
            elif self.position == ValuePosition.EQUITY:
                target = primary_target if primary_target is not None else self._compute_diagnostic_target("gini", current_metrics, policy_context)
                target = min(base_gini - 0.01, target)
                target = max(target, achievable_bounds["gini"] * 1.05)
                target = max(0.01, min(0.99, target))
                constraints.constraints.append(Constraint(
                    metric="gini", operator="<=", value=round(target, 4),
                    rationale=f"公平优先：现状Gini{base_gini:.3f}，诊断/可达目标{target:.3f}"
                ))
            elif self.position == ValuePosition.VULNERABLE:
                target = primary_target if primary_target is not None else self._compute_diagnostic_target("elderly_coverage", current_metrics, policy_context)
                target = max(base_eld + 0.01, target)
                target = min(target, achievable_bounds["elderly_coverage"] * 0.95)
                target = max(0.05, min(0.99, target))
                constraints.constraints.append(Constraint(
                    metric="elderly_coverage", operator=">=", value=round(target, 4),
                    rationale=f"弱势关怀：现状老年覆盖率{base_eld:.1%}，诊断/可达目标{target:.1%}"
                ))
            else:
                target = primary_target if primary_target is not None else self._compute_diagnostic_target("coverage", current_metrics, policy_context)
                target = max(base_cov + 0.01, target)
                target = min(target, achievable_bounds["coverage"] * 0.95)
                target = max(0.05, min(0.99, target))
                constraints.constraints.append(Constraint(
                    metric="coverage", operator=">=", value=round(target, 4),
                    rationale=f"综合平衡：现状覆盖率{base_cov:.1%}，诊断/可达目标{target:.1%}"
                ))
            if not raw_reasoning:
                raw_reasoning = f"基于{self.name}价值立场与现状指标的默认提案"

        # 最终兜底：若 reasoning 仍为空或模板化，生成基于街道数据的上下文理由
        if not raw_reasoning or len(str(raw_reasoning).strip()) < 10 or "价值立场" in str(raw_reasoning) or "默认提案" in str(raw_reasoning):
            parts = []
            for c in constraints.constraints:
                if c.metric == "coverage" and c.operator in (">=", ">"):
                    parts.append(f"覆盖率需提升至{c.value:.0%}以上")
                elif c.metric == "gini" and c.operator in ("<=", "<"):
                    parts.append(f"Gini需控制在{c.value:.2f}以下")
                elif c.metric == "elderly_coverage" and c.operator in (">=", ">"):
                    parts.append(f"老年覆盖率需达到{c.value:.0%}以上")
                elif c.metric == "avg_travel_time" and c.operator in ("<=", "<"):
                    parts.append(f"平均出行时间需控制在{c.value:.0f}分钟内")
            if parts:
                raw_reasoning = (
                    f"{task.district}当前覆盖率{current_metrics.get('coverage', 0):.1%}、Gini{current_metrics.get('gini', 0):.3f}，"
                    f"作为{self.name}，我认为应{'，'.join(parts)}，以改善公共服务均衡性。"
                )
            else:
                raw_reasoning = f"基于{self.name}价值立场的默认提案"

        # 提取预期指标（强制转换为数值类型；LLM未返回时基于约束自动推算，而非全部套用现状）
        expected = (
            proposal_data.get("expected_outcome")
            or proposal_data.get("expected_metrics")
            or parsed.get("expected_metrics")
            or {}
        )
        # 从约束中推算各指标的合理预期值
        def _constraint_target(metric_name: str, operator_preference: str = ">=") -> float | None:
            for c in constraints.constraints:
                if c.metric == metric_name:
                    if operator_preference in c.operator:
                        return _safe_float(c.value)
            return None

        cov_target = _constraint_target("coverage", ">=")
        gini_target = _constraint_target("gini", "<=")
        elder_target = _constraint_target("elderly_coverage", ">=")

        base_cov = float(current_metrics.get("coverage", 0) or 0)
        base_gini = float(current_metrics.get("gini", 0) or 0)
        base_elder = float(current_metrics.get("elderly_coverage", 0) or 0)

        metrics = Metrics(
            coverage=_safe_float(expected.get("coverage", cov_target if cov_target is not None else base_cov), base_cov),
            gini=_safe_float(expected.get("gini", gini_target if gini_target is not None else base_gini), base_gini),
            elderly_coverage=_safe_float(expected.get("elderly_coverage", elder_target if elder_target is not None else base_elder), base_elder)
        )

        # 创建提案
        proposal = Proposal(
            agent_name=self.name,
            constraints=constraints,
            expected_metrics=metrics,
            rationale=str(raw_reasoning)[:500]
        )

        # 记录日志
        if self.logger:
            self.logger.log_agent_action(
                self.name, "propose",
                {"proposal": asdict(proposal) if hasattr(proposal, "__dataclass_fields__") else proposal.__dict__}
            )

        return proposal

    def critique_proposal(self, target_proposal: Proposal, task: TaskConfig) -> Optional[Critique]:
        """
        Round 2: 批评其他Agent的提案

        必须基于数据证据，不能空泛批评。
        """
        # 获取目标提案信息
        target_name = target_proposal.agent_name
        target_constraints = target_proposal.constraints
        target_rationale = target_proposal.rationale

        # v5.8: 初始化LLM自判定的批评类型和目标指标
        _auto_type = None
        _auto_target = None

        # 获取现状用于对比
        status = self.engine.query_status_quo(task.district, task.facility_type)

        # 构建批评提示
        if AgentPrompts:
            context = {
                "target_agent": target_name,
                "proposal_summary": f"约束: {len(target_constraints.constraints)}个",
                "proposal_constraints": [
                    {"metric": c.metric, "operator": c.operator, "value": c.value}
                    for c in target_constraints.constraints
                ],
                "proposal_rationale": target_rationale,
                "status_quo": f"覆盖率{status.get('current_metrics', {}).get('coverage', 0):.1%}, "
                             f"Gini{status.get('current_metrics', {}).get('gini', 0):.3f}",
                "your_position": self.position.value
            }
            prompt = AgentPrompts.get_critique_prompt(context)
        else:
            prompt = f"""请批评以下提案：

提案者: {target_name}
提案理由: {target_rationale}
约束条件: {len(target_constraints.constraints)}个

请从{self.name}的价值立场分析该提案的问题，
必须基于数据提出具体批评。
"""

        # 调用LLM
        response = LLMCaller.chat([{"role": "user", "content": prompt}], self.system_prompt)
        parsed = self._parse_json_response(response)

        # 如果LLM认为可以接受，不生成批评
        acceptability = parsed.get("acceptability", "")
        if acceptability == "acceptable":
            return None

        # 提取批评内容
        issues = parsed.get("issues", [])
        # 新增：若 LLM 返回空 issues 或模板化评估，用引擎数据生成实质性批评
        if not issues or (parsed.get("assessment", "").strip() in ("", "有保留意见", f"对{target_name}的提案有保留意见")):
            status = self.engine.query_status_quo(task.district, task.facility_type)
            current = status.get("current_metrics", {})
            target_constraints = {c.metric: c.value for c in target_proposal.constraints.constraints}
            # 根据被批评者的约束缺失生成具体批评
            auto_issues = []
            if "coverage" not in target_constraints and current.get("coverage", 0) < 0.5:
                auto_issues.append({
                    "type": "metric",
                    "severity": "high",
                    "description": f"提案未设置覆盖率约束，但当前覆盖率仅{current['coverage']:.1%}，严重不足",
                    "evidence": {
                        "metric_name": "coverage",
                        "actual_value": current["coverage"],
                        "claimed_value": target_constraints.get("coverage", "未声明"),
                        "description": "基于现状数据的评估"
                    }
                })
            if "gini" not in target_constraints and current.get("gini", 0) > 0.6:
                auto_issues.append({
                    "type": "metric",
                    "severity": "high",
                    "description": f"提案未设置Gini约束，但当前Gini系数{current['gini']:.3f}，公平性严重不足",
                    "evidence": {
                        "metric_name": "gini",
                        "actual_value": current["gini"],
                        "claimed_value": target_constraints.get("gini", "未声明"),
                        "description": "基于现状数据的评估"
                    }
                })
            if "elderly_coverage" not in target_constraints and current.get("elderly_coverage", 0) < 0.5:
                auto_issues.append({
                    "type": "metric",
                    "severity": "high",
                    "description": f"提案未设置老年覆盖率约束，但当前老年覆盖率仅{current['elderly_coverage']:.1%}，弱势群体保护不足",
                    "evidence": {
                        "metric_name": "elderly_coverage",
                        "actual_value": current["elderly_coverage"],
                        "claimed_value": target_constraints.get("elderly_coverage", "未声明"),
                        "description": "基于现状数据的评估"
                    }
                })
            if auto_issues:
                issues = auto_issues
                parsed["issues"] = issues

        if not issues:
            # 简化版批评
            content = parsed.get("assessment", "") or f"对{target_name}的提案有保留意见"
            evidence = Evidence(
                metric_name="coverage",
                metric_value=status.get("current_metrics", {}).get("coverage", 0),
                description="基于现状数据的评估"
            )
            reasoning = parsed.get("reasoning", "") or content
        else:
            first_issue = issues[0]
            content = first_issue.get("description", "")
            evidence_data = first_issue.get("evidence", {})
            evidence = Evidence(
                metric_name=evidence_data.get("metric_name", ""),
                metric_value=evidence_data.get("actual_value", 0),
                reference_value=evidence_data.get("claimed_value", 0),
                description=evidence_data.get("description", "")
            )
            # v5.8: LLM自判定的批评类型和目标指标
            _auto_type = first_issue.get("critique_type")
            if _auto_type not in ("value_neglect", "constraint_tighten", "other"):
                _auto_type = None
            _auto_target = first_issue.get("target_metric")
            if _auto_target not in ("coverage", "gini", "elderly_coverage", "avg_travel_time"):
                _auto_target = None
            # 优先使用顶层 reasoning，否则用 assessment 或 description 兜底
            reasoning = parsed.get("reasoning", "") or parsed.get("assessment", "") or content

        # v5.6: 动态确定severity（与protocol._determine_severity逻辑一致）
        _critique_text = (content or "") + " " + (str(reasoning) or "")
        _critique_lower = _critique_text.lower()
        if any(kw in _critique_lower for kw in ["严重", "必须", "极端", "危机", "不可接受", "迫切", "根本", "核心"]):
            _dynamic_severity = "high"
        elif any(kw in _critique_lower for kw in ["建议", "可以", "进一步", "或许", "不妨", "稍微", "略微"]):
            _dynamic_severity = "low"
        else:
            _dynamic_severity = "medium"

        critique = Critique(
            source=self.name,
            target=target_name,
            content=content,
            evidence=evidence,
            severity=_dynamic_severity,
            reasoning=str(reasoning)[:300],
            auto_classification=_auto_type,
            auto_target_metric=_auto_target
        )

        # 记录日志
        if self.logger:
            self.logger.log_agent_action(
                self.name, "critique",
                {"critique": asdict(critique) if hasattr(critique, "__dataclass_fields__") else critique.__dict__}
            )

        return critique

    def adjust_proposal(
        self,
        critiques: List[Critique],
        current_proposal: Proposal,
        task: TaskConfig
    ) -> Proposal:
        """
        Round 3: 根据批评调整提案

        分析批评的有效性，决定让步或坚持。
        """
        if not critiques:
            return current_proposal

        # 获取现状
        status = self.engine.query_status_quo(task.district, task.facility_type)

        # 构建调整提示
        critiques_text = "\n".join([
            f"- {c.source}: {c.content}"
            for c in critiques
        ])

        if AgentPrompts:
            context = {
                "critiques": critiques_text,
                "current_proposal": {
                    "constraints": [
                        {"metric": c.metric, "operator": c.operator, "value": c.value}
                        for c in current_proposal.constraints.constraints
                    ],
                    "rationale": current_proposal.rationale
                },
                "status_quo": json.dumps(status.get("current_metrics", {}), ensure_ascii=False)
            }
            prompt = AgentPrompts.get_adjustment_prompt(context)
        else:
            prompt = f"""你收到了以下批评：

{critiques_text}

你当前的提案理由: {current_proposal.rationale}

请分析每条批评的有效性，决定是否调整你的提案。
"""

        # v5.8: R3 records responses; numeric changes are applied once in R4.
        import copy
        response = LLMCaller.chat([{"role": "user", "content": prompt}], self.system_prompt)
        parsed = self._parse_json_response(response)
        new_proposal = copy.deepcopy(current_proposal)
        new_proposal.adjustment_response = parsed
        if self.logger:
            self.logger.log_agent_action(self.name, "adjust", {
                "numeric_changes_deferred_to": "R4", "response": parsed,
            })
        return new_proposal

    def interpret_solution(self, solution: Any, metrics: Metrics) -> str:
        """
        Round 4: 解读最终方案

        从自身价值立场评价最终方案。
        """
        if AgentPrompts:
            context = {
                "solution_description": str(solution),
                "metrics": json.dumps({
                    "coverage": metrics.coverage,
                    "gini": metrics.gini,
                    "elderly_coverage": metrics.elderly_coverage
                }, ensure_ascii=False),
                "original_proposal": "见协商记录"
            }
            prompt = AgentPrompts.get_interpretation_prompt(context)
        else:
            prompt = f"""请从{self.name}的价值立场解读以下方案：

方案指标:
- 覆盖率: {metrics.coverage:.1%}
- Gini系数: {metrics.gini:.3f}
- 老年覆盖率: {metrics.elderly_coverage:.1%}

请说明该方案在你的价值标准下表现如何。
"""

        response = LLMCaller.chat([{"role": "user", "content": prompt}], self.system_prompt)
        parsed = self._parse_json_response(response)

        interpretation = parsed.get("interpretation_for_decision_maker", "") or \
                        parsed.get("evaluation", {}).get("net_assessment", "") or \
                        str(response)[:200]

        # 记录日志
        if self.logger:
            self.logger.log_agent_action(
                self.name, "interpret",
                {"interpretation": interpretation}
            )

        return interpretation

    def propose_structured_action(
        self,
        scenario_id: str,
        version: int,
        scenario_metrics: Dict[str, float],
        available_evidence: List[Dict[str, Any]],
        policy_baselines: Dict[str, Dict[str, Any]],
        tool_ctx: Optional[Any] = None,
    ) -> "StructuredAction":
        """P5: 提交结构化协商动作（accept/reject/修改软目标/修改偏好/位置替换/请求重优化）。

        - available_evidence: 黑板中的工具证据 [{event_id, tool, result_summary}]——
          动作必须引用其中之一，否则校验必拒（普通文本不参与约束更新）；
        - policy_baselines: 政策硬基线 {metric: {operator, value}}——提案不得放松（校验层兜底）。
        P4 改造：提案优先走 run_with_tools 工具循环（Agent 自主选择工具→观察→输出动作），
        工具循环不可用/失败/未产出动作时回退纯 chat 路径（一次生成+一次修正）；
        两条路径都失败 → REJECT 动作（rationale 注明），由 validate_actions 正常留痕。
        LLM 只负责选择动作与给参数；合法性与边界由 negotiation.validate_actions 确定性裁决。
        """
        from trade_off.legacy_four_agent.agents.action_schema import StructuredAction, StructuredActionType
        prompt = self._structured_action_prompt(
            scenario_id, version, scenario_metrics, available_evidence, policy_baselines)

        action: Optional["StructuredAction"] = None
        self.last_proposal_tool_events = []
        if tool_ctx is not None:
            self.tool_ctx = tool_ctx
        if getattr(self, "tool_ctx", None) is not None:
            try:
                out = self.run_with_tools(
                    prompt + "\n\n（你可以先调用工具核实证据，再输出最终动作 JSON。）",
                    parse_json=True,
                )
                parsed = out.get("parsed")
                if isinstance(parsed, dict) and parsed.get("action_type"):
                    action = self._build_structured_action(parsed, scenario_id, version)
                    self.last_proposal_tool_events = list(out.get("tool_events") or [])
            except Exception as exc:
                print(f"  [{self.name}] 工具循环提案失败（{type(exc).__name__}: {exc}），回退纯 chat 路径")
                action = None
        if action is None:
            action = self._propose_via_chat(prompt, scenario_id, version, available_evidence)
        if action is None:
            action = StructuredAction(
                agent_id=self.name,
                action_type=StructuredActionType.REJECT,
                scenario_id=scenario_id,
                version=version,
                rationale="提案生成失败（工具循环与纯 chat 路径均失败）",
            )
        if self.logger:
            self.logger.log_agent_action(self.name, "structured_action",
                                         {"action": action.to_dict()})
        return action

    def _structured_action_prompt(
        self,
        scenario_id: str,
        version: int,
        scenario_metrics: Dict[str, float],
        available_evidence: List[Dict[str, Any]],
        policy_baselines: Dict[str, Dict[str, Any]],
    ) -> str:
        evidence_lines = "\n".join(
            f"- [{e.get('event_id')}] 工具 {e.get('tool')}: {str(e.get('result_summary'))[:120]}"
            for e in available_evidence[:8]
        ) or "  （暂无工具证据——只能选择 accept/reject）"
        baseline_lines = "\n".join(
            f"- {m} {v.get('operator')} {v.get('value')}" for m, v in (policy_baselines or {}).items()
        ) or "  （无）"
        return f"""基于以下方案评价与证据，提交你的结构化协商动作。

当前方案 {scenario_id}（版本 v{version}）指标：{json.dumps(scenario_metrics, ensure_ascii=False)}

可用证据（动作 evidence_id 必须引用其中之一）：
{evidence_lines}

政策硬基线（你的动作不得放松）：
{baseline_lines}

可选动作类型（action_type）：
- accept: 接受当前方案
- reject: 拒绝当前方案
- modify_soft_target: 修改软目标（soft_target: {{"coverage": {{"operator": ">=", "value": 0.7}}}}）
- modify_preference: 修改目标权重（preference_weights: {{"coverage": 0.5, "elderly_coverage": 0.3, "gini": 0.2}}）
- suggest_site_replacement: 建议位置替换（site_replacement: {{"remove_index": 0, "add_site": {{"lon": 114.1, "lat": 30.5}}}}，1:1 不得改数量）
- request_reoptimization: 请求重新空间优化（预算受限，仅在必要时）

注意：evidence_id 为必填——从可用证据列表原样复制（如 evt_1）；无证据引用的动作一律被拒绝。

输出 JSON：
{{"action_type": "...", "evidence_id": "evt_N", "rationale": "简短理由（引用证据）",
  "soft_target": {{}}, "preference_weights": {{}}, "site_replacement": {{}}}}
"""

    def _propose_via_chat(
        self,
        prompt: str,
        scenario_id: str,
        version: int,
        available_evidence: List[Dict[str, Any]],
    ) -> Optional["StructuredAction"]:
        """纯 chat 提案路径（工具循环的兜底）：一次生成 + 一次证据修正。

        生成/解析彻底失败时返回 None（由调用方降级为 REJECT 并留痕）。
        """
        try:
            response = LLMCaller.chat([{"role": "user", "content": prompt}], self.system_prompt)
        except Exception as exc:
            print(f"  [{self.name}] 纯 chat 提案失败: {type(exc).__name__}: {exc}")
            return None
        action = self._build_structured_action(
            self._parse_json_response(response), scenario_id, version)
        # 一次修正机会：证据引用缺失/失效时把问题反馈给模型重答（与 P4 工具错误一次修正同语义）
        if available_evidence and self._evidence_problem(action, available_evidence):
            fix_prompt = (
                f"你上一次提交的动作被拒绝：{self._evidence_problem(action, available_evidence)}\n"
                f"可用证据：{json.dumps([str(e.get('event_id')) for e in available_evidence], ensure_ascii=False)}\n"
                "请重新输出完整 JSON 动作，evidence_id 必须从可用证据列表中原样选择。"
            )
            try:
                action = self._build_structured_action(
                    self._parse_json_response(
                        LLMCaller.chat([{"role": "user", "content": fix_prompt}], self.system_prompt)),
                    scenario_id, version)
            except Exception as exc:
                print(f"  [{self.name}] 纯 chat 修正失败: {type(exc).__name__}: {exc}")
                return None
        return action

    @staticmethod
    def _evidence_problem(action: "StructuredAction",
                          available_evidence: List[Dict[str, Any]]) -> Optional[str]:
        """证据引用的确定性预检（完整校验仍在 negotiation.validate_actions）。"""
        if not action.evidence_id or action.evidence_id == "None":
            return "缺少证据引用（evidence_id）"
        valid_ids = {str(e.get("event_id")) for e in available_evidence}
        if action.evidence_id not in valid_ids:
            return f"证据不存在: {action.evidence_id}"
        return None

    def _build_structured_action(
        self,
        parsed: Dict[str, Any],
        scenario_id: str,
        version: int,
    ) -> "StructuredAction":
        from trade_off.legacy_four_agent.agents.action_schema import StructuredAction, StructuredActionType
        try:
            action_type = StructuredActionType(str(parsed.get("action_type", "")))
        except ValueError:
            action_type = StructuredActionType.REJECT
        return StructuredAction(
            agent_id=self.name,
            action_type=action_type,
            scenario_id=scenario_id,
            version=version,
            evidence_id=str(parsed.get("evidence_id", "") or ""),
            rationale=str(parsed.get("rationale", ""))[:300],
            soft_target=dict(parsed.get("soft_target", {}) or {}),
            preference_weights=dict(parsed.get("preference_weights", {}) or {}),
            site_replacement=dict(parsed.get("site_replacement", {}) or {}),
        )

    def _parse_json_response(self, response: str) -> Dict:
        """解析LLM的JSON响应，带错误处理"""
        try:
            # 尝试直接解析
            return json.loads(response)
        except json.JSONDecodeError:
            # 尝试提取JSON代码块
            try:
                if "```json" in response:
                    json_str = response.split("```json")[1].split("```")[0].strip()
                    return json.loads(json_str)
                elif "```" in response:
                    json_str = response.split("```")[1].split("```")[0].strip()
                    return json.loads(json_str)
            except Exception as _bare_e:
                print(f"[warn] bare except caught: {_bare_e}", flush=True)
                pass

            # 部分兼容 API 会在 JSON 前输出推理文本。逐个起始符尝试解码，
            # 保留第一个完整对象，避免把有效提案降级成全零指标。
            decoder = json.JSONDecoder()
            for index, char in enumerate(response):
                if char not in "[{":
                    continue
                try:
                    value, _ = decoder.raw_decode(response[index:])
                except json.JSONDecodeError:
                    continue
                if isinstance(value, dict):
                    return value

            # 回退：返回原始文本包装
            return {"raw_response": response, "reasoning": response[:200]}


# ===== 具体Agent实现 （只传递参数，不执行=====

class EfficiencyAgent(ValueAgent):
    """效率Agent - 最大化服务覆盖率"""

    def __init__(self, spatial_engine, logger=None, rule_guided: bool = False):
        super().__init__(
            name="效率Agent",
            position=ValuePosition.EFFICIENCY, #规定agent角色
            spatial_engine=spatial_engine,
            logger=logger,
            rule_guided=rule_guided,
        )


class EquityAgent(ValueAgent):
    """公平Agent - 最小化区域间差距"""

    def __init__(self, spatial_engine, logger=None, rule_guided: bool = False):
        super().__init__(
            name="公平Agent",
            position=ValuePosition.EQUITY,
            spatial_engine=spatial_engine,
            logger=logger,
            rule_guided=rule_guided,
        )


class VulnerableAgent(ValueAgent):
    """弱势关怀Agent - 优先保护老年人口"""

    def __init__(self, spatial_engine, logger=None, rule_guided: bool = False):
        super().__init__(
            name="弱势关怀Agent",
            position=ValuePosition.VULNERABLE,
            spatial_engine=spatial_engine,
            logger=logger,
            rule_guided=rule_guided,
        )


class DomainExpertAgent(ValueAgent):
    """规范专家Agent - 符合规划标准"""

    def __init__(self, spatial_engine, logger=None, rule_guided: bool = False):
        super().__init__(
            name="规范专家Agent",
            position=ValuePosition.NORMATIVE,
            spatial_engine=spatial_engine,
            logger=logger,
            rule_guided=rule_guided,
        )

    def propose_initial_constraints(self, task: TaskConfig,
                                    policy_context: Optional[dict] = None) -> Proposal:
        """
        Round 1: 规范专家Agent提出初始约束。

        与基类的区别在于：注入 MetricStandardResolver 查询到的真实标准值，
        使规范专家的提案基于政策文件/标准条文，而非仅凭硬编码先验。
        policy_context 提供时，附加 R0 规则库注入的政策标准基线。
        """
        # 获取现状
        status = self.engine.query_status_quo(task.district, task.facility_type)
        current_metrics = status.get("current_metrics", {})

        # 查询指标标准值（通过 MetricStandardResolver 五级降级链）
        metric_evidence = self._fetch_metric_standards(task)

        # 规则引导上下文（R0 注入）
        policy_text = self._format_policy_context(policy_context) if policy_context else ""

        # 构建提示：在现状基础上追加真实标准证据
        prompt = f"""任务：为{task.district}规划{task.n_new}个{task.facility_type}设施。

区域现状：
- 总面积: {status.get('area_km2', 0):.1f} km²
- 总人口: {status.get('total_population', 0):,}
- 老年人口: {status.get('elderly_population', 0):,} ({status.get('elderly_ratio', 0):.1%})
- 现有设施: {status.get('existing_facilities_count', 0)}个
- 当前覆盖率: {current_metrics.get('coverage', 0):.1%}
- 当前Gini系数: {current_metrics.get('gini', 0):.3f}
- 当前老年覆盖率: {current_metrics.get('elderly_coverage', 0):.1%}

政策标准依据（来自规范库查询）：
{self._format_metric_evidence(metric_evidence)}

{policy_text}

请：
1. 分析现状与政策标准之间的差距
2. 基于上述真实标准提出具体约束条件（必须引用标准来源）
3. 说明预期结果和可能的权衡
4. （若规则上下文提供了诊断缺口信息）建议 coverage / gini / elderly_coverage 三项目标的相对权重，以 JSON 数字表示，三者和为 1

输出 JSON 格式示例：
{{
    "reasoning": "...",
    "proposal": {{
        "constraints": [...],
        "objective_weights": {{"coverage": 0.50, "gini": 0.20, "elderly_coverage": 0.30}}
    }}
}}

【重要】输出JSON时，"reasoning"字段必须包含基于上述街道数据的分析（不少于50字），不能为空。
"""

        # 调用LLM
        response = LLMCaller.chat([{"role": "user", "content": prompt}], self.system_prompt)
        parsed = self._parse_json_response(response)

        # 提取约束（兼容多种字段名 + 默认兜底）
        constraints = ConstraintSet()
        proposal_data = parsed.get("proposal", {})
        if not isinstance(proposal_data, dict):
            proposal_data = {}
        if not proposal_data:
            for key in ("constraints", "requirements", "proposal_constraints"):
                if isinstance(parsed.get(key), list) and parsed.get(key):
                    proposal_data = {"constraints": parsed[key]}
                    break
        raw_reasoning = (
            parsed.get("reasoning") or parsed.get("analysis")
            or parsed.get("justification") or parsed.get("explanation")
            or proposal_data.get("reasoning") or ""
        )

        # 新增：若 reasoning 为空或是模板化文本，用聚焦 prompt 重试一次
        _is_template_like = "价值立场" in str(raw_reasoning) or "默认提案" in str(raw_reasoning)
        if not raw_reasoning or len(str(raw_reasoning).strip()) < 10 or _is_template_like:
            retry_prompt = (
                f"你刚才为{task.district}提出了设施规划约束，但没有说明推理过程。"
                f"请用1-2句话解释：基于该街道现状（覆盖率{current_metrics.get('coverage', 0):.1%}、"
                f"Gini{current_metrics.get('gini', 0):.3f}、老年覆盖率{current_metrics.get('elderly_coverage', 0):.1%}），"
                f"作为{self.name}，你为什么提出这些约束？直接输出纯文本，不要JSON格式。"
            )
            try:
                retry_response = LLMCaller.chat(
                    [{"role": "user", "content": retry_prompt}],
                    self.system_prompt,
                    max_tokens=200,
                    require_json=False,
                )
                raw_reasoning = retry_response.strip().replace("\n", " ")[:200]
            except Exception:
                pass
        for c in proposal_data.get("constraints", []) or []:
            if not isinstance(c, dict):
                continue
            constraints.constraints.append(Constraint(
                metric=c.get("metric", ""),
                operator=c.get("operator", ">="),
                value=c.get("value", 0),
                rationale=c.get("rationale", str(raw_reasoning)[:100])
            ))
        # Fix 2A: 解析规范专家提出的目标权重建议（仅 ExpertOnly 模式使用）
        _raw_weights = (
            proposal_data.get("objective_weights")
            or parsed.get("objective_weights")
            or {}
        )
        if isinstance(_raw_weights, dict):
            _clean_weights = {}
            for k, v in _raw_weights.items():
                if k in ("coverage", "gini", "elderly_coverage"):
                    _clean_weights[k] = _safe_float(v)
            # 归一化
            _total = sum(_clean_weights.values())
            if _total > 0:
                _clean_weights = {k: round(v / _total, 4) for k, v in _clean_weights.items()}
                constraints.objective_weights = _clean_weights
                print(f"       [规范专家] 建议目标权重: {_clean_weights}", flush=True)

        # 规范专家默认约束：基于政策标准的综合平衡
        if not constraints.constraints:
            constraints.constraints.append(Constraint(metric="coverage", operator=">=", value=0.75, rationale="规范标准：基层医疗覆盖率不低于75%"))
            constraints.constraints.append(Constraint(metric="avg_travel_time", operator="<=", value=15, rationale="规范标准：15分钟步行可达"))
            if not raw_reasoning:
                raw_reasoning = "基于政策标准的默认规范提案"

        # 最终兜底：若 reasoning 仍为空或模板化，生成基于街道数据的上下文理由
        if not raw_reasoning or len(str(raw_reasoning).strip()) < 10 or "默认提案" in str(raw_reasoning):
            parts = []
            for c in constraints.constraints:
                if c.metric == "coverage" and c.operator in (">=", ">"):
                    parts.append(f"覆盖率需提升至{c.value:.0%}以上")
                elif c.metric == "gini" and c.operator in ("<=", "<"):
                    parts.append(f"Gini需控制在{c.value:.2f}以下")
                elif c.metric == "elderly_coverage" and c.operator in (">=", ">"):
                    parts.append(f"老年覆盖率需达到{c.value:.0%}以上")
                elif c.metric == "avg_travel_time" and c.operator in ("<=", "<"):
                    parts.append(f"平均出行时间需控制在{c.value:.0f}分钟内")
            if parts:
                raw_reasoning = (
                    f"{task.district}当前覆盖率{current_metrics.get('coverage', 0):.1%}、Gini{current_metrics.get('gini', 0):.3f}，"
                    f"作为{self.name}，我认为应{'，'.join(parts)}，以符合政策标准并改善公共服务水平。"
                )
            else:
                raw_reasoning = "基于政策标准的默认规范提案"

        # 提取预期指标（LLM未返回时基于约束自动推算，而非全部套用现状）
        expected = (
            proposal_data.get("expected_outcome")
            or proposal_data.get("expected_metrics")
            or parsed.get("expected_metrics")
            or {}
        )
        # 从约束中推算各指标的合理预期值
        def _constraint_target(metric_name: str, operator_preference: str = ">=") -> float | None:
            for c in constraints.constraints:
                if c.metric == metric_name:
                    if operator_preference in c.operator:
                        return _safe_float(c.value)
            return None

        cov_target = _constraint_target("coverage", ">=")
        gini_target = _constraint_target("gini", "<=")
        elder_target = _constraint_target("elderly_coverage", ">=")

        base_cov = float(current_metrics.get("coverage", 0) or 0)
        base_gini = float(current_metrics.get("gini", 0) or 0)
        base_elder = float(current_metrics.get("elderly_coverage", 0) or 0)

        metrics = Metrics(
            coverage=_safe_float(expected.get("coverage", cov_target if cov_target is not None else base_cov), base_cov),
            gini=_safe_float(expected.get("gini", gini_target if gini_target is not None else base_gini), base_gini),
            elderly_coverage=_safe_float(expected.get("elderly_coverage", elder_target if elder_target is not None else base_elder), base_elder)
        )

        proposal = Proposal(
            agent_name=self.name,
            constraints=constraints,
            expected_metrics=metrics,
            rationale=str(raw_reasoning)[:500]
        )

        # 记录日志（追加标准证据）
        if self.logger:
            self.logger.log_agent_action(
                self.name, "propose",
                {
                    "proposal": asdict(proposal) if hasattr(proposal, "__dataclass_fields__") else proposal.__dict__,
                    "metric_evidence": {k: v for k, v in metric_evidence.items() if v is not None}
                }
            )

        return proposal

    def _fetch_metric_standards(self, task: TaskConfig) -> Dict[str, Any]:
        """
        查询关键指标的标准值。

        rule_guided 模式：通过 MetricStandardResolver 查询规则库。
        非 rule_guided 模式：返回硬编码先验，完全隔离规则库。

        返回字典：{metric_name: {"value": ..., "source": ..., "confidence": ...}, ...}
        """
        if not getattr(self, "rule_guided", False):
            return {
                "coverage": {"value": 0.70, "unit": "ratio", "source": "hardcoded_prior_no_rules", "confidence": 0.5, "expr": "coverage >= 0.70"},
                "gini": {"value": 0.35, "unit": "ratio", "source": "hardcoded_prior_no_rules", "confidence": 0.5, "expr": "gini <= 0.35"},
                "elderly_coverage": {"value": 0.65, "unit": "ratio", "source": "hardcoded_prior_no_rules", "confidence": 0.5, "expr": "elderly_coverage >= 0.65"},
                "avg_travel_time": {"value": 15.0, "unit": "min", "source": "hardcoded_prior_no_rules", "confidence": 0.9, "expr": "avg_travel_time <= 15.0"},
            }

        try:
            from trade_off.knowledge.legacy.metric_standards import MetricStandardResolver
        except ImportError:
            return {}

        resolver = MetricStandardResolver(self.engine.data_client)

        # 将 facility_type 统一为中文 type_level2（resolver 需要中文）
        # 若已是中文则直接透传；若是英文则尝试通过 rule_vocab 映射
        type_level2 = self._canonicalize_facility_type(task.facility_type)

        metrics_to_query = ["coverage", "gini", "elderly_coverage", "avg_travel_time"]
        evidence = {}
        for metric in metrics_to_query:
            try:
                from trade_off.knowledge.runtime.compiler import NEGOTIATION_REFERENCE_STAGE
                std = resolver.resolve_metric(
                    type_level2, metric, district=task.district,
                    consumer_stage=NEGOTIATION_REFERENCE_STAGE,
                )
                if std.standard_value is not None:
                    evidence[metric] = {
                        "value": std.standard_value,
                        "unit": std.standard_unit,
                        "source": std.source,
                        "confidence": std.confidence,
                        "expr": std.requirement_expr,
                    }
            except Exception:
                continue
        return evidence

    @staticmethod
    def _canonicalize_facility_type(facility_type: str) -> str:
        """将 facility_type 统一为中文 type_level2，供 MetricStandardResolver 使用。"""
        # 若已是中文（含常见中文字符），直接返回
        if any("一" <= ch <= "鿿" for ch in facility_type):
            return facility_type
        # 尝试通过 rule_vocab 映射
        try:
            from trade_off.knowledge.domain.taxonomy import canonicalize_facility_type
            canonical = canonicalize_facility_type(facility_type)
            if canonical:
                return canonical
        except Exception:
            pass
        # 硬编码兜底映射（项目主要设施类型）
        hardcoded = {
            "community_health": "社区卫生服务中心",
            "hospital": "综合医院",
            "clinic": "诊所",
            "specialty_hospital": "专科医院",
            "emergency_center": "急救中心",
            "nursing_home": "老年护理机构",
        }
        return hardcoded.get(facility_type, facility_type)

    @staticmethod
    def _format_metric_evidence(evidence: Dict[str, Any]) -> str:
        """将指标标准证据格式化为 prompt 文本。"""
        if not evidence:
            return "  （未查询到具体标准值，请基于通用规划原则提出约束）"
        lines = []
        metric_labels = {
            "coverage": "覆盖率",
            "gini": "Gini系数（公平性）",
            "elderly_coverage": "老年人口覆盖率",
            "avg_travel_time": "平均出行时间",
        }
        for metric, data in evidence.items():
            label = metric_labels.get(metric, metric)
            val = data.get("value")
            unit = data.get("unit", "")
            src = data.get("source", "unknown")
            conf = data.get("confidence", 0.0)
            expr = data.get("expr", "")
            unit_str = f" {unit}" if unit and unit != "none" else ""
            lines.append(
                f"- {label}: 标准要求 {val}{unit_str} "
                f"(来源: {src}, 置信度: {conf:.2f}, 表达式: {expr})"
            )
        return "\n".join(lines)


class PlanningAuthorityAgent(DomainExpertAgent):
    """Planning authority stakeholder: planning compliance and land-use governance."""


class HealthServiceAgent(EfficiencyAgent):
    """Health-service stakeholder: service coverage and facility-capacity delivery."""


class CommunityGovernanceAgent(EquityAgent):
    """Community governance stakeholder: local service gaps and spatial equity."""


class ResidentRepresentativeAgent(VulnerableAgent):
    """Resident stakeholder: walkability, elderly access, and service convenience."""


# ===== 协调者Agent =====

class MediatorAgent:
    """
    协调者Agent

    不负责提出约束，而是整合各方约束、调解冲突、生成情景。
    """

    def __init__(self, spatial_engine, logger=None):
        self.engine = spatial_engine
        self.logger = logger

        if AgentPrompts:
            self.system_prompt = AgentPrompts.MEDIATOR_SYSTEM_PROMPT
        else:
            self.system_prompt = "你是中立的协调者，负责整合各方约束、调解冲突。"

    def integrate_constraints(
        self,
        agent_proposals: Dict[str, Proposal],
        critiques: List[Critique],
        metric_baseline: Optional[Dict[str, float]] = None,
        relative_guidance: bool = False,
        objective_weights: Optional[Dict[str, float]] = None,
        guidance_metadata: Optional[Dict[str, Any]] = None,
    ) -> ConstraintSet:
        """Merge strictest targets, preserving provenance and hardening."""
        import copy
        from trade_off.legacy_four_agent.shared.common.decision import metric_name
        integrated = ConstraintSet()
        if relative_guidance:
            integrated.objective_weights = dict(objective_weights or {})
            integrated.guidance_metadata = copy.deepcopy(guidance_metadata or {})
        merged = {}
        for agent_name, proposal in agent_proposals.items():
            for original in proposal.constraints.constraints:
                c = copy.deepcopy(original)
                c.metric = metric_name(c.metric)
                if not c.metric or c.operator not in (">=", ">", "<=", "<"):
                    continue
                c.sources = list(dict.fromkeys(c.sources + [agent_name]))
                direction = "lower" if c.operator in (">", ">=") else "upper"
                key = (c.metric, direction)
                if key not in merged:
                    merged[key] = c
                    continue
                old = merged[key]
                stricter = c.value > old.value if direction == "lower" else c.value < old.value
                if c.value == old.value and c.operator in (">", "<"):
                    stricter = True
                winner = c if stricter else old
                winner.sources = list(dict.fromkeys(old.sources + c.sources))
                winner.hardened_by_critique = old.hardened_by_critique or c.hardened_by_critique
                merged[key] = winner
        if relative_guidance and ("avg_travel_time", "upper") not in merged:
            merged[("avg_travel_time", "upper")] = Constraint(
                "avg_travel_time", "<=", float((metric_baseline or {}).get("avg_travel_time", 15.0)),
                "shared travel target", sources=["shared_travel_target"])
        integrated.constraints = list(merged.values())
        return integrated

    def _negotiated_lower_bound(self, values: List[float], hard_floor: Optional[float]) -> float:
        """v4.5.1: 取最严格下界（所有Agent提案的最大值），不再协商折中。
        P0-2: hard_floor 为 None 时，仅使用 Agent 提案值。"""
        if not values:
            if hard_floor is None:
                raise ValueError("_negotiated_lower_bound: values 为空且 hard_floor 为 None")
            return hard_floor
        if hard_floor is None:
            return max(values)
        return max(hard_floor, max(values))

    def _negotiated_upper_bound(self, values: List[float], hard_ceiling: Optional[float]) -> float:
        """v4.5.1: 取最严格上界（所有Agent提案的最小值），不再协商折中。
        P0-2: hard_ceiling 为 None 时，仅使用 Agent 提案值。"""
        if not values:
            if hard_ceiling is None:
                raise ValueError("_negotiated_upper_bound: values 为空且 hard_ceiling 为 None")
            return hard_ceiling
        if hard_ceiling is None:
            return min(values)
        return min(hard_ceiling, min(values))

    def generate_scenarios(
        self,
        integrated_constraints: ConstraintSet,
        task: TaskConfig
    ) -> List[Any]:
        """基于整合后的约束生成多个情景"""

        # 调用引擎搜索
        solutions = self.engine.search_pareto(
            integrated_constraints, task.district, task.n_new, task.facility_type
        )

        scenarios = []
        for i, sol in enumerate(solutions[:3], 1):  # 最多3个情景
            from trade_off.legacy_four_agent.shared.common.core_types import Scenario

            scenario = Scenario(
                name=f"情景{i}: {sol.get('objective', 'balanced')}",
                facilities=sol.get("sites", []),
                metrics=Metrics(**sol.get("metrics", {})),
                value_tradeoff=sol.get("trade_off", f"基于{sol.get('objective', 'balanced')}目标优化")
            )
            scenarios.append(scenario)

        # 记录日志
        if self.logger:
            self.logger.log_scenario_generation([
                {"name": s.name, "metrics": s.metrics.__dict__}
                for s in scenarios
            ])

        return scenarios


if __name__ == "__main__":
    # 测试Agent
    print("=" * 60)
    print("Agent模块测试")
    print("=" * 60)

    # 创建模拟引擎
    from trade_off.legacy_four_agent.backend.spatial_engine import SpatialEngine
    engine = SpatialEngine()

    # 创建Agent
    agents = [
        EfficiencyAgent(engine),
        EquityAgent(engine),
        VulnerableAgent(engine),
        DomainExpertAgent(engine),
    ]

    # 创建任务
    task = TaskConfig(
        task_id="test_001",
        district="武昌区",
        facility_type="community_health",
        n_new=3
    )

    print("\n【测试各Agent提案】")
    for agent in agents:
        print(f"\n{'='*40}")
        print(f"Agent: {agent.name}")
        print(f"{'='*40}")

        proposal = agent.propose_initial_constraints(task)
        print(f"\n提案理由: {proposal.rationale[:150]}...")
        print(f"约束条件:")
        for c in proposal.constraints.constraints:
            print(f"  - {c.metric} {c.operator} {c.value}")
        print(f"预期指标: coverage={proposal.expected_metrics.coverage:.1%}, "
              f"gini={proposal.expected_metrics.gini:.3f}")

    print("\n" + "=" * 60)
    print("测试完成")
    print("=" * 60)
