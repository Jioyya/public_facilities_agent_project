# draw：执行顺序、数据输入与输出

更新时间：2026-12-15。默认正式批次：`quota-citywide-20261126`。

所有命令从project目录运行。优先使用已安装完整项目依赖的Python。编号入口通过_run_results.py隔离暂存和发布；不要直接执行_source中的历史源脚本。

## 使用顺序

1. experiments完成同编号PassA/PassB。
2. 01、02筛选市级点位，03统一路网复评。
3. 04、05生成两设施分析，06—10核验，11—13及16绘统计/市级地图。
4. 按需14/15制作案例；14后可执行21及23。19/20依赖基础图，22登记输入指纹。18是机制示意。
5. 需要恢复现有定稿图表而非重新计算时，使用24。

## 通用参数

| 参数 | 实际作用 |
| --- | --- |
| --run-id | 01—23选择批次；新批次不能套用原批次旧诊断/复评结果 |
| --dry-run | 预览计划，不验证数据库或证明实际绘图成功 |
| --case | 04/05设置导出单案例，15设置轨迹街道；不改变14的固定JOBS |
| --facility | 仅15选择小学或基层医疗卫生机构 |
| --basemap tianditu | 仅15选择天地图；需要有效服务端权限；14有自己的回退逻辑 |
| --refresh-diagnosis | 仅04/05按当前数据库重算诊断，不重跑优化 |

## 01_市级筛选_A0-A1-A2

```powershell
python results/draw/01_市级筛选_A0-A1-A2.py --run-id quota-citywide-20261126
```

源实现：[select_citywide.py](<_source/select_citywide.py>)。

输入：PassB/results.jsonl、manifest.json；规则规模及间距配置。

对应阶段：quota-citywide-20261126/PassB: A0,A1,A2。

计算内容：data/_work/编号/outputs/experiments/编号/citywide-selection-A0/A1/A2-设施.json及选择器汇总CSV。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

本步骤不直接查询数据库，仍需项目依赖。

## 02_市级筛选_A3

```powershell
python results/draw/02_市级筛选_A3.py --run-id quota-citywide-20261126
```

源实现：[select_citywide.py](<_source/select_citywide.py>)。

输入：PassA/results.jsonl中的final_selection记录、manifest.json。

对应阶段：quota-citywide-20261126/PassA: A3与适用轮次。

计算内容：citywide-selection-A3-设施.json；市级入选、落选、边际覆盖和原因。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

本步骤不直接查询数据库，仍需项目依赖。

## 03_全市统一路网复评

```powershell
python results/draw/03_全市统一路网复评.py --run-id quota-citywide-20261126
```

源实现：[review_merged_panel.py](<_source/review_merged_panel.py>)。

输入：01/02生成的八份市级selection JSON；两阶段manifest；数据库全市人口、现状供给、路网及容量配置。

对应阶段：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

计算内容：merged-review-A0/A1/A2/A3.json：全市现状与新增方案覆盖、基尼、有效覆盖和溢出等。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

需数据库、路网/基础空间数据及依赖环境。

## 04_小学图表导出

```powershell
python results/draw/04_小学图表导出.py --run-id quota-citywide-20261126
```

源实现：[export_chapter6.py](<_source/export_chapter6.py>)。

输入：PassA/PassB的manifest、status、results及PassA审计；市级复评；诊断快照或数据库现算；边界、供给和人口。

对应阶段：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

计算内容：小学table_*.csv；fig_6-1至6-9及map_*：供需、任务状态、四维诊断、布局、配对差、单案例和机制图。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

需数据库、路网/基础空间数据及依赖环境。

## 05_基层医疗图表导出

```powershell
python results/draw/05_基层医疗图表导出.py --run-id quota-citywide-20261126
```

源实现：[export_chapter6.py](<_source/export_chapter6.py>)。

输入：同04，设施切换基层医疗；默认案例粮道街街道。

对应阶段：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

计算内容：基层医疗table_*.csv及fig_*.png、map_*；机器内部编号不等于报告编号。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

需数据库、路网/基础空间数据及依赖环境。

## 06_街道任务与规模底表

```powershell
python results/draw/06_街道任务与规模底表.py --run-id quota-citywide-20261126
```

源实现：[audit_chapter6_streets.py](<_source/audit_chapter6_streets.py>)。

输入：PassB A2结果、PassA审计、两设施diagnosis_recomputed.json。

对应阶段：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

计算内容：street_reconciliation.csv：街道任务、规模上限与审计对账。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

本步骤不直接查询数据库，仍需项目依赖。

## 07_市级数量和点集对账

```powershell
python results/draw/07_市级数量和点集对账.py --run-id quota-citywide-20261126
```

源实现：[audit_chapter6_selection.py](<_source/audit_chapter6_selection.py>)。

输入：八份citywide-selection JSON与四份merged-review JSON。

对应阶段：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

计算内容：selection_reconciliation.csv：各组输入、入选、落选原因、复评点数、数量平衡及点集一致。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

本步骤不直接查询数据库，仍需项目依赖。

## 08_配对统计与点位流转底表

```powershell
python results/draw/08_配对统计与点位流转底表.py --run-id quota-citywide-20261126
```

源实现：[audit_chapter6_pairs.py](<_source/audit_chapter6_pairs.py>)。

输入：两阶段results.jsonl；A2、A3_R0、A3终选和R1/R2点集。

对应阶段：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

计算内容：paired_recheck.csv、point_transitions.csv：配对检验及各街道保留/新增/移除点数。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

本步骤不直接查询数据库，仍需项目依赖。

## 09_LLM配置与提案审计表

```powershell
python results/draw/09_LLM配置与提案审计表.py --run-id quota-citywide-20261126
```

源实现：[audit_chapter6_models.py](<_source/audit_chapter6_models.py>)。

输入：PassA的manifest、status、audit，六项LLM白名单。

对应阶段：quota-citywide-20261126/PassA: A3与适用轮次。

计算内容：model_task_evidence.csv：五街道六任务的配置、过程记录及采纳标识，不等于成功请求日志。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

本步骤不直接查询数据库，仍需项目依赖。

## 10_对照可比性核验表

```powershell
python results/draw/10_对照可比性核验表.py --run-id quota-citywide-20261126
```

源实现：[audit_chapter6_comparability.py](<_source/audit_chapter6_comparability.py>)。

输入：PassB A2、PassA R0及审计。

对应阶段：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

计算内容：comparability.csv：候选池数量、上限、计算口径；不能由数量相同证明候选身份一致。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

本步骤不直接查询数据库，仍需项目依赖。

## 11_市级和轮次汇总图

```powershell
python results/draw/11_市级和轮次汇总图.py --run-id quota-citywide-20261126
```

源实现：[plot_summary_charts.py](<_source/plot_summary_charts.py>)。

输入：PassB/status；PassA审计与results；四组merged-review与A3市级selection。

对应阶段：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

计算内容：summary_status、summary_arms、summary_ks、summary_sankey_设施、summary_reject_A3_设施.png。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

本步骤不直接查询数据库，仍需项目依赖。

## 12_全市拟建点位地图

```powershell
python results/draw/12_全市拟建点位地图.py --run-id quota-citywide-20261126
```

源实现：[plot_city_maps.py](<_source/plot_city_maps.py>)。

输入：merged-review-A0至A3.json的new_points；数据库街道和现状设施。

对应阶段：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

计算内容：city_layout_A0至A3_设施.png：市级方案点位与现状设施分布。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

需数据库、路网/基础空间数据及依赖环境。

## 13_市级入选落选地图

```powershell
python results/draw/13_市级入选落选地图.py --run-id quota-citywide-20261126
```

源实现：[plot_selection_maps.py](<_source/plot_selection_maps.py>)。

输入：citywide-selection-A2/A3-设施.json；数据库街道边界。

对应阶段：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

计算内容：selection_map_A2/A3_设施.png：入选/落选点与边际人口。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

需数据库、路网/基础空间数据及依赖环境。

## 14_典型街道四联图

```powershell
python results/draw/14_典型街道四联图.py --run-id quota-citywide-20261126
```

源实现：[draw_quota_case_panels.py](<_source/draw_quota_case_panels.py>)。

输入：PassA/PassB逐轮结果和审计；A3市级selection；数据库街道、人口、供给；可选天地图服务端密钥。

对应阶段：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

计算内容：关东/慈惠/沌口/武东/安山小学、安山/慈惠医疗共7项案例的A2/R0/R1/R2四联图，points.csv、supply.csv、map_config.json；原脚本任务列表不含粮道街。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

需数据库、路网/基础空间数据及依赖环境。

14当前固定案例列表不含粮道街；不能据此声称终稿粮道街四联图已完整重绘。

## 15_单街道点位轨迹图

```powershell
python results/draw/15_单街道点位轨迹图.py --run-id quota-citywide-20261126
```

源实现：[plot_case_trajectories.py](<_source/plot_case_trajectories.py>)。

输入：PassA/results.jsonl按--case和--facility筛选；数据库边界/供给；可选天地图。

对应阶段：quota-citywide-20261126/PassA: A3与适用轮次。

计算内容：case_街道_设施_trajectory*.png：R0/R1/R2和终选点位变化；可用于粮道街医疗。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

需数据库、路网/基础空间数据及依赖环境。

## 16_配对差分布重绘

```powershell
python results/draw/16_配对差分布重绘.py --run-id quota-citywide-20261126
```

源实现：[redraw_chapter6_paired.py](<_source/redraw_chapter6_paired.py>)。

输入：两设施table_6-9.csv（配对指标汇总），不是原始results直接成图。

对应阶段：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

计算内容：两设施fig_6-5.png：覆盖、基尼、重点群体、出行、半径外占比、点数的中位差及四分位区间。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

本步骤不直接查询数据库，仍需项目依赖。

## 17_任务规模与轮次统计图

```powershell
python results/draw/17_任务规模与轮次统计图.py --run-id quota-citywide-20261126
```

源实现：[plot_chapter6_verified.py](<_source/plot_chapter6_verified.py>)。

输入：street_reconciliation.csv、point_transitions.csv；原脚本F09固定绘制7项间距冲突与8项零边际。

对应阶段：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

计算内容：F05_status、F06_ks、F12_rounds、F09_rejection.png；F09是固定正式批次数值，仅允许原正式编号。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

本步骤不直接查询数据库，仍需项目依赖。

含原批次固定7、8数量，仅支持原正式编号；不可用于新批次统计。

## 18_实验与规则路径示意图

```powershell
python results/draw/18_实验与规则路径示意图.py --run-id quota-citywide-20261126
```

源实现：[draw_chapter6_mechanisms.py](<_source/draw_chapter6_mechanisms.py>)。

输入：脚本中的研究流程文字，不读取实验指标。

对应阶段：研究流程文字，无定量批次消费；统一入口仍准备正式两阶段。

计算内容：F01_experiment、F02_rules.png：总体流程、规则进入诊断与优化路径。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

本步骤不直接查询数据库，仍需项目依赖。

## 19_四维诊断组图

```powershell
python results/draw/19_四维诊断组图.py --run-id quota-citywide-20261126
```

源实现：[compose_chapter6_diagnosis.py](<_source/compose_chapter6_diagnosis.py>)。

输入：两设施map_city_bottomline/scale/access/quality.png。

对应阶段：quota-citywide-20261126派生图件或案例配置；详见inputs字段。

计算内容：F07_primary、F07_medical.png：已有四幅地图的拼接，不重新计算诊断。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

本步骤不直接查询数据库，仍需项目依赖。

只是拼基础图，不独立重算诊断；旧过程小学品质图不得替代最终均衡缺口口径图。

## 20_全市地图对照组图

```powershell
python results/draw/20_全市地图对照组图.py --run-id quota-citywide-20261126
```

源实现：[compose_chapter6_map_pairs.py](<_source/compose_chapter6_map_pairs.py>)。

输入：两设施map_city_status；city_layout_A3；selection_map_A3。

对应阶段：quota-citywide-20261126派生图件或案例配置；详见inputs字段。

计算内容：paired_status、paired_city_layout、paired_city_selection.png：小学/医疗左右对照。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

本步骤不直接查询数据库，仍需项目依赖。

## 21_案例缓冲区图层导出

```powershell
python results/draw/21_案例缓冲区图层导出.py --run-id quota-citywide-20261126
```

源实现：[export_case_buffers.py](<_source/export_case_buffers.py>)。

输入：14生成的案例map_config.json；数据库街道边界。

对应阶段：quota-citywide-20261126派生图件或案例配置；详见inputs字段。

计算内容：buffers.geojson：街道界、规则半径几何外扩、供给查询外扩；不是步行服务区。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

需数据库、路网/基础空间数据及依赖环境。

## 22_输入文件指纹与清单

```powershell
python results/draw/22_输入文件指纹与清单.py --run-id quota-citywide-20261126
```

源实现：[freeze_chapter6_inputs.py](<_source/freeze_chapter6_inputs.py>)。

输入：两阶段原始运行文件及其参数；只登记文件，不冻结数据库。

对应阶段：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

计算内容：input_inventory.json：参数、完成状态、任务数与文件指纹；不冻结数据库，保留data工作区，不属于论文图表。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

本步骤不直接查询数据库，仍需项目依赖。

## 23_典型案例图核验

```powershell
python results/draw/23_典型案例图核验.py --run-id quota-citywide-20261126
```

源实现：[verify_quota_case_panels.py](<_source/verify_quota_case_panels.py>)。

输入：14的points.csv、map_config与原始轮次、市级selection。

对应阶段：quota-citywide-20261126派生图件或案例配置；详见inputs字段。

计算内容：检查信息；核验输出以脚本实际记录为准，不生成新的地图。这里的内部编号属于源脚本工作文件；发布路径按内容命名清单转换，实际规范文件见逐项输出复现清单。

本步骤不直接查询数据库，仍需项目依赖。

## 24：混合生成当前180项图表

```powershell
python results/draw/24_定稿图表恢复与子图提取.py
```

35项由25/26基于数据重新绘制，129项从归档结果恢复，16项从定稿图提取。不是所有图表都重算，也不再将七幅图只恢复为报告图片。该入口用当前Python运行子脚本，因此需完整项目依赖；不会重跑优化。可加--output-root输出至project内独立目录；不会更改报告原图或实验结果。

## 25：六个典型街道案例的完整图与子图

```powershell
python results/draw/25_典型街道点位图重绘.py --run-id quota-citywide-20261126
```

读取正式PassB A2、PassA各轮selected/selected_json及audit，按实际final_selection标记街道终选；读取正式市级selection检查入选点属于街道终选。当前六案例固定为关东小学、沌口小学、粮道街医疗、安山小学、安山医疗、武东小学。输出到fig/批次/chapter6_quota/primary或medical/典型街道/街道，文件名含街道拼音和设施；每个案例1张组图、4张独立子图。证据在data/redraw_evidence/批次/case_points.csv、case_validation.json及cases_provenance.json。

不读报告或压缩图片。安山小学保留无搜索分支；粮道街医疗R2显示真实点位替换。地图范围、投影、缓冲、规则半径和底图来源随证据记录。人口热度街道内归一；同一案例各轮范围和热度口径相同。已缓存天地图完全离线使用，缺失时使用真实边界底图，不联网补瓦片。

## 26：小学四维诊断组图及四张子图

```powershell
python results/draw/26_小学四维诊断图重绘.py --run-id quota-citywide-20261126
```

小学172街道中159个使用正式PassA审计诊断，13个缺审计的街道使用报告期diagnosis_recomputed.json补全；159个重叠街道的底线、规模、支撑及均衡缺口逐项一致。品质维绘制equity_gap=max(0,G-G标准)，不使用旧quality_gap=0.9的定义性基线。

生成primary/map_city_four_dimension_diagnosis_final.png及primary/子图中的底线、规模、支撑、品质地图；底线颜色表示问题数，三个比例缺口使用固定0—1范围。绘图数值与来源逐街道保存于data/redraw_evidence/批次/primary_diagnosis_values.csv，指纹见primary_provenance.json。

## 25/26通用参数和依赖

--output-root：写到project内独立目录；--refresh-spatial-inputs：显式刷新只读数据库空间快照；--dry-run：仅预览。当前入口只配置原正式批次，不允许将这些诊断快照套用于其他批次。首次缺空间输入时需数据库；快照齐全后可离线读取。需要geopandas、psycopg2、matplotlib、pyproj、scipy、rasterio、Pillow及原项目依赖。_redraw_final_maps.py是共享实现，沿用cartography与既有export_chapter6的版式辅助函数；不向figures或旧project/outputs写文件。

五个案例使用真实天地图离线缓存；粮道街离线瓦片不足，重绘图当前使用真实街道边界底图。脚本不联网、不调用语言模型。新分类图与报告原图保留不同版本，不能按文件字节一致声称版式完全相同。

README仅保留到三级：results为第一级，fig/tab/data/draw为第二级，其下目录为第三级。更深层文件的说明统一汇总到上级README和逐文件复现清单。
