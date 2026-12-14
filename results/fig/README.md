# 图件内容索引

仅收录正式批次quota-citywide-20261126的图件。

| 文件或目录 | 图件内容 | 数据来源与入口 |
| --- | --- | --- |
| 验收报告原图/图6-01至图6-22 | 实验流程、规则路径、全市供需、诊断、优化、消融、轮次、市级筛选及六项典型案例 | 报告原图直接提取，图号标题见data/报告对应关系；不是本次重新绘制 |
| chapter6_quota/primary及medical/fig_6-1、map_city_existing/demand | 现状设施与人口供需分布 | 正式批次范围+数据库，04/05 |
| fig_6-2、map_city_status | 街道任务状态分布 | 正式PassA/PassB状态，04/05 |
| fig_6-3、map_city_bottomline/scale/access/quality | 四维诊断地图 | 报告期诊断快照+边界，04/05；旧品质图不能替代报告最终图 |
| fig_6-4、fig_6-4b、map_city_A3_layout等 | A3与四组点位布局、覆盖变化 | 原始方案、复评及数据库，04/05 |
| fig_6-5 | 街道消融配对差 | table_6-9，16 |
| fig_6-6 | A3内部轮次指标变化 | 原始逐轮方案，04/05 |
| fig_6-7、map_case_* | 导出器单案例四联图及分图 | 案例以sources.json与实际参数为准，部分旧标题未同步；04/05 |
| fig_6-8、fig_6-9 | 规则与智能体机制示意 | 脚本研究流程及案例审计，04/05 |
| chapter6_freeze/figures/F05、F06、F12 | 任务状态、规模上限、轮次点位流转 | 核验CSV，17 |
| F09 | 正式医疗市级落选7/8原因图 | 源脚本固定数，仅原批次17；新批次用11 |
| F01、F02 | 实验流程与规则进入任务路径 | 机制文字，18 |
| F07、paired_* | 两设施四维地图及状态、布局、市级筛选的拼图 | 既有地图，19/20 |
| batch_figures/city_layout_* | 市级方案点位分布 | merged-review，12 |
| batch_figures/selection_map_* | 市级入选、落选及边际覆盖 | selection JSON，13 |
| batch_figures/summary_* | 全市组别对照、任务、规模、点位流转与落选原因 | 原始记录和市级结果，11 |

各图的批次及执行入口见总README和draw/README。逐文件精确路径、原始来源、判断边界与SHA256见data/图表来源清单.json。重绘后图件单独发布到对应编号的重绘与重算目录，不覆盖已复制图件。

## 本次全面核查同步

当前只保留正式quota-citywide-20261126资料。已删除全部PDF及两张不完整的过程消融PNG，并同步来源清单；统一入口今后只保留非PDF图件。完整的来源/数值核查及未独立重算的边界见总README与data/全面批次核查报告.json。
