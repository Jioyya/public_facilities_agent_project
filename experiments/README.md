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

| 目录 | 性质 |
|---|---|
| `baseline_v3_20261111/` | 口径重构 v3 正式基线（只读存档，见其 README） |
