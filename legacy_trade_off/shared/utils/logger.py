"""
trade_off/utils/logger.py - 协商过程日志记录器

提供详细的协商过程记录，支持：
1. 结构化JSON日志（用于存储和后续分析）
2. 富文本终端输出（用于实时监控）
3. Markdown报告（用于人工阅读和分享）
4. HTML交互式报告（用于演示）
"""
import json
import os
from datetime import datetime
from typing import Dict, List, Optional, Any
from dataclasses import asdict, is_dataclass
from pathlib import Path

from trade_off.legacy_four_agent.shared.common.config import LOG_DIR


class NegotiationLogger:
    """协商过程日志记录器"""

    def __init__(self, task_id: str, log_dir: Optional[str] = None):
        if log_dir is None:
            log_dir = LOG_DIR
        self.task_id = task_id
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)

        self.start_time = datetime.now()
        self.rounds: List[Dict] = []
        self.current_round = 0

        # 元数据
        self.metadata = {
            "task_id": task_id,
            "start_time": self.start_time.isoformat(),
            "version": "2.0",
        }

        # 统计信息
        self.stats = {
            "total_agent_messages": 0,
            "total_engine_calls": 0,
            "total_critiques": 0,
            "evidence_based_critiques": 0,
        }

    def log_round_start(self, round_num: int, round_type: str, description: str = ""):
        """记录轮次开始"""
        self.current_round = round_num
        round_entry = {
            "round_num": round_num,
            "round_type": round_type,
            "description": description,
            "timestamp": datetime.now().isoformat(),
            "events": [],
        }
        self.rounds.append(round_entry)

        # 终端输出
        print(f"\n{'='*80}")
        print(f"  第 {round_num} 轮: {self._get_round_name(round_type)}")
        if description:
            print(f"  {description}")
        print(f"{'='*80}")

    def log_agent_action(self, agent_name: str, action: str, details: Dict[str, Any]):
        """记录Agent行为"""
        event = {
            "type": "agent_action",
            "timestamp": datetime.now().isoformat(),
            "agent": agent_name,
            "action": action,
            "details": self._serialize(details),
        }
        self._add_event(event)
        self.stats["total_agent_messages"] += 1

        # 终端输出
        action_mark = self._get_action_emoji(action)
        print(f"\n  [{action_mark}] [{agent_name}] {self._get_action_name(action)}")

        # 输出关键信息
        if "proposal" in details:
            p = details["proposal"]
            print(f"      提案: {p.get('rationale', '无说明')[:80]}...")
            # constraints 是 ConstraintSet 类型，结构为 {"constraints": [...], "priority_areas": [...]}
            constraints_data = p.get("constraints", {})
            if isinstance(constraints_data, dict):
                constraint_list = constraints_data.get("constraints", [])
            elif isinstance(constraints_data, list):
                constraint_list = constraints_data
            else:
                constraint_list = []
            for c in constraint_list:
                if isinstance(c, dict):
                    print(f"      约束: {c.get('metric')} {c.get('operator')} {c.get('value')}")

        if "critique" in details:
            c = details["critique"]
            print(f"      批评: {c.get('content', '无内容')[:80]}...")
            if c.get("reasoning"):
                print(f"      推理: {c['reasoning'][:80]}...")
            if c.get("evidence"):
                print(f"      证据: {c['evidence'].get('description', '无')[:60]}...")

        if "metrics" in details:
            m = details["metrics"]
            print(f"      指标: coverage={m.get('coverage', 0):.2%}, gini={m.get('gini', 0):.3f}")

    def log_engine_call(self, method: str, params: Dict, result: Dict):
        """记录空间计算引擎调用"""
        event = {
            "type": "engine_call",
            "timestamp": datetime.now().isoformat(),
            "method": method,
            "params": self._serialize(params),
            "result_summary": self._summarize_result(result),
        }
        self._add_event(event)
        self.stats["total_engine_calls"] += 1

    def log_consensus_extraction(self, proposals: Dict, consensus: Dict):
        """记录共识提取过程"""
        event = {
            "type": "consensus_extraction",
            "timestamp": datetime.now().isoformat(),
            "proposals_count": len(proposals),
            "extracted_constraints": consensus,
        }
        self._add_event(event)

        # 终端输出
        print(f"\n  [共识] 共识提取:")
        for metric, value in consensus.items():
            print(f"      {metric}: {value}")

    def log_conflict(self, conflict_type: str, description: str,
                     involved_agents: List[str], resolution: Optional[str] = None):
        """记录冲突和调解"""
        event = {
            "type": "conflict",
            "timestamp": datetime.now().isoformat(),
            "conflict_type": conflict_type,
            "description": description,
            "involved_agents": involved_agents,
            "resolution": resolution,
        }
        self._add_event(event)
        self.stats["total_critiques"] += 1

        # 终端输出
        print(f"\n  [警告] 冲突检测:")
        print(f"      类型: {conflict_type}")
        print(f"      描述: {description}")
        print(f"      涉及: {', '.join(involved_agents)}")
        if resolution:
            print(f"      调解: {resolution}")

    def log_scenario_generation(self, scenarios: List[Dict]):
        """记录情景生成"""
        event = {
            "type": "scenario_generation",
            "timestamp": datetime.now().isoformat(),
            "scenario_count": len(scenarios),
            "scenarios": scenarios,
        }
        self._add_event(event)

        # 终端输出
        print(f"\n  [情景] 生成情景 ({len(scenarios)}个):")
        for i, s in enumerate(scenarios, 1):
            print(f"      情景{i}: {s.get('name', '未命名')}")
            if "metrics" in s:
                m = s["metrics"]
                print(f"        coverage={m.get('coverage', 0):.1%}, gini={m.get('gini', 0):.3f}")

    def log_final_result(self, result: Dict):
        """记录最终结果"""
        self.end_time = datetime.now()
        self.duration = (self.end_time - self.start_time).total_seconds()

        event = {
            "type": "final_result",
            "timestamp": self.end_time.isoformat(),
            "duration_seconds": self.duration,
            "result": self._serialize(result),
        }
        self._add_event(event)

        # 终端输出
        print(f"\n{'='*80}")
        print(f"  [OK] 协商完成")
        print(f"  [时间] 耗时: {self.duration:.1f}秒")
        print(f"{'='*80}")

    def log_event(self, event_type: str, **details):
        """Record an arbitrary custom event (generic interface)."""
        from datetime import datetime
        event = {'type': event_type, 'timestamp': datetime.now().isoformat()}
        for k, v in details.items():
            event[k] = self._serialize(v)
        self._add_event(event)

    def _add_event(self, event: Dict):
        """添加事件到当前轮次"""
        if self.rounds:
            self.rounds[-1]["events"].append(event)

    def _serialize(self, obj: Any) -> Any:
        """序列化对象"""
        if is_dataclass(obj):
            return asdict(obj)
        elif isinstance(obj, dict):
            return {k: self._serialize(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [self._serialize(item) for item in obj]
        return obj

    def _summarize_result(self, result: Dict) -> Dict:
        """总结引擎返回结果"""
        if "coverage" in result:
            return {
                "coverage": result.get("coverage"),
                "gini": result.get("gini"),
            }
        return {"keys": list(result.keys())[:5]}

    def _get_round_name(self, round_type: str) -> str:
        """获取轮次中文名称"""
        names = {
            "proposal": "各自提案",
            "critique": "交叉批评",
            "adjustment": "迭代调整",
            "synthesis": "综合产出",
        }
        return names.get(round_type, round_type)

    def _get_action_emoji(self, action: str) -> str:
        """获取行为标记"""
        marks = {
            "propose": "提案",
            "critique": "批评",
            "adjust": "调整",
            "interpret": "解读",
            "query": "查询",
        }
        return marks.get(action, "*")

    def _get_action_name(self, action: str) -> str:
        """获取行为中文名称"""
        names = {
            "propose": "提交提案",
            "critique": "提出批评",
            "adjust": "调整提案",
            "interpret": "方案解读",
            "query": "查询数据",
        }
        return names.get(action, action)

    # ===== 输出方法 =====

    def save_json(self) -> str:
        """保存为JSON格式日志"""
        output = {
            "metadata": self.metadata,
            "statistics": self.stats,
            "rounds": self.rounds,
        }

        # P0-fix: 从第四轮 events 中提取顶层字段，方便后续读取
        final_result = None
        interpretations = {}
        for round_data in self.rounds:
            if round_data.get('round_type') == 'synthesis':
                for event in round_data.get('events', []):
                    if event.get('type') == 'final_result':
                        final_result = event.get('result', {})
                    elif event.get('type') == 'agent_action' and event.get('action') == 'interpret':
                        agent = event.get('agent', '')
                        interp = event.get('details', {}).get('interpretation', '')
                        if agent and interp:
                            interpretations[agent] = interp

        if final_result:
            output['final_result'] = final_result
            output['final_scenarios'] = final_result.get('final_scenarios') or final_result.get('scenarios', [])
            output['selected_sites'] = final_result.get('selected_sites') or final_result.get('sites', [])
        if interpretations:
            output['interpretations'] = interpretations

        filepath = self.log_dir / f"{self.task_id}.json"
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(output, f, ensure_ascii=False, indent=2)

        print(f"\n  [保存] JSON日志已保存: {filepath}")
        return str(filepath)

    def save_markdown(self) -> str:
        """生成Markdown格式报告"""
        lines = []
        lines.append(f"# 协商过程报告: {self.task_id}")
        lines.append(f"\n**生成时间**: {self.start_time.strftime('%Y-%m-%d %H:%M:%S')}")
        if hasattr(self, 'duration'):
            lines.append(f"\n**总耗时**: {self.duration:.1f}秒")
        lines.append(f"\n---\n")

        # 统计概览
        lines.append("## 📊 统计概览\n")
        lines.append(f"- Agent消息数: {self.stats['total_agent_messages']}")
        lines.append(f"- 引擎调用次数: {self.stats['total_engine_calls']}")
        lines.append(f"- 总批评数: {self.stats['total_critiques']}")
        lines.append(f"\n---\n")

        # 各轮详情
        for round_data in self.rounds:
            lines.append(f"\n## {self._get_round_name(round_data['round_type'])} (第{round_data['round_num']}轮)\n")
            lines.append(f"**时间**: {round_data['timestamp']}\n")

            for event in round_data.get("events", []):
                etype = event.get("type")

                if etype == "agent_action":
                    agent = event.get("agent", "Unknown")
                    action = self._get_action_name(event.get("action", ""))
                    lines.append(f"\n### {self._get_action_emoji(event.get('action', ''))} [{agent}] {action}\n")

                    details = event.get("details", {})
                    if "proposal" in details:
                        p = details["proposal"]
                        lines.append(f"**提案理由**: {p.get('rationale', '无')}\n")
                        # constraints 是 ConstraintSet 类型，结构为 {"constraints": [...], "priority_areas": [...]}
                        constraints_data = p.get("constraints", {})
                        if isinstance(constraints_data, dict):
                            constraint_list = constraints_data.get("constraints", [])
                        elif isinstance(constraints_data, list):
                            constraint_list = constraints_data
                        else:
                            constraint_list = []
                        if constraint_list:
                            lines.append("**约束条件**:\n")
                            for c in constraint_list:
                                if isinstance(c, dict):
                                    lines.append(f"- {c.get('metric')} {c.get('operator')} {c.get('value')}\n")

                    if "critique" in details:
                        c = details["critique"]
                        lines.append(f"**批评内容**: {c.get('content', '无')}\n")
                        if c.get("reasoning"):
                            lines.append(f"**推理依据**: {c.get('reasoning')}\n")
                        if c.get("evidence"):
                            e = c["evidence"]
                            lines.append(f"**证据**: {e.get('description', '无')}\n")

                    # P0-fix: 第四轮方案解读（action=interpret）
                    if event.get("action") == "interpret" and "interpretation" in details:
                        lines.append(f"**解读内容**: {details['interpretation']}\n")

                elif etype == "conflict":
                    lines.append(f"\n### ⚠️ 冲突\n")
                    lines.append(f"**类型**: {event.get('conflict_type')}\n")
                    lines.append(f"**描述**: {event.get('description')}\n")
                    lines.append(f"**涉及Agent**: {', '.join(event.get('involved_agents', []))}\n")
                    if event.get("resolution"):
                        lines.append(f"**调解方案**: {event['resolution']}\n")

                elif etype == "scenario_generation":
                    lines.append(f"\n### [情景] 生成情景\n")
                    for s in event.get("scenarios", []):
                        lines.append(f"- **{s.get('name')}**: {s.get('value_tradeoff', '无描述')}\n")

        # 添加最终结果
        lines.append("\n## 最终结果\n")

        # P0-fix: 从第四轮 events 中提取 final_result 和解读
        final_result_data = None
        for round_data in self.rounds:
            if round_data.get('round_type') == 'synthesis':
                for event in round_data.get('events', []):
                    if event.get('type') == 'final_result':
                        final_result_data = event.get('result', {})
                    elif event.get('type') == 'consensus_extraction':
                        ec = event.get('extracted_constraints', {})
                        if ec:
                            lines.append("### 共识约束\n")
                            for metric, value in ec.items():
                                lines.append(f"- {metric}: {value}\n")
                            lines.append("\n")

        if final_result_data:
            # 最终情景
            scenarios = final_result_data.get('final_scenarios') or final_result_data.get('scenarios', [])
            if scenarios:
                lines.append("### 最终情景\n")
                lines.append("| 情景名称 | 覆盖率 | Gini系数 | 老年覆盖 | 平均出行时间 |\n")
                lines.append("|---------|--------|----------|----------|-------------|\n")
                for s in scenarios:
                    sdict = s if isinstance(s, dict) else {}
                    name = sdict.get('name', '-')
                    metrics = sdict.get('metrics', {})
                    if not isinstance(metrics, dict):
                        metrics = {}
                    cov = metrics.get('coverage', 0)
                    gini = metrics.get('gini', 0)
                    eld = metrics.get('elderly_coverage', 0)
                    trav = metrics.get('avg_travel_time', 0)
                    lines.append(f"| {name} | {cov:.1%} | {gini:.3f} | {eld:.1%} | {trav:.1f}min |\n")
                lines.append("\n")

            # 最终选中站点
            sites = final_result_data.get('selected_sites') or final_result_data.get('sites', [])
            if sites:
                lines.append(f"### 选中站点（{len(sites)}个）\n")
                for i, site in enumerate(sites):
                    sdict = site if isinstance(site, dict) else {}
                    lat = sdict.get('lat', sdict.get('latitude', '?'))
                    lon = sdict.get('lon', sdict.get('longitude', '?'))
                    lines.append(f"{i+1}. ({lat}, {lon})\n")
                lines.append("\n")
        else:
            # 兼容旧格式：尝试读取JSON中的最终结果
            json_path = self.log_dir / f"{self.task_id}.json"
            if json_path.exists():
                try:
                    with open(json_path, 'r', encoding='utf-8') as f:
                        full_data = json.load(f)
                    final_scenarios = full_data.get('final_scenarios', [])
                    if final_scenarios:
                        lines.append("\n### 最终情景\n")
                        lines.append("| 情景名称 | 覆盖率 | Gini系数 | 权衡说明 |\n")
                        lines.append("|---------|--------|----------|----------|\n")
                        for s in final_scenarios:
                            name = s.get('name', '-')
                            metrics = s.get('metrics', {})
                            if isinstance(metrics, dict):
                                cov = metrics.get('coverage', 0)
                                gini = metrics.get('gini', 0)
                            else:
                                cov = getattr(metrics, 'coverage', 0)
                                gini = getattr(metrics, 'gini', 0)
                            tradeoff = s.get('value_tradeoff', '-')
                            lines.append(f"| {name} | {cov:.1%} | {gini:.3f} | {tradeoff} |\n")

                    # 添加解读
                    interpretations = full_data.get('interpretations', {})
                    if interpretations:
                        lines.append("\n### Agent解读\n")
                        for agent, interp in interpretations.items():
                            lines.append(f"\n**[{agent}]** ")
                            if isinstance(interp, str):
                                if interp.startswith('{'):
                                    try:
                                        interp_dict = json.loads(interp)
                                        reasoning = interp_dict.get('reasoning', interp)
                                        lines.append(f"{reasoning}\n")
                                    except:
                                        lines.append(f"{interp}\n")
                                else:
                                    lines.append(f"{interp}\n")
                            else:
                                lines.append(f"{str(interp)}\n")
                except Exception as e:
                    lines.append(f"\n*注：读取详细结果时出错: {e}*\n")

        filepath = self.log_dir / f"{self.task_id}.md"
        with open(filepath, "w", encoding="utf-8") as f:
            f.writelines(lines)

        print(f"  [保存] Markdown报告已保存: {filepath}")
        return str(filepath)

    def generate_summary(self) -> str:
        """生成简洁的摘要"""
        lines = []
        lines.append(f"\n{'='*80}")
        lines.append(f"  [摘要] 协商摘要: {self.task_id}")
        lines.append(f"{'='*80}")

        if hasattr(self, 'duration'):
            lines.append(f"\n  [时间] 总耗时: {self.duration:.1f}秒")
        lines.append(f"  [消息] Agent消息: {self.stats['total_agent_messages']}")
        lines.append(f"  [引擎] 引擎调用: {self.stats['total_engine_calls']}")
        lines.append(f"  [批评] 批评次数: {self.stats['total_critiques']}")

        # 各轮要点
        lines.append(f"\n  [要点] 协商要点:")
        for round_data in self.rounds:
            rtype = round_data.get("round_type", "")
            rnum = round_data.get("round_num", 0)

            if rtype == "proposal":
                count = sum(1 for e in round_data.get("events", [])
                          if e.get("type") == "agent_action" and e.get("action") == "propose")
                lines.append(f"    R{rnum}: {count}个Agent提交初始提案")

            elif rtype == "critique":
                count = sum(1 for e in round_data.get("events", [])
                          if e.get("type") == "agent_action" and e.get("action") == "critique")
                lines.append(f"    R{rnum}: 产生{count}条批评意见")

            elif rtype == "synthesis":
                for e in round_data.get("events", []):
                    if e.get("type") == "scenario_generation":
                        lines.append(f"    R{rnum}: 生成{e.get('scenario_count', 0)}个最终情景")

        lines.append(f"\n{'='*80}\n")
        return "\n".join(lines)
