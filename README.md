# 多源空间数据与AI协同驱动国土空间品质提升与优化关键技术

本项目面向武汉市公共服务设施诊断与空间布局优化，包含多源数据底座、政策规则应用、四维评价、价值协商与主体仿真反馈。当前正式验证对象为小学和基层医疗卫生机构。

整理后的工作顺序为：**原始数据与数据库准备 → 数据预处理 → 路网缓存 → 实验批次执行 → 市级筛选与统一复评 → 统计底表 → 全市和典型街道图表。**已有可用数据库和缓存时，不必为复现实验重新导入数据。

## 1. 当前目录与入口

| 目录或文件 | 用途 | 使用说明 |
| --- | --- | --- |
| `data/` | 原始空间数据，按boundary、dem、eco、land、poi、pop分类 | 原始数据与数据库是计算输入，不能用图表或JSONL代替 |
| `data/preprocess/` | 13个数据入库、初高中识别、人工复核、教育点位清洗、路网缓存及基础校验脚本 | [数据处理说明](data/preprocess/README.md)；日志默认在其logs目录 |
| `experiments/` | 正式实验批次入口与公共执行引擎 | [实验执行说明](experiments/README.md)；正式脚本直接放本层 |
| `experiments/ego/` | 历史测试入口、补充实验、规则/半径审计工具 | [历史与补充工具说明](experiments/ego/README.md)；不混入正式验收统计 |
| `experiments/outputs/` | 原始批次输出：manifest、status、results、audit等 | 正式新批次按编号保存；历史和补充工具另行分组 |
| `results/draw/` | 23个正式制图、制表与配套处理入口；公共适配器和内部源脚本 | [图表执行手册](results/README.md)、[逐脚本对应说明](results/draw/README.md)；使用编号入口 |
| `results/fig/` | 正式图件及按任务分组的新生成图件 | [图件索引](results/fig/README.md)；当前保留非PDF图件 |
| `results/tab/` | 正式统计底表、报告原表与新生成表格 | [表格索引](results/tab/README.md)；机器编号不等于最终报告表号 |
| `results/data/` | 市级筛选、统一复评、诊断快照、来源清单与核查证据 | `_work/批次编号/`是执行时的隔离工作区，保存后续步骤所需配套文件 |
| `synplan/` | 计算与数据库访问实现 | dataio/db、knowledge、diagnosis、agents4d、optimization、simulation/loop、network、reporting等模块；入口脚本仍依赖此目录 |
| `cache/` | 路网、距离矩阵、诊断单元、地图底图等运行缓存 | 主要包括osm、osmnx、network_matrix、diag_cells、tianditu；与输入版本共同管理 |
| `webapp/` | 自然语言交互和规划应用原型 | backend为服务端，frontend为前端，deploy为部署配置，logs为运行日志，scripts为Web自身SQL资源；不属于批次主入口，见[部署说明](webapp/deploy/DEPLOY.md) |
| `backups/` | 压缩备份、已退役脚本和整理/隔离验证证据 | 仅追溯与恢复，不将备份中的旧程序当作当前执行入口 |
| `交付包_20261105/` | 早期交付资料、规则库网页和数据库恢复材料 | [交付总览](交付包_20261105/README_总览.md)；数据库备份日期早于正式实验时点 |
| `项目技术报告撰写计划/` | 研究报告撰写方案、样式和验证过程资料 | 文档过程材料，不是实验输入目录 |
| `261206-验收最终版-研究报告-附两份技术方案.docx` | 验收研究报告及两份技术方案 | [研究报告](261206-验收最终版-研究报告-附两份技术方案.docx) |
| `.env`、`.env.example` | 本机数据库、模型服务和运行配置；配置样例 | 不在README或运行记录中公开凭证 |
| `.git/`、`.gitignore` | 版本管理及忽略规则 | 代码维护使用，不作为业务数据 |
| `.claude/` | 项目辅助配置 | 不属于正式实验数据或结果 |
| `.pytest_cache/`、`.pytest_tmp/` | 测试运行临时文件 | 不作为正式结果或复现输入 |

## 2. 环境准备与批次约定

以下均为PowerShell命令，从项目根目录执行。设置经过验证、具有空间计算依赖的解释器；如果使用其他环境，替换为实际解释器路径。

```powershell
Set-Location -LiteralPath 'E:\公共服务设施布局优化项目\project'
$py = 'C:\Users\qiaoy\AppData\Local\Programs\Python\Python313\python.exe'
& $py -c "import numpy, pandas, scipy, geopandas, shapely, psycopg2, networkx, osmnx; print('核心依赖导入通过')"
```

- 数据库为PostgreSQL/PostGIS。`POSTGIS_CONN`由本机`.env`或环境变量提供；需要边界、人口、设施、规则与运行绑定等数据已就绪。
- 正式计算采用步行路网，使用`cache/osm/hubei-latest.osm.pbf`以及GraphML、矩阵缓存；只有PBF不代表所有缓存已完整。
- PassA的LLM任务需要有效`LLM_API_KEY`、`LLM_BASE_URL`及模型访问权限。正式保存配置为GLM / glm-5.3-flash；脚本不恢复密钥。天地图底图按服务端密钥与瓦片权限另行配置。
- 原项目环境优先；Web后端依赖文件不能当作完整科研计算依赖清单。同随机种子不保证跨数据库、规则或模型环境得到完全相同的数字。

### 正式实验设计

| 项目 | 保存的设计 |
| --- | --- |
| 参考批次 | `quota-citywide-20261126` |
| 范围 | 172个街道×小学、基层医疗两类设施，各阶段344项街道×设施任务 |
| PassB | A0贪心覆盖、A1无规则多目标、A2静态规则多目标，关闭LLM |
| PassA | A3价值协商与仿真反馈，内部形成R0初始优化、R1仿真修正、R2反馈再优化或沿用 |
| 搜索参数 | seed=42、network、NSGA-II种群40、60代、policy数量约束 |
| LLM混合配置 | 关东小学、安山基层医疗、慈惠小学与基层医疗、武东小学、沌口小学，共5个街道6项任务；其余338项配置确定性路径 |

价值协商内部最多3轮，不等于R0—R2闭环轮次。终选按`final_selection`读取，不固定取最后一轮。本期不建、空方案与有效方案分别登记，344项任务不等于344个有效选址方案。

## 3. 数据导入和基础预处理

### 3.1 先判断是否需要更新数据

**复现既有正式批次时，优先使用已核对的数据库与缓存，直接从第4节开始。**以下导入命令仅供建立或更新输入时使用，可能改写数据库，不是每次实验都执行的前置批处理。

现有脚本只覆盖部分数据集，不是从空数据库自动重建全部底座的安装程序。街道边界、医疗设施、规则及绑定等仍需既有数据库或另行核实的恢复来源。早期交付SQL不能直接视为正式实验时点的精确数据库快照。

### 3.2 导入原始数据

确认街道边界、输入文件、数据库权限和空间工具已就绪后，按需执行。先DEM再路网密度，因为后者使用前者注册的SRID；DEM/路网密度脚本还依赖其代码中指定的PostgreSQL空间工具路径。

```powershell
& $py -I data/preprocess/import_edu_shp.py
& $py -I data/preprocess/import_pop_age.py
& $py -I data/preprocess/import_dem_30m.py
& $py -I data/preprocess/import_road_density_100m.py
& $py -I data/preprocess/import_eco_constraints.py
```

输入分别来自教育SHP、人口栅格、DEM、本地路网与生态图层，详见[data/preprocess说明](data/preprocess/README.md)。这些直接入库脚本不一定支持`--help`，不能为了查看帮助而盲目执行。

### 3.3 初高中识别、人工复核与点位清洗

教育设施入库后，先预览分类和剔除结果，默认不写分类字段：

```powershell
& $py data/preprocess/classify_junior_senior.py
& $py data/preprocess/apply_split_verdicts.py
& $py data/preprocess/deactivate_edu_noise.py
& $py data/preprocess/deactivate_edu_pending7.py
```

初高中识别优先匹配`data/poi/education/初中.csv`，名称规则辅助并保留置信度/复核标记。人工判定工具使用固定复核序号，教育表或排序改变后必须重新核对，不应直接沿用原判定。

确需应用且已核对时，给对应命令显式加`--apply`；例如：

```powershell
& $py data/preprocess/classify_junior_senior.py --apply
```

其他三个维护脚本也使用`--apply`明确写库。审计日志默认写`data/preprocess/logs/`。数据处理完成后，如需刷新来源总登记，再执行：

```powershell
& $py -I data/preprocess/create_source_record.py
```

该命令会清空并重登记`data.source_record`，不是只读查询。只有确需重新登记时才运行。

### 3.4 构建路网缓存

先小范围检查缓存构建，再按需全市构建；已有同版本缓存可复用。

```powershell
& $py data/preprocess/build_graph_cache.py 关东街道
& $py data/preprocess/build_graph_cache_all.py --limit 2
```

全市预构建命令：

```powershell
& $py data/preprocess/build_graph_cache_all.py
```

缓存写`cache/osmnx/`。`data/preprocess/validate_network.py`用于核验数据库存量优化表，不是正式JSONL批次的完整性检查，不应把它当成所有新批次的必跑步骤。

## 4. 执行实验：先PassB，再PassA

### 4.1 指定新批次编号并预览

```powershell
$runId = 'quota-replay-20261215-01'
& $py experiments/quota-citywide-20261126_PassB_A0-A1-A2.py --run-id $runId --dry-run
& $py experiments/quota-citywide-20261126_PassA_A3_R0-R1-R2.py --run-id $runId --dry-run
```

检查范围、搜索参数、LLM白名单和输出位置。`--dry-run`不连接数据库、不验证API是否可用，也不开始计算；正式配置的“待补信息”应为空。

### 4.2 实际执行

```powershell
& $py experiments/quota-citywide-20261126_PassB_A0-A1-A2.py --run-id $runId
& $py experiments/quota-citywide-20261126_PassA_A3_R0-R1-R2.py --run-id $runId
```

两阶段使用同一新编号，期间保持输入数据库和规则等环境一致。PassA不读取PassB的新结果作为启动条件；依次执行便于过程核查和后续配对。实际PassA会按白名单发送项目上下文到配置的模型服务。

输出位置：

```text
experiments/outputs/新编号/
  PassB/  manifest.json、status.jsonl、results.jsonl、results.csv
  PassA/  manifest.json、status.jsonl、results.jsonl、results.csv、audit.jsonl
```

对应阶段目录已存在时入口拒绝覆盖；当前封装不支持`--resume`。中断后保留记录核查，再用新编号，不要删除状态文件后继续写入同一批次。完成后检查退出码、两阶段各344项唯一完成状态、有效方案/空方案/本期不建及实际终选；具体只读检查命令见[实验执行说明](experiments/README.md)。

`experiments/outputs/quota-citywide-20261126/`是已保存的正式参考记录；`independence-20261215`仅为关东小学单任务验证子集，不能混入全市统计。历史与补充工具放`experiments/ego`，不作为本节正式流程的替代入口。

## 5. 制图制表：读取同一编号的实验结果

以下继续使用第4节的`$runId`。任何命令都可先加`--dry-run`预览，去掉后才真实处理；图表任务不会自动执行其前置步骤。

### 5.1 市级筛选与全市统一复评

```powershell
& $py results/draw/01_市级筛选_A0-A1-A2.py --run-id $runId
& $py results/draw/02_市级筛选_A3.py --run-id $runId
& $py results/draw/03_全市统一路网复评.py --run-id $runId
```

01、02分别读取PassB方案和PassA终选，生成市级入选/落选点集；03结合全市人口、现状供给、容量与路网复评，生成四组`merged-review`。市级筛选与统一复评JSON留在`results/data/_work/新编号/`，供后续导出与制图使用。

### 5.2 两类设施的诊断、指标表及基础图

```powershell
& $py results/draw/04_小学图表导出.py --run-id $runId --case 关东街道
& $py results/draw/05_基层医疗图表导出.py --run-id $runId --case 粮道街街道
```

读取同编号两阶段及市级复评，并查询空间数据。新批次缺诊断快照时按当前数据库补算，不能将另一批次诊断直接当作本批输入。这里的`--case`为导出器单案例，不能选择没有完整逐轮记录的本期不建任务。

### 5.3 数量、配对与过程证据底表

```powershell
& $py results/draw/06_街道任务与规模底表.py --run-id $runId
& $py results/draw/07_市级数量和点集对账.py --run-id $runId
& $py results/draw/08_配对统计与点位流转底表.py --run-id $runId
& $py results/draw/09_LLM配置与提案审计表.py --run-id $runId
& $py results/draw/10_对照可比性核验表.py --run-id $runId
```

06依赖诊断；07依赖市级筛选和复评；08直接读取A2与A3的轮次/终选；09只核查已保存的LLM配置和审计，不再次调用模型；10比较候选数量、数量上限及指标口径，不把候选数量相同解释为候选身份一致。

### 5.4 全市汇总、空间布局、配对差与组图

```powershell
& $py results/draw/11_市级和轮次汇总图.py --run-id $runId
& $py results/draw/12_全市拟建点位地图.py --run-id $runId
& $py results/draw/13_市级入选落选地图.py --run-id $runId
& $py results/draw/16_配对差分布重绘.py --run-id $runId
& $py results/draw/19_四维诊断组图.py --run-id $runId
& $py results/draw/20_全市地图对照组图.py --run-id $runId
```

16读取两设施配对汇总表；19、20拼接已生成的基础地图，不重算指标。17号入口的落选原因图使用原参考批次固定数值，仅能重绘原参考批次，不能把它用于新编号；新批次使用11读取实际筛选结果。

### 5.5 典型街道与方法图件（按需）

单街道轨迹示例：

```powershell
& $py results/draw/15_单街道点位轨迹图.py --run-id $runId --case 粮道街街道 --facility 基层医疗卫生机构
```

需要天地图时，仅给15追加`--basemap tianditu`，并确认服务权限。固定案例四联图、其缓冲图层和点位核验按顺序执行：

```powershell
& $py results/draw/14_典型街道四联图.py --run-id $runId
& $py results/draw/21_案例缓冲区图层导出.py --run-id $runId
& $py results/draw/23_典型案例图核验.py --run-id $runId
```

14的固定清单含7项设施任务，包含慈惠、不含粮道街医疗；15的轨迹图不能称为同版式四联图。21输出几何外扩，不是步行路网等时服务区。

方法示意与输入指纹可另行生成：

```powershell
& $py results/draw/18_实验与规则路径示意图.py --run-id $runId
& $py results/draw/22_输入文件指纹与清单.py --run-id $runId
```

18绘制方法文字框架；22登记输入文件，不冻结完整数据库。所有编号入口在真实执行前均会准备同编号的两个Pass目录，不能把方法示意入口当作完全脱离批次目录的独立程序。

## 6. 图表保存位置与来源追溯

| 内容 | 保存位置与读法 |
| --- | --- |
| 新生成图件 | `results/fig/新编号/重绘与重算/任务名/`，下层保留生成器的相对目录 |
| 新生成表格 | `results/tab/新编号/重绘与重算/任务名/` |
| 配套JSON、GeoJSON、诊断及工作文件 | `results/data/_work/新编号/`；后续任务从工作区读取，不从发布目录猜输入 |
| 每次图表执行记录 | `results/data/_work/新编号/执行记录_任务名.json`，published列出实际发布文件 |
| 报告最终22幅原图与19张原表 | `results/fig/quota-citywide-20261126/验收报告原图/`及`results/tab/quota-citywide-20261126/验收报告原表/` |
| 逐件图表来源与哈希 | [图表来源清单](results/data/图表来源清单.json) |
| 正式原始批次位置与参数指纹 | [批次原始数据索引](results/data/批次原始数据索引.json) |
| 各任务完整输入、输出和限制 | [results执行手册](results/README.md) |

只发布本次新增或更新的图表，JSON/GeoJSON不会自动分入fig或tab。图件不保留PDF；源程序临时生成的PDF由统一入口清理。不要直接执行`results/draw/_source`中的原始模板，避免绕过隔离与格式策略。

例如08的点位流转表发布到`results/tab/新编号/重绘与重算/08_配对统计与点位流转底表/chapter6_freeze/point_transitions.csv`。`chapter6_quota`表示两设施分析导出，`chapter6_freeze`表示输入登记和核验资料，它们不是两个独立实验批次。

## 7. 备份、验证与使用边界

- [备份与隔离验证记录](backups/20261215_outputs_retirement/处理说明.md)：两个原输出目录已压缩备份；新入口完成14项代表性真实验证，包含关东小学A3及图表执行。不是全市全量重跑，也不保证外部模型逐次返回相同结果。
- [脚本最终去向](backups/20261215_scripts_retirement/README.md)：重复原副本已清理；数据处理、正式实验与图表入口均按本README导航使用。备份中的旧代码仅追溯，不直接运行。
- 已保存结果可重绘与从头重算是两种操作。使用默认参考编号时，会补齐同批次已归档的配套数据；使用新编号时，不套用参考批次的诊断、复评或统计表。
- 当前源代码与数据库并非已经证明等同历史运行时的完整冻结环境。规则、输入、容量假设、路网、库版本和模型服务变化均应另行记录。
- 小学报告最终品质图与部分过程图口径不同；粮道街医疗最终四联图的独立工程未全部找回。完整边界见[图表手册](results/README.md)，不能用任一同名过程图直接替代报告终稿。

日常使用优先查看三个入口说明：[数据处理](data/preprocess/README.md) → [实验执行](experiments/README.md) → [制图制表](results/README.md)。
