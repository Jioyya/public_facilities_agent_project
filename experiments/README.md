# experiments/ —— 正式实验输出目录

每个正式实验一个独立子目录，**自包含**该次运行的全部产物（诊断/优化/闭环/协商/
规则审计/图件），互不混淆、可整体打包归档。

## 用法

方式一（推荐）：`.env` 或环境变量指定 run 目录后正常执行流水线：

```powershell
# PowerShell（当前会话生效）
$env:SYNPLAN_OUTPUT_DIR = "e:\公共服务设施布局优化项目\project\experiments\run_20261201_citywide"
python -m synplan rule-audit        # 审计件随 run 目录重建（NL 层即时可用）
python scripts/run_citywide.py --stages diagnose,optimize
python -m synplan deliver           # 成果包从当前 run 目录收编
```

方式二：直接改 `.env` 中 `SYNPLAN_OUTPUT_DIR=`（对之后所有会话生效，用完记得清掉）。

## 约定

- 目录名建议 `run_YYYYMMDD_主题`（如 `run_20261112_negotiation_sweep`）；
- **先跑 `rule-audit`**：run 目录内生成 `rule_audit/` 审计件，其后 diagnose/optimize/ask
  的溯源与标准表都取自当前 run 目录（未生成时自动回退 `baseline_v3_20261111/`）；
- 数据库表（`diagnostic.*`、`loop.*`）按 street+type 幂等 upsert，多次实验共用 DB，
  CSV/JSON 产物按 run 目录隔离；
- 跑完可在 run 目录补一个 `NOTES.md`：口径、开关（NEGOTIATION_ROUNDS / LLM_* 等）、
  与基线的差异结论。

## 现有内容

| 目录/文件 | 性质 |
|---|---|
| `baseline_v3_20261111/` | 口径重构 v3 正式基线（只读存档，见其 README） |
| `run_20261115_baseline/` `run_20261115_agents/` | 2026-11-15/16 正式双配置全市跑批（688 诊断+1755 优化+闭环；表A-表D 证据源） |
| `run_20261119_radius/` | 表H' 半径通道全市验证（--no-persist 零落库，55.9% 咬合） |
| `run_20261120_split/` | ★ 二期初高中拆分口径全部产物（E2-E5，即将创建；`--no-persist --resume` 模式） |
| `sweep_20261118/` | 表G 参数响应面（8 点 × 36 组合） |
| `loop_panel_20261118.csv` `radius_panel_20261118.csv` | 表F/表H 面板数据 |
| `ablation_20261115.md` | 证据链文档：表A-表H'（二期表 I/I' 续写于此） |
| `FORMAL_RUN_LOG_20261115.md` | 执行日志（补充实验 1-5 已记） |
| `edu_split_analysis_20261119.md` | 初高中识别方法与依据分析 |
| `_smoke*` / `archive*` | 冒烟与归档（可随时清理） |

## 断点续跑（2026-11-20 起）

长跑批统一用 `run_citywide.py --no-persist --resume`：每组合完成即写检查点
（`checkpoint.jsonl`），CSV 每 10 组合增量合并落盘；LLM 必需模式（`SYNPLAN_LLM_REQUIRED=1`）
下调用失败自动中止（exit 2），修复网络/额度后**原命令重跑即续跑**，已完成组合不重算。
