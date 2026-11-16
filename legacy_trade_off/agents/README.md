# agents/ — 多智能体协商

本目录包含价值显式化多智能体（Value-Explicit Multi-Agent）协商模块。

面向基层医疗固定新增数量的六指标、价值角色、规则引导和点位级协商改造契约见 [基层医疗空间价值协商设计](VALUE_AGENT_SPATIAL_NEGOTIATION_DESIGN.md)。下文描述现有实现；设计文档中的新增能力尚未全部接入运行流程。

## 核心概念

**Value-Explicit**：每个Agent的价值立场在系统提示词中显式声明，确保协商过程透明、可解释。

## Agent列表

| Agent | 价值立场 | 核心诉求 |
|-------|----------|----------|
| `EfficiencyAgent` (效率Agent) | `EFFICIENCY` | 最大化服务覆盖率 |
| `EquityAgent` (公平Agent) | `EQUITY` | 最小化区域间可达性差距（Gini） |
| `VulnerableAgent` (弱势关怀Agent) | `VULNERABLE` | 优先保障老年人口可达性 |
| `DomainExpertAgent` (规范专家Agent) | `NORMATIVE` | 确保方案符合规划标准与法规 |
| `MediatorAgent` (协调者Agent) | `MEDIATOR` | 整合各方约束、调解冲突、生成情景 |

## 协商流程（R1-R4）

由本目录 `protocol.py` 中的 `DeliberationProtocol` 编排：

1. **R1 各自提案**：各Agent基于价值立场提出初始约束
2. **R2 交叉批评**：Agent相互批评，必须基于数据证据
3. **R3 迭代调整**：Agent根据批评调整提案
4. **R4 综合产出**：Mediator整合约束，生成多个情景

## 文件说明

| 文件 | 功能 |
|------|------|
| `core.py` | Agent 基类 `ValueAgent`、四个价值 Agent、MediatorAgent、LLMCaller |
| `prompts.py` | 系统提示词模板（`AgentPrompts`） |
| `protocol.py` | `DeliberationProtocol` 协商流程编排（R1-R4） |
| `blackboard.py` | 协商共享状态（黑板） |
| `action_schema.py` | 结构化协商动作定义 |
| `reflection.py` | 协商反思/复盘 |
| `compliance_checker.py` | 方案合规检查（规则约束否决） |
| `rule_expressions.py` / `rule_schema.py` | 规则表达式与约束结构 |
| `constraints_init.py` / `decision_init.py` | 约束初始化与决策产出 |

## LLM调用

- 支持 `mock` 模式和真实 API（OpenAI-compatible）
- 通过 `LLMCaller.chat()` 统一调用
- 所有LLM响应要求JSON格式，包含 reasoning/evidence/proposal/confidence
