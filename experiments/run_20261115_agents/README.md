# run_20261115_agents —— 正式实验·智能体增强配置

全市 172 街道 × 4 类型，**SYNPLAN_NEGOTIATION_ROUNDS=3 + SYNPLAN_DIAGNOSTIC_AGENTS=1**
（张力→让步多轮协商 + 诊断感知型四维智能体）。与 baseline（run_20261115_baseline）构成消融对照。

- 启动：2026-11-15；口径：`--require-network`
- 预期差异信号：critical 缺口街道软界更紧（升级⑥让步减速 ×0.5）、capacity_binding
  记忆街道再 ×0.75、audit_json 含 diagnostic_perception/agent_memory 条目
- DB 库表行会被本配置覆盖 baseline——baseline 证据以其 run 目录 CSV 为准
- 母日志：`experiments/FORMAL_RUN_LOG_20261115.md`
