# 旧四智能体协商实验（冻结兼容包）

本目录承载原“效率、公平、重点群体、领域专家”四智能体交叉批评协议的公共入口。旧协议、诊断器、案例配置和 benchmark 算法保持原结果结构，不再作为新系统的内部依赖。

## PostGIS 输入

旧流程通过共享的 PostgreSQL/PostGIS 数据库读取人口、设施、路网及空间数据。旧 Agent、诊断、benchmark、空间后端以及旧版专用的 `shared/common`、`shared/constraints`、`shared/utils` 均在本目录内；不调用新框架对应模块。数据库和政策知识库不复制，仍作为输入。

## 执行命令

```powershell
python -m trade_off.legacy_four_agent.cli negotiate --district 武昌区 --facility community_health --n-new 3
python -m trade_off.legacy_four_agent.cli diagnose --facility community_health
python -m trade_off.legacy_four_agent.cli extract-cases --facility community_health --per-group 1
python -m trade_off.legacy_four_agent.cli cases
python -m trade_off.legacy_four_agent.cli benchmark --methods GA NSGA-II MultiAgent Rules+MultiAgent
```

## 代码边界

- `runtime.py`：四智能体协商执行入口。
- `diagnosis.py`：旧诊断和冻结案例读取。
- `case_extraction.py`：按“形态场景 × 主要问题”从 PostGIS 诊断表只读提取代表案例。
- `experiments.py`：旧对比实验与消融实验入口。
- `cli.py`：上述能力的独立命令行。
- `engine/`：旧街道诊断、规划标准解析、相对诊断和旧场景分类实现。
- `agents/`：旧四价值 Agent、旧黑板、旧工具循环和旧协商协议的完整实现。
- `benchmark/`：旧算法对照、案例配置读取和指标汇总的完整实现。
- `marl/`：旧协商策略学习实验。
- `backend/`：旧系统独立使用的空间计算后端副本。
- `shared/`：旧系统专用的通用类型、参数、约束和可视化依赖副本。

旧包的 Agent、benchmark、诊断引擎、MARL 和空间后端均在本目录内。该目录用于复现实验和历史对照，不作为新系统的依赖；新系统实现位于顶层 `agents/`、`spatial_engine/`、`workflow/` 和 `experiments/`。
