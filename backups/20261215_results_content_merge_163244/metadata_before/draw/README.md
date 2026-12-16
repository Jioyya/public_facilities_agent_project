# 图表脚本的数据与输出对应说明

所有命令从project目录执行。建议先在对应命令末尾加`--dry-run`查看数据来源与发布位置；不加此参数会真实执行。不要直接执行`_source`内的旧脚本，它们保留原路径用于追溯，应运行本层的中文编号入口。

入口将原始记录从experiments/outputs复制到results/data/_work内的隔离工作区，统一把旧脚本ROOT及批次路径转向该工作区。生成的图发布到fig/编号/重绘与重算/任务名，CSV等表发布到tab/编号/重绘与重算/任务名；配套JSON和工作文件保留在data/_work。不会把新结果写回原project/outputs、experiments/outputs或final_outputs。

## 正式批次脚本对照

| 执行入口 | 实际脚本 | 读取的数据 | 输出内容 | 数据库 |
| --- | --- | --- | --- | --- |
| 01_市级筛选_A0-A1-A2.py | select_citywide.py | PassB/results.jsonl、manifest.json；规则规模及间距配置 | data/_work/编号/outputs/experiments/编号/citywide-selection-A0/A1/A2-设施.json及选择器汇总CSV | 不直接查询 |
| 02_市级筛选_A3.py | select_citywide.py | PassA/results.jsonl中的final_selection记录、manifest.json | citywide-selection-A3-设施.json；市级入选、落选、边际覆盖和原因 | 不直接查询 |
| 03_全市统一路网复评.py | review_merged_panel.py | 01/02生成的八份市级selection JSON；两阶段manifest；数据库全市人口、现状供给、路网及容量配置 | merged-review-A0/A1/A2/A3.json：全市现状与新增方案覆盖、基尼、有效覆盖和溢出等 | 需要 |
| 04_小学图表导出.py | export_chapter6.py | PassA/PassB的manifest、status、results及PassA审计；市级复评；诊断快照或数据库现算；边界、供给和人口 | 小学table_*.csv；fig_6-1至6-9及map_*：供需、任务状态、四维诊断、布局、配对差、单案例和机制图 | 需要 |
| 05_基层医疗图表导出.py | export_chapter6.py | 同04，设施切换基层医疗；默认案例粮道街街道 | 基层医疗table_*.csv及fig_*.png、map_*；机器内部编号不等于报告编号 | 需要 |
| 06_街道任务与规模底表.py | audit_chapter6_streets.py | PassB A2结果、PassA审计、两设施diagnosis_recomputed.json | street_reconciliation.csv：街道任务、规模上限与审计对账 | 不直接查询 |
| 07_市级数量和点集对账.py | audit_chapter6_selection.py | 八份citywide-selection JSON与四份merged-review JSON | selection_reconciliation.csv：各组输入、入选、落选原因、复评点数、数量平衡及点集一致 | 不直接查询 |
| 08_配对统计与点位流转底表.py | audit_chapter6_pairs.py | 两阶段results.jsonl；A2、A3_R0、A3终选和R1/R2点集 | paired_recheck.csv、point_transitions.csv：配对检验及各街道保留/新增/移除点数 | 不直接查询 |
| 09_LLM配置与提案审计表.py | audit_chapter6_models.py | PassA的manifest、status、audit，六项LLM白名单 | model_task_evidence.csv：五街道六任务的配置、过程记录及采纳标识，不等于成功请求日志 | 不直接查询 |
| 10_对照可比性核验表.py | audit_chapter6_comparability.py | PassB A2、PassA R0及审计 | comparability.csv：候选池数量、上限、计算口径；不能由数量相同证明候选身份一致 | 不直接查询 |
| 11_市级和轮次汇总图.py | plot_summary_charts.py | PassB/status；PassA审计与results；四组merged-review与A3市级selection | summary_status、summary_arms、summary_ks、summary_sankey_设施、summary_reject_A3_设施.png | 不直接查询 |
| 12_全市拟建点位地图.py | plot_city_maps.py | merged-review-A0至A3.json的new_points；数据库街道和现状设施 | city_layout_A0至A3_设施.png：市级方案点位与现状设施分布 | 需要 |
| 13_市级入选落选地图.py | plot_selection_maps.py | citywide-selection-A2/A3-设施.json；数据库街道边界 | selection_map_A2/A3_设施.png：入选/落选点与边际人口 | 需要 |
| 14_典型街道四联图.py | draw_quota_case_panels.py | PassA/PassB逐轮结果和审计；A3市级selection；数据库街道、人口、供给；可选天地图服务端密钥 | 关东/慈惠/沌口/武东/安山小学、安山/慈惠医疗共7项案例的A2/R0/R1/R2四联图，points.csv、supply.csv、map_config.json；原脚本任务列表不含粮道街 | 需要 |
| 15_单街道点位轨迹图.py | plot_case_trajectories.py | PassA/results.jsonl按--case和--facility筛选；数据库边界/供给；可选天地图 | case_街道_设施_trajectory*.png：R0/R1/R2和终选点位变化；可用于粮道街医疗 | 需要 |
| 16_配对差分布重绘.py | redraw_chapter6_paired.py | 两设施table_6-9.csv（配对指标汇总），不是原始results直接成图 | 两设施fig_6-5.png：覆盖、基尼、重点群体、出行、半径外占比、点数的中位差及四分位区间 | 不直接查询 |
| 17_任务规模与轮次统计图.py | plot_chapter6_verified.py | street_reconciliation.csv、point_transitions.csv；原脚本F09固定绘制7项间距冲突与8项零边际 | F05_status、F06_ks、F12_rounds、F09_rejection.png；F09是固定正式批次数值，仅允许原正式编号 | 不直接查询 |
| 18_实验与规则路径示意图.py | draw_chapter6_mechanisms.py | 脚本中的研究流程文字，不读取实验指标 | F01_experiment、F02_rules.png：总体流程、规则进入诊断与优化路径 | 不直接查询 |
| 19_四维诊断组图.py | compose_chapter6_diagnosis.py | 两设施map_city_bottomline/scale/access/quality.png | F07_primary、F07_medical.png：已有四幅地图的拼接，不重新计算诊断 | 不直接查询 |
| 20_全市地图对照组图.py | compose_chapter6_map_pairs.py | 两设施map_city_status；city_layout_A3；selection_map_A3 | paired_status、paired_city_layout、paired_city_selection.png：小学/医疗左右对照 | 不直接查询 |
| 21_案例缓冲区图层导出.py | export_case_buffers.py | 14生成的案例map_config.json；数据库街道边界 | buffers.geojson：街道界、规则半径几何外扩、供给查询外扩；不是步行服务区 | 需要 |
| 22_输入文件指纹与清单.py | freeze_chapter6_inputs.py | 两阶段原始运行文件及其参数；只登记文件，不冻结数据库 | input_inventory.json：参数、完成状态、任务数与文件指纹；不冻结数据库，保留data工作区，不属于论文图表 | 不直接查询 |
| 23_典型案例图核验.py | verify_quota_case_panels.py | 14的points.csv、map_config与原始轮次、市级selection | 检查信息；核验输出以脚本实际记录为准，不生成新的地图 | 不直接查询 |

## 输入和执行顺序

- 原正式编号`quota-citywide-20261126`：可以使用本次已复制的市级结果、诊断和核验表重绘；工作区首次使用时才填入归档配套数据，之后不再用旧副本覆盖该工作区新生成的文件。
- 新编号：只读取experiments/outputs/新编号/PassA与PassB，绝不填入旧批次诊断、复评或旧图。需要依次生成市级筛选、统一复评和两类设施导出，再生成依赖它们的图表。
- `--case`选择单街道轨迹或导出器案例，`--facility`用于15单街道轨迹任务；04、05的设施由脚本名称固定，不由--facility覆盖。
- 14四联图执行的是原脚本7项任务列表，包含慈惠，不含粮道街；15可显式选择粮道街医疗的轮次轨迹，不能把它称为同版式四联图。
- 17的原脚本F09直接写有7与8，仅限制原正式编号；这是原正式图件重绘入口，不能直接套到新批次。新批次落选原因图用11，它读取实际selection。
- 18是研究机制示意，读取脚本文字而非实验统计；19、20只拼接已有图，不重算地图指标。
- 部分输入来自数据库和报告期诊断补算，不是只读原始results就能重建全部地图；底图和实测容量等边界见总README。

## 原脚本快照与限制

_source中保存21个原脚本的逐字节副本，来源与SHA256在data/原脚本来源与校验.json；入口通过路径适配执行，不修改原算法。脚本数不等于图件数，一个export或plot脚本可能生成多幅图表。

报告最终图片与当前脚本可能有局部修订差异。来源清单会列出是否找到逐字节相同的过程图，未找到时不推断是哪份脚本生成。所有编号如fig_6-1是内部编号，报告中的图6-1可能是另一张图，须以报告对应清单为准。

## 本次全面核查同步

当前只保留正式quota-citywide-20261126资料。已删除全部PDF及两张不完整的过程消融PNG，并同步来源清单；统一入口今后只保留非PDF图件。完整的来源/数值核查及未独立重算的边界见总README与data/全面批次核查报告.json。

## 图表发布路径简化（2026-12-15）

新生成图表直接保存到`fig或tab/批次/重绘与重算/任务名/文件`，不再附加`experiments/批次/figures`或`chapter6_freeze/figures`等工作区层级。`chapter6_quota`前缀也不再发布；必要的`primary`、`medical`及案例子目录保留，防止不同设施文件重名。仅简化发布路径，工作区及原始实验数据路径保持不变。
