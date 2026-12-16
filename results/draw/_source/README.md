# _source：计算与制图源实现

更新时间：2026-12-15。默认正式批次：`quota-citywide-20261126`。

这里保存21份原始实现快照，包含源脚本内部文件名和历史输出结构。由上层适配器重定向到data/_work；不直接执行，不批量替换其中历史路径来改变科学计算。

| 源文件 | 对应公开入口 | 操作方式 |
| --- | --- | --- |
| [audit_chapter6_comparability.py](<audit_chapter6_comparability.py>) | 10_对照可比性核验表 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [audit_chapter6_models.py](<audit_chapter6_models.py>) | 09_LLM配置与提案审计表 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [audit_chapter6_pairs.py](<audit_chapter6_pairs.py>) | 08_配对统计与点位流转底表 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [audit_chapter6_selection.py](<audit_chapter6_selection.py>) | 07_市级数量和点集对账 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [audit_chapter6_streets.py](<audit_chapter6_streets.py>) | 06_街道任务与规模底表 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [compose_chapter6_diagnosis.py](<compose_chapter6_diagnosis.py>) | 19_四维诊断组图 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [compose_chapter6_map_pairs.py](<compose_chapter6_map_pairs.py>) | 20_全市地图对照组图 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [draw_chapter6_mechanisms.py](<draw_chapter6_mechanisms.py>) | 18_实验与规则路径示意图 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [draw_quota_case_panels.py](<draw_quota_case_panels.py>) | 14_典型街道四联图 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [export_case_buffers.py](<export_case_buffers.py>) | 21_案例缓冲区图层导出 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [export_chapter6.py](<export_chapter6.py>) | 04_小学图表导出；05_基层医疗图表导出 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [freeze_chapter6_inputs.py](<freeze_chapter6_inputs.py>) | 22_输入文件指纹与清单 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [plot_case_trajectories.py](<plot_case_trajectories.py>) | 15_单街道点位轨迹图 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [plot_chapter6_verified.py](<plot_chapter6_verified.py>) | 17_任务规模与轮次统计图 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [plot_city_maps.py](<plot_city_maps.py>) | 12_全市拟建点位地图 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [plot_selection_maps.py](<plot_selection_maps.py>) | 13_市级入选落选地图 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [plot_summary_charts.py](<plot_summary_charts.py>) | 11_市级和轮次汇总图 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [redraw_chapter6_paired.py](<redraw_chapter6_paired.py>) | 16_配对差分布重绘 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [review_merged_panel.py](<review_merged_panel.py>) | 03_全市统一路网复评 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [select_citywide.py](<select_citywide.py>) | 01_市级筛选_A0-A1-A2；02_市级筛选_A3 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |
| [verify_quota_case_panels.py](<verify_quota_case_panels.py>) | 23_典型案例图核验 | 通过上层编号入口执行，保留旧工作文件名但不以旧路径发布 |

源文件中的内部编号与报告编号不同，实际命令见[draw执行手册](<../README.md>)。
