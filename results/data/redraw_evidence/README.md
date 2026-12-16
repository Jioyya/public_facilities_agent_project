# 七幅图的数据重绘证据

批次子目录中的case_points.csv逐点列出街道、设施、轮次、坐标、街道终选、市级入选；case_validation.json记录每轮点数、增删、实际终选、底图与半径来源。primary_diagnosis_values.csv为172街道实际绘图值，区分159正式审计和13报告期补全。cases_provenance.json、primary_provenance.json记录正式输入文件及输出SHA256。

小学172街道中159个使用正式PassA审计诊断，13个缺审计的街道使用报告期diagnosis_recomputed.json补全；159个重叠街道的底线、规模、支撑及均衡缺口逐项一致。品质维绘制equity_gap=max(0,G-G标准)，不使用旧quality_gap=0.9的定义性基线。

注意安山小学没有新增搜索，四个面板的点集均为空；500米仅作为制图参照，未被写成已执行约束。粮道街医疗R1→R2增删各1个点。证据来自25/26实际执行，不是从报告截图反推坐标。

README仅保留到三级：results为第一级，fig/tab/data/draw为第二级，其下目录为第三级。更深层文件的说明统一汇总到上级README和逐文件复现清单。
