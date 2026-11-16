"""
trade_off/agents/protocol.py - 四轮协商协议 v2.0（协商系统并入 agents）

核心编排器：管理从R1到R4的完整协商流程。
集成日志记录、可视化和详细的过程追踪。

四轮协商：
R1: 各自提案 - 各Agent基于价值立场提出初始约束
R2: 交叉批评 - Agent相互批评，必须基于数据证据
R3: 迭代调整 - Agent根据批评调整提案
R4: 综合产出 - 协调者整合约束，生成多个情景
"""
from typing import Dict, List, Any, Optional
from datetime import datetime
import copy
import math
import os
from trade_off.legacy_four_agent.shared.common.decision import (
    DEFAULT_WEIGHTS, normalized_weights, runtime_config, metric_name,
    constraint_snapshot, snapshot_changed, target_violations, target_penalty,
    weighted_utility, serialize_constraints,
    target_violation_detail, target_violation_score,
    compute_reachable_bounds, counterfactual_ranking,
    jointly_feasible, project_to_reachable, normalized_target_penalty,
    relax_to_joint_feasible, hard_policy_target_audit,
    ensure_normative_hard_constraints, ensure_aspirational_travel_target,
)

# 导入核心类型
from trade_off.legacy_four_agent.shared.common.core_types import (
    NegotiationRound, Scenario, Metrics, ConstraintSet,
    TaskConfig, Proposal, Critique, serialize_proposal
)

# 导入Agent
from trade_off.legacy_four_agent.agents.core import (
    EfficiencyAgent, EquityAgent, VulnerableAgent,
    DomainExpertAgent, MediatorAgent
)

# 导入空间计算引擎
from trade_off.legacy_four_agent.backend.spatial_engine import SpatialEngine

# v4.5: 约束方向合法性校验（模块级常量，R1/R3 共用）
_VALID_OPERATORS = {
    "coverage": {">=", ">"},
    "elderly_coverage": {">=", ">"},
    "gini": {"<=", "<"},
    "accessibility_gini": {"<=", "<"},
    "avg_travel_time": {"<=", "<"},
}

# 导入日志和可视化
try:
    from trade_off.legacy_four_agent.shared.utils.logger import NegotiationLogger
    from trade_off.legacy_four_agent.shared.utils.visualizer import NegotiationVisualizer
except ImportError:
    NegotiationLogger = None
    NegotiationVisualizer = None

# 导入配置
from trade_off.legacy_four_agent.shared.common.config import (
    MAX_ROUNDS, LOG_LEVEL, OUTPUT_FORMATS, LOG_DIR, VISUALIZATION_DIR,
    OPTIMIZATION_ITERATIONS, OPTIMIZATION_IMPROVEMENT_EPS, SAVE_LOG
)
from trade_off.knowledge.legacy.metric_standards import MetricStandardResolver
from trade_off.knowledge.runtime.compiler import NEGOTIATION_CONSTRAINT_STAGE



def _site_set_hash(facilities):
    """基于坐标去重，不受 rationale/name/capacity 影响。"""
    coords = []
    for s in (facilities or []):
        if isinstance(s, dict):
            lon = float(s.get("lon", s.get("longitude", 0)))
            lat = float(s.get("lat", s.get("latitude", 0)))
        else:
            lon = float(getattr(s, "lon", 0))
            lat = float(getattr(s, "lat", 0))
        coords.append((round(lon, 6), round(lat, 6)))
    return tuple(sorted(coords))


class DeliberationProtocol:
    """
    四轮协商协议

    完整的协商流程编排，包含详细的过程记录和可视化。
    """

    def __init__(self, max_rounds: int = MAX_ROUNDS, enable_critiques: bool = True,
                 rule_guided: bool = False, rule_only_expert: bool = False,
                 value_only_rule: bool = False, engine=None, run_config=None,
                 external_proposals=None):
        # v5.9-v13: 外部注入初始提案（用于配对消融：有/无批评使用相同R1提案）
        self.external_proposals = external_proposals
        # 共享 engine 复用 case_context / 候选池缓存；未传入时自建。
        self.engine = engine if engine is not None else SpatialEngine()
        self.runtime_options = dict(run_config or runtime_config())
        self.decision_trace = {}
        self.max_rounds = max_rounds
        self.enable_critiques = enable_critiques
        # 规则引导模式：将 R0 加载的政策标准 + 优先级规则注入各价值 Agent 的约束生成
        self.rule_guided = rule_guided
        # 仅规范专家 Agent 引入规则：其他价值 Agent 保持纯价值判断，
        # 只有规范专家 Agent 接收规则上下文。必须与 rule_guided=True 同时使用。
        self.rule_only_expert = rule_only_expert and rule_guided
        # 仅价值 Agent 引入规则，不添加规范专家 Agent：
        # 3个价值Agent全部接收规则上下文，但无专家Agent参与协商。
        # 必须与 rule_guided=True 同时使用，与 rule_only_expert 互斥。
        self.value_only_rule = value_only_rule and rule_guided and not rule_only_expert

        # 初始化日志记录器（如果可用）
        self.logger = None
        self.visualizer = None

        # 初始化Agent（日志记录器将在run时注入）
        self.agents = []
        self.mediator = None

        # 协商状态
        self.proposals: Dict[str, Proposal] = {}
        self.critiques: List[Critique] = []
        self.adjusted_proposals: Dict[str, Proposal] = {}
        self.final_scenarios: List[Scenario] = []
        self.interpretations: Dict[str, str] = {}
        self.optimization_history: List[Dict[str, Any]] = []
        self.metric_baselines: Dict[str, float] = {}
        self.metric_baseline_evidence: Dict[str, Dict[str, Any]] = {}
        self.diagnostic_guidance: Dict[str, Any] = {}
        # 规则引导上下文：政策标准基线 + 优先级规则（按 agent 关注指标筛好）
        self.policy_context: Dict[str, Any] = {}
        # 协商元数据（模型性能指标用）
        self._adopted_adjustment_count = 0
        # v5.9: 协商采纳审计（细粒度统计）
        self._negotiation_audit = {
            "total_critiques": 0,
            "valid_critiques": 0,
            "r3_adjustment_requested": 0,
            "r3_adjustment_accepted": 0,
            "r3_adjustment_rejected": 0,
            "r3_rejection_reasons": [],
            "r4_constraint_updates_applied": 0,
            "r4_weight_updates_applied": 0,
            "r4_tighten_details": [],
            "r4_weight_details": [],
        }
        # v5.7: 场景自适应+角色自适应参数（在_run_round1_proposal中计算）
        self._adaptive_params = None

    # 指标 → Agent 关注关键词（用于筛选注入哪些优先级规则）
    AGENT_RULE_KW = {
        "效率Agent": ["覆盖", "可及", "布局", "均衡", "效率", "15分钟"],
        "公平Agent": ["公平", "均衡", "均等", "布局", "差异"],
        "弱势关怀Agent": ["老年", "友善", "养老", "弱势", "儿童"],
        "规范专家Agent": ["标准", "规范", "建设", "用地", "配置", "规划"],
    }

    def _load_priority_rules(self, task: TaskConfig) -> List[Dict]:
        """从规则库加载与当前设施类型相关的优先级规则（定性指导）。"""
        if not self.rule_guided:
            return []
        try:
            db = self.engine.data_client
            rows = db.query(
                "SELECT rule_name, priority_expr, rule_type, severity, source_title, type_level2, "
                "priority_level, scenario_type "
                "FROM rules_priorities WHERE active = TRUE"
            )
        except Exception as exc:
            if self.logger and hasattr(self.logger, "log_event"):
                try:
                    self.logger.log_event("priority_rules_load_failed", error=str(exc))
                except Exception:
                    pass
            return []
        # 按设施类型过滤（type_level2 含当前类型或"基层医疗卫生机构"别名或全局）
        relevant = []
        for r in rows:
            scopes = list(r.get("type_level2") or [])
            if scopes and task.facility_type not in scopes:
                continue
            blob = " ".join(str(r.get(key) or "") for key in ("rule_name", "priority_expr", "rule_type"))
            if any(term in blob.lower() for term in ("床位", "人员编制", "编制床位", "capacity")):
                continue
            if not any(term in blob for term in ("15分钟", "可达", "老年", "公平", "均衡", "用地", "土地", "间距")):
                continue
            relevant.append({
                "rule_name": r["rule_name"],
                "priority_expr": r["priority_expr"],
                "rule_type": r["rule_type"],
                "severity": r["severity"],
                "source": r["source_title"],
            })
        return relevant

    def _load_agent_position_rules(self, agent_role: str) -> List[Dict]:
        """v4.6: 从 rules_agent_position 加载与特定Agent立场匹配的规则。"""
        if not self.rule_guided:
            return []
        try:
            db = self.engine.data_client
            rows = db.query(
                "SELECT rule_id, agent_role, rule_name, priority_expr, priority_weight, "
                "position_rationale, priority_level "
                "FROM rules_agent_position WHERE active = TRUE AND agent_role = %s",
                (agent_role,),
            )
            return list(rows)
        except Exception:
            return []

    def _load_metric_baselines(self, task: TaskConfig) -> Dict[str, float]:
        """Load policy standards for negotiation.

        rule_guided 模式：查询规则库获取真实政策标准。
        非 rule_guided 模式：使用基于现状的硬编码先验，完全隔离规则库。
        """
        evidence: Dict[str, Dict[str, Any]] = {}
        if not self.rule_guided:
            # Option A: 非规则模式完全不加载政策硬约束阈值，完全由价值 Agent
            # 从各自立场出发提案，才能体现“无规则介入”的消融语义。
            evidence["mode"] = {
                "rule_guided": False,
                "source": "no_policy_baseline_loaded",
                "note": "非规则方法不预置 coverage/gini/elderly/facility_density 政策阈值",
            }
            self.metric_baseline_evidence = evidence
            return {}

        resolver = MetricStandardResolver(self.engine.data_client)
        baselines: Dict[str, float] = {}
        metrics = ("coverage", "gini", "elderly_coverage", "avg_travel_time")
        for metric in metrics:
            std = resolver.resolve_metric(
                task.facility_type, metric, district=task.district,
                consumer_stage=NEGOTIATION_CONSTRAINT_STAGE,
            )
            if std.standard_value is None:
                continue
            source_class = std.source_class or std.source
            if source_class not in {"policy_exact", "policy_inherited"}:
                # 保留可追溯记录，但给出明确警告
                evidence[metric] = {
                    "source_class": source_class,
                    "rule_ids": list(std.rule_ids),
                    "binding_ids": list(std.binding_ids),
                    "requirement_expr": std.requirement_expr,
                    "warning": f"政策规则未命中（来源={source_class}），协商约束基于模型默认值",
                }
                if self.logger:
                    self.logger.log_event(
                        "metric_baseline_fallback",
                        metric=metric,
                        source_class=source_class,
                        warning="政策规则未命中，协商约束基于模型默认值",
                    )
                continue
            baselines[metric] = float(std.standard_value)
            evidence[metric] = {
                "source_class": source_class,
                "rule_ids": list(std.rule_ids),
                "binding_ids": list(std.binding_ids),
                "requirement_expr": std.requirement_expr,
            }
        self.metric_baseline_evidence = evidence
        return baselines

    def _initialize_agents(self):
        """初始化Agent并注入日志记录器。

        非规则引导模式只保留 3 个价值立场 Agent，完全排除规范专家 Agent。
        规则引导模式默认 4 个 Agent 都接收规则。
        rule_only_expert 模式：4 个 Agent 参与协商，但仅规范专家 Agent 接收规则。
        """
        # value agents 的 rule_guided：只有在“全 Agent 规则”模式下才为 True
        value_rule_guided = self.rule_guided and not self.rule_only_expert
        self.agents = [
            EfficiencyAgent(self.engine, self.logger, rule_guided=value_rule_guided),
            EquityAgent(self.engine, self.logger, rule_guided=value_rule_guided),
            VulnerableAgent(self.engine, self.logger, rule_guided=value_rule_guided),
        ]
        # 只有 rule_only_expert 模式才添加规范专家Agent
        # Rules+MultiAgent 是3价值Agent全规则引导，无专家
        if self.rule_only_expert:
            self.agents.append(DomainExpertAgent(self.engine, self.logger, rule_guided=True))
        if self.rule_only_expert:
            print("  [初始化] 规则仅专家模式：4 个 Agent 参与（3价值+1专家），仅规范专家引入规则")
        elif self.rule_guided:
            print("  [初始化] 规则引导模式：启用 3 个价值 Agent（全部引入规则，不含规范专家）")
        else:
            print("  [初始化] 非规则引导模式：启用 3 个价值 Agent（不含规范专家）")
        # P4: 黑板=任务记忆——所有价值 Agent 共享同一黑板与工具上下文
        # （工具证据/可达边界缓存跨 Agent 复用，空间搜索预算全任务共享）
        if not hasattr(self, "blackboard") or self.blackboard is None:
            from trade_off.legacy_four_agent.agents.blackboard import DecisionBlackboard
            self.blackboard = DecisionBlackboard(task=getattr(self, "task", None))
        for agent in self.agents:
            agent.tool_ctx.blackboard = self.blackboard
        self.mediator = MediatorAgent(self.engine, self.logger)

    def run(self, task: TaskConfig) -> Dict[str, Any]:
        """
        执行完整协商流程

        Args:
            task: 任务配置

        Returns:
            包含协商结果的字典
        """
        # 初始化日志记录器
        if SAVE_LOG and NegotiationLogger:
            self.logger = NegotiationLogger(task.task_id, log_dir=LOG_DIR)
            self.logger.metadata.update({
                "district": task.district,
                "facility_type": task.facility_type,
                "n_new": task.n_new,
                "data_mode": "postgis"
            })

        # 初始化可视化器
        if SAVE_LOG and NegotiationVisualizer:
            self.visualizer = NegotiationVisualizer(output_dir=VISUALIZATION_DIR)

        # 初始化Agent
        self._initialize_agents()

        # Fix 3.2: 保存任务随机种子，确保协商内部 NSGA-II 与 task.random_seed 一致
        self.task_random_seed = int(getattr(task, "random_seed", 42))

        self.metric_baselines = self._load_metric_baselines(task)
        if self.metric_baselines:
            print("  [政策约束] 已加载运行时绑定标准：")
            for metric, value in self.metric_baselines.items():
                print(f"    - {metric}: {value}")

        # 诊断指导：所有模式都计算，用于为价值 Agent 提供方向性目标。
        # 诊断缺口本身来自街道数据，规则库信息已在规则引导模式的 metric_baselines 中体现。
        self.diagnostic_guidance = self.engine.diagnostic_objective_guidance(
            task.district, task.facility_type
        )

        self._full_diagnostic_guidance = copy.deepcopy(self.diagnostic_guidance)
        if self.rule_only_expert:
            self.diagnostic_guidance = {
                k: copy.deepcopy(v) for k, v in self.diagnostic_guidance.items()
                if k in {"raw_gaps", "scene_percentiles", "scenario_type", "current_metrics"}
            }
        # 构建政策上下文（数值基线 + 优先级规则）注入各 Agent
        if self.rule_guided:
            self.policy_context = {
                "baselines": self.metric_baselines,
                "baseline_evidence": self.metric_baseline_evidence,
                "priority_rules": self._load_priority_rules(task),
                "diagnostic_guidance": self._full_diagnostic_guidance,
                "rule_guided": True,
            }
            # R_neg instrumentation: metrics that the rule base can steer.
            # v4.6: 从 priority_rules 动态推导 metric 名称，而非写死
            _dynamic_metrics = {"coverage", "gini", "accessibility_gini", "elderly_coverage", "avg_travel_time"}
            for _pr in self.policy_context.get("priority_rules", []) or []:
                _expr = (_pr.get("priority_expr") or "").strip()
                if ":" in _expr:
                    _metric = _expr.split(":", 1)[0].strip().lower()
                    if _metric:
                        _dynamic_metrics.add(_metric)
            self.rule_theme_metrics = _dynamic_metrics
            print("  [规则引导] 已构建政策上下文：%d 条硬标准 + %d 条定性规则 + 诊断相对权重 %s"
                  % (len(self.metric_baselines), len(self.policy_context.get("priority_rules", [])),
                     self.diagnostic_guidance.get("objective_weights", {})))
        else:
            # 非规则模式：不加载政策基线与优先级规则，但保留诊断缺口作为方向性默认值
            self.policy_context = {
                "baselines": {},
                "baseline_evidence": self.metric_baseline_evidence,
                "priority_rules": [],
                "diagnostic_guidance": self.diagnostic_guidance,
                "rule_guided": False,
            }

        # 打印协商头部信息
        self._print_header(task)

        # ===== R1: 各自提案 =====
        # v5.9-v13: 配对消融模式：如果注入了外部提案，跳过R1生成，直接使用共享提案
        if self.external_proposals is not None:
            print("\n  [paired-ablation] 使用外部注入的初始提案（跳过R1生成）")
            # v5.9-v13b: 外部提案路径仍需初始化自适应参数（与正常R1一致）
            status = self.engine.query_status_quo(task.district, task.facility_type)
            self.status_quo = status
            self._adaptive_params = self._compute_adaptive_params(task, status)
            self.proposals = dict(self.external_proposals)
            self._compute_r_neg_for_proposals(self.proposals, round_tag="r1")
        else:
            self._run_round1_proposal(task)

        # v5.9-v13: 保存真正的R1初始提案（深拷贝，供配对消融使用，不被R2/R3修改）
        import copy as _copy
        self.initial_proposals = _copy.deepcopy(getattr(self, "proposals", {}) or {})
        # v5.9-v13r: 使用统一的proposal_bundle_hash函数（基于完整序列化，包含所有元数据）
        from trade_off.legacy_four_agent.shared.common.core_types import proposal_bundle_hash
        self._proposal_bundle_hash = proposal_bundle_hash(self.initial_proposals)
        self._proposal_count = len(self.initial_proposals)

        # ===== R2: 交叉批评 =====
        if self.enable_critiques:
            self._run_round2_critique(task)
        else:
            print("\n  [ablation] critique round disabled")
            self.critiques = []

        # ===== R3: 迭代调整 =====
        self._run_round3_adjustment(task)
        # v4.6: R3 结束后计算调整后的 r_neg，与 R1 取平均
        self._compute_r_neg_for_proposals(getattr(self, "adjusted_proposals", {}) or self.proposals, round_tag="r3")

        # ===== R4: 综合产出 =====
        self._run_round4_synthesis(task)

        # 生成最终结果
        result = self._generate_result(task)

        # 保存日志和报告
        self._save_outputs(task.task_id, result)

        return result

    def _print_header(self, task: TaskConfig):
        """打印协商头部信息"""
        print("\n" + "=" * 80)
        print(f"  [协商] 公共服务设施布局多智能体协商")
        print(f"  任务: {task.task_id}")
        print(f"  区域: {task.district} | 设施类型: {task.facility_type} | 新增: {task.n_new}个")
        print("  数据模式: PostGIS")
        print(f"  协商轮次: {self.max_rounds}")
        print("=" * 80)

    def _run_round1_proposal(self, task: TaskConfig):
        """第一轮：各自提案"""
        if self.logger:
            self.logger.log_round_start(1, "proposal", "各Agent基于价值立场提出初始约束")

        print("\n" + "─" * 80)
        print("  [第1轮] 各Agent提出初始提案")
        print("─" * 80)

        # 查询现状作为参考
        status = self.engine.query_status_quo(task.district, task.facility_type)
        self.status_quo = status  # P0-fix: 保存现状基线供最终结果使用
        print(f"\n  区域现状: {status['district']}")
        print(f"    人口: {status['total_population']:,} (老年{status['elderly_ratio']:.1%})")
        print(f"    当前覆盖: {status['current_metrics'].get('coverage', 0):.1%}")
        print(f"    当前Gini: {status['current_metrics'].get('gini', 0):.3f}")

        # v5.7: 计算场景自适应+角色自适应参数
        self._adaptive_params = self._compute_adaptive_params(task, status)

        # 各Agent提案
        proposals = {}
        for agent in self.agents:
            print(f"\n  [Agent] {agent.name} 正在分析...")
            # v4.6: 为每个Agent注入与其立场匹配的规则或诊断上下文
            agent_ctx = dict(self.policy_context) if self.policy_context else {}
            if self.rule_guided:
                # rule_only_expert 模式下，仅规范专家 Agent 接收规则上下文
                if self.rule_only_expert and agent.name != "规范专家Agent":
                    # 非专家 Agent 仅保留诊断缺口（数据驱动，不含规则基线/优先级规则）
                    agent_ctx = {
                        "baselines": {},
                        "priority_rules": [],
                        "diagnostic_guidance": self.diagnostic_guidance,
                        "rule_guided": False,
                    }
                else:
                    # 确定Agent角色并加载立场专属规则
                    role_map = {
                        "效率Agent": "efficiency",
                        "公平Agent": "equity",
                        "弱势关怀Agent": "vulnerable",
                        "规范专家Agent": "normative",
                    }
                    role = role_map.get(agent.name)
                    if role:
                        pos_rules = self._load_agent_position_rules(role)
                        if pos_rules:
                            agent_ctx["agent_position_rules"] = pos_rules
                            agent_ctx["agent_role"] = role
            proposal = agent.propose_initial_constraints(
                task,
                policy_context=agent_ctx,
            )
            proposals[agent.name] = proposal

            # 打印提案摘要
            print(f"    [OK] 提案完成")
            print(f"       理由: {proposal.rationale[:80]}...")
            if proposal.constraints.constraints:
                c = proposal.constraints.constraints[0]
                print(f"       核心约束: {c.metric} {c.operator} {c.value}")
            print(f"       预期: coverage={proposal.expected_metrics.coverage:.1%}, "
                  f"gini={proposal.expected_metrics.gini:.3f}")

        self.proposals = proposals

        # 2-2: 提案方向/数值合法性校验（使用模块级 _VALID_OPERATORS）
        # 正确方向：coverage/elderly >= , gini/avg_travel_time <=
        invalid_proposal_count = 0
        invalid_proposal_details = []
        for name, p in proposals.items():
            kept = []
            for c in p.constraints.constraints:
                metric_lower = (getattr(c, "metric", "") or "").lower()
                valid_ops = _VALID_OPERATORS.get(metric_lower)
                if valid_ops and c.operator not in valid_ops:
                    invalid_proposal_count += 1
                    invalid_proposal_details.append({
                        "agent": name,
                        "metric": c.metric,
                        "operator": c.operator,
                        "value": c.value,
                        "expected": sorted(valid_ops),
                    })
                else:
                    kept.append(c)
            p.constraints.constraints = kept
        self.proposals = proposals
        self.invalid_proposal_count = invalid_proposal_count
        self.invalid_proposal_details = invalid_proposal_details
        if invalid_proposal_count > 0:
            print(f"     [WARN] 检测到 {invalid_proposal_count} 条方向错误的提案约束，已移除，不计入规则对齐率")

        # v4.6-fix P3: 规则引用校验（rule_guided 模式下）
        if getattr(self, "rule_guided", False):
            theme = getattr(self, "rule_theme_metrics", set())
            priority_rules = (self.policy_context.get("priority_rules", []) or [])
            rule_names = [str(r.get("rule_name", "")) for r in priority_rules if r.get("rule_name")]
            no_rule_ref_agents = []
            for name, p in proposals.items():
                cons = p.constraints.constraints
                rationale = (getattr(p, "rationale", "") or "").lower()
                # 检查是否有约束命中 rule_theme_metrics
                has_theme_metric = any(
                    (getattr(c, "metric", "") or "").lower() in theme
                    for c in cons
                )
                # 检查 reasoning 中是否引用了规则名称
                has_rule_name = any(
                    rn.lower() in rationale
                    for rn in rule_names if rn
                )
                if not has_theme_metric and not has_rule_name:
                    no_rule_ref_agents.append(name)
                    self.invalid_proposal_count += 1
                    self.invalid_proposal_details.append({
                        "agent": name,
                        "reason": "no_rule_reference",
                        "round": "r1",
                        "constraint_count": len(cons),
                    })
            if no_rule_ref_agents:
                print(f"     [WARN] 以下Agent提案未引用规则: {', '.join(no_rule_ref_agents)}")

        # R_neg instrumentation: share of each agent's proposal constraints that hit
        # rule-theme metrics (coverage / gini / elderly_coverage / avg_travel_time).
        # v4.6: 调用通用方法，存储为 r_neg_r1
        if getattr(self, "rule_guided", False):
            self._compute_r_neg_for_proposals(self.proposals, round_tag="r1")

        # 可视化对比
        if self.visualizer:
            self.visualizer.print_proposals_table(proposals)

    def _run_round2_critique(self, task: TaskConfig):
        """第二轮：交叉批评"""
        if self.logger:
            self.logger.log_round_start(2, "critique", "Agent相互批评，必须基于数据证据")

        print("\n" + "─" * 80)
        print("  [第2轮] 交叉批评")
        print("─" * 80)

        critiques = []
        agent_names = [a.name for a in self.agents]

        # 每个Agent批评其他Agent
        for critic in self.agents:
            for target_name, target_proposal in self.proposals.items():
                if critic.name == target_name:
                    continue

                print(f"\n  [批评] {critic.name} -> {target_name}")
                critique = critic.critique_proposal(target_proposal, task)

                if critique:
                    critiques.append(critique)
                    print(f"     [警告] 批评: {critique.content[:60]}...")
                    if critique.evidence:
                        print(f"     [数据] 证据: {critique.evidence.description[:50]}...")
                else:
                    print(f"     [OK] 无重大异议")

        self.critiques = critiques

        # 可视化批评矩阵
        if self.visualizer and critiques:
            self.visualizer.print_critiques_matrix(critiques, agent_names)

        print(f"\n  [统计] 本轮共产生 {len(critiques)} 条批评意见")

    def _run_round3_adjustment(self, task: TaskConfig):
        """第三轮：迭代调整"""
        if self.logger:
            self.logger.log_round_start(3, "adjustment", "Agent根据批评调整提案")

        print("\n" + "─" * 80)
        print("  [第3轮] 迭代调整")
        print("─" * 80)

        adjusted = {}

        for agent in self.agents:
            # 获取针对该Agent的批评
            agent_critiques = [c for c in self.critiques if c.target == agent.name]

            if not agent_critiques:
                print(f"\n  [OK] {agent.name}: 无批评，保持原提案")
                adjusted[agent.name] = self.proposals[agent.name]
                continue

            print(f"\n  [调整] {agent.name} 收到 {len(agent_critiques)} 条批评，正在调整...")

            # 调整提案
            new_proposal = agent.adjust_proposal(
                agent_critiques,
                self.proposals[agent.name],
                task
            )
            adjusted[agent.name] = new_proposal

            # 比较调整前后（按内容比较，避免对象引用问题）
            old = self.proposals[agent.name]
            new = new_proposal
            old_cons = sorted([(c.metric, c.operator, c.value) for c in old.constraints.constraints])
            new_cons = sorted([(c.metric, c.operator, c.value) for c in new.constraints.constraints])

            # v5.9: 协商采纳审计
            self._negotiation_audit["r3_adjustment_requested"] += 1
            if old_cons != new_cons:
                self._adopted_adjustment_count += 1
                self._negotiation_audit["r3_adjustment_accepted"] += 1
                print(f"     [调整] 已调整约束")
                old_cons_map = {c.metric: c.value for c in old.constraints.constraints}
                new_cons_map = {c.metric: c.value for c in new.constraints.constraints}
                for m in set(old_cons_map.keys()) | set(new_cons_map.keys()):
                    if old_cons_map.get(m) != new_cons_map.get(m):
                        print(f"        {m}: {old_cons_map.get(m)} → {new_cons_map.get(m)}")
            else:
                self._negotiation_audit["r3_adjustment_rejected"] += 1
                # v5.9: 从LLM回应中提取拒绝理由（前200字）
                reject_reason = (getattr(new_proposal, "reasoning", "") or "")[:200]
                if reject_reason:
                    self._negotiation_audit["r3_rejection_reasons"].append({
                        "agent": agent.name,
                        "reason": reject_reason,
                    })
                print(f"     [保持] 坚持原提案")
                if reject_reason:
                    print(f"        理由: {reject_reason[:100]}")

            # 显示预期指标变化
            old_metrics = old.expected_metrics
            new_metrics = new.expected_metrics
            print(f"     [指标] 预期指标变化:")
            print(f"        coverage: {old_metrics.coverage:.1%} → {new_metrics.coverage:.1%}")
            print(f"        gini: {old_metrics.gini:.3f} → {new_metrics.gini:.3f}")

        self.adjusted_proposals = adjusted
        # v4.5: R3 调整后也做方向清洗
        for name, p in adjusted.items():
            kept = []
            for c in p.constraints.constraints:
                metric_lower = (getattr(c, "metric", "") or "").lower()
                valid_ops = _VALID_OPERATORS.get(metric_lower)
                if valid_ops and c.operator not in valid_ops:
                    print(f"     [WARN] {name} 调整后约束方向错误，已移除: {c.metric} {c.operator} {c.value}")
                else:
                    kept.append(c)
            p.constraints.constraints = kept
        self.proposals = adjusted  # 更新为调整后的提案

    def _run_round4_synthesis(self, task: TaskConfig):
        """第四轮：综合产出"""
        if self.logger:
            self.logger.log_round_start(4, "synthesis", "协调者整合约束，生成最终情景")

        print("\n" + "─" * 80)
        print("  [第4轮] 综合产出")
        print("─" * 80)

        # v5.9-v8: 15分钟是规范硬约束；自适应改善目标（现状*0.95）仅作辅助软评价，
        # 不放进metric_baselines（避免协调器把19分钟等值当作政策硬标准）
        _effective_metric_baselines = dict(self.metric_baselines or {})
        # 自适应改善目标单独记录，供诊断/解释用
        _adaptive_travel_target = 15.0
        try:
            _status = self.engine.query_status_quo(task.district, task.facility_type)
            _baseline_travel = float(
                (_status.get("current_metrics") or {}).get("avg_travel_time", 15.0)
            )
            if _baseline_travel > 15.0:
                _adaptive_travel_target = round(_baseline_travel * 0.95, 2)
            # 规范硬约束始终为15分钟
            _effective_metric_baselines["avg_travel_time"] = 15.0
            self.decision_trace["adaptive_travel_improvement_target"] = _adaptive_travel_target
        except Exception:
            pass

        # Fix 2A: 在 rule_only_expert 模式下，提取规范专家 Agent 建议的目标权重，
        # 通过正常协商流程影响优化方向，而不是后台注入规则库权重。
        _expert_weights = {}
        if self.rule_only_expert:
            _expert_proposal = self.proposals.get("规范专家Agent")
            if _expert_proposal and getattr(_expert_proposal.constraints, "objective_weights", None):
                _expert_weights = dict(_expert_proposal.constraints.objective_weights)
                print(f"     [ExpertOnly] 规范专家建议权重: {_expert_weights}")

        if self.rule_only_expert:
            try:
                if not _expert_weights:
                    raise ValueError("missing expert weights")
                _expert_weights = normalized_weights(_expert_weights, default={})
            except (ValueError, TypeError):
                _expert_weights = dict(DEFAULT_WEIGHTS)
                self.decision_trace["expert_weight_fallback"] = "equal_weights: missing_or_invalid"
        # 协调者整合约束
        print("\n  [协调] 协调者整合各方约束...")
        # rule_only_expert 模式下：relative_guidance=True 以启用权重，但使用专家权重而非诊断权重
        _use_relative_guidance = bool(self.rule_guided)
        _guidance_weights = (
            _expert_weights
            if self.rule_only_expert
            else self.diagnostic_guidance.get("objective_weights", {})
        )
        integrated = self.mediator.integrate_constraints(
            self.proposals,
            self.critiques,
            metric_baseline=_effective_metric_baselines or None,
            relative_guidance=_use_relative_guidance,
            objective_weights=_guidance_weights,
            guidance_metadata=self.diagnostic_guidance,
        )
        # 保存专家权重供后续评分使用
        self._expert_objective_weights = _expert_weights

        # Fix 3.2: 把任务随机种子注入综合约束，保证内部 NSGA-II 可复现且与 task 一致
        integrated.random_seed = self.task_random_seed

        # P0-4: 规则方法统一触发 engine 级规则候选池过滤。
        # v5.8-fix: 所有规则引导模式（含ExpertOnly）都启用后台规则注入，
        # 专家Agent在后台规则基础上额外提出规则约束，形成双重规则保障。
        if self.rule_guided:
            integrated.use_approved_rules = True
            integrated.skip_rule_merge = False

        print(f"     整合后约束 ({len(integrated.constraints)}个):")
        for c in integrated.constraints:
            print(f"       - {c.metric} {c.operator} {c.value}")

        # 记录共识提取
        if self.logger:
            consensus_dict = {c.metric: c.value for c in integrated.constraints}
            self.logger.log_consensus_extraction(self.proposals, consensus_dict)


        # P0-3: 规则引导模式下，强制传导规则软约束和权重到优化器。
        # v5.8-fix: 所有规则引导模式（含ExpertOnly）都注入规则库软约束，
        # 专家Agent在后台规则基础上额外提出规则约束。
        self._rule_floors: Dict[str, Optional[float]] = {}
        if self.rule_guided:
            print("\n  [P0-3] 规则引导模式：计算规则目标 floor 并注入约束/权重...")
            try:
                eng = self.mediator.engine
                # 从规则库获取合并后的约束（含 rule_soft_constraints、硬边距和 objective_weights）
                rule_merged = eng._merge_approved_rule_constraints(
                    {}, task.facility_type, task.district
                )
                rule_soft = rule_merged.get("rule_soft_constraints", {}) or {}
                # 记录规则软目标，作为 R3 自适应反馈的“不可突破”底线/顶线
                self._rule_floors = {
                    "coverage": float(rule_soft["coverage_min"]) if rule_soft.get("coverage_min") is not None else None,
                    "gini": float(rule_soft["gini_max"]) if rule_soft.get("gini_max") is not None else None,
                    "elderly_coverage": float(rule_soft["elderly_min"]) if rule_soft.get("elderly_min") is not None else None,
                }
                if not self.rule_only_expert:
                    # 使用 engine 已计算的硬边距（0.95/1.05）注入 integrated，
                    # 比原始 rule_soft 更易对 Agent 提案产生约束力
                    soft_added = 0
                    if rule_merged.get("min_coverage") is not None:
                        self._raise_lower_bound(integrated, "coverage",
                            float(rule_merged["min_coverage"]),
                            f"规则硬边距: coverage>={rule_merged['min_coverage']}")
                        soft_added += 1
                    if rule_merged.get("max_accessibility_gini") is not None:
                        self._lower_upper_bound(integrated, "gini",
                            float(rule_merged["max_accessibility_gini"]),
                            f"规则硬边距: gini<={rule_merged['max_accessibility_gini']}")
                        soft_added += 1
                    if rule_merged.get("min_elderly_coverage") is not None:
                        self._raise_lower_bound(integrated, "elderly_coverage",
                            float(rule_merged["min_elderly_coverage"]),
                            f"规则硬边距: elderly_coverage>={rule_merged['min_elderly_coverage']}")
                        soft_added += 1
                    # 注入诊断权重到 integrated
                    diag_weights = self.diagnostic_guidance.get("objective_weights", {})
                    if diag_weights:
                        integrated.objective_weights = dict(diag_weights)
                        print(f"     [P0-3] 诊断权重: {diag_weights}")
                    print(f"     [P0-3] 规则硬边距注入完成（{soft_added}个），最终约束:")
                    for c in integrated.constraints:
                        print(f"       - {c.metric} {c.operator} {c.value}")
            except Exception as e:
                print(f"     [P0-3] 规则约束注入失败: {e}，使用整合约束")

        if self.rule_guided and not self.rule_only_expert and "rule_merged" in locals():
            offsets = rule_merged.get("rule_priority_offsets", {})
            base = normalized_weights(integrated.objective_weights)
            integrated.objective_weights = normalized_weights({k: max(.01, base[k] + offsets.get(k, 0)) for k in base})
            self.decision_trace["rule_priority_offsets"] = dict(offsets)
        self.decision_trace["base_weights"] = normalized_weights(integrated.objective_weights)
        # v5.7: 无论是否有批评，都先应用角色偏置到基础权重（确保NoCritique也有角色差异）
        _adaptive = getattr(self, "_adaptive_params", None) or {}
        role_bias = _adaptive.get("role_bias", {})
        if not integrated.objective_weights:
            # 非规则模式：等权 + 角色偏置
            base = {"coverage": 0.34, "elderly_coverage": 0.33, "gini": 0.33}
            integrated.objective_weights = {
                k: max(0.01, base[k] + role_bias.get(k, 0)) for k in base
            }
            print(f"     [角色偏置] 非规则模式基础权重+角色偏置: {integrated.objective_weights}")
        else:
            # 规则/专家模式：已有权重 + 角色偏置
            for k in ("coverage", "elderly_coverage", "gini"):
                if k in integrated.objective_weights:
                    integrated.objective_weights[k] = max(
                        0.01, integrated.objective_weights[k] + role_bias.get(k, 0)
                    )
            print(f"     [角色偏置] 规则/专家模式权重+角色偏置: {integrated.objective_weights}")

        integrated.objective_weights = normalized_weights(integrated.objective_weights)
        integrated.objective_weights_final = True
        integrated.runtime_options = dict(self.runtime_options)
        self.decision_trace["role_bias"] = dict(role_bias)
        self.decision_trace["weights_after_role"] = dict(integrated.objective_weights)
        # R2 批判权重偏移：用交叉批评的证据强化 MultiAgent 与 NoCritique 的差异。
        # NoCritique 的 critiques 为空，因此不会获得这些偏移，但角色偏置已在上一步应用。
        # v5.9-v8 P0修复: aspirational与effective真正分层
        # 0. 确保aspirational愿景层包含15分钟政策目标（只补缺失，不覆盖更严格愿景）
        integrated = ensure_aspirational_travel_target(integrated)
        # 1. 批评作用于愿景层（aspirational）：可修改权重、非travel约束收紧、travel愿景调整
        if self.enable_critiques and self.critiques:
            aspirational = self._apply_critique_weight_offsets(self._clone_constraints(integrated))
        else:
            aspirational = self._clone_constraints(integrated)
        # 2. 保存aspirational（含批评后的愿景目标，如travel≤12.75），仅用于目标达成评价
        self._aspirational_constraints = self._clone_constraints(aspirational)
        self.aspirational_policy_targets = serialize_constraints(aspirational)
        # 3. pre_critique快照：批评前的effective（travel=15，权重=基础）
        pre_effective = ensure_normative_hard_constraints(self._clone_constraints(integrated))
        self._constraints_pre_critique = self._clone_constraints(pre_effective)
        # 4. effective从aspirational克隆，ensure把travel改回15（批评后的travel愿景不进入搜索）
        effective = ensure_normative_hard_constraints(self._clone_constraints(aspirational))
        # 5. post_critique快照：批评后的effective（travel仍=15，权重=批评偏移后）
        self._constraints_post_critique = self._clone_constraints(effective)
        # 6. 搜索用effective（travel=15硬约束，权重已偏移）
        integrated = effective

        # 迭代优化：优化出方案 -> Agent评价 -> 更新约束 -> 再优化
        # P0-1: NoCritique 消融不再在此处短路，只跳过 R2 批判轮，其余流程与完整 MultiAgent 一致
        print("\n  [迭代优化] 方案生成、评价与约束更新...")
        scenarios, interpretations = self._run_iterative_optimization(integrated, task)
        self.final_scenarios = scenarios

        self.interpretations = interpretations

        # 可视化最终情景
        if self.visualizer and scenarios:
            self.visualizer.print_scenarios_table(scenarios)

        # 打印博弈过程覆盖率/Gini变化总览
        print("\n" + "═" * 80)
        print("  [统计] 博弈过程关键指标变化")
        print("═" * 80)

    def _ensure_joint_feasible_targets(self, constraints, label="") -> ConstraintSet:
        """v5.9-v5: 统一联合可行投影入口。

        1. 先逐指标投影到可达边界
        2. 仍不可行则放宽到真实archive锚点（标准化缺口最小）
        返回投影/放宽后的约束，并记录过程。
        """
        relaxed = []
        anchor_hash = None
        if not getattr(self, "_feasible_envelope", None):
            return constraints
        projected = project_to_reachable(constraints, self._reachable_bounds)
        if not jointly_feasible(self._feasible_envelope, projected):
            projected, relaxed, anchor_hash = relax_to_joint_feasible(
                self._feasible_envelope, projected,
                projected.objective_weights, self._reachable_bounds)
            if relaxed:
                print(f"     [v5.9] {label} 放宽到联合可行锚点: {relaxed} (anchor={anchor_hash})")
        self.decision_trace.setdefault("joint_feasibility_trace", []).append({
            "label": label,
            "jointly_feasible_after_projection": jointly_feasible(self._feasible_envelope, projected),
            "relaxed_metrics": relaxed,
            "anchor_hash": anchor_hash,
            "constraints": serialize_constraints(projected),
        })
        return projected

    def _run_iterative_optimization(self, initial_constraints, task):
        constraints = self._clone_constraints(initial_constraints)
        # v5.9-v8: 首次搜索前确保15分钟规范硬约束存在（防止LLM提案缺失travel约束）
        constraints = ensure_normative_hard_constraints(constraints)
        constraints.random_seed = self.task_random_seed
        constraints.runtime_options = dict(self.runtime_options)
        archive = []
        last_snapshot = None
        interpretations = {}
        self.optimization_history = []
        for iteration in range(1, self.runtime_options["optimization_iterations"] + 1):
            snapshot = constraint_snapshot(constraints)
            changed = snapshot_changed(last_snapshot, snapshot)
            if changed:
                solutions = self.mediator.engine.search_pareto(
                    constraints, task.district, task.n_new, task.facility_type)
                # v5.9-v13b: 直接读取engine生成的候选池hash和size（spatial_engine已计算）
                if not getattr(self, "_candidate_pool_hash", None):
                    self._candidate_pool_hash = getattr(self.mediator.engine, "_last_candidate_pool_hash", None)
                    _pool_stats = getattr(self.mediator.engine, "_last_candidate_pool_stats", {}) or {}
                    self._candidate_pool_size = (_pool_stats.get("candidates_after_dedup")
                                                 or _pool_stats.get("total_candidates")
                                                 or getattr(self.mediator.engine, "_last_candidate_pool_size", None))
                # v5.9-v11: 累计每次search_pareto的engine timing（MultiAgent多轮搜索不覆盖）
                _engine_timing = getattr(self.mediator.engine, "_last_timing", {}) or {}
                if not hasattr(self, "_accumulated_engine_timing"):
                    self._accumulated_engine_timing = {}
                for _k, _v in _engine_timing.items():
                    if isinstance(_v, (int, float)):
                        self._accumulated_engine_timing[_k] = self._accumulated_engine_timing.get(_k, 0.0) + float(_v)
                archive.extend(self._solutions_to_scenarios(solutions))
                # Preserve rank-independent archive entries; deduplicate coordinates.
                unique = {}
                for scenario in archive:
                    unique.setdefault(_site_set_hash(scenario.facilities), scenario)
                archive = list(unique.values())
                # v5.9-v13: 保存首次archive快照（用于配对消融审计）
                if not hasattr(self, "_initial_archive_size"):
                    self._initial_archive_size = len(archive)
                    _archive_hashes = sorted(str(_site_set_hash(s.facilities)) for s in archive)
                    import hashlib as _hl
                    self._initial_archive_hash = _hl.md5(
                        "|".join(_archive_hashes).encode()).hexdigest()[:16]
                # v5.9-v4: 每次archive扩展后重新计算可达边界（最终使用完整archive）
                self._reachable_bounds, self._feasible_envelope = compute_reachable_bounds(archive)
                last_snapshot = snapshot
                counts = [s["decision_trace"]["candidate_count"] for s in solutions if s.get("decision_trace")]
                if counts:
                    self._update_candidate_factor(min(counts))
                # v5.9-v3: 首次搜索后做真正的反事实排序和目标投影（可达边界已在上方计算）
                if iteration == 1:
                    # 真正的反事实排序：用批评前后快照在同一archive上排序
                    if hasattr(self, "_constraints_pre_critique") and hasattr(self, "_constraints_post_critique"):
                        self.decision_trace["common_archive_counterfactual_audit"] = counterfactual_ranking(
                            archive, self._constraints_pre_critique, self._constraints_post_critique,
                            self._reachable_bounds)
                        cf = self.decision_trace["common_archive_counterfactual_audit"]
                        print(f"     [v5.9] 反事实审计: lead_changed={cf.get('lead_changed_by_critique')} "
                              f"spearman={cf.get('spearman_rank_correlation')} "
                              f"jaccard={cf.get('top10_jaccard')}")
                    # v5.9-v5: 统一联合可行投影入口（首次搜索后）
                    self.decision_trace["joint_feasibility_initial"] = jointly_feasible(
                        self._feasible_envelope, constraints)
                    constraints = self._ensure_joint_feasible_targets(constraints, "首轮")
                    self.effective_feasible_targets = serialize_constraints(constraints)
                    self.decision_trace["joint_feasibility"] = {
                        "jointly_feasible_initial": self.decision_trace["joint_feasibility_initial"],
                        "jointly_feasible_after_projection": jointly_feasible(self._feasible_envelope, constraints),
                    }
                    cov_r = self._reachable_bounds.get('coverage', {})
                    gini_r = self._reachable_bounds.get('gini', {})
                    print(f"     [v5.9] 可达范围: cov[{cov_r.get('min',0):.3f},{cov_r.get('max',0):.3f}] "
                          f"gini[{gini_r.get('min',0):.3f},{gini_r.get('max',0):.3f}]")
            ranked = self._resort_archive(constraints, archive)
            if not ranked:
                raise ValueError("No spatially feasible solution within search budget")
            lead = ranked[0]
            self._feedback_relaxation_allowed = not any(not target_violations(constraints, s.metrics) for s in archive)
            interpretations = self._collect_agent_evaluations(lead)
            updated = self._derive_constraints_from_agent_feedback(constraints, lead.metrics, interpretations)
            # v5.9-v6: 每轮反馈后无条件执行联合可行投影
            # （P0修复：原代码条件写反，只在约束未变化时才保护，真正收紧时反而跳过）
            updated = self._ensure_joint_feasible_targets(updated, f"反馈后第{iteration}轮")
            changes = self._constraint_changes(constraints, updated)

            self.optimization_history.append({
                "iteration": iteration, "constraints": serialize_constraints(constraints),
                "objective_weights": dict(constraints.objective_weights),
                "best_scenario": lead.name, "site_hash": _site_set_hash(lead.facilities),
                "metrics": vars(lead.metrics), "score": weighted_utility(lead.metrics, constraints.objective_weights),
                "policy_targets_satisfied": not target_violations(constraints, lead.metrics),
                "target_violations": target_violations(constraints, lead.metrics),
                "constraint_updates": changes, "search_rerun": changed,
                "search_reason": "initial" if iteration == 1 else "effective_constraints_or_weights_changed",
                "feedback_applied": bool(changes) and iteration < self.runtime_options["optimization_iterations"],
                "profiles": [sol.get("decision_trace", {}) for sol in solutions] if changed else [],
            })
            print(f"     [v5.8] iteration={iteration} lead={lead.name} targets_satisfied={not target_violations(constraints, lead.metrics)}")
            if not snapshot_changed(snapshot, constraint_snapshot(updated)) or iteration == self.runtime_options["optimization_iterations"]:
                break
            constraints = updated
        # v5.9-v6: P0修复——先投影/兜底到联合可行，回写局部constraints，
        # 确保最终排序、结果、trace全部使用同一个投影后约束对象
        constraints = self._ensure_joint_feasible_targets(constraints, "最终兜底")
        self.final_constraints = self._clone_constraints(constraints)
        self.effective_feasible_targets = serialize_constraints(constraints)
        self.decision_trace["joint_feasibility"]["jointly_feasible_final"] = jointly_feasible(
            self._feasible_envelope, constraints)
        # v5.9-v7: 最终锚点从后往前回溯最后一个非空anchor（避免被无放松的兜底轮覆盖）
        _jf_trace = self.decision_trace.get("joint_feasibility_trace", [])
        _final_anchor = next(
            (item.get("anchor_hash") for item in reversed(_jf_trace) if item.get("anchor_hash")),
            None,
        )
        self.decision_trace["joint_feasibility"]["final_joint_anchor_hash"] = _final_anchor
        # 累计全部轮次的放松指标（去重保序），并保留最后一次单独记录
        _all_relaxed = []
        for item in _jf_trace:
            _all_relaxed.extend(item.get("relaxed_metrics", []) or [])
        _all_relaxed = list(dict.fromkeys(_all_relaxed))
        _last_relaxed = _jf_trace[-1].get("relaxed_metrics", []) if _jf_trace else []
        self.decision_trace["joint_feasibility"]["final_relaxed_metrics"] = _all_relaxed
        self.decision_trace["joint_feasibility"]["last_relaxed_metrics"] = _last_relaxed
        # v5.9-v7: 硬政策目标审计（15分钟是否真的可满足）
        _hard_feasible, _hard_violations = hard_policy_target_audit(
            self._feasible_envelope, constraints)
        self.decision_trace["joint_feasibility"]["hard_policy_target_feasible"] = _hard_feasible
        self.decision_trace["joint_feasibility"]["hard_policy_target_violations"] = _hard_violations
        if _hard_feasible is False:
            _best = _hard_violations[0].get("reachable_best") if _hard_violations else None
            print(f"     [v5.9] 警告: 15分钟硬政策目标在当前archive不可达"
                  + (f" (best={_best:.2f}min)" if _best is not None else ""))
        elif _hard_feasible is None:
            print(f"     [v5.9] 注意: 15分钟硬政策目标无法评价（archive为空或无travel指标）")
        final = self._pick_diverse_scenarios(self._resort_archive(constraints, archive), 3, constraints)
        # v5.9-v13: 保存最终archive（用于审计）
        self._final_archive = list(archive)
        # v5.9-v8: 两套目标达成评价——规范目标(aspirational) vs 有效目标(effective)
        _final_metrics = final[0].metrics if final else None
        _aspirational_constraints = getattr(self, "_aspirational_constraints", None)
        _reachable = getattr(self, "_reachable_bounds", {})
        # 规范目标达成度（规则/Agent/政策提出的原始目标）
        if _aspirational_constraints and _final_metrics:
            _asp_details = target_violation_detail(_aspirational_constraints, _final_metrics, _reachable)
            _asp_violations = target_violations(_aspirational_constraints, _final_metrics)
            _asp_score_raw = target_violation_score(_asp_details)
            _asp_score_norm = normalized_target_penalty(
                _asp_violations, _reachable, _aspirational_constraints.objective_weights)
            _asp_satisfied = all(d.get("satisfied") for d in _asp_details if d.get("satisfied") is not None)
        else:
            _asp_details, _asp_violations, _asp_score_raw, _asp_score_norm, _asp_satisfied = [], [], 0.0, 0.0, None
        # 有效目标达成度（投影后可实现的目标）
        if _final_metrics:
            _eff_details = target_violation_detail(constraints, _final_metrics, _reachable)
            _eff_violations = target_violations(constraints, _final_metrics)
            _eff_score_raw = target_violation_score(_eff_details)
            _eff_score_norm = normalized_target_penalty(
                _eff_violations, _reachable, constraints.objective_weights)
            _eff_satisfied = all(d.get("satisfied") for d in _eff_details if d.get("satisfied") is not None)
        else:
            _eff_details, _eff_violations, _eff_score_raw, _eff_score_norm, _eff_satisfied = [], [], 0.0, 0.0, None
        self.decision_trace.update({
            "final_weights": dict(constraints.objective_weights),
            "effective_constraints": serialize_constraints(constraints),
            "reachable_bounds": _reachable,
            "feasible_envelope_count": len(getattr(self, "_feasible_envelope", [])),
            "aspirational_policy_targets": getattr(self, "aspirational_policy_targets", []),
            "effective_feasible_targets": getattr(self, "effective_feasible_targets", []),
            # v5.9-v8: 规范目标达成评价
            "aspirational_targets_satisfied": _asp_satisfied,
            "aspirational_target_violation_detail": _asp_details,
            "aspirational_target_violation_score_raw": _asp_score_raw,
            "aspirational_target_violation_score_normalized": _asp_score_norm,
            # v5.9-v8: 有效目标达成评价
            "effective_targets_satisfied": _eff_satisfied,
            "effective_target_violation_detail": _eff_details,
            "effective_target_violation_score_raw": _eff_score_raw,
            "effective_target_violation_score_normalized": _eff_score_norm,
            # 兼容旧字段：policy_targets_satisfied对应规范目标
            "policy_targets_satisfied": _asp_satisfied,
            "adaptive_parameters": dict(self._adaptive_params or {}),
            "iterations": self.optimization_history,
            "recommended_site_hash": _site_set_hash(final[0].facilities) if final else None,
            "runtime_options": dict(self.runtime_options),
        })
        return final, interpretations

    def _update_candidate_factor(self, count):
        if count <= 0:
            raise ValueError("Actual search candidate pool is empty")
        if self._adaptive_params is None:
            self._adaptive_params = {}
        factor = 1.0 + (1.0 - min(30, count) / 30.0)
        self._adaptive_params.update(candidate_count=count, candidate_factor=factor,
                                     gap_ratio_non_rule=min(.5, .30 * factor),
                                     gap_ratio_rule=min(.5, .15 * factor))

    def _solutions_to_scenarios(self, solutions: List[Dict[str, Any]]) -> List[Scenario]:
        """把 search_pareto 的全部解构造成 Scenario（与 MediatorAgent.generate_scenarios 等价）。"""
        from trade_off.legacy_four_agent.shared.common.core_types import Scenario

        scenarios = []
        for i, sol in enumerate(solutions, 1):
            scenarios.append(
                Scenario(
                    name=f"情景{i}: {sol.get('objective', 'balanced')}",
                    facilities=sol.get("sites", []),
                    metrics=Metrics(**sol.get("metrics", {})),
                    value_tradeoff=sol.get("trade_off", f"基于{sol.get('objective', 'balanced')}目标优化"),
                )
            )
        return scenarios

    def _resort_archive(self, constraints, archive):
        """v5.9-v3: 统一排序入口，使用标准化违反分数和_scenario_score。"""
        reachable = getattr(self, "_reachable_bounds", None)
        def rank(sc):
            violations = target_violations(constraints, sc.metrics)
            if reachable:
                penalty = normalized_target_penalty(violations, reachable, constraints.objective_weights)
            else:
                penalty = target_penalty(violations)
            return (bool(violations), penalty,
                    -self._scenario_score(sc, constraints),
                    _site_set_hash(sc.facilities))
        return sorted((sc for sc in archive if sc.metrics is not None), key=rank)

    def _pick_diverse_scenarios(self, scenarios, k=3, constraints=None):
        """v5.9-fix: 优先选择满足约束的方案，再按站点hash去重。"""
        picked, seen = [], set()
        # 第一遍：只选满足约束的
        if constraints is not None:
            for scenario in scenarios:
                if len(picked) >= k:
                    break
                key = _site_set_hash(scenario.facilities)
                if key not in seen and not target_violations(constraints, scenario.metrics):
                    picked.append(scenario)
                    seen.add(key)
        # 第二遍：补足不满足约束但空间可行的
        for scenario in scenarios:
            if len(picked) >= k:
                break
            key = _site_set_hash(scenario.facilities)
            if key not in seen:
                picked.append(scenario)
                seen.add(key)
        return picked

    def _ensure_archive_diversity(self, archive: List[Scenario], task: TaskConfig, constraints: ConstraintSet) -> List[Scenario]:
        """P0-2: 强制保证 archive 中至少有 3 个不同站点集合的解。
        如果多样性不足，用极端 objective_weights 重新运行优化器生成多样性解。
        """
        if not archive:
            return archive
        unique_sites = set()
        for sc in archive:
            sites = getattr(sc, "facilities", []) or []
            unique_sites.add(_site_set_hash(sites))
        if len(unique_sites) >= 3:
            return archive
        print(f"     [P0-2] archive 多样性不足（{len(unique_sites)}种站点），强制生成多样性解...")
        from trade_off.legacy_four_agent.shared.common.core_types import Scenario, Metrics
        diverse_weights = [
            {"coverage": 0.8, "elderly_coverage": 0.1, "gini": 0.1},
            {"coverage": 0.1, "elderly_coverage": 0.1, "gini": 0.8},
            {"coverage": 0.1, "elderly_coverage": 0.8, "gini": 0.1},
        ]
        for i, weights in enumerate(diverse_weights):
            try:
                # P0-2-fix: 传入当前完整约束（含已收紧的coverage/gini/elderly/travel阈值），
                # 再覆盖 objective_weights，避免多样性解违反硬约束被后续筛掉
                _div_constraints = self.mediator.engine._extract_constraints(constraints)
                _div_constraints["objective_weights"] = weights
                result = self.mediator.engine.optimize_facility_locations(
                    district=task.district,
                    n_new=task.n_new,
                    facility_type=task.facility_type,
                    objective="balanced",
                    algorithm="nsga2",
                    constraints=_div_constraints,
                )
                facilities = result.get("facilities", [])
                if not facilities:
                    continue
                site_key = _site_set_hash(facilities)
                if site_key in unique_sites:
                    continue
                metrics_obj = result.get("metrics")
                # P0-2-fix: metrics 可能是 Metrics 对象或字典，统一处理
                if isinstance(metrics_obj, Metrics):
                    sc_metrics = metrics_obj
                elif isinstance(metrics_obj, dict):
                    _valid_fields = {"coverage", "gini", "elderly_coverage", "avg_travel_time", "accessibility_gini", "travel_time_gini"}
                    _filtered = {k: v for k, v in metrics_obj.items() if k in _valid_fields}
                    sc_metrics = Metrics(**_filtered)
                else:
                    sc_metrics = Metrics(coverage=0, gini=1, elderly_coverage=0, avg_travel_time=30)
                sc = Scenario(
                    name=f"情景_diverse_{i}: weights={list(weights.keys())[0]}",
                    facilities=facilities,
                    metrics=sc_metrics,
                    value_tradeoff=f"强制多样性: {weights}",
                )
                # 修复5: 多样性解放在 archive 前面，确保 _pick_diverse_scenarios 能选到
                archive.insert(0, sc)
                unique_sites.add(site_key)
                _cov = getattr(sc_metrics, "coverage", 0) if not isinstance(sc_metrics, dict) else sc_metrics.get("coverage", 0)
                _gini = getattr(sc_metrics, "gini", 0) if not isinstance(sc_metrics, dict) else sc_metrics.get("gini", 0)
                print(f"     [P0-2] 生成多样性解 {i+1}: coverage={_cov:.3f} gini={_gini:.3f}")
            except Exception as e:
                print(f"     [P0-2] 多样性解 {i+1} 生成失败: {e}")
        return archive

    def _collect_agent_evaluations(self, scenario: Scenario) -> Dict[str, str]:
        print("\n     [Agent评价] 基于当前优化方案评价约束缺口")
        interpretations = {}
        for agent in self.agents:
            interp = agent.interpret_solution(scenario, scenario.metrics)
            interpretations[agent.name] = interp
            print(f"       {agent.name}: {interp[:100]}...")
        return interpretations

    def _derive_constraints_from_agent_feedback(
        self,
        constraints: ConstraintSet,
        metrics: Metrics,
        interpretations: Dict[str, str],
    ) -> ConstraintSet:
        """P0-4-fix-v3: 自适应约束调整（收紧或放松）。
        核心逻辑：比较当前约束值与当前方案 metrics。
        - 若方案远未达到约束（差距>0.10），说明约束过紧，向可行方向放松30%缺口（妥协），
          但规则模式下不得低于规则目标 floor/ceil。
        - 若方案接近约束（差距<=0.10）：
          * 规则模式下，若未达规则目标则按缺口收紧至规则目标；
          * 非规则模式下，不引入外部固定基线，保持当前 Agent 协商约束。
        """
        updated = self._clone_constraints(constraints)
        # v4.6-fix: 规则模式使用规则库推导的目标作为 floor/ceil；非规则模式不设外部基线
        rule_floors = getattr(self, "_rule_floors", {}) or {}
        cov_floor = rule_floors.get("coverage")
        gini_ceil = rule_floors.get("gini")
        elderly_floor = rule_floors.get("elderly_coverage")

        # v5.9-v18: 规则floor必须与可达边界取交集，防止不可行约束（如农村案例elderly>=0.712但可达上限0.228）
        # 导致每轮迭代约束在"规则floor"和"投影后可达边界"之间反复震荡，反复触发LLM调用甚至卡住
        _reachable = getattr(self, "_reachable_bounds", {}) or {}
        def _clamp_floor(floor, metric, is_lower):
            if floor is None:
                return None
            r = _reachable.get(metric, {})
            if is_lower and r.get("max") is not None and floor > r["max"]:
                print(f"     [v5.9-v18] 规则floor {metric}>={floor:.3f} 超过可达上限{r['max']:.3f}，截断到可达边界")
                return r["max"]
            if not is_lower and r.get("min") is not None and floor < r["min"]:
                print(f"     [v5.9-v18] 规则ceil {metric}<={floor:.3f} 低于可达下限{r['min']:.3f}，截断到可达边界")
                return r["min"]
            return floor
        cov_floor = _clamp_floor(cov_floor, "coverage", True)
        gini_ceil = _clamp_floor(gini_ceil, "gini", False)
        elderly_floor = _clamp_floor(elderly_floor, "elderly_coverage", True)

        # v5.7: 使用场景自适应参数（放松比例和过紧阈值）
        _adaptive = getattr(self, "_adaptive_params", None) or {}
        _gap_ratio = (_adaptive.get("gap_ratio_rule", 0.15)
                      if getattr(self, "rule_guided", False)
                      else _adaptive.get("gap_ratio_non_rule", 0.30))
        _tight_threshold = _adaptive.get("tight_threshold", 0.10)

        def _get_lower_bound(cs, metric):
            for c in cs.constraints:
                if c.metric == metric and c.operator in (">=", ">"):
                    return c.value, getattr(c, "hardened_by_critique", False)
            return None, False

        def _get_upper_bound(cs, metric):
            for c in cs.constraints:
                if c.metric == metric and c.operator in ("<=", "<"):
                    return c.value, getattr(c, "hardened_by_critique", False)
            return None, False

        # coverage: 自适应调整
        cur_cov_bound, cov_hardened = _get_lower_bound(constraints, "coverage")
        if cur_cov_bound is not None:
            _gap = cur_cov_bound - metrics.coverage
            if _gap > _tight_threshold:
                if cov_hardened:
                    # P1-方案A: 批评硬化约束不放松，保持原值（仅非规则模式会标记硬化）
                    print(f"     [批评硬化] coverage约束保持{cur_cov_bound:.3f}，不放松")
                else:
                    _relax_target = cur_cov_bound - _gap_ratio * _gap
                    if cov_floor is not None:
                        _relax_target = max(_relax_target, cov_floor)
                    self._lower_lower_bound(updated, "coverage", _relax_target,
                                         f"P0-4 约束过紧放松覆盖率: {cur_cov_bound:.3f}-> {_relax_target:.3f} (方案{metrics.coverage:.3f})")
            elif cov_floor is not None and metrics.coverage < cov_floor:
                _cov_gap = cov_floor - metrics.coverage
                new_cov = metrics.coverage + _gap_ratio * _cov_gap
                self._raise_lower_bound(updated, "coverage", min(new_cov, cov_floor),
                                         f"P0-4 缺口驱动收紧覆盖率: {cur_cov_bound:.3f}-> {min(new_cov, cov_floor):.3f}")
            elif cov_floor is not None:
                self._raise_lower_bound(updated, "coverage", cov_floor, "P0-4 覆盖率已达规则目标，保持")
            # 非规则模式下，可行时不引入外部基线，保持 Agent 协商值

        # gini: 自适应调整
        cur_gini_bound, gini_hardened = _get_upper_bound(constraints, "gini")
        if cur_gini_bound is not None:
            _gap = metrics.gini - cur_gini_bound
            if _gap > _tight_threshold:
                if gini_hardened:
                    # P1-方案A: 批评硬化约束不放松
                    print(f"     [批评硬化] gini约束保持{cur_gini_bound:.3f}，不放松")
                else:
                    _relax_target = cur_gini_bound + _gap_ratio * _gap
                    if gini_ceil is not None:
                        _relax_target = min(_relax_target, gini_ceil)
                    self._raise_upper_bound(updated, "gini", _relax_target,
                                             f"P0-4 约束过紧放松Gini: {cur_gini_bound:.3f}-> {_relax_target:.3f} (方案{metrics.gini:.3f})")
            elif gini_ceil is not None and metrics.gini > gini_ceil:
                _gini_gap = metrics.gini - gini_ceil
                new_gini = metrics.gini - _gap_ratio * _gini_gap
                self._lower_upper_bound(updated, "gini", max(new_gini, gini_ceil),
                                        f"P0-4 缺口驱动收紧Gini: {cur_gini_bound:.3f}-> {max(new_gini, gini_ceil):.3f}")
            elif gini_ceil is not None:
                self._lower_upper_bound(updated, "gini", gini_ceil, "P0-4 Gini已达规则目标，保持")
            # 非规则模式下，可行时不引入外部基线

        # elderly_coverage: 同 coverage 逻辑
        cur_eld_bound, eld_hardened = _get_lower_bound(constraints, "elderly_coverage")
        if cur_eld_bound is not None:
            _gap = cur_eld_bound - metrics.elderly_coverage
            if _gap > _tight_threshold:
                if eld_hardened:
                    # P1-方案A: 批评硬化约束不放松
                    print(f"     [批评硬化] elderly_coverage约束保持{cur_eld_bound:.3f}，不放松")
                else:
                    _relax_target = cur_eld_bound - _gap_ratio * _gap
                    if elderly_floor is not None:
                        _relax_target = max(_relax_target, elderly_floor)
                    self._lower_lower_bound(updated, "elderly_coverage", _relax_target,
                                             f"P0-4 约束过紧放松老年覆盖: {cur_eld_bound:.3f}-> {_relax_target:.3f}")
            elif elderly_floor is not None and metrics.elderly_coverage < elderly_floor:
                _eld_gap = elderly_floor - metrics.elderly_coverage
                new_eld = metrics.elderly_coverage + _gap_ratio * _eld_gap
                self._raise_lower_bound(updated, "elderly_coverage", min(new_eld, elderly_floor),
                                         f"P0-4 缺口驱动收紧老年覆盖: {cur_eld_bound:.3f}-> {min(new_eld, elderly_floor):.3f}")
            elif elderly_floor is not None:
                self._raise_lower_bound(updated, "elderly_coverage", elderly_floor, "P0-4 老年覆盖已达规则目标，保持")
            # 非规则模式下，可行时不引入外部基线

        # 出行时间反馈（v5.9-v17: 15分钟从硬约束改为愿景目标，使用自适应上限）
        feedback = " ".join((interpretations or {}).values()).lower()
        travel_terms = ["travel", "出行", "时间", "可达", "距离", "远"]
        if any(term in feedback for term in travel_terms):
            # v5.9-v17: 使用自适应上限（baseline*0.95，不低于15），而非固定15分钟
            _adaptive_limit = self.decision_trace.get("adaptive_travel_improvement_target", 15.0)
            if metrics.avg_travel_time <= _adaptive_limit + 1e-9:
                print(f"     [P0-4] 出行时间{metrics.avg_travel_time:.1f}min已满足自适应上限{_adaptive_limit:.1f}min，不再硬收紧")
            else:
                # 未满足自适应上限时，收紧到自适应上限（比baseline缩短）
                self._lower_upper_bound(updated, "avg_travel_time", _adaptive_limit,
                                         f"P0-4 出行时间未达自适应上限，收紧到改善目标: {metrics.avg_travel_time:.1f}-> {_adaptive_limit:.1f}min")

        # 打印约束调整结果
        _before = {c.metric: (c.operator, c.value) for c in constraints.constraints}
        _after = {c.metric: (c.operator, c.value) for c in updated.constraints}
        _changed = []
        for metric, (op, val) in _after.items():
            if metric in _before:
                old_op, old_val = _before[metric]
                if abs(val - old_val) > 0.001:
                    _changed.append(f"{metric} {old_op} {old_val:.3f} -> {op} {val:.3f}")
            else:
                _changed.append(f"新增 {metric} {op} {val:.3f}")
        if _changed:
            print(f"     [P0-4] 约束调整: {'; '.join(_changed)}", flush=True)
        else:
            print(f"     [P0-4] 约束无变化", flush=True)
        return updated


    def _derive_constraints_from_evaluations(self, constraints: ConstraintSet, metrics: Metrics) -> ConstraintSet:
        """风险应对: 与 _derive_constraints_from_agent_feedback 保持一致的缺口驱动收紧。
        当前未被调用，修改为缺口驱动以保持代码一致性，避免未来启用时固定步长导致不可行。
        v4.6-fix: 使用规则 floor/ceil（若存在），非规则模式不引入硬编码基线。
        """
        updated = self._clone_constraints(constraints)
        rule_floors = getattr(self, "_rule_floors", {}) or {}
        cov_floor = rule_floors.get("coverage")
        gini_ceil = rule_floors.get("gini")
        elderly_floor = rule_floors.get("elderly_coverage")
        # v5.7: 使用场景自适应参数（与_derive_constraints_from_agent_feedback保持一致）
        _adaptive = getattr(self, "_adaptive_params", None) or {}
        _gap_ratio = (_adaptive.get("gap_ratio_rule", 0.15)
                      if getattr(self, "rule_guided", False)
                      else _adaptive.get("gap_ratio_non_rule", 0.30))

        # coverage
        if cov_floor is not None and metrics.coverage < cov_floor:
            _cov_gap = cov_floor - metrics.coverage
            new_cov = metrics.coverage + _gap_ratio * _cov_gap
            self._raise_lower_bound(updated, "coverage", min(new_cov, cov_floor),
                                     "效率Agent评价后缺口驱动收紧覆盖率")
        # gini
        if gini_ceil is not None and metrics.gini > gini_ceil:
            _gini_gap = metrics.gini - gini_ceil
            new_gini = metrics.gini - _gap_ratio * _gini_gap
            self._lower_upper_bound(updated, "gini", max(new_gini, gini_ceil),
                                    "公平Agent评价后缺口驱动收紧Gini")
        # elderly_coverage
        if elderly_floor is not None and metrics.elderly_coverage < elderly_floor:
            _eld_gap = elderly_floor - metrics.elderly_coverage
            new_eld = metrics.elderly_coverage + _gap_ratio * _eld_gap
            self._raise_lower_bound(updated, "elderly_coverage", min(new_eld, elderly_floor),
                                     "弱势关怀Agent评价后缺口驱动收紧老年覆盖")

        return updated

    def _clone_constraints(self, constraints):
        return copy.deepcopy(constraints)

    def _raise_lower_bound(self, constraints: ConstraintSet, metric: str, value: float, rationale: str):
        existing = [c for c in constraints.constraints if c.metric == metric and c.operator in [">=", ">"]]
        if existing:
            existing[0].value = max(existing[0].value, value)
            existing[0].rationale = rationale
        else:
            from trade_off.legacy_four_agent.shared.common.core_types import Constraint
            constraints.constraints.append(Constraint(metric=metric, operator=">=", value=value, rationale=rationale))

    def _lower_upper_bound(self, constraints: ConstraintSet, metric: str, value: float, rationale: str):
        existing = [c for c in constraints.constraints if c.metric == metric and c.operator in ["<=", "<"]]
        if existing:
            existing[0].value = min(existing[0].value, value)
            existing[0].rationale = rationale
        else:
            from trade_off.legacy_four_agent.shared.common.core_types import Constraint
            constraints.constraints.append(Constraint(metric=metric, operator="<=", value=value, rationale=rationale))

    def _relax_bound(self, constraints, metric, value, rationale, lower):
        metric = metric_name(metric)
        matches = [c for c in constraints.constraints if metric_name(c.metric) == metric
                   and (c.operator in (">=", ">")) == lower]
        if not matches or any(c.hardened_by_critique for c in matches):
            return
        if not getattr(self, "_feedback_relaxation_allowed", False):
            return
        floor = (getattr(self, "_rule_floors", {}) or {}).get(metric)
        if floor is not None:
            value = max(value, floor) if lower else min(value, floor)
        for c in matches:
            c.value = min(c.value, value) if lower else max(c.value, value)
            c.rationale = rationale

    def _lower_lower_bound(self, constraints, metric, value, rationale):
        self._relax_bound(constraints, metric, value, rationale, True)

    def _raise_upper_bound(self, constraints, metric, value, rationale):
        self._relax_bound(constraints, metric, value, rationale, False)

    def _constraint_changes(self, before, after):
        a, b = constraint_snapshot(before), constraint_snapshot(after)
        if not snapshot_changed(a, b):
            return []
        return [{"before": a, "after": b}]

    def _classify_critique(self, critique) -> str:
        """分类批评类型：value_neglect(价值忽视→权重偏移) / constraint_tighten(约束值问题→收紧约束) / other
        v5.8: 优先使用LLM自判定的auto_classification，回退到关键词匹配"""
        # 优先使用LLM自判定的类型
        auto_type = getattr(critique, "auto_classification", None)
        if auto_type in ("value_neglect", "constraint_tighten"):
            return auto_type
        content = (critique.content or "").lower()
        value_neglect_keywords = [
            "忽略", "忽视", "不重视", "只追求", "偏向", "不顾", "牺牲", "无视",
            "未包含", "未约束", "未提出", "未要求", "完全未", "未涉及", "缺少",
            "缺乏", "没有考虑", "未关注", "未体现", "未对", "完全未对",
            "未设定", "未设置", "没有约束", "无约束", "未纳入"
        ]
        constraint_keywords = [
            "太松", "过低", "不够", "仅要求", "标准低", "阈值低", "要求低", "目标低",
            "与现状相同", "完全相同", "未利用", "未改进", "未提升", "未提高",
            "仅设为", "仅为现状", "没有改进", "无提升", "过于保守", "仅要求不低于",
            "仅为", "仅设", "与现状", "保守", "未充分利用", "未能充分"
        ]
        if any(kw in content for kw in value_neglect_keywords):
            return "value_neglect"
        if any(kw in content for kw in constraint_keywords):
            return "constraint_tighten"
        return "other"

    def _determine_severity(self, critique) -> str:
        """根据批评内容动态确定severity（修复硬编码medium问题）"""
        content = (critique.content or "").lower()
        high_keywords = ["严重", "必须", "极端", "危机", "不可接受", "迫切", "根本", "核心"]
        low_keywords = ["建议", "可以", "进一步", "或许", "不妨", "稍微", "略微"]
        if any(kw in content for kw in high_keywords):
            return "high"
        if any(kw in content for kw in low_keywords):
            return "low"
        return "medium"

    def _get_critique_target_metric(self, critique) -> str:
        """根据批评来源和目标，确定应该偏移哪个指标的权重
        v5.8: 优先使用LLM自判定的auto_target_metric，回退到启发式推断"""
        # 优先使用LLM自判定的目标指标
        auto_target = getattr(critique, "auto_target_metric", None)
        if auto_target in ("coverage", "gini", "elderly_coverage", "avg_travel_time"):
            return auto_target
        source = critique.source or ""
        target = critique.target or ""
        # 效率Agent批评公平Agent → 公平Agent忽视了覆盖率 → 提高coverage权重
        if "效率" in source and "公平" in target:
            return "coverage"
        # 公平Agent批评效率Agent → 效率Agent忽视了公平性 → 提高gini权重
        if "公平" in source and "效率" in target:
            return "gini"
        # 弱势关怀Agent批评效率Agent → 提高elderly权重
        if "弱势" in source and "效率" in target:
            return "elderly_coverage"
        # 弱势关怀Agent批评公平Agent → 提高elderly权重
        if "弱势" in source and "公平" in target:
            return "elderly_coverage"
        # 效率Agent批评弱势关怀Agent → 提高coverage权重
        if "效率" in source and "弱势" in target:
            return "coverage"
        # 公平Agent批评弱势关怀Agent → 提高gini权重
        if "公平" in source and "弱势" in target:
            return "gini"
        # 专家批评任何Agent → 从批评内容识别指标
        if "专家" in source or "规范" in source:
            content = (critique.content or "").lower()
            if "gini" in content or "公平" in content:
                return "gini"
            if "elderly" in content or "老年" in content:
                return "elderly_coverage"
            if "coverage" in content or "覆盖" in content:
                return "coverage"
        # fallback：从批评内容识别指标
        content = (critique.content or "").lower()
        if "gini" in content or "公平" in content or "equity" in content:
            return "gini"
        if "elderly" in content or "老年" in content:
            return "elderly_coverage"
        if "coverage" in content or "覆盖" in content:
            return "coverage"
        return "coverage"  # 默认

    def _compute_role_bias(self, task):
        """v5.7: 根据selection_role计算指标权重偏置。
        T=效率导向(coverage+), X=公平导向(gini+), H=混合平衡,
        V=脆弱群体导向(elderly+), D=密度导向(coverage小幅+)
        """
        role = getattr(task, "selection_role", "H") or "H"
        bias_map = {
            "T": {"coverage": 0.10, "gini": -0.05, "elderly_coverage": -0.05},
            "X": {"coverage": -0.05, "gini": 0.10, "elderly_coverage": -0.05},
            "H": {"coverage": 0.0, "gini": 0.0, "elderly_coverage": 0.0},
            "V": {"coverage": -0.05, "gini": -0.05, "elderly_coverage": 0.10},
            "D": {"coverage": 0.05, "gini": 0.0, "elderly_coverage": -0.05},
        }
        return bias_map.get(role, bias_map["H"])

    def _compute_adaptive_params(self, task, status):
        """v5.7: 根据案例特征动态计算调节参数（场景自适应+角色自适应）。
        
        驱动因子：
        - space_factor: 优化空间越小，权重偏移/约束收紧幅度越大
        - candidate_factor: 候选池越少，约束放松比例越大
        - marginal_factor: 单站点增益越大，过紧阈值越大
        - role_bias: 角色权重偏置（T偏coverage, X偏gini, V偏elderly）
        """
        current_metrics = status.get("current_metrics", {})
        cov = float(current_metrics.get("coverage", 0.5) or 0.5)
        gini = float(current_metrics.get("gini", 0.7) or 0.7)
        
        # 1. 估算可达边界（用n_new个站点的边际增益近似）
        marginal_gain = getattr(task, "marginal_coverage_reference", 0.1) or 0.1
        achievable_cov = min(1.0, cov + marginal_gain * task.n_new * 0.8)
        achievable_gini = max(0.3, gini - marginal_gain * task.n_new * 0.5)
        cov_room = max(0.01, achievable_cov - cov)
        gini_room = max(0.01, gini - achievable_gini)
        avg_room = (cov_room + gini_room) / 2
        
        # 2. 优化空间系数
        mode = self.runtime_options.get("space_factor_mode", "legacy")
        raw_space_factor = 1.0 / (math.sqrt(max(.05, avg_room)) if mode == "sqrt" else max(.05, avg_room))
        space_factor = min(2.5, max(.5, raw_space_factor))
        
        # 3. 候选池系数
        candidate_count = 30  # provisional neutral factor; replaced after actual search
        candidate_factor = 1.0 + (1.0 - min(30, candidate_count) / 30.0)
        
        # 4. 过紧阈值（单站点增益×0.5）
        tight_threshold = min(0.15, max(0.03, marginal_gain * 0.5))
        
        # 5. 角色偏置
        role_bias = self._compute_role_bias(task)
        
        # 6. 自适应参数
        severity_offset = {
            "low": min(0.30, 0.05 * space_factor),
            "medium": min(0.30, 0.10 * space_factor),
            "high": min(0.30, 0.15 * space_factor),
            "critical": min(0.30, 0.25 * space_factor),
        }
        severity_tighten = {
            "low": min(0.30, 0.05 * space_factor),
            "medium": min(0.30, 0.10 * space_factor),
            "high": min(0.30, 0.15 * space_factor),
            "critical": min(0.30, 0.20 * space_factor),
        }
        gap_ratio_non_rule = min(0.50, 0.30 * candidate_factor)
        gap_ratio_rule = min(0.50, 0.15 * candidate_factor)
        significant_change_threshold = 0.02 if task.n_new == 1 else 0.01
        
        params = {
            "space_factor": round(space_factor, 3),
            "space_factor_raw": raw_space_factor,
            "space_factor_capped": raw_space_factor > 2.5,
            "avg_room": avg_room,
            "space_factor_mode": mode,
            "candidate_count": None,
            "candidate_factor": round(candidate_factor, 3),
            "tight_threshold": round(tight_threshold, 4),
            "role_bias": role_bias,
            "severity_offset": severity_offset,
            "severity_tighten": severity_tighten,
            "gap_ratio_non_rule": round(gap_ratio_non_rule, 3),
            "gap_ratio_rule": round(gap_ratio_rule, 3),
            "significant_change_threshold": significant_change_threshold,
        }
        
        print(f"     [场景自适应] space_factor={space_factor:.2f} "
              f"candidate_factor={candidate_factor:.2f} "
              f"role={task.selection_role or 'H'} "
              f"权重偏移(med)={severity_offset['medium']:.3f} "
              f"放松(非规则)={gap_ratio_non_rule:.2f}")
        return params

    def _apply_critique_weight_offsets(self, constraints: ConstraintSet) -> ConstraintSet:
        """根据 R2 交叉批评调整目标权重和约束值（v5.6重设计）。

        核心改进：
        1. 批评类型分类：
           - value_neglect（价值忽视）→ 权重偏移
           - constraint_tighten（约束值太松）→ 收紧约束值
        2. 动态severity：根据批评内容确定严重程度
        3. 考虑批评来源和目标：精准确定被忽视的指标
        4. Top-2偏移：只偏移被批评最多的2个指标，避免归一化稀释
        5. 专家批评×2.5：专家话语权更大
        """
        if not self.critiques:
            return constraints

        # v5.9: 协商采纳审计 - 批评总数和有效批评数
        self._negotiation_audit["total_critiques"] = len(self.critiques)
        valid_count = sum(1 for c in self.critiques if self._classify_critique(c) != "other")
        self._negotiation_audit["valid_critiques"] = valid_count

        # v5.7: 使用场景自适应参数（如果已计算）
        _adaptive = getattr(self, "_adaptive_params", None) or {}
        severity_offset = _adaptive.get("severity_offset", {
            "low": 0.05, "medium": 0.10, "high": 0.15, "critical": 0.25
        })
        severity_tighten = _adaptive.get("severity_tighten", {
            "low": 0.02, "medium": 0.05, "high": 0.08, "critical": 0.12
        })
        EXPERT_CRITIQUE_MULTIPLIER = 2.5

        # ===== 第一部分：value_neglect类批评 → 权重偏移 =====
        offsets = {"coverage": 0.0, "elderly_coverage": 0.0, "gini": 0.0}
        weight_applied = []

        # ===== 第二部分：constraint_tighten类批评 → 收紧约束值 =====
        # v5.9-v11: travel从可收紧目标中移除——15分钟是规范硬约束，不通过批评生成更严愿景
        tighten_amounts = {"coverage": 0.0, "elderly_coverage": 0.0, "gini": 0.0}
        MAX_CRITIQUE_TIGHTEN_RATIO = 0.20  # sensitivity cap: 单指标累计收紧不超过20%
        tighten_applied = []

        for critique_index, critique in enumerate(self.critiques):
            critique_id = str(critique_index)
            if critique_id in constraints.applied_critique_ids:
                continue
            constraints.applied_critique_ids.append(critique_id)
            critique_type = self._classify_critique(critique)
            sev = self._determine_severity(critique)
            source = critique.source or ""
            is_expert = "专家" in source or "规范" in source

            if critique_type == "value_neglect":
                # 权重偏移
                metric_key = self._get_critique_target_metric(critique)
                if metric_key not in offsets:
                    continue
                offset = severity_offset.get(sev, 0.10)
                if is_expert:
                    offset *= EXPERT_CRITIQUE_MULTIPLIER
                offsets[metric_key] += offset
                weight_applied.append((critique.source, critique.target, metric_key, round(offset, 3), sev))

            elif critique_type == "constraint_tighten":
                # 收紧约束值 + 同时增加对应指标权重（0.5倍偏移，体现该指标被重视）
                # v5.8: 优先使用LLM自判定的auto_target_metric，回退到关键词匹配
                metric_key = getattr(critique, "auto_target_metric", None)
                # v5.9-v12: travel批评优先识别（auto_target_metric明确为travel时直接处理，不进入关键词回退）
                if metric_key == "avg_travel_time":
                    self._negotiation_audit.setdefault("travel_critiques_acknowledged", []).append({
                        "source": critique.source, "target": critique.target,
                        "severity": sev, "reason": "15min_is_normative_hard_constraint",
                    })
                    continue
                if metric_key not in tighten_amounts:
                    content = (critique.content or "").lower()
                    metric_key = None
                    if "gini" in content or "公平" in content or "equity" in content:
                        metric_key = "gini"
                    elif "elderly" in content or "老年" in content:
                        metric_key = "elderly_coverage"
                    elif "coverage" in content or "覆盖" in content:
                        metric_key = "coverage"
                    elif "travel" in content or "出行" in content or "时间" in content:
                        # v5.9-v11: travel批评只记录审计，不修改目标值（15分钟是硬约束）
                        self._negotiation_audit.setdefault("travel_critiques_acknowledged", []).append({
                            "source": critique.source, "target": critique.target,
                            "severity": sev, "reason": "15min_is_normative_hard_constraint",
                        })
                        continue
                if metric_key is None or metric_key not in tighten_amounts:
                    continue
                tighten = severity_tighten.get(sev, 0.05)
                if is_expert:
                    tighten *= EXPERT_CRITIQUE_MULTIPLIER
                # v5.9-v11: 限制累计收紧幅度（sensitivity cap）
                tighten_amounts[metric_key] = min(
                    tighten_amounts[metric_key] + tighten, MAX_CRITIQUE_TIGHTEN_RATIO)
                tighten_applied.append((critique.source, critique.target, metric_key, round(tighten, 3), sev))
                # v5.8-fix: constraint_tighten也产生权重偏移（0.5倍），体现该指标被批评重视
                if metric_key in offsets:
                    weight_offset = severity_offset.get(sev, 0.10) * 0.5
                    if is_expert:
                        weight_offset *= EXPERT_CRITIQUE_MULTIPLIER
                    offsets[metric_key] += weight_offset
                    weight_applied.append((critique.source, critique.target, metric_key + "(tighten)", round(weight_offset, 3), sev))

        # ===== 应用权重偏移 =====
        if weight_applied:
            # Top-2偏移
            top2 = sorted(offsets.items(), key=lambda x: x[1], reverse=True)[:2]
            top2_metrics = {m for m, _ in top2}
            for m in offsets:
                if m not in top2_metrics:
                    offsets[m] = 0.0

            # v5.7: 优先使用constraints中已有的权重（已包含角色偏置），否则重新计算
            if getattr(constraints, "objective_weights", None):
                base_weights = dict(constraints.objective_weights)
            elif self.rule_guided and not self.rule_only_expert and getattr(self, "diagnostic_guidance", None):
                base_weights = dict(self.diagnostic_guidance.get("objective_weights", {}))
                # 叠加角色偏置
                role_bias = _adaptive.get("role_bias", {})
                for k in ("coverage", "elderly_coverage", "gini"):
                    base_weights[k] = max(0.01, base_weights.get(k, 0.33) + role_bias.get(k, 0))
            elif self.rule_only_expert and getattr(self, "_expert_objective_weights", None):
                base_weights = dict(self._expert_objective_weights)
                role_bias = _adaptive.get("role_bias", {})
                for k in ("coverage", "elderly_coverage", "gini"):
                    base_weights[k] = max(0.01, base_weights.get(k, 0.33) + role_bias.get(k, 0))
            else:
                base_weights = {"coverage": 0.34, "elderly_coverage": 0.33, "gini": 0.33}
                role_bias = _adaptive.get("role_bias", {})
                for k in ("coverage", "elderly_coverage", "gini"):
                    base_weights[k] = max(0.01, base_weights.get(k, 0.33) + role_bias.get(k, 0))

            weights = dict(base_weights)
            for k in ("coverage", "elderly_coverage", "gini"):
                if k in weights:
                    weights[k] = max(0.01, weights[k] + offsets.get(k, 0))

            # v5.9: 记录权重更新详情
            for m, off in offsets.items():
                if off > 0:
                    self._negotiation_audit["r4_weight_updates_applied"] += 1
                    self._negotiation_audit["r4_weight_details"].append({
                        "metric": m,
                        "offset": round(off, 4),
                        "before": round(base_weights.get(m, 0), 4),
                        "after": round(weights.get(m, 0), 4),
                    })

            total = sum(weights[k] for k in ("coverage", "elderly_coverage", "gini") if k in weights)
            if total > 0:
                weights = {k: round(v / total, 4) for k, v in weights.items()}

            constraints.objective_weights = weights
            self._critique_objective_weights = dict(weights)
            print(f"     [R2-权重] 基于 {len(weight_applied)} 条价值忽视类批评调整权重: {weights}")
            print(f"     [R2-权重] 偏移明细: {[(a[0],a[1],a[2],a[3],a[4]) for a in weight_applied]}")

        # ===== 应用约束收紧 =====
        if tighten_applied:
            tightened_count = 0
            for c in constraints.constraints:
                metric = c.metric
                if metric not in tighten_amounts or tighten_amounts[metric] <= 0:
                    continue
                tighten = tighten_amounts[metric]
                if metric in ("coverage", "elderly_coverage") and c.operator in (">=", ">"):
                    # 提高下界（v5.7: 相对比例收紧，最小绝对值保底0.01）
                    old_val = c.value
                    tighten_abs = max(0.01, c.value * tighten)  # tighten作为比例使用
                    c.value = max(old_val, round(min(c.value + tighten_abs, 0.99), 4))
                    c.rationale = (c.rationale or "") + f" [批评收紧+{tighten_abs:.3f}(比例{tighten:.1%})]"
                    c.hardened_by_critique = True  # 批评收紧的约束不允许后续放松
                    tightened_count += 1
                    self._negotiation_audit["r4_constraint_updates_applied"] += 1
                    self._negotiation_audit["r4_tighten_details"].append({
                        "metric": metric, "before": round(old_val, 4),
                        "after": round(c.value, 4), "ratio": round(tighten, 4),
                    })
                    print(f"     [R2-收紧] {metric}: {old_val:.3f} -> {c.value:.3f} (相对比例{tighten:.1%}，已硬化)")
                elif metric == "gini" and c.operator in ("<=", "<"):
                    # 降低上界（v5.7: 相对比例收紧，最小绝对值保底0.01）
                    old_val = c.value
                    tighten_abs = max(0.01, c.value * tighten)  # tighten作为比例使用
                    c.value = min(old_val, round(max(c.value - tighten_abs, 0.01), 4))
                    c.rationale = (c.rationale or "") + f" [批评收紧-{tighten_abs:.3f}(比例{tighten:.1%})]"
                    c.hardened_by_critique = True  # 批评收紧的约束不允许后续放松
                    tightened_count += 1
                    self._negotiation_audit["r4_constraint_updates_applied"] += 1
                    self._negotiation_audit["r4_tighten_details"].append({
                        "metric": metric, "before": round(old_val, 4),
                        "after": round(c.value, 4), "ratio": round(tighten, 4),
                    })
                    print(f"     [R2-收紧] {metric}: {old_val:.3f} -> {c.value:.3f} (相对比例{tighten:.1%}，已硬化)")
                elif metric == "avg_travel_time" and c.operator in ("<=", "<"):
                    # 降低上界（v5.7: 相对比例收紧，出行时间单位是分钟，比例直接应用）
                    old_val = c.value
                    tighten_abs = max(0.5, c.value * tighten)  # 最小保底0.5分钟
                    c.value = min(old_val, round(max(c.value - tighten_abs, 1.0), 2))
                    c.rationale = (c.rationale or "") + f" [批评收紧-{tighten_abs:.2f}min(比例{tighten:.1%})]"
                    c.hardened_by_critique = True  # 批评收紧的约束不允许后续放松
                    tightened_count += 1
                    self._negotiation_audit["r4_constraint_updates_applied"] += 1
                    self._negotiation_audit["r4_tighten_details"].append({
                        "metric": metric, "before": round(old_val, 4),
                        "after": round(c.value, 4), "ratio": round(tighten, 4),
                    })
                    print(f"     [R2-收紧] {metric}: {old_val:.2f} -> {c.value:.2f} (相对比例{tighten:.1%}，已硬化)")
            print(f"     [R2-收紧] 共收紧 {tightened_count} 个约束，基于 {len(tighten_applied)} 条约束类批评")

        return constraints

    def _scenario_score(self, scenario: Scenario, constraints=None) -> float:
        """v5.9-v2: 统一权重入口，使用constraints.objective_weights（与_resort_archive一致）。"""
        m = scenario.metrics
        if constraints is not None and getattr(constraints, "objective_weights", None):
            weights = constraints.objective_weights
        elif getattr(self, "_critique_objective_weights", None):
            weights = self._critique_objective_weights
        else:
            weights = {"coverage": 0.34, "elderly_coverage": 0.33, "gini": 0.33}
        return weighted_utility(m, weights)

    def _format_constraints(self, constraints: ConstraintSet) -> str:
        if not constraints.constraints:
            return "none"
        parts = []
        for c in constraints.constraints:
            if isinstance(c.value, (int, float)):
                parts.append(f"{c.metric}{c.operator}{c.value:.3f}")
            else:
                parts.append(f"{c.metric}{c.operator}{c.value}")
        return ", ".join(parts)

    def _compute_top1_margin(self):
        """v5.9-v13: 使用最终目标权重计算Top1-Top2效用差。"""
        fs = self.final_scenarios or []
        if len(fs) < 2:
            return None
        weights = (self.final_constraints.objective_weights
                   if getattr(self, "final_constraints", None) else {})
        w_cov = weights.get("coverage", 0.34)
        w_elder = weights.get("elderly_coverage", 0.33)
        w_gini = weights.get("gini", 0.33)
        def _u(s):
            return (s.metrics.coverage * w_cov
                    + s.metrics.elderly_coverage * w_elder
                    + (1 - s.metrics.gini) * w_gini)
        return _u(fs[0]) - _u(fs[1])

    def _get_actual_llm_model(self):
        """v5.9-v13b: 从core.LLM_STATS或环境变量获取真实模型名。"""
        try:
            from trade_off.legacy_four_agent.agents.core import LLM_STATS
            if LLM_STATS.get("model"):
                return LLM_STATS["model"]
        except Exception:
            pass
        import os
        return os.environ.get("LLM_MODEL", "unknown")

    def _get_actual_llm_temperature(self):
        """v5.9-v13b: 从core.LLM_STATS或环境变量获取真实温度。"""
        try:
            from trade_off.legacy_four_agent.agents.core import LLM_STATS
            if LLM_STATS.get("temperature") is not None:
                return float(LLM_STATS["temperature"])
        except Exception:
            pass
        import os
        try:
            _t = float(os.environ.get("LLM_TEMPERATURE", "0.3"))
            import math as _m
            if not _m.isfinite(_t) or _t < 0:
                _t = 0.3
            return _t
        except (TypeError, ValueError):
            return 0.3

    def _get_actual_llm_provider(self):
        """v5.9-v13b: 从core.LLM_STATS或环境变量获取真实provider。"""
        try:
            from trade_off.legacy_four_agent.agents.core import LLM_STATS
            if LLM_STATS.get("provider"):
                return LLM_STATS["provider"]
        except Exception:
            pass
        import os
        return os.environ.get("LLM_PROVIDER", "unknown")

    def _generate_result(self, task: TaskConfig) -> Dict[str, Any]:
        """生成最终结果"""
        # v5.9-v8: 计算aspirational(规范目标)和effective(有效目标)两套details
        _reachable = getattr(self, "_reachable_bounds", None)
        _final_metrics = self.final_scenarios[0].metrics if self.final_scenarios else None
        _asp_constraints = getattr(self, "_aspirational_constraints", None)
        # effective目标详情（投影后可实现的目标）
        _eff_details = (target_violation_detail(
            self.final_constraints, _final_metrics, reachable_bounds=_reachable)
            if _final_metrics else [])
        _eff_violations = target_violations(self.final_constraints, _final_metrics) if _final_metrics else []
        # aspirational目标详情（规则/Agent/政策提出的原始目标）
        if _asp_constraints and _final_metrics:
            _asp_details = target_violation_detail(_asp_constraints, _final_metrics, reachable_bounds=_reachable)
            _asp_violations = target_violations(_asp_constraints, _final_metrics)
        else:
            _asp_details, _asp_violations = [], []
        # 兼容旧字段：全部映射到aspirational（规范目标）
        _final_details = _asp_details
        result = {
            "task_id": task.task_id,
            "district": task.district,
            "facility_type": task.facility_type,
            "n_new": task.n_new,
            "data_mode": "postgis",
            "proposals": {
                name: {
                    "constraints": [
                        {"metric": c.metric, "operator": c.operator, "value": c.value}
                        for c in p.constraints.constraints
                    ],
                    "expected_metrics": {
                        "coverage": p.expected_metrics.coverage,
                        "gini": p.expected_metrics.gini,
                        "elderly_coverage": p.expected_metrics.elderly_coverage,
                        "avg_travel_time": p.expected_metrics.avg_travel_time
                    },
                    "rationale": p.rationale[:200]
                }
                for name, p in self.proposals.items()
            },
            # v5.9-v13: 真正的R1初始提案（批评前，用于配对消融，不被R2/R3修改）
            # v5.9-v13r: 使用统一serialize_proposal，包含完整Constraint/ConstraintSet/Metrics元数据
            "initial_proposals": {
                name: serialize_proposal(p)
                for name, p in (getattr(self, "initial_proposals", {}) or {}).items()
            },
            "critiques": [
                {
                    "source": c.source,
                    "target": c.target,
                    "content": c.content,
                    "severity": c.severity,
                    "reasoning": getattr(c, "reasoning", "")[:200]
                }
                for c in self.critiques
            ],
            "final_scenarios": self.final_scenarios,
            "decision_trace": self.decision_trace,
            # v5.9-v8: 旧兼容字段全部映射到aspirational（规范目标），语义统一
            "policy_targets_satisfied": bool(_final_metrics) and not _asp_violations,
            "target_violations": _asp_violations,
            "target_violation_detail": _asp_details,
            "target_violation_score_raw": target_violation_score(_asp_details),
            "target_violation_score_normalized": normalized_target_penalty(
                _asp_violations, _reachable or {},
                _asp_constraints.objective_weights if _asp_constraints else {}),
            "target_violation_score": target_violation_score(_asp_details),
            "unreachable_target_count": sum(1 for d in _asp_details if d.get("reachable") is False),
            "individually_unreachable_target_count": sum(1 for d in _asp_details if d.get("reachable") is False),
            # v5.9-v8: 明确输出两套目标达成评价
            "aspirational_targets_satisfied": self.decision_trace.get("aspirational_targets_satisfied"),
            "aspirational_target_violations": _asp_violations,
            "aspirational_target_violation_detail": _asp_details,
            "aspirational_target_violation_score_raw": target_violation_score(_asp_details),
            "aspirational_target_violation_score_normalized": normalized_target_penalty(
                _asp_violations, _reachable or {},
                _asp_constraints.objective_weights if _asp_constraints else {}),
            "effective_targets_satisfied": self.decision_trace.get("effective_targets_satisfied"),
            "effective_target_violations": _eff_violations,
            "effective_target_violation_detail": _eff_details,
            "effective_target_violation_score_raw": target_violation_score(_eff_details),
            "effective_target_violation_score_normalized": normalized_target_penalty(
                _eff_violations, _reachable or {},
                self.final_constraints.objective_weights),
            "jointly_feasible_final": (self.decision_trace.get("joint_feasibility", {})
                                       .get("jointly_feasible_final", None)),
            "aspirational_policy_targets": getattr(self, "aspirational_policy_targets", []),
            "effective_feasible_targets": getattr(self, "effective_feasible_targets", []),
            "joint_feasibility": self.decision_trace.get("joint_feasibility", {}),
            "interpretations": self.interpretations,
            "optimization_history": self.optimization_history,
            "policy_metric_baselines": self.metric_baselines,
            "status_quo_metrics": (getattr(self, "status_quo", {}) or {}).get("current_metrics", {}) if getattr(self, "status_quo", None) else {},
            "existing_facilities": (getattr(self, "status_quo", {}) or {}).get("existing_facilities", []) if getattr(self, "status_quo", None) else [],
            "boundary_geojson": self._get_boundary_geojson(),
            "district_center": self._get_district_center(),
            "policy_metric_evidence": self._build_policy_metric_evidence(),
            "diagnostic_guidance": self.diagnostic_guidance,
            "negotiation_meta": {
                "actual_deliberation_rounds": len(self.optimization_history),
                "optimization_iterations": len(self.optimization_history),
                "critique_count": len(self.critiques),
                "adopted_adjustment_count": self._adopted_adjustment_count,
                "max_rounds": self.max_rounds,
                "enable_critiques": bool(self.enable_critiques),
                "rule_guided": bool(getattr(self, "rule_guided", False)),
                # P2: 新增观测指标
                # v5.9-v8: feasible_after_tightening表示最终有效目标是否实现（而非最后一次迭代中间状态）
                "feasible_after_tightening": self.decision_trace.get("effective_targets_satisfied"),
                # v5.9-v8 P1: consensus_constraints使用投影后的最终约束（而非最后一轮迭代历史）
                "consensus_constraints": serialize_constraints(self.final_constraints),
                "final_constraint_count": len(self.final_constraints.constraints),
                # v5.9: 协商采纳审计（细粒度统计）
                "negotiation_audit": self._negotiation_audit,
            },
            # v5.9-v11: 累计的engine timing（MultiAgent多轮搜索不覆盖）
            "engine_timing": getattr(self, "_accumulated_engine_timing", {}) or {},
            # v5.9-v13: 配对消融审计字段（证明有/无批评使用相同初始条件）
            "audit": {
                "proposal_bundle_hash": getattr(self, "_proposal_bundle_hash", None),
                "proposal_count": getattr(self, "_proposal_count", 0),
                # v5.9-v13: 首次搜索archive（非共享，因约束不同搜索结果可能不同）
                "first_search_archive_size": getattr(self, "_initial_archive_size", None),
                "first_search_archive_hash": getattr(self, "_initial_archive_hash", None),
                # v5.9-v13: 候选池公平性证明（有/无批评使用同一候选池）
                "candidate_pool_size": getattr(self, "_candidate_pool_size", None),
                "candidate_pool_hash": getattr(self, "_candidate_pool_hash", None),
                "final_archive_size": len(getattr(self, "_final_archive", []) or []),
                # v5.9-v13: 区分最终展示方案(最多3个)和完整archive的唯一数
                "selected_unique_scenario_count": len({
                    _site_set_hash(s.facilities) for s in (self.final_scenarios or [])
                }),
                "selected_unique_metric_vector_count": len({
                    (round(s.metrics.coverage, 6), round(s.metrics.gini, 6),
                     round(s.metrics.elderly_coverage, 6), round(s.metrics.avg_travel_time, 4))
                    for s in (self.final_scenarios or [])
                }),
                "archive_unique_scenario_count": len({
                    _site_set_hash(s.facilities) for s in (getattr(self, "_final_archive", []) or [])
                }),
                "archive_unique_metric_vector_count": len({
                    (round(s.metrics.coverage, 6), round(s.metrics.gini, 6),
                     round(s.metrics.elderly_coverage, 6), round(s.metrics.avg_travel_time, 4))
                    for s in (getattr(self, "_final_archive", []) or [])
                }),
                # v5.9-v13: Top1-Top2 margin使用最终目标权重（批评/规则调整后的权重）
                "top1_vs_top2_utility_margin": self._compute_top1_margin(),
                # v5.9-v13: LLM和随机种子使用真实运行值
                "llm_model": self._get_actual_llm_model(),
                "llm_temperature": self._get_actual_llm_temperature(),
                "llm_provider": self._get_actual_llm_provider(),
                "random_seed": getattr(self, "task_random_seed", None),
                # v5.9-v13c: 批评开关状态（用于配对消融验收）
                "enable_critiques": bool(getattr(self, "enable_critiques", False)),
                "critique_count": len(getattr(self, "critiques", []) or []),
            },
        }
        # v5.9-v11: LLM响应文本编码审计（Agent名/rationale/批评内容入口检测）
        from trade_off.legacy_four_agent.shared.common.text_utils import audit_text_encoding
        _llm_texts = {}
        for _name, _p in self.proposals.items():
            _llm_texts[f"agent_name:{_name}"] = _name
            _llm_texts[f"rationale:{_name}"] = getattr(_p, "rationale", "") or ""
        for _ci, _c in enumerate(self.critiques[:20]):
            _llm_texts[f"critique:{_ci}"] = getattr(_c, "content", "") or ""
        result["text_encoding_audit"] = audit_text_encoding(_llm_texts)

        # 记录最终结果
        if self.logger:
            self.logger.log_final_result(result)
            print(self.logger.generate_summary())

        return result

    def _get_boundary_geojson(self) -> dict:
        """获取当前街道边界的 GeoJSON（用于地图渲染）。"""
        try:
            district = getattr(self, "current_district", "") or ""
            if not district and getattr(self, "status_quo", None):
                district = (self.status_quo or {}).get("district", "")
            if not district:
                return {}
            boundary = self.engine._boundary(district)
            geom = getattr(boundary, "geometry", None)
            if geom is None or not hasattr(geom, "__geo_interface__"):
                return {}
            import json
            return json.loads(json.dumps(geom.__geo_interface__, allow_nan=False))
        except Exception:
            return {}

    def _get_district_center(self) -> dict:
        """获取街道中心点坐标和名称。"""
        try:
            district = getattr(self, "current_district", "") or ""
            if not district and getattr(self, "status_quo", None):
                district = (self.status_quo or {}).get("district", "")
            if not district:
                return {}
            boundary = self.engine._boundary(district)
            return {
                "lat": float(getattr(boundary, "center_lat", 0) or 0),
                "lon": float(getattr(boundary, "center_lon", 0) or 0),
                "name": district,
                "area_km2": float(getattr(boundary, "area_km2", 0) or 0),
            }
        except Exception:
            return {}

    def _compute_r_neg_for_proposals(self, proposals_dict, round_tag="r1"):
        """v4.6: 通用 r_neg 计算方法，支持 R1 和 R3。
        计算每个 Agent 的提案约束中命中 rule_theme_metrics 的比例。
        """
        if not getattr(self, "rule_guided", False):
            return
        theme = getattr(self, "rule_theme_metrics", set())
        hits_agent = {}
        for name, p in (proposals_dict or {}).items():
            cons = p.constraints.constraints if hasattr(p, "constraints") else []
            if not cons:
                hits_agent[name] = 0.0
                continue
            valid_cons = [
                c for c in cons
                if (getattr(c, "metric", "") or "").lower() not in _VALID_OPERATORS
                or c.operator in _VALID_OPERATORS.get((getattr(c, "metric", "") or "").lower(), set())
            ]
            hit = sum(
                1 for c in valid_cons if (getattr(c, "metric", "") or "").lower() in theme
            )
            hits_agent[name] = round(hit / len(valid_cons), 6) if valid_cons else 0.0
        if round_tag == "r1":
            self.rule_negotiation_hits_agent_r1 = hits_agent
            self.rule_negotiation_hits_agent = hits_agent  # 兼容旧字段
        elif round_tag == "r3":
            self.rule_negotiation_hits_agent_r3 = hits_agent

    def _build_policy_metric_evidence(self):
        """RDI instrumentation: attach rules injected into the negotiation, each agent's
        proposal constraints, negotiation rounds and critique count, so runner can later
        compute rule decision impact (RDI / PDS). All modes record basic stats; rule
        modes additionally record rules_injected and r_neg."""
        evidence = dict(self.metric_baseline_evidence or {})
        proposals = getattr(self, "proposals", {}) or {}
        # P2-fix: 所有模式都记录基本协商统计
        evidence["proposal_constraints"] = {
            name: [
                {"metric": c.metric, "operator": c.operator, "value": c.value}
                for c in p.constraints.constraints
            ]
            for name, p in proposals.items()
        }
        evidence["negotiation_rounds"] = len(getattr(self, "optimization_history", []) or [])
        evidence["actual_negotiation_rounds"] = len(getattr(self, "optimization_history", []) or [])
        evidence["critique_count"] = len(getattr(self, "critiques", []) or [])
        evidence["critique_adopted_count"] = int(getattr(self, "_adopted_adjustment_count", 0) or 0)
        evidence["critique_rejected_count"] = max(
            0, len(getattr(self, "critiques", []) or []) - int(getattr(self, "_adopted_adjustment_count", 0) or 0)
        )
        evidence["invalid_proposal_count"] = int(getattr(self, "invalid_proposal_count", 0) or 0)
        evidence["invalid_proposal_details"] = getattr(self, "invalid_proposal_details", []) or []
        if not getattr(self, "rule_guided", False):
            return evidence
        policy_context = getattr(self, "policy_context", {}) or {}
        priority_rules = policy_context.get("priority_rules", []) or []
        baselines = getattr(self, "metric_baselines", {}) or {}
        evidence["rules_injected"] = {
            "baselines": dict(baselines),
            "priority_rules": list(priority_rules),
            "diagnostic_guidance": dict(getattr(self, "diagnostic_guidance", {}) or {}),
        }
        # v4.6: r_neg 取 R1 和 R3 的平均值（如果 R3 存在）
        hits_r1 = getattr(self, "rule_negotiation_hits_agent_r1", {}) or {}
        hits_r3 = getattr(self, "rule_negotiation_hits_agent_r3", {}) or {}
        if hits_r3:
            # 取 R1 和 R3 各 Agent 的平均值
            all_agents = set(hits_r1.keys()) | set(hits_r3.keys())
            hits_avg = {}
            for agent in all_agents:
                v1 = hits_r1.get(agent, 0.0)
                v3 = hits_r3.get(agent, v1)
                hits_avg[agent] = round((v1 + v3) / 2, 6)
            hits = hits_avg
            evidence["r_neg_round1"] = round(sum(hits_r1.values()) / len(hits_r1), 6) if hits_r1 else 0.0
            evidence["r_neg_round3"] = round(sum(hits_r3.values()) / len(hits_r3), 6) if hits_r3 else 0.0
        else:
            hits = hits_r1 or getattr(self, "rule_negotiation_hits_agent", {}) or {}
        values = [v for v in hits.values()]
        evidence["r_neg"] = round(sum(values) / len(values), 6) if values else 0.0
        evidence["r_neg_by_agent"] = hits
        return evidence


    def _build_full_proposals(self):
        """构建完整的Agent提案数据，包含完整rationale（不截断）和约束详情。"""
        result = []
        for k, v in (self.proposals or {}).items():
            constraints_list = []
            if hasattr(v, "constraints") and hasattr(v.constraints, "constraints"):
                for c in v.constraints.constraints:
                    constraints_list.append({
                        "metric": getattr(c, "metric", ""),
                        "operator": getattr(c, "operator", ""),
                        "value": getattr(c, "value", ""),
                        "rationale": getattr(c, "rationale", ""),
                        "hardened_by_critique": getattr(c, "hardened_by_critique", False),
                        "sources": list(getattr(c, "sources", []) or []),
                    })
            rationale = getattr(v, "rationale", "") or ""
            result.append({
                "agent": k,
                "rationale": rationale,
                "constraints": {c["metric"]: c["value"] for c in constraints_list} if constraints_list else {},
                "constraints_detail": constraints_list,
                "expected_metrics": {
                    "coverage": getattr(getattr(v, "expected_metrics", None), "coverage", None),
                    "gini": getattr(getattr(v, "expected_metrics", None), "gini", None),
                    "elderly_coverage": getattr(getattr(v, "expected_metrics", None), "elderly_coverage", None),
                    "avg_travel_time": getattr(getattr(v, "expected_metrics", None), "avg_travel_time", None),
                },
            })
        return result

    def _extract_agent_rule_references(self):
        """从各Agent提案的rationale中提取规则名引用，并尝试匹配来源。

        支持多种引号格式：【规则名】、'规则名'、"规则名"、"规则名"、'规则名'
        同时提取"依据XX规则"、"根据XX标准"、"遵循XX原则"等句式中的规则名。
        """
        import re as _re
        # 1. 方括号格式：【规则名】
        bracket_pattern = _re.compile(r'【([^】]{2,30})】')
        # 2. 中文/英文单引号：'规则名' '规则名'
        single_quote_pattern = _re.compile(r"['\u2018\u2019]([^'\u2018\u2019]{2,30})['\u2018\u2019]")
        # 3. 中文/英文双引号："规则名" "规则名"
        double_quote_pattern = _re.compile(r'["\u201c\u201d]([^"\u201c\u201d]{2,30})["\u201c\u201d]')
        # 4. 句式提取：依据/根据/遵循/按照 + 规则名 + 规则/标准/原则/政策
        sentence_pattern = _re.compile(
            r'(?:依据|根据|遵循|按照|参照|基于)([^，。；：、\s]{2,20}?)(?:规则|标准|原则|政策|要求|规范|指引|基线)'
        )
        # 过滤掉非规则名称的通用词汇
        stop_words = {
            "现状", "当前", "此", "该", "其", "之", "的", "了", "在", "是", "有",
            "可达边界", "现状覆盖率", "现状数据", "诊断缺口", "可达边界内",
            "query_status_quo", "evaluate_config", "Pareto边界",
        }
        all_rule_names = set()
        agent_refs = {}
        for k, v in (self.proposals or {}).items():
            rationale = getattr(v, "rationale", "") or ""
            found = []
            # 按优先级提取：方括号 > 句式 > 引号
            found.extend(bracket_pattern.findall(rationale))
            found.extend(sentence_pattern.findall(rationale))
            found.extend(single_quote_pattern.findall(rationale))
            found.extend(double_quote_pattern.findall(rationale))
            # 去重并过滤
            cleaned = []
            seen = set()
            for name in found:
                name = name.strip().strip("：:，,。.；;")
                if (len(name) >= 2 and name not in stop_words
                        and name not in seen
                        and not _re.match(r'^[\d.]+$', name)
                        and not name.startswith("avg_")
                        and not name.startswith("coverage")
                        and not name.startswith("gini")
                        and not name.startswith("elderly")):
                    cleaned.append(name)
                    seen.add(name)
            if cleaned:
                agent_refs[k] = cleaned
                all_rule_names.update(cleaned)
        rule_sources = {}
        pme = getattr(self, "metric_baseline_evidence", {}) or {}
        for rule_name in sorted(all_rule_names):
            source_info = {
                "rule_name": rule_name,
                "source": "Agent提案引用",
                "source_detail": "",
                "referenced_by": [a for a, refs in agent_refs.items() if rule_name in refs],
                "matched_metric": None,
            }
            for metric, ev in pme.items():
                if isinstance(ev, dict):
                    rule_ids = ev.get("rule_ids", []) or []
                    source_class = ev.get("source_class", "")
                    rule_text = str(ev.get("rule_text", "")) + str(ev.get("description", ""))
                    for rid in rule_ids:
                        rid_str = str(rid)
                        if rule_name in rid_str or rid_str in rule_name or rule_name in rule_text:
                            source_info["source"] = source_class or "政策基线"
                            source_info["matched_metric"] = metric
                            source_info["source_detail"] = f"规则ID: {rid_str}"
                            break
                    if source_info["matched_metric"]:
                        break
            rule_sources[rule_name] = source_info
        return {
            "all_referenced_rules": sorted(all_rule_names),
            "agent_references": agent_refs,
            "rule_sources": rule_sources,
            "total_references": sum(len(v) for v in agent_refs.values()),
        }

    def _build_rule_trace(self) -> Dict[str, Any]:
        """构建规则全链路追踪数据，供 integrated_report 的标准来源追踪展示。
        包含3层：指标基线标准（已有）、硬性空间约束（候选池过滤）、软约束与权重（优化器）。
        非规则引导模式也展示基础硬约束。
        """
        engine = getattr(self.mediator, "engine", None)
        pool_stats = dict(getattr(engine, "_last_candidate_pool_stats", {}) or {}) if engine else {}
        rule_evidence = getattr(engine, "_last_rule_evidence", None) if engine else None
        rule_filter_info = getattr(engine, "_last_rule_filter_info", None) if engine else None
        rule_soft = dict(getattr(engine, "_last_rule_soft_constraints", {}) or {}) if engine else {}

        # ===== 子表2: 硬性空间约束 =====
        hard_constraints = []
        excluded_land = pool_stats.get("excluded_land", 0) or 0
        hard_constraints.append({
            "type": "土地适宜度", "expr": "land_suitability > 0",
            "rule_id": "CON-LAND-FORBID-*", "stage": "候选池构建",
            "excluded_count": int(excluded_land),
        })
        excluded_spacing = pool_stats.get("excluded_spacing", 0) or 0
        hard_constraints.append({
            "type": "物理间距", "expr": "haversine >= 0.5km（新增-新增、新增-已有）",
            "rule_id": "-", "stage": "候选池+优化器",
            "excluded_count": int(excluded_spacing),
        })
        snap_stats = pool_stats.get("snap_distance_stats", {}) or {}
        excluded_snap = pool_stats.get("excluded_snap_distance", 0) or 0
        hard_constraints.append({
            "type": "路网吸附距离", "expr": f"snap_distance <= {snap_stats.get('threshold_m', 1500)}m",
            "rule_id": "-", "stage": "候选池过滤",
            "excluded_count": int(excluded_snap),
        })
        if rule_filter_info and rule_filter_info.get("applied"):
            hard_constraints.append({
                "type": "规则方向性过滤",
                "expr": f"gap_score >= {rule_filter_info.get('threshold', 0.40)} (保留{rule_filter_info.get('keep_ratio', 0.5):.0%})",
                "rule_id": "rules_priorities", "stage": "候选池过滤",
                "excluded_count": int(rule_filter_info.get("removed", 0)),
            })
        excluded_compliance = pool_stats.get("excluded_compliance", 0) or 0
        if excluded_compliance > 0:
            hard_constraints.append({
                "type": "合规检查", "expr": "compliance_checker.check_candidate",
                "rule_id": "rules_constraints", "stage": "候选池过滤",
                "excluded_count": int(excluded_compliance),
            })

        # ===== 子表3: 软约束与权重 =====
        soft_constraints = []
        is_rule_guided = getattr(self, "rule_guided", False)
        if is_rule_guided and rule_soft:
            penalty_lambda = 0.5
            if rule_soft.get("coverage_min") is not None:
                soft_constraints.append({"type": "软约束惩罚", "metric": "coverage",
                    "threshold": f">= {rule_soft['coverage_min']:.3f}", "penalty": f"λ={penalty_lambda}",
                    "rule_id": "NRM-COV-*", "stage": "NSGA-II适应度函数"})
            if rule_soft.get("gini_max") is not None:
                soft_constraints.append({"type": "软约束惩罚", "metric": "gini",
                    "threshold": f"<= {rule_soft['gini_max']:.3f}", "penalty": f"λ={penalty_lambda}",
                    "rule_id": "NRM-GINI-*", "stage": "NSGA-II适应度函数"})
            if rule_soft.get("elderly_min") is not None:
                soft_constraints.append({"type": "软约束惩罚", "metric": "elderly_coverage",
                    "threshold": f">= {rule_soft['elderly_min']:.3f}", "penalty": f"λ={penalty_lambda}",
                    "rule_id": "NRM-ELD-*", "stage": "NSGA-II适应度函数"})
            if rule_evidence and rule_evidence.get("weight_delta"):
                for metric, delta in rule_evidence["weight_delta"].items():
                    if abs(delta) > 0.001:
                        soft_constraints.append({"type": "优先级权重偏移", "metric": metric,
                            "threshold": f"{'+' if delta > 0 else ''}{delta:.3f}", "penalty": "-",
                            "rule_id": "PRI-*", "stage": "objective_weights"})
            soft_constraints.append({"type": "候选点评分加成", "metric": "elderly_population:high",
                "threshold": "bonus=0.02", "penalty": "-", "rule_id": "PRI-ELDERLY-*",
                "stage": "候选点评分排序"})
        else:
            soft_constraints.append({"type": "默认权重", "metric": "balanced",
                "threshold": "cov=0.40, eld=0.25, gini=0.35", "penalty": "-", "rule_id": "-",
                "stage": "objective_weights（无规则注入）"})

        return {
            "hard_constraints": hard_constraints,
            "soft_constraints": soft_constraints,
            "candidate_pool_summary": {
                "total_cells": pool_stats.get("total_cells", 0),
                "after_dedup": pool_stats.get("candidates_after_dedup", 0),
                "after_filter": pool_stats.get("candidates_after_filter", 0),
            },
            "is_rule_guided": is_rule_guided,
        }


    def _save_outputs(self, task_id: str, result: Dict):
        """保存所有输出文件"""
        if not self.logger:
            return

        print("\n" + "─" * 80)
        print("  [保存] 保存输出文件")
        print("─" * 80)

        # JSON日志
        if OUTPUT_FORMATS.get("json", True):
            json_path = self.logger.save_json()
            print(f"     [OK] JSON日志: {json_path}")

        # Markdown报告
        if OUTPUT_FORMATS.get("markdown", True):
            md_path = self.logger.save_markdown()
            print(f"     [OK] Markdown报告: {md_path}")

        # 计算PDS指标（供HTML报告展示）
        try:
            from trade_off.legacy_four_agent.benchmark.runner import compute_pds
            if self.final_scenarios and hasattr(self, "task") and self.task:
                _best = self.final_scenarios[0]
                _best_m = _best.get("metrics", {}) if isinstance(_best, dict) else getattr(_best, "metrics", {})
                if isinstance(_best_m, dict) and _best_m:
                    _pds_result = compute_pds(_best_m, self.task)
                    result["pds"] = {
                        "pds_hard": _pds_result.get("pds_hard"),
                        "pds_soft": _pds_result.get("pds_soft"),
                        "pds_magnitude": _pds_result.get("pds_magnitude"),
                        "pds_hard_states": _pds_result.get("pds_hard_states"),
                        "pds_soft_directions": _pds_result.get("pds_soft_directions"),
                    }
                    result["hard_violation_count"] = _best_m.get("hard_violation_count", 0)
                    result["spacing_satisfied"] = _best_m.get("spacing_satisfied", True)
        except Exception as _e:
            print(f"     [WARN] PDS计算失败: {_e}")

        # HTML报告
        if OUTPUT_FORMATS.get("html", True) and self.visualizer:
            log_data = {
                "metadata": self.logger.metadata,
                "statistics": self.logger.stats,
                "rounds": self.logger.rounds
            }
            html_path = self.visualizer.generate_html_report(task_id, result, log_data)
            print(f"     [OK] HTML报告: {html_path}")

        # GeoJSON导出
        if OUTPUT_FORMATS.get("geojson", True) and self.visualizer:
            if self.final_scenarios:
                geo_path = self.visualizer.export_to_geojson(self.final_scenarios, task_id)
                print(f"     [OK] GeoJSON: {geo_path}")

        # 全链路统一报告
        try:
            from trade_off.legacy_four_agent.shared.utils.integrated_report import IntegratedReportData, IntegratedReportGenerator

            # 构造规则提取统计（从政策基线证据推导）
            pme = self.metric_baseline_evidence or {}
            extraction_total = len(pme) if pme else 4
            extraction_auto = sum(1 for v in pme.values() if isinstance(v, dict) and v.get("source_class") in ("policy_exact", "global_config"))
            # 构造诊断溯源数据（从 status_quo_metrics 计算缺口）
            sq = result.get("status_quo_metrics", {}) or {}
            diag_streets = [{
                "street_name": result.get("district", ""),
                "coverage_gap": max(0, 0.75 - (sq.get("coverage", 0) or 0)),
                "gini_gap": max(0, (sq.get("gini", 0) or 0) - 0.4),
                "elderly_gap": max(0, 0.75 - (sq.get("elderly_coverage", 0) or 0)),
            }]
            # 构造 before_after（嵌套结构，匹配 integrated_report.js 期望的格式）
            best_m = {}
            if self.final_scenarios:
                s0 = self.final_scenarios[0]
                if isinstance(s0, dict):
                    best_m = s0.get("metrics", {}) or {}
                else:
                    m = getattr(s0, "metrics", None)
                    if isinstance(m, dict):
                        best_m = m
                    elif m is not None:
                        best_m = {k: getattr(m, k, 0) for k in ("coverage", "gini", "elderly_coverage", "avg_travel_time")}
            before_after = {
                "before": {
                    "coverage": sq.get("coverage", 0),
                    "gini": sq.get("gini", 0),
                    "elderly_coverage": sq.get("elderly_coverage", 0),
                    "avg_travel_time": sq.get("avg_travel_time", 0),
                },
                "after": {
                    "coverage": best_m.get("coverage", 0),
                    "gini": best_m.get("gini", 0),
                    "elderly_coverage": best_m.get("elderly_coverage", 0),
                    "avg_travel_time": best_m.get("avg_travel_time", 0),
                },
            }
            # metric_coverage（补全4个核心指标）
            metric_cov = {}
            for m in ("coverage", "gini", "elderly_coverage", "avg_travel_time"):
                metric_cov[m] = "policy_exact" if m in (self.metric_baselines or {}) else "derived"

            integrated = IntegratedReportData(
                task_id=task_id,
                district=result.get("district", ""),
                facility_type=result.get("facility_type", ""),
                extraction_total=extraction_total,
                extraction_auto_approved=extraction_auto,
                extraction_flagged=max(0, extraction_total - extraction_auto),
                extraction_manual=0,
                extraction_conflicts_auto_resolved=0,
                extraction_conflicts_blocking=0,
                metric_coverage=metric_cov,
                diagnostic_streets=diag_streets,
                cdi_weights=(self.diagnostic_guidance or {}).get("weights", {}) if isinstance(self.diagnostic_guidance, dict) else {},
                metric_baselines=self.metric_baselines,
                metric_baseline_evidence=self.metric_baseline_evidence,
                optimization_iterations=len(self.optimization_history),
                optimization_history=[{"score": h.get("score"), "iteration": h.get("iteration")} for h in self.optimization_history],
                proposals=self._build_full_proposals(),
                full_proposals=self._build_full_proposals(),
                agent_rule_references=self._extract_agent_rule_references(),
                before_after=before_after,
                scenarios=[
                    {
                        "name": s.get("name", "") if isinstance(s, dict) else getattr(s, "name", ""),
                        "facilities": [
                            {
                                "lat": f["lat"] if isinstance(f, dict) else f.lat,
                                "lon": f["lon"] if isinstance(f, dict) else f.lon,
                                "name": f.get("name", "") if isinstance(f, dict) else getattr(f, "name", ""),
                            }
                            for f in (s.get("facilities", []) if isinstance(s, dict) else getattr(s, "facilities", []))
                        ],
                    }
                    for s in (self.final_scenarios or [])
                ],
                existing_facilities=result.get("existing_facilities", []),
                boundary_geojson=result.get("boundary_geojson", {}),
                district_center=result.get("district_center", {}),
                rule_trace=self._build_rule_trace(),
            )
            gen = IntegratedReportGenerator()
            integrated_path = gen.generate(integrated)
            print(f"     [OK] 全链路报告: {integrated_path}")
        except Exception as exc:
            print(f"     [WARN] 全链路报告生成失败: {exc}")


# ===== P5: 结构化协商协议（v2.0-structured） =====

class StructuredNegotiationProtocol:
    """结构化动作 + 确定性冲突处理（PLAN.md §P5）。

    流程：现状与初始偏好 → 首轮空间搜索（受控预算）→ 多方案评价 →
    结构化协商（动作校验 → 调整包 → 档案重排）→ 应用最优包 → 终止判定 → 最终复核。

    与旧 DeliberationProtocol（固定四轮流程，作为"固定流程协商"对照方法）并存；
    每轮事件原样落 negotiation.negotiation_events（含未采纳动作与拒绝原因）。
    """

    def __init__(self, engine=None, logger=None, max_rounds: int = 5,
                 policy_baselines: Optional[Dict[str, Dict[str, Any]]] = None,
                 persist: bool = True):
        self.engine = engine or SpatialEngine()
        self.logger = logger
        self.max_rounds = max_rounds
        self.policy_baselines = dict(policy_baselines or {})
        self.persist = persist
        self.blackboard = None
        self.tool_ctx = None
        self.agents: List[Any] = []
        self.round_records: List[Dict[str, Any]] = []
        self.constraints: ConstraintSet = ConstraintSet()
        self.current_version = 0
        self.protocol_version = "v2.0-structured"
        # P3：协商共识的位置替换结果钉定为最终候选（只指向档案中已登记方案）
        self._pinned_plan_id: Optional[str] = None
        self._final_selection: Dict[str, Any] = {}

    # --- 初始化 ---
    def _initialize(self, task: TaskConfig):
        from trade_off.legacy_four_agent.agents.blackboard import DecisionBlackboard
        from trade_off.legacy_four_agent.agents.tools import ToolContext
        self.blackboard = DecisionBlackboard(task=task)
        self.tool_ctx = ToolContext(engine=self.engine, blackboard=self.blackboard)
        self.agents = [
            EfficiencyAgent(self.engine, self.logger, rule_guided=True),
            EquityAgent(self.engine, self.logger, rule_guided=True),
            VulnerableAgent(self.engine, self.logger, rule_guided=True),
            DomainExpertAgent(self.engine, self.logger, rule_guided=True),
        ]
        # 全体共享同一工具上下文与黑板（预算共享、证据互通）
        for agent in self.agents:
            agent.tool_ctx = self.tool_ctx
        if self.logger and hasattr(self.logger, "log_event"):
            self.logger.log_event("structured_protocol_init", agents=[a.name for a in self.agents])

    # --- 主入口 ---
    def run(self, task: TaskConfig) -> Dict[str, Any]:
        from trade_off.legacy_four_agent.agents.negotiation import (
            NEGOTIATION_PROTOCOL_VERSION,
            ValidationContext,
            build_adjustment_packages,
            evaluate_packages,
            termination_check,
            validate_actions,
        )
        self._initialize(task)
        print(f"\n{'=' * 60}\n[结构化协商 v2.0] {task.district}（预算 {self.max_rounds} 轮）\n{'=' * 60}")

        # 首轮受控空间搜索（协调者调度，计入全任务预算）
        search = dispatch_request_spatial_search(
            self.tool_ctx, {"district": task.district, "n_new": task.n_new,
                            "facility_type": task.facility_type})
        if "error" in search:
            raise RuntimeError(f"首轮空间搜索失败: {search['error']}")
        # 协调者级工具调用同样落黑板证据（P4 由 run_with_tools 记录；协议直连 dispatcher 需自行记录，
        # 否则 Agent 无证据可引，动作全部被拒）
        self._record_tool_evidence("request_spatial_search",
                                   {"district": task.district, "n_new": task.n_new,
                                    "facility_type": task.facility_type}, search)

        stagnation = 0
        last_state: Optional[str] = None
        terminated = False
        termination_reason = ""
        all_accepted = False

        for round_index in range(1, self.max_rounds + 1):
            self.current_version += 1
            print(f"\n----- 第 {round_index} 轮（方案版本 v{self.current_version}）-----")

            # 1) 各 Agent 基于证据提交结构化动作
            evidence = [e for e in self.blackboard.tool_results]
            actions = []
            for agent in self.agents:
                action = agent.propose_structured_action(
                    scenario_id=f"{task.district}-current",
                    version=self.current_version,
                    scenario_metrics=self._lead_metrics(),
                    available_evidence=evidence,
                    policy_baselines=self.policy_baselines,
                )
                actions.append(action)
                print(f"  [{agent.name}] {action.action_type.value} evidence={action.evidence_id or '-'}")

            # 2) 确定性校验（非法动作拒绝并留痕）
            ctx = ValidationContext(
                current_version=self.current_version,
                policy_baselines=self.policy_baselines,
                blackboard=self.blackboard,
                spatial_search_remaining=self.tool_ctx.max_spatial_search - self.tool_ctx.spatial_search_used,
                n_new=task.n_new,
            )
            valid, rejections = validate_actions(actions, ctx)
            for r in rejections:
                print(f"  [拒绝] {r.action.get('agent_id')}: {r.reason}")

            accepts = [a for a in valid if a.action_type.value == "accept"]
            all_accepted = len(accepts) == len(self.agents) and len(self.agents) > 0

            # 3) 调整包构建 + 档案重排评估
            packages = build_adjustment_packages(valid)
            archive = [
                {"plan_id": pid, "metrics": rec["metrics"], "evaluation": rec["evaluation"]}
                for pid, rec in self.tool_ctx.plan_archive.items()
            ]
            frozen_weights = dict(self.constraints.objective_weights or DEFAULT_WEIGHTS)
            ranked = evaluate_packages(packages, archive, frozen_weights)
            for pkg in ranked:
                print(f"  [调整包] {pkg.package_id} rank={pkg.rank} feasible={pkg.hard_feasible} "
                      f"utility={pkg.utility}")
                if pkg.skipped_unverified_plans:
                    # 缺评价方案不参与包评估——如实暴露（缺评价 ≠ 合规）
                    print(f"  [调整包] {pkg.package_id} 跳过未评价方案: {pkg.skipped_unverified_plans}")

            # 4) 应用最优可行包（无可行调整则维持现状方案）
            applied = self._apply_package(ranked, task) if ranked else None

            # 4.5) 结构化反思（P4）：每个 Agent 对"预期 vs 应用后实际"做五字段反思
            post_metrics = self._lead_metrics()
            reflections = {}
            for agent, action in zip(self.agents, actions):
                from trade_off.legacy_four_agent.agents.reflection import build_structured_reflection
                expected = {}
                if getattr(action, "soft_target", None):
                    expected = {m: float(s.get("value")) for m, s in action.soft_target.items()
                                if isinstance(s, dict) and s.get("value") is not None}
                elif getattr(action, "preference_weights", None):
                    expected = {k: float(v) for k, v in action.preference_weights.items()
                                if isinstance(v, (int, float))}
                reflections[agent.name] = build_structured_reflection(
                    expected=expected,
                    actual={k: post_metrics.get(k) for k in expected} if expected else {},
                    tool_events=getattr(agent, "last_proposal_tool_events", None) or [],
                    agent_name=agent.name,
                ).to_dict()

            # 5) 终止判定（连续两轮无有效变化 ∨ 全部接受 ∨ 预算耗尽）
            state_sig = repr(sorted((p.package_id, p.rank) for p in ranked)) + "|" + str(applied)
            if state_sig == last_state:
                stagnation += 1
            else:
                stagnation = 0
            last_state = state_sig
            terminated, termination_reason = termination_check(
                round_index, self.max_rounds, all_accepted, stagnation)

            round_record = {
                "round": round_index,
                "actions": [a.to_dict() for a in actions],
                "rejections": [r.to_dict() for r in rejections],
                "packages": [p.to_dict() for p in ranked],
                "applied": applied,
                "reflections": reflections,
                "archive_summary": {pid: rec["metrics"] for pid, rec in self.tool_ctx.plan_archive.items()},
                "termination": {"terminated": terminated, "reason": termination_reason,
                                 "all_accepted": all_accepted, "stagnation": stagnation},
            }
            self.round_records.append(round_record)
            self._persist_round(task, round_record)
            if terminated:
                break

        # 最终复核：最终排序或方案选择变化后必须重新核验并交全部 Agent 评价
        final_plan_id = self._final_plan_id()
        final_review = self._final_review(task, final_plan_id)
        self._persist_final_review(task, final_review)

        return {
            "protocol_version": self.protocol_version,
            "task": task.task_id,
            "rounds": self.round_records,
            "terminated": terminated,
            "termination_reason": termination_reason,
            "all_accepted": all_accepted,
            "final_plan_id": final_plan_id,
            "final_review": final_review,
        }

    # --- 辅助 ---
    def _record_tool_evidence(self, tool: str, arguments: Dict[str, Any],
                              result: Dict[str, Any]) -> str:
        """协调者直连 dispatcher 的工具调用也写入黑板证据（供 Agent 动作引用 evt_N）。"""
        import json
        summary = json.dumps(result, ensure_ascii=False, default=str)[:400]
        return self.blackboard.record_tool_result("coordinator", tool, arguments, summary)

    def _lead_metrics(self) -> Dict[str, float]:
        """档案中冻结效用最高的方案指标（当前已发现的最好水平，非数学上界）。"""
        from trade_off.legacy_four_agent.shared.common.decision import weighted_utility
        from trade_off.legacy_four_agent.shared.common.core_types import Metrics as M
        best, best_u = {}, float("-inf")
        for pid, rec in self.tool_ctx.plan_archive.items():
            m = rec["metrics"]
            u = weighted_utility(M(coverage=m["coverage"], accessibility_gini=m["gini"],
                                   elderly_coverage=m["elderly_coverage"]),
                                 self.constraints.objective_weights or DEFAULT_WEIGHTS)
            if u > best_u:
                best, best_u = m, u
        return best

    def _final_plan_id(self) -> str:
        """最终方案选择：协商共识替换（pin）优先 → 软目标过滤 → 效用排序。"""
        # P3：pin 的替换结果优先（pin 只指向档案中已登记且硬可行的方案）
        pinned = getattr(self, "_pinned_plan_id", None)
        if pinned and pinned in (self.tool_ctx.plan_archive or {}):
            ev = self.tool_ctx.plan_archive[pinned].get("evaluation") or {}
            if int(ev.get("hard_violation_count", 0) or 0) == 0:
                self._final_selection = {"mode": "pinned_replacement", "plan_id": pinned}
                return pinned
        selected, note = self._select_final_plan()
        self._final_selection = note
        return selected

    def _soft_targets_from_constraints(self) -> Dict[str, Dict[str, Any]]:
        """协商写入的软目标约束 → {metric: {operator, value}}（仅限已知方向指标）。"""
        from trade_off.legacy_four_agent.agents.negotiation import _METRIC_IS_LOWER
        return {
            c.metric: {"operator": c.operator, "value": float(c.value)}
            for c in self.constraints.constraints
            if c.metric in _METRIC_IS_LOWER
        }

    def _select_final_plan(self) -> tuple:
        """软目标硬过滤 → 过滤集内取冻结效用最高；全部不满足则回退全集最高并标注。

        返回 (plan_id, note)；不做连续软惩罚（确定性可测，最小化调权自由度）。
        """
        from trade_off.legacy_four_agent.shared.common.decision import weighted_utility
        from trade_off.legacy_four_agent.shared.common.core_types import Metrics as M
        from trade_off.legacy_four_agent.agents.negotiation import _satisfies_soft_targets
        archive = self.tool_ctx.plan_archive or {}
        if not archive:
            return "", {"mode": "empty_archive"}
        soft_targets = self._soft_targets_from_constraints()
        weights = self.constraints.objective_weights or DEFAULT_WEIGHTS
        best_all, best_all_u = "", float("-inf")
        best_sat, best_sat_u = "", float("-inf")
        for pid, rec in sorted(archive.items()):
            m = rec.get("metrics") or {}
            metrics = M(
                coverage=float(m.get("coverage", 0.0)),
                accessibility_gini=float(m.get("gini", 0.0)),
                elderly_coverage=float(m.get("elderly_coverage", 0.0)),
                avg_travel_time=float(m.get("avg_travel_time", 0.0)),
            )
            u = float(weighted_utility(metrics, weights))
            if u > best_all_u:
                best_all, best_all_u = pid, u
            if not soft_targets or _satisfies_soft_targets(metrics, soft_targets):
                if u > best_sat_u:
                    best_sat, best_sat_u = pid, u
        if soft_targets:
            if best_sat:
                return best_sat, {"mode": "soft_targets_filter",
                                  "soft_targets": soft_targets, "plan_id": best_sat}
            # 无方案满足协商软目标——回退效用最高并如实标注（不静默假装满足）
            return best_all, {"mode": "fallback_utility_no_soft_target_satisfied",
                              "soft_targets": soft_targets, "plan_id": best_all}
        return best_all, {"mode": "utility_only", "plan_id": best_all}

    def _lead_metrics_id(self) -> str:
        from trade_off.legacy_four_agent.shared.common.decision import weighted_utility
        from trade_off.legacy_four_agent.shared.common.core_types import Metrics as M
        best, best_u = "", float("-inf")
        for pid, rec in self.tool_ctx.plan_archive.items():
            m = rec["metrics"]
            u = weighted_utility(M(coverage=m["coverage"], accessibility_gini=m["gini"],
                                   elderly_coverage=m["elderly_coverage"]),
                                 self.constraints.objective_weights or DEFAULT_WEIGHTS)
            if u > best_u:
                best, best_u = pid, u
        return best

    def _apply_package(self, ranked: List[Any], task: TaskConfig) -> Optional[Dict[str, Any]]:
        """把排名最优的硬可行调整包应用到协商约束（权重/软目标/替换/重优化）。"""
        for pkg in ranked:
            if not pkg.hard_feasible:
                continue
            if pkg.merged_weights:
                self.constraints.objective_weights = dict(pkg.merged_weights)
            if pkg.merged_soft_targets:
                for metric, spec in pkg.merged_soft_targets.items():
                    self._upsert_constraint(metric, str(spec["operator"]), float(spec["value"]),
                                            f"调整包 {pkg.package_id}")
            replacement_out: Optional[Dict[str, Any]] = None
            if pkg.site_replacement:
                # P3：位置替换真正执行——1:1 替换 → 重评价 + 逐点准入核验；
                # 可行则登记新方案并钉定为最终候选，不可行则拒绝留痕（不再只校验不执行）
                replacement_out = self._execute_site_replacement(pkg, task)
                if replacement_out.get("replacement") == "applied":
                    print(f"  [位置替换] 已应用 → {replacement_out.get('new_plan_id')}")
                else:
                    print(f"  [位置替换被拒] {replacement_out}")
            if pkg.request_reoptimization:
                from trade_off.legacy_four_agent.agents.tools import dispatch_tool
                reopt_args = {"district": task.district, "n_new": task.n_new,
                              "facility_type": task.facility_type,
                              "objective_weights": self.constraints.objective_weights or None}
                if pkg.merged_soft_targets:
                    # 软目标作为搜索约束传入（_extract_constraints 支持 min_*/max_* 键族）
                    reopt_args["soft_targets"] = dict(pkg.merged_soft_targets)
                out = dispatch_tool("request_spatial_search", reopt_args, self.tool_ctx)
                if "error" in out:
                    print(f"  [重优化被拒] {out['error']}")
                else:
                    self._record_tool_evidence("request_spatial_search", reopt_args, out)
            return {"package_id": pkg.package_id,
                    "weights": pkg.merged_weights,
                    "soft_targets": pkg.merged_soft_targets,
                    "replacement": replacement_out,
                    "reoptimization": pkg.request_reoptimization}
        return None

    def _execute_site_replacement(self, pkg: Any, task: TaskConfig) -> Dict[str, Any]:
        """执行位置替换：对当前最优方案 1:1 替换点位 → 重评价 + 逐点准入核验。

        可行 → 登记新方案并 pin 为最终候选；不可行 → 不应用，留痕返回。
        """
        lead_id = self._lead_metrics_id()
        rec = (self.tool_ctx.plan_archive or {}).get(lead_id)
        if not rec or not (rec.get("sites") or []):
            return {"replacement": "rejected_no_plan", "plan_id": lead_id}
        sites = [dict(s) for s in rec["sites"]]
        try:
            idx = int(pkg.site_replacement.get("remove_index"))
        except (TypeError, ValueError):
            return {"replacement": "rejected_invalid_index",
                    "remove_index": pkg.site_replacement.get("remove_index")}
        if idx < 0 or idx >= len(sites):
            return {"replacement": "rejected_invalid_index",
                    "remove_index": idx, "n_sites": len(sites)}
        add = pkg.site_replacement.get("add_site") or {}
        sites[idx] = {
            "lon": float(add.get("lon")),
            "lat": float(add.get("lat")),
            "name": add.get("name", f"proposed_{idx + 1}"),
            "rationale": f"协商替换（{pkg.package_id}）",
        }
        evaluation = self.engine.evaluate_config_full(
            proposed_sites=sites, district=task.district, facility_type=task.facility_type)
        hard_violations = getattr(evaluation, "hard_violations", None) or []
        admission = []
        verify = getattr(self.engine, "verify_sites_admission", None)
        if callable(verify):
            admission = verify(sites, task.district, task.facility_type) or []
        infeasible = [a for a in admission if not a.get("feasible")]
        if hard_violations or infeasible:
            return {
                "replacement": "rejected_infeasible",
                "hard_violations": [getattr(v, "rule_id", "") for v in hard_violations[:5]],
                "admission_violations": [
                    {"lon": a.get("lon"), "lat": a.get("lat"), "violations": a.get("violations")}
                    for a in infeasible[:5]
                ],
            }
        em = evaluation.metrics
        metrics = {
            "coverage": float(em.coverage),
            "gini": float(em.accessibility_gini),
            "elderly_coverage": float(em.elderly_coverage),
            "avg_travel_time": float(em.avg_travel_time),
        }
        new_plan_id = f"{lead_id}-repl{len(self.tool_ctx.plan_archive) + 1:02d}"
        from trade_off.legacy_four_agent.shared.constraints.rule_schema import summarize_evaluation
        self.tool_ctx.register_plan(new_plan_id, metrics, sites=sites,
                                    evaluation=summarize_evaluation(evaluation))
        self._pinned_plan_id = new_plan_id
        return {"replacement": "applied", "removed_index": idx,
                "new_plan_id": new_plan_id, "metrics": metrics}

    def _upsert_constraint(self, metric: str, operator: str, value: float, rationale: str):
        for c in self.constraints.constraints:
            if c.metric == metric and c.operator == operator:
                stricter = value > c.value if operator == ">=" else value < c.value
                if stricter:
                    c.value = value
                    c.rationale = rationale
                return
        from trade_off.legacy_four_agent.shared.common.core_types import Constraint
        self.constraints.constraints.append(
            Constraint(metric=metric, operator=operator, value=value, rationale=rationale))

    def _final_review(self, task: TaskConfig, plan_id: str) -> Dict[str, Any]:
        """最终复核：最终方案重新核验并交全部 Agent 评价；硬规则由确定性检查器判定。

        P3：无方案/无点位/评价缺失一律不判硬约束通过（缺评价 ≠ 合规）；
        并对最终方案各新增点逐点执行土地准入核验（check_scenario 只做聚合评价）。
        """
        rec = (self.tool_ctx.plan_archive or {}).get(plan_id)
        if not rec:
            return {"status": "no_final_plan", "plan_id": plan_id, "hard_constraints_ok": False}
        sites = rec.get("sites") or []
        if not sites:
            return {"status": "empty_sites", "plan_id": plan_id, "hard_constraints_ok": False}
        evaluation = self.engine.evaluate_config_full(
            proposed_sites=sites, district=task.district, facility_type=task.facility_type)
        interpretations = {}
        scenario_metrics = rec["metrics"]
        for agent in self.agents:
            from trade_off.legacy_four_agent.shared.common.core_types import Metrics as M
            m = M(coverage=scenario_metrics.get("coverage", 0.0),
                  accessibility_gini=scenario_metrics.get("gini", 0.0),
                  elderly_coverage=scenario_metrics.get("elderly_coverage", 0.0),
                  avg_travel_time=float(scenario_metrics.get("avg_travel_time", 0.0) or 0.0))
            interpretations[agent.name] = agent.interpret_solution(plan_id, m)
        hard_violations = getattr(evaluation, "hard_violations", None) or []
        # 逐点土地准入核验（引擎无该方法时如实标注 unavailable，不假装核验过）
        admission_results = []
        verify = getattr(self.engine, "verify_sites_admission", None)
        admission_note = "unavailable"
        if callable(verify):
            admission_results = verify(sites, task.district, task.facility_type) or []
            infeasible = [a for a in admission_results if not a.get("feasible")]
            admission_note = "checked" if admission_results else "unavailable"
        else:
            infeasible = []
        hard_ok = (not hard_violations) and (not infeasible) and evaluation is not None
        # 剩余分歧：历轮未达成 accept 的动作原样保留
        disagreements = [
            a for rec in self.round_records for a in rec["actions"]
            if a.get("action_type") != "accept"
        ]
        return {
            "plan_id": plan_id,
            "metrics": scenario_metrics,
            "hard_constraints_ok": hard_ok,   # 确定性检查器判定，任何投票不能豁免
            "hard_violations": [getattr(v, "rule_id", "") for v in hard_violations[:5]],
            "site_admission": {
                "status": admission_note,
                "infeasible_sites": [
                    {"lon": a.get("lon"), "lat": a.get("lat"), "violations": a.get("violations")}
                    for a in infeasible[:5]
                ],
            },
            "final_selection": dict(getattr(self, "_final_selection", {}) or {}),
            "agent_interpretations": interpretations,
            "remaining_disagreements": disagreements,
        }

    def _persist_final_review(self, task: TaskConfig, review: Dict[str, Any]):
        """最终复核落库（record_type='final_review'，round_index=轮数+1）。同样 fail-fast。"""
        if not self.persist:
            return
        import json as _json
        sql = """
        INSERT INTO negotiation.negotiation_events
            (case_id, round_index, record_type, method, protocol_version,
             evaluation, policy_baselines, tool_events)
        VALUES (%(case_id)s, %(round_index)s, 'final_review', %(method)s, %(protocol_version)s,
                %(evaluation)s::jsonb, %(policy_baselines)s::jsonb, %(tool_events)s::jsonb)
        """
        params = {
            "case_id": task.task_id,
            "round_index": len(self.round_records) + 1,
            "method": "tool_negotiation",
            "protocol_version": self.protocol_version,
            "evaluation": _json.dumps(review, ensure_ascii=False, default=str),
            "policy_baselines": _json.dumps(self.policy_baselines, ensure_ascii=False, default=str),
            "tool_events": _json.dumps(self.blackboard.tool_results, ensure_ascii=False, default=str),
        }
        self.engine.data_client.execute(sql, params)

    def _persist_round(self, task: TaskConfig, record: Dict[str, Any]):
        """协商事件落库（negotiation.negotiation_events）。持久化失败=运行失败（fail-fast）。"""
        if not self.persist:
            return
        import json as _json
        sql = """
        INSERT INTO negotiation.negotiation_events
            (case_id, round_index, record_type, method, protocol_version, actions, rejections,
             packages, evaluation, termination, policy_baselines, tool_events)
        VALUES (%(case_id)s, %(round_index)s, 'round', %(method)s, %(protocol_version)s,
                %(actions)s::jsonb, %(rejections)s::jsonb, %(packages)s::jsonb,
                %(evaluation)s::jsonb, %(termination)s::jsonb, %(policy_baselines)s::jsonb,
                %(tool_events)s::jsonb)
        """
        params = {
            "case_id": task.task_id,
            "round_index": record["round"],
            "method": "tool_negotiation",
            "protocol_version": self.protocol_version,
            "actions": _json.dumps(record["actions"], ensure_ascii=False, default=str),
            "rejections": _json.dumps(record["rejections"], ensure_ascii=False, default=str),
            "packages": _json.dumps(record["packages"], ensure_ascii=False, default=str),
            "evaluation": _json.dumps(
                {**record.get("archive_summary", {}),
                 "reflections": record.get("reflections", {})},  # P4 反思随 evaluation jsonb 落库
                ensure_ascii=False, default=str),
            "termination": _json.dumps(record["termination"], ensure_ascii=False, default=str),
            "policy_baselines": _json.dumps(self.policy_baselines, ensure_ascii=False, default=str),
            "tool_events": _json.dumps(self.blackboard.tool_results, ensure_ascii=False, default=str),
        }
        self.engine.data_client.execute(sql, params)


def dispatch_request_spatial_search(tool_ctx, args: Dict[str, Any]) -> Dict[str, Any]:
    """协调者统一调度首轮空间搜索（计入全任务预算）。"""
    from trade_off.legacy_four_agent.agents.tools import dispatch_tool
    return dispatch_tool("request_spatial_search", args, tool_ctx)


# ===== 便捷函数 =====

def run_negotiation(
    district: str,
    facility_type: str = "community_health",
    n_new: int = 3,
    task_id: Optional[str] = None
) -> Dict[str, Any]:
    """
    便捷函数：运行单次协商

    Args:
        district: 区域名称
        facility_type: 设施类型
        n_new: 新增设施数量
        task_id: 任务ID（可选）

    Returns:
        协商结果字典
    """
    if task_id is None:
        task_id = f"{district}_{facility_type}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

    task = TaskConfig(
        task_id=task_id,
        district=district,
        facility_type=facility_type,
        n_new=n_new
    )

    protocol = DeliberationProtocol()
    return protocol.run(task)


if __name__ == "__main__":
    # 测试协商协议
    print("=" * 80)
    print("协商协议测试")
    print("=" * 80)

    # 运行协商
    result = run_negotiation(
        district="武昌区",
        facility_type="community_health",
        n_new=3,
        task_id="test_negotiation_001"
    )

    print("\n" + "=" * 80)
    print("协商完成")
    print(f"任务ID: {result['task_id']}")
    print(f"最终情景数: {len(result['final_scenarios'])}")
    print("=" * 80)
