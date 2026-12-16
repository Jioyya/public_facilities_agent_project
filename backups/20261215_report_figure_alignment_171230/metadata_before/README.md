# 正式批次图表执行手册

本目录仅介绍正式验收批次的制图、制表与配套分析。这里列出的23个编号入口均在`results/draw/`，原始运行记录来自`experiments/outputs/`。历史测试不在本手册范围。

## 全面核查与清理结论

已对正式批次`quota-citywide-20261126`进行来源、批次字段、源文件指纹、脚本引用、图件总览和关键数值交叉核查。当前来源清单保留224个资料文件：122个PNG图件、69个表格文件、33个配套数据及对应清单文件；核查报告、README和脚本不计入该资料文件数。

| 核查项 | 结果与边界 |
| --- | --- |
| 原始批次记录 | experiments中的PassA/PassB共9个文件与原实验目录指纹一致 |
| 任务状态 | 两阶段各344项唯一任务均有完成状态；不代表每项都有有效选址方案 |
| 市级点集 | A0—A3×两设施共8组，入选点均来自对应街道原始方案，且与统一复评点集一致；数量平衡通过 |
| 指标与案例 | 两设施市级指标表与正式复评一致；方案表共7,054个可比数值与原始记录一致；慈惠两类设施案例审计的已检字段一致 |
| 脚本 | 21份原脚本快照来源指纹一致，未发现硬编码旧批次引用；23个执行入口预览通过 |
| 历史混入 | 之前误收录的4份medical_review_A*.json已移除；本次未发现新的明确旧批次数据标识 |
| 图件清理 | 删除100个PDF；另删除ablation_arms_compare.png空坐标图、ablation_by_type.png缺少A3的过程图。后两张是质量不完整，不是判定为旧批次 |

PDF已全部移出当前results。原脚本快照保持原样，其中可能仍有输出PDF的语句；统一入口不发布PDF，并清理工作区临时生成的PDF，保留PNG等非PDF图件。不要直接运行_source绕过该策略。

完整核查记录见[data/全面批次核查报告.json](data/全面批次核查报告.json)、[数值检查明细](data/全面批次核查_明细.json)和[本次清理记录](data/本次清理记录.json)。逐件来源、SHA256及batch_validation标记已同步到[data/图表来源清单.json](data/图表来源清单.json)。原experiments、project/outputs和final_outputs未改动。

这些检查能证明所列文件与正式记录、配套来源及已核对指标的关系，不能替代重新执行数据库诊断、路网分析或逐像素反算地图。没有运行标识的图件/快照按来源链追溯；共享基础图和流程文字可能与旧批次完全相同，这本身不构成历史混入证据。最终报告图与现存生成器之间的局部版本差异继续保留说明，不将“有来源副本”写成“已独立完整复现”。

## 1. 批次、环境与执行约定

所有命令从项目根目录执行：

```powershell
Set-Location -LiteralPath 'E:\公共服务设施布局优化项目\project'
```

默认批次为`quota-citywide-20261126`，对应原正式设计：武汉172个街道、两类设施，共344项街道×设施任务；PassB保存A0/A1/A2，PassA保存A3的R0/R1/R2及实际终选。LLM白名单为5个街道的6项设施任务，其余338项配置确定性路径，完整实验设计见[experiments说明](../experiments/README.md)。制图入口不重新执行协商或空间选址求解。

使用原项目已配置依赖的Python；涉及数据库的任务需要原PostGIS连接、人口/供给/规则等数据、路网缓存与适当字体。地图底图按原服务权限配置。实际执行可能读取或更新原项目运行缓存；本说明的隔离承诺针对图表和分析输出。

每条命令均可先加`--dry-run`，仅展示任务和输出路径，不查询数据库或生成图表；不加该参数会真实执行。当前统一入口在真实执行前会检查所选编号的PassA和PassB的manifest，即便某项任务理论上只使用其中一个阶段，也应先保存完整批次目录。

### 路径缩写

为逐脚本说明准确到文件，下文使用以下统一缩写。其中`R`为`--run-id`，`S`为当前脚本名去掉`.py`。

| 缩写 | 相对于project的实际路径 |
| --- | --- |
| E | `experiments/outputs/R`：只读原始批次记录 |
| W | `results/data/_work/R/outputs`：隔离工作目录，后续脚本从这里读配套输入 |
| J | `results/data/_work/R/outputs/experiments/R`：暂存原始Pass与市级selection、merged-review及部分基础图 |
| F | `results/fig/R`：该脚本此次新增或更新图件的发布根目录 |
| T | `results/tab/R`：该脚本此次新增或更新CSV等表格的发布根目录 |

例如08生成的点位流转表实际保存为`results/tab/quota-citywide-20261126/chapter6_freeze/point_transitions.csv`。后续脚本读取的是工作目录W中的同一表，不是自动去T寻找文件。

每次执行记录保存在`results/data/_work/R/执行记录_S.json`，其中`published`列出本次发布的实际图表路径。JSON、GeoJSON和其他工作文件留在W，不会自动分入fig/tab。只有本次新增或更新的图表被发布，因此发布文件数0也可能是任务只生成JSON，不能直接理解为失败。

### 原批次与新批次

- 原正式编号：默认使用本目录已归档的市级、诊断和核验资料在工作区首次补齐缺失输入，然后执行选定任务；不代表本次从原始记录重新算完全部链路。
- 新编号：先在experiments完成同编号两阶段。results只从该编号复制原始Pass，不填入旧批次诊断、复评或统计表，按下文依赖顺序生成配套资料。
- 已归档图表保存在fig/tab下的`验收报告原图`、`验收报告原表`、`chapter6_quota`、`chapter6_freeze`等目录。新生成文件按内容归入现有目录；同内容文件合并，同名但内容不同的文件使用`_重新生成`后缀，后续不同版本再附加内容哈希，保留已有版本。
- `_source`是21份原脚本快照，不直接运行；运行下文中文编号入口，由公共适配器隔离旧输入输出路径。`_run_results.py`仅为调度支持文件，不是第24项图表任务。

## 2. 逐脚本命令、输入与输出

以下每个命令都显式给出正式批次编号。如要处理新运行批次，替换为实际新编号；17例外，只支持原正式编号。说明中的数据输入是该任务实际消费的信息，不将所有图都笼统写成读取PassA和PassB。

### 01_市级筛选_A0-A1-A2

原实现：`draw/_source/select_citywide.py`。对应批次/阶段：PassB：A0、A1、A2。

```powershell
python results/draw/01_市级筛选_A0-A1-A2.py --run-id quota-citywide-20261126
```

- **读取数据**：E/PassB/results.jsonl、manifest.json；运行时数量与间距配置。
- **生成内容与保存位置**：J/citywide-selection-A0/A1/A2-设施.json；T/batch_figures/experiments/R/citywide-selection-summary.csv。JSON记录入选、落选、边际新增覆盖及原因。
- **前置步骤与边界**：先有同编号两阶段原始记录；此步骤不绘图。
- **数据库**：该任务本身不直接查询；仍需相应Python依赖。

### 02_市级筛选_A3

原实现：`draw/_source/select_citywide.py`。对应批次/阶段：PassA：A3终选。

```powershell
python results/draw/02_市级筛选_A3.py --run-id quota-citywide-20261126
```

- **读取数据**：E/PassA/results.jsonl中final_selection=true的记录、manifest.json及相应选择增量。
- **生成内容与保存位置**：J/citywide-selection-A3-设施.json；T/batch_figures/experiments/R/citywide-selection-summary.csv。
- **前置步骤与边界**：01、02各自发布的CSV分开保存；工作区公共汇总CSV会被后一次选择器调用重写。
- **数据库**：该任务本身不直接查询；仍需相应Python依赖。

### 03_全市统一路网复评

原实现：`draw/_source/review_merged_panel.py`。对应批次/阶段：PassB与PassA：A0—A3市级方案。

```powershell
python results/draw/03_全市统一路网复评.py --run-id quota-citywide-20261126
```

- **读取数据**：J下01、02生成的八份citywide-selection-组别-设施.json；两阶段manifest；数据库全市人口、现状供给、容量假设与路网。
- **生成内容与保存位置**：J/merged-review-A0.json至merged-review-A3.json，包含统一需求分母下的覆盖、基尼、有效覆盖、溢出等。没有直接发布到fig或tab的图表文件。
- **前置步骤与边界**：新批次先运行01、02；03需要数据库与路网。
- **数据库**：需要。

### 04_小学图表导出

原实现：`draw/_source/export_chapter6.py`。对应批次/阶段：PassB A0—A2、PassA A3/R0—R2，设施为小学。

```powershell
python results/draw/04_小学图表导出.py --run-id quota-citywide-20261126 --case 关东街道
```

- **读取数据**：E/PassA和PassB的manifest、status、results，PassA/audit.jsonl；J/merged-review-A*.json；W/chapter6_quota/primary/diagnosis_recomputed.json或当前数据库补算结果；街道边界、设施和人口。
- **生成内容与保存位置**：F/chapter6_quota/primary/fig_*.png及map_*；T/chapter6_quota/primary/table_*.csv。内容包括全市供需、任务状态、诊断、布局、配对差、案例与机制；诊断、review_A*.json、sources.json等保留在W/chapter6_quota/primary。
- **前置步骤与边界**：新批次先完成03；示例案例关东街道。--case必须选择有完整逐轮记录的街道，不能直接选本期不建分支。
- **数据库**：需要。

### 05_基层医疗图表导出

原实现：`draw/_source/export_chapter6.py`。对应批次/阶段：PassB A0—A2、PassA A3/R0—R2，设施为基层医疗。

```powershell
python results/draw/05_基层医疗图表导出.py --run-id quota-citywide-20261126 --case 粮道街街道
```

- **读取数据**：与04相同阶段，筛选基层医疗卫生机构；诊断和review配套文件位于W/chapter6_quota/medical；仍需数据库边界、人口与供给。
- **生成内容与保存位置**：F/chapter6_quota/medical/fig_*.png及map_*；T/chapter6_quota/medical/table_*.csv；对应医疗全市分析与单案例图表。JSON配套文件保留在W/chapter6_quota/medical。
- **前置步骤与边界**：新批次先完成03；示例案例粮道街街道。该导出器的单案例图不保证等同验收报告最终四联图。
- **数据库**：需要。

### 06_街道任务与规模底表

原实现：`draw/_source/audit_chapter6_streets.py`。对应批次/阶段：PassB的A2、PassA审计。

```powershell
python results/draw/06_街道任务与规模底表.py --run-id quota-citywide-20261126
```

- **读取数据**：E/PassB/results.jsonl、E/PassA/audit.jsonl；W/chapter6_quota/primary和medical下的diagnosis_recomputed.json。
- **生成内容与保存位置**：T/chapter6_freeze/street_reconciliation.csv：街道人口、设施数、任务状态、规模核算上限与审计对账。
- **前置步骤与边界**：新批次先完成04、05，取得诊断快照；不查询数据库。
- **数据库**：该任务本身不直接查询；仍需相应Python依赖。

### 07_市级数量和点集对账

原实现：`draw/_source/audit_chapter6_selection.py`。对应批次/阶段：A0—A3的市级整理与统一复评。

```powershell
python results/draw/07_市级数量和点集对账.py --run-id quota-citywide-20261126
```

- **读取数据**：J/citywide-selection-组别-设施.json八份，以及J/merged-review-组别.json四份。
- **生成内容与保存位置**：T/chapter6_freeze/selection_reconciliation.csv：输入、入选、落选及原因、复评点数、点集一致和数量平衡。
- **前置步骤与边界**：新批次先完成01—03；不查询数据库。
- **数据库**：该任务本身不直接查询；仍需相应Python依赖。

### 08_配对统计与点位流转底表

原实现：`draw/_source/audit_chapter6_pairs.py`。对应批次/阶段：PassB A2与PassA R0、R1、R2及实际终选。

```powershell
python results/draw/08_配对统计与点位流转底表.py --run-id quota-citywide-20261126
```

- **读取数据**：E/PassB/results.jsonl与E/PassA/results.jsonl；仅纳入代码定义的有效配对记录，排除本期不建stub。
- **生成内容与保存位置**：T/chapter6_freeze/paired_recheck.csv和point_transitions.csv：配对中位差及Wilcoxon检验、各街道点集保留/新增/移除与净变化。
- **前置步骤与边界**：直接使用原始记录，不需要04、05的表；依赖scipy，不查询数据库。
- **数据库**：该任务本身不直接查询；仍需相应Python依赖。

### 09_LLM配置与提案审计表

原实现：`draw/_source/audit_chapter6_models.py`。对应批次/阶段：PassA的六项LLM白名单任务。

```powershell
python results/draw/09_LLM配置与提案审计表.py --run-id quota-citywide-20261126
```

- **读取数据**：E/PassA/manifest.json、status.jsonl、audit.jsonl，按五街道六项设施任务读取配置和过程证据。
- **生成内容与保存位置**：T/chapter6_freeze/model_task_evidence.csv：配置、完成状态、价值主体记录、工具事件、提案采纳及标识。
- **前置步骤与边界**：不调用LLM。过程记录与配置不能解释为实际成功请求次数。
- **数据库**：该任务本身不直接查询；仍需相应Python依赖。

### 10_对照可比性核验表

原实现：`draw/_source/audit_chapter6_comparability.py`。对应批次/阶段：PassB A2与PassA R0。

```powershell
python results/draw/10_对照可比性核验表.py --run-id quota-citywide-20261126
```

- **读取数据**：E/PassB/results.jsonl、E/PassA/results.jsonl及audit.jsonl中的候选数量、街道上限和metric_basis。
- **生成内容与保存位置**：T/chapter6_freeze/comparability.csv：候选数量、上限、计算口径与可比性证据。
- **前置步骤与边界**：不查询数据库；候选数相同不证明候选点身份一致。
- **数据库**：该任务本身不直接查询；仍需相应Python依赖。

### 11_市级和轮次汇总图

原实现：`draw/_source/plot_summary_charts.py`。对应批次/阶段：PassB任务状态、PassA轮次及A0—A3市级结果。

```powershell
python results/draw/11_市级和轮次汇总图.py --run-id quota-citywide-20261126
```

- **读取数据**：E/PassB/status.jsonl、E/PassA/results.jsonl和audit.jsonl；J/merged-review-A*.json与A3市级selection。
- **生成内容与保存位置**：F/batch_figures/summary_status、summary_arms、summary_ks、summary_sankey_设施、summary_reject_A3_设施.png：状态、组间指标、规模、点位流转和落选原因。
- **前置步骤与边界**：完整新批次汇总需先完成01—03；不直接查询数据库。
- **数据库**：该任务本身不直接查询；仍需相应Python依赖。

### 12_全市拟建点位地图

原实现：`draw/_source/plot_city_maps.py`。对应批次/阶段：A0—A3的全市统一复评结果。

```powershell
python results/draw/12_全市拟建点位地图.py --run-id quota-citywide-20261126
```

- **读取数据**：J/merged-review-A0.json至A3.json中的new_points；数据库街道边界与现状设施。
- **生成内容与保存位置**：F/batch_figures/city_layout_组别_设施.png：各组市级拟建点与现状供给分布。
- **前置步骤与边界**：新批次先完成03；需要数据库。
- **数据库**：需要。

### 13_市级入选落选地图

原实现：`draw/_source/plot_selection_maps.py`。对应批次/阶段：A2和A3市级筛选结果。

```powershell
python results/draw/13_市级入选落选地图.py --run-id quota-citywide-20261126
```

- **读取数据**：J/citywide-selection-A2/A3-设施.json中的selected、rejected及边际覆盖；数据库街道边界。
- **生成内容与保存位置**：F/batch_figures/selection_map_A2/A3_设施.png：市级入选、落选、边际人口。
- **前置步骤与边界**：新批次先完成01、02；需要数据库。
- **数据库**：需要。

### 14_典型街道四联图

原实现：`draw/_source/draw_quota_case_panels.py`。对应批次/阶段：PassB A2与PassA R0—R2、终选和A3市级入选。

```powershell
python results/draw/14_典型街道四联图.py --run-id quota-citywide-20261126
```

- **读取数据**：E/PassB与PassA/results.jsonl、PassA/audit.jsonl；J/citywide-selection-A3-设施.json；数据库街道、人口、供给及可选天地图。
- **生成内容与保存位置**：F/第六章_限额实验修订工作稿/典型街道四联图/街道_设施/fig_6-7.*及map_case_*；T相同相对路径下的points.csv、supply.csv；map_config.json保留在W中对应案例目录。
- **前置步骤与边界**：批量固定7项：关东、慈惠、沌口、武东、安山小学，安山、慈惠医疗。--case不改变这份JOBS列表；不含粮道街。
- **数据库**：需要。

### 15_单街道点位轨迹图

原实现：`draw/_source/plot_case_trajectories.py`。对应批次/阶段：PassA单街道、单设施的R0—R2和终选。

```powershell
python results/draw/15_单街道点位轨迹图.py --run-id quota-citywide-20261126 --case 粮道街街道 --facility 基层医疗卫生机构
```

- **读取数据**：E/PassA/results.jsonl按--case与--facility筛选；数据库边界和现状供给；--basemap tianditu时使用地图服务与缓存。
- **生成内容与保存位置**：F/batch_figures/case_街道_设施_trajectory*.png：点位保留、移除、新纳入及终选叠加轨迹。
- **前置步骤与边界**：示例为粮道街医疗；这是轨迹叠加图，不是14的四联图，也不等同报告最终四联图。
- **数据库**：需要。

### 16_配对差分布重绘

原实现：`draw/_source/redraw_chapter6_paired.py`。对应批次/阶段：由同批次A0—A3生成的两设施配对汇总。

```powershell
python results/draw/16_配对差分布重绘.py --run-id quota-citywide-20261126
```

- **读取数据**：W/chapter6_quota/primary/table_6-9.csv和medical/table_6-9.csv。
- **生成内容与保存位置**：F/chapter6_quota/primary/fig_6-5.png及medical同名图：六项指标的中位差、四分位区间与零差线。
- **前置步骤与边界**：新批次先完成04、05；不直接从results.jsonl计算配对统计。
- **数据库**：该任务本身不直接查询；仍需相应Python依赖。

### 17_任务规模与轮次统计图

原实现：`draw/_source/plot_chapter6_verified.py`。对应批次/阶段：仅原正式编号quota-citywide-20261126。

```powershell
python results/draw/17_任务规模与轮次统计图.py --run-id quota-citywide-20261126
```

- **读取数据**：W/chapter6_freeze/street_reconciliation.csv和point_transitions.csv；F09源代码固定为7项间距冲突和8项零边际。
- **生成内容与保存位置**：F/chapter6_freeze/figures/F05_status、F06_ks、F12_rounds、F09_rejection.png：任务构成、规模上限、轮次流转及原批次落选原因。
- **前置步骤与边界**：禁止换成新run-id。新批次落选原因图使用11，从实际selection计算。
- **数据库**：该任务本身不直接查询；仍需相应Python依赖。

### 18_实验与规则路径示意图

原实现：`draw/_source/draw_chapter6_mechanisms.py`。对应批次/阶段：不消费实验定量结果，说明正式研究流程。

```powershell
python results/draw/18_实验与规则路径示意图.py --run-id quota-citywide-20261126
```

- **读取数据**：源脚本中的总体流程与规则进入任务的文字。
- **生成内容与保存位置**：F/chapter6_freeze/figures/F01_experiment.png、F02_rules.png：实验总体流程与规则消费路径。
- **前置步骤与边界**：内容不需要数值输入，但当前统一入口仍会准备两阶段目录，因此E/PassA、PassB必须存在。
- **数据库**：该任务本身不直接查询；仍需相应Python依赖。

### 19_四维诊断组图

原实现：`draw/_source/compose_chapter6_diagnosis.py`。对应批次/阶段：同批次两设施的四维诊断过程图。

```powershell
python results/draw/19_四维诊断组图.py --run-id quota-citywide-20261126
```

- **读取数据**：W/chapter6_quota/primary与medical下的map_city_bottomline、map_city_scale、map_city_access、map_city_quality.png。
- **生成内容与保存位置**：F/chapter6_freeze/figures/F07_primary.png、F07_medical.png：四维地图2×2拼图。
- **前置步骤与边界**：新批次先完成04、05。只拼接，不重算诊断；旧小学品质过程图不能替代报告最终均衡缺口图。
- **数据库**：该任务本身不直接查询；仍需相应Python依赖。

### 20_全市地图对照组图

原实现：`draw/_source/compose_chapter6_map_pairs.py`。对应批次/阶段：同批次小学与医疗的状态、布局与市级筛选图。

```powershell
python results/draw/20_全市地图对照组图.py --run-id quota-citywide-20261126
```

- **读取数据**：W/chapter6_quota/两设施/map_city_status.png；J/figures/city_layout_A3_设施.png和selection_map_A3_设施.png。
- **生成内容与保存位置**：F/chapter6_freeze/figures/paired_status、paired_city_layout、paired_city_selection.png：两设施左右对照。
- **前置步骤与边界**：新批次先完成04、05、12、13；只拼图，不改变原图指标。
- **数据库**：该任务本身不直接查询；仍需相应Python依赖。

### 21_案例缓冲区图层导出

原实现：`draw/_source/export_case_buffers.py`。对应批次/阶段：同批次14已生成的案例配置。

```powershell
python results/draw/21_案例缓冲区图层导出.py --run-id quota-citywide-20261126
```

- **读取数据**：W/第六章_限额实验修订工作稿/典型街道四联图/街道_设施/map_config.json；数据库街道边界。
- **生成内容与保存位置**：W/第六章_限额实验修订工作稿/典型街道四联图/街道_设施/buffers.geojson。GeoJSON不发布到fig或tab。
- **前置步骤与边界**：先运行14；输出是几何外扩图层，不是步行路网等时服务区。
- **数据库**：需要。

### 22_输入文件指纹与清单

原实现：`draw/_source/freeze_chapter6_inputs.py`。对应批次/阶段：PassA与PassB的原始批次文件。

```powershell
python results/draw/22_输入文件指纹与清单.py --run-id quota-citywide-20261126
```

- **读取数据**：E/PassA、PassB的manifest、status、results及实际存在的audit，登记参数和指纹。
- **生成内容与保存位置**：W/chapter6_freeze/input_inventory.json：输入版本、文件哈希、任务状态数量和轮次情况；不生成图或统计CSV。
- **前置步骤与边界**：只登记文件，不冻结完整数据库。
- **数据库**：该任务本身不直接查询；仍需相应Python依赖。

### 23_典型案例图核验

原实现：`draw/_source/verify_quota_case_panels.py`。对应批次/阶段：同批次14的案例图示点位与原始结果。

```powershell
python results/draw/23_典型案例图核验.py --run-id quota-citywide-20261126
```

- **读取数据**：14产生的points.csv与map_config.json；E/PassA、PassB原始结果和J/A3市级selection。
- **生成内容与保存位置**：T/第六章_限额实验修订工作稿/典型街道四联图/点位核验.csv：图示与归档点数、点集一致性；不生成新地图。
- **前置步骤与边界**：先运行14；存在不一致时会报错，不能将检查通过等同于底图和全部指标均已核验。
- **数据库**：该任务本身不直接查询；仍需相应Python依赖。

## 3. 新批次的推荐执行顺序

假设`experiments/outputs/quota-replay-01/PassA`和`PassB`已完成：

1. 运行01、02，为A0—A3生成市级selection；运行03生成四组统一复评。
2. 运行04、05，生成两设施诊断、机器表和基础图。无诊断快照时会按当前数据库补算，应确认输入版本可比；需要主动重算时，只给04/05加`--refresh-diagnosis`。
3. 运行06—10，生成规模、数量、配对、LLM证据及可比性底表。
4. 运行11—13、16，生成汇总、布局、市级筛选地图和配对差图；新批次不要运行17。
5. 按需运行14或15制作案例；14之后可以运行21导出几何、23核验点位。运行19/20前，先生成它们各自依赖的基础图。
6. 18为机制示意，可按需执行；22登记原始输入文件与参数，不代表数据库冻结。

例如新批次首条命令：

```powershell
python results/draw/01_市级筛选_A0-A1-A2.py --run-id quota-replay-01 --dry-run
```

确认后去掉`--dry-run`。所有后续步骤使用相同新编号。03等步骤不会自动运行前置任务，缺输入时应先完成依赖，不要从原正式批次拷贝一个同名旧结果充当新结果。市级选择器每次改写J中的公共summary.csv，01和02在T中各自发布的汇总表应分别保存。

### 通用参数的实际作用

| 参数 | 含义与生效范围 |
| --- | --- |
| `--run-id` | 所有入口，默认quota-citywide-20261126；只能使用合法批次编号 |
| `--dry-run` | 所有入口；仅计划预览，不检查数据库、API、图表文件是否齐全 |
| `--case` | 04、05选择导出器单案例，15选择轨迹街道；不会改变14的固定JOBS列表 |
| `--facility` | 仅15用来选择小学或基层医疗卫生机构；04/05的设施由任务固定 |
| `--basemap tianditu` | 仅15选择天地图底图；需要可用服务端密钥与权限；14按其原脚本逻辑尝试天地图并可回退 |
| `--refresh-diagnosis` | 仅04、05生效；按当前数据库重算诊断，不重跑选址实验 |

## 4. 图表编号、归档版本与待核验内容

- 机器文件名`fig_6-x`、`table_6-x`是生成器内部编号，不是最终报告编号。报告22幅原图与19张原表分别保存在`fig/quota-citywide-20261126/验收报告原图/`和`tab/quota-citywide-20261126/验收报告原表/`，原表为文本导出，合并单元格按网格展开。
- `data/报告对应关系/`保存最终报告图表号与标题；`data/图表来源清单.json`逐文件保存原始来源、批次、生成器判断、SHA256及未核验说明。找不到同字节过程图时，不推断当前脚本能完整重建。
- 小学报告最终品质图采用均衡缺口展示，旧过程品质图口径不同。19只是拼旧基础图，不能用其输出直接替代报告最终图。
- 报告粮道街医疗四联图已保全，但独立最终制图工程未全部找回。14不含该案例，15生成的是轨迹图，04/05单案例样式也不能直接声称等同报告终稿。
- 17的F09固定绘制7和8，不能用于新批次；11按实际市级落选记录统计。部分内部标题仍有早期案例名，应结合实际`--case`、sources.json及对应清单核验。
- 本次仅更新README，逐条验证命令可构造预览，未重新查询数据库、执行模型、生成图表或证明完整实验已复现。依赖环境、数据/规则版本、诊断口径、容量假设和底图仍需在真实执行时核对。

## chapter6目录名称与来源核对

`chapter6_quota`表示正式限额实验的两设施分析导出，保存诊断、复评与案例配套数据；`chapter6_freeze`表示用于章节核验的输入指纹和对账资料，不是完整数据库冻结。两者是分析资料目录名，不是两个独立实验批次。

正式原始记录来自experiments/outputs/quota-citywide-20261126。sources.json中的旧project/outputs/experiments路径是保留的生成时来源，已核验与新experiments目录副本一致。原chapter6_freeze中另有4份medical_review_A*.json来自旧wuhan批次，已从results正式资料中剔除，原project/outputs文件保持不变；正式市级复评以data/quota-citywide-20261126/batch_aux/merged-review-A*.json为准。

## 2026-12-15旧目录隔离验证与退役

原project/outputs与project/final_outputs均已删除，压缩备份保存在project/backups/20261215_outputs_retirement/outputs.zip与final_outputs.zip。两个压缩包通过CRC及逐文件SHA256检查，删除前再次核对隔离原目录与备份完全一致。

两个旧目录被移开且读取被拦截时，先完成13项实际验证（统计、图件、全市布局、粮道街医疗地图及关东小学A0—A2）。经用户明确授权，再将关东小学所需上下文发送到已配置的open.bigmodel.cn，A3实际执行完成，R0/R1/R2及唯一终选记录通过检查。共14项有效代表性验证通过；先前网络受限失败记录保留并标记为被已授权重试替代。模型核验日志仅记录主机、HTTP状态和响应情况，不保存密钥或请求正文。

这不是172街道×两类设施的全量重跑，也不表示当前外部模型必然复现历史数字。用于验证的单任务输出单独保存在experiments/outputs/independence-20261215，不能混入正式批次。

新入口已修复导入配置前的输出路径初始化，避免重新创建旧outputs。请使用experiments下的批次入口及results/draw编号入口；原scripts中固定读旧路径的旧命令不在本次新入口验证范围，需要追溯时从压缩包恢复到独立目录。

来源记录中的旧outputs/final_outputs路径仅是生成时来源，已在results/data/图表来源清单.json中补充对应压缩包成员与SHA256。新图表执行从experiments/outputs与results归档副本读取，不回读被删除的目录。验证日志与删除证据见backups/20261215_outputs_retirement/隔离验证结果.json及删除前核验.json。

## 2026-12-15原scripts目录已退役

已删除20个核验过的重复原脚本；10个补充实验/规则审计工具迁入experiments/ego；19个旧稿、旧图、旧归档及原共享依赖脚本保存到backups/20261215_scripts_retirement/unused_originals。原scripts目录已清空并移除。

13个数据导入与基础处理脚本已在data/preprocess。正式实验仍用experiments根目录入口，正式制图制表仍用results/draw编号入口和内部_source副本，不使用备份目录中的旧脚本。原始源文件路径仅保留作追溯，已在来源清单中登记对应压缩包。

10个迁入工具--help、25个正式入口预览及2个实际统计/绘图任务通过，未重跑实验、调用模型或写入数据库。完整去向与校验记录见backups/20261215_scripts_retirement/处置计划与记录.json。

## 数据JSON与重新生成图表的说明入口

详见[data/README.md](data/README.md)，附JSON用途与清理建议、归档来源、脚本输入输出及重新生成图表版本说明CSV。运行配置与计算数据JSON继续保留；小学旧品质组图等过程版本不能直接替代报告终稿。


## 图表内容归并（2026-12-15）

已移除fig/tab下的“重绘与重算”目录。后续发布按内容归入`batch_figures`、`chapter6_freeze`、`chapter6_quota`等现有分类；同字节合并，同名差异版本以`_重新生成`后缀保留，若仍冲突则加内容哈希。工作区和原始实验记录不变，验收报告原图、原表不覆盖。详见[data/README.md](data/README.md)。

## 终稿图表去重与旧版清理（2026-12-15）

本次删除53个重复/旧版文件，当前fig共90个文件，tab共55个文件。完全相同的文件优先保留验收报告原图/原表；多条来源可以指向同一规范文件，不是重复存储。六张_重新生成布局图删除并保留同主题原归档版本；慈惠两设施旧轨迹、旧案例图和配套案例表删除；小学旧品质口径的三张展示图删除。底层诊断快照、复评、全街道机器表和正式实验原始记录保留。

删除前文件已压缩备份且逐项SHA256校验，清单见`backups/20261215_results_dedup_163656/删除清单.csv`。先前核查报告及归并记录中的数量是历史快照，以本节当前数量和现行来源清单为准。再次运行制图可能生成过程图；小学旧品质口径图和慈惠旧案例不能作为报告终稿。
