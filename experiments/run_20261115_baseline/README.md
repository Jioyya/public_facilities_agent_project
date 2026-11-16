# run_20261115_baseline —— 正式实验·基线配置

全市 172 街道 × 4 类型，**全开关默认**（NEGOTIATION_ROUNDS=0、DIAGNOSTIC_AGENTS=0）=
口径重构 v3 基线的全域跑批。与 agents 配置（run_20261115_agents）构成消融对照。

- 启动：2026-11-15；口径：`--require-network`（直线回退记 SKIP）
- 本目录由 rule-audit 先行使自包含（rule_audit/ 标准表快照）
- 证据以本目录 CSV 为准（DB 行会被 agents 配置覆盖）
- 母日志：`experiments/FORMAL_RUN_LOG_20261115.md`
