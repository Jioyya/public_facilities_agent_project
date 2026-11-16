# baseline_v3_20261111 —— 口径重构 v3 正式基线存档

**来源**：原 `outputs/`（2026-11-11 口径重构 v3：适龄人口 + 路网主口径）产出，整理日 2026-11-12 归档于此。

**性质**：只读基线。W5 成果包（`deliverables/结题_202612/`）的数据源凭证；
正式实验（`experiments/run_*/`）前的对照锚点。归档后 `synplan` 运行不再写这里。

## 内容

| 子目录 | 内容 | 收编位置 |
|---|---|---|
| `rule_audit/` | 规则绑定全量审计（929 norm / 1383 bindings）、四维诊断标准表（NL 层运行时依赖） | 05_技术验证 |
| `diagnosis/` | 172 街道×4 类型四维诊断（小学/基层医疗 v3 正式 33+33 行入库对应 CSV） | 02_问题清单/四维诊断_* |
| `optimization/` | 典型街道优化 33 行、路网复核、Pareto 前沿 | 05_技术验证 |
| `loop/` | 闭环仿真 33 行、loop_audit、规划者 top-3 | 04/05 分册 |
| `negotiation/` | 四维协商审计三件套（含智谱 GLM 提案 3 采纳实测件） | 05_技术验证 |
| `edu_import/` | unknown_for_review.csv（教育 POI 人工复核清单） | —— |

## 归档时删除的冗余（均已有收编版或过程件）

- `figures/`（18 张图件 → 与 `deliverables/…/03_专题图件/` 逐一相同）
- `diagnosis/_backup_network_20261111/`（迁移期备份）
- `diagnosis/straightline_compare_*.csv`、`caliber_migration_compare_20261111.csv`（口径迁移过程对照，结论已写入报告第 4 章与图 18）
- `diagnosis/recheck_historical_medical.csv`（→ `deliverables/…/02_问题清单/历史对照_医疗5案例.csv`）

## NL 层回退

`config.rule_audit_file()` 保证：新 run 目录未跑 `rule-audit` 前，报告/问答自动读本基线的
`rule_audit/diagnostic_standards.csv`。
