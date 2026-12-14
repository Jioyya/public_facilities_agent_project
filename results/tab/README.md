# 表格内容索引

仅收录正式批次quota-citywide-20261126的表格。验收报告原表目录保存表6-1至表6-19的文本导出，报告号与下面机器内部table_6-x号不是同一体系。

| 内部表名 | 内容 | 输入和执行入口 |
| --- | --- | --- |
| chapter6_freeze/street_reconciliation.csv | 街道任务、设施数量、规模上限与审计对账 | PassB A2、PassA审计、诊断快照，06 |
| selection_reconciliation.csv | 市级输入、入选、落选、原因和点集复评一致性 | selection+merged-review，07 |
| paired_recheck.csv、point_transitions.csv | 配对差检验、逐街道保留与换点数量 | PassB A2、PassA R0/终选/R1/R2，08 |
| model_task_evidence.csv | 五街道六项LLM配置及过程审计证据 | PassA manifest/status/audit，09 |
| comparability.csv | 候选数量、上限与口径比较 | A2与R0，10 |
| 两设施table_6-1、6-2a、6-2b、6-3 | manifest、分组、终选轮次、指标定义 | 两阶段manifest与方案，04/05 |
| table_6-4、6-5 | 规则进入环节及条款审计 | PassA审计、规则配置，04/05 |
| table_6-6、table_diagnosis、table_schemes | 任务状态、诊断与各方案原始指标 | 两阶段及诊断快照，04/05 |
| table_6-7 | 分行政区诊断汇总 | 诊断数据，04/05 |
| table_6-8 | 市级现状与各组复评指标 | review_A0至A3.json，来自03，04/05导出 |
| table_6-9、table_paired_detail | 配对差中位数、四分位、检验与明细 | 可配对的街道方案，04/05；6-9供16绘图 |
| table_6-10 | 反馈轮次动作和点位变化 | PassA轮次与审计，04/05 |
| table_6-11、6-12（若有） | 案例轮次指标与独立核验材料 | 选定案例、审计与数据库，04/05；只收录实际存在文件 |
| table_case_all_points、table_case_supply | 案例方案点集与现状供给 | 案例及数据库，04/05 |
| table_6-13至6-16、table_compliance_retention | 规划建议、机制信息、过程追踪及规则达标保留等 | 脚本文字与审计，04/05 |
| 典型街道points.csv、supply.csv | 四联图点位编号、方案、终选、市级入选和现状设施 | 14；几何缓冲区在21输出GeoJSON |

表格文件只做复制归档，本次未重新统计。逐件来源见data/图表来源清单.json。不要把机器编号表和报告原表混成同一套最终编号。

## 本次全面核查同步

当前只保留正式quota-citywide-20261126资料。已删除全部PDF及两张不完整的过程消融PNG，并同步来源清单；统一入口今后只保留非PDF图件。完整的来源/数值核查及未独立重算的边界见总README与data/全面批次核查报告.json。
