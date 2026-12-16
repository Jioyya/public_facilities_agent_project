# 原scripts最终处置说明

迁移前完整原版：../20261215_scripts_migration/scripts_before_migration.zip（63个文件，含62个执行脚本和README）。本轮处置前剩余文件另存scripts_remaining_before_cleanup.zip（51个文件）。两次压缩均逐文件校验。

| 处置 | 数量 | 位置 |
| --- | --- | --- |
| 删除已迁移的原副本 | 20 | 新版本在experiments/_batch_engine.py与results/draw/_source |
| 保留数据与基础处理（上一轮已移） | 13 | data/preprocess |
| 迁移可复用补充工具 | 10 | experiments/ego |
| 归档当前不再适用的旧脚本 | 19 | unused_originals/scripts |

## 为什么这19个脚本转入备份

旧报告/附件生成器依赖已退役输出或缺失工作稿；旧框图和旧归档程序不再对应当前正式入口；旧Pareto导出与诊断图脚本使用早期评估/设施分组或缺失默认数据。备份不代表这些方法永远没有价值，而是当前未适配、未验证可执行，不放入正式运行目录。旧案例绘图及export_chapter6→review_merged_panel依赖链在备份中一起保存。

## 逐脚本去向

| 原路径 | 处置 | 新位置 |
| --- | --- | --- |
| scripts/chapter6/audit_chapter6_comparability.py | 删除重复原副本 | results/draw/_source/audit_chapter6_comparability.py |
| scripts/chapter6/audit_chapter6_models.py | 删除重复原副本 | results/draw/_source/audit_chapter6_models.py |
| scripts/chapter6/audit_chapter6_pairs.py | 删除重复原副本 | results/draw/_source/audit_chapter6_pairs.py |
| scripts/chapter6/audit_chapter6_selection.py | 删除重复原副本 | results/draw/_source/audit_chapter6_selection.py |
| scripts/chapter6/audit_chapter6_streets.py | 删除重复原副本 | results/draw/_source/audit_chapter6_streets.py |
| scripts/chapter6/compose_chapter6_diagnosis.py | 删除重复原副本 | results/draw/_source/compose_chapter6_diagnosis.py |
| scripts/chapter6/compose_chapter6_map_pairs.py | 删除重复原副本 | results/draw/_source/compose_chapter6_map_pairs.py |
| scripts/chapter6/draw_chapter6_mechanisms.py | 删除重复原副本 | results/draw/_source/draw_chapter6_mechanisms.py |
| scripts/chapter6/draw_quota_case_panels.py | 删除重复原副本 | results/draw/_source/draw_quota_case_panels.py |
| scripts/chapter6/export_case_buffers.py | 删除重复原副本 | results/draw/_source/export_case_buffers.py |
| scripts/chapter6/freeze_chapter6_inputs.py | 删除重复原副本 | results/draw/_source/freeze_chapter6_inputs.py |
| scripts/chapter6/plot_case_trajectories.py | 删除重复原副本 | results/draw/_source/plot_case_trajectories.py |
| scripts/chapter6/plot_chapter6_verified.py | 删除重复原副本 | results/draw/_source/plot_chapter6_verified.py |
| scripts/chapter6/plot_city_maps.py | 删除重复原副本 | results/draw/_source/plot_city_maps.py |
| scripts/chapter6/plot_selection_maps.py | 删除重复原副本 | results/draw/_source/plot_selection_maps.py |
| scripts/chapter6/plot_summary_charts.py | 删除重复原副本 | results/draw/_source/plot_summary_charts.py |
| scripts/chapter6/redraw_chapter6_paired.py | 删除重复原副本 | results/draw/_source/redraw_chapter6_paired.py |
| scripts/chapter6/verify_quota_case_panels.py | 删除重复原副本 | results/draw/_source/verify_quota_case_panels.py |
| scripts/runners/run_ablation_panel.py | 删除重复原副本 | experiments/_batch_engine.py |
| scripts/runners/select_citywide.py | 删除重复原副本 | results/draw/_source/select_citywide.py |
| scripts/runners/audit_radius_rules.py | 移动为补充实验工具 | experiments/ego/audit_radius_rules.py |
| scripts/runners/probe_radius_resolve.py | 移动为补充实验工具 | experiments/ego/probe_radius_resolve.py |
| scripts/runners/compare_citywide_radius.py | 移动为补充实验工具 | experiments/ego/compare_citywide_radius.py |
| scripts/runners/compare_radius_panel.py | 移动为补充实验工具 | experiments/ego/compare_radius_panel.py |
| scripts/runners/run_citywide.py | 移动为补充实验工具 | experiments/ego/run_citywide.py |
| scripts/runners/run_loop_panel.py | 移动为补充实验工具 | experiments/ego/run_loop_panel.py |
| scripts/runners/run_param_sweep.py | 移动为补充实验工具 | experiments/ego/run_param_sweep.py |
| scripts/runners/run_radius_panel.py | 移动为补充实验工具 | experiments/ego/run_radius_panel.py |
| scripts/runners/smoke_llm_loop.py | 移动为补充实验工具 | experiments/ego/smoke_llm_loop.py |
| scripts/runners/smoke_radius_channel.py | 移动为补充实验工具 | experiments/ego/smoke_radius_channel.py |
| scripts/chapter6/archive_acceptance.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/chapter6/archive_acceptance.py |
| scripts/chapter6/assemble_chapter6.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/chapter6/assemble_chapter6.py |
| scripts/chapter6/backup_chapter6_final_outputs.ps1 | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/chapter6/backup_chapter6_final_outputs.ps1 |
| scripts/chapter6/build_annex2_docx.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/chapter6/build_annex2_docx.py |
| scripts/chapter6/build_annex2_rounds_docx.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/chapter6/build_annex2_rounds_docx.py |
| scripts/chapter6/build_chapter6_docx.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/chapter6/build_chapter6_docx.py |
| scripts/chapter6/build_chapter6_quota_docx.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/chapter6/build_chapter6_quota_docx.py |
| scripts/chapter6/draft_chapter6_twofacility.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/chapter6/draft_chapter6_twofacility.py |
| scripts/chapter6/draw_ch6_case_maps.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/chapter6/draw_ch6_case_maps.py |
| scripts/chapter6/draw_ch6_design_figures.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/chapter6/draw_ch6_design_figures.py |
| scripts/chapter6/draw_ch6_fig3_agents.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/chapter6/draw_ch6_fig3_agents.py |
| scripts/chapter6/export_chapter6.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/chapter6/export_chapter6.py |
| scripts/chapter6/package_chapter6_revision.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/chapter6/package_chapter6_revision.py |
| scripts/chapter6/render_chapter6_pdf.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/chapter6/render_chapter6_pdf.py |
| scripts/chapter6/review_merged_panel.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/chapter6/review_merged_panel.py |
| scripts/oneoff_maintenance/extract_pareto.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/oneoff_maintenance/extract_pareto.py |
| scripts/oneoff_maintenance/regen_diag_figures.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/oneoff_maintenance/regen_diag_figures.py |
| scripts/runners/build_final_ablation_design.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/runners/build_final_ablation_design.py |
| scripts/runners/plot_ablation_charts.py | 转入备份，不作当前执行入口 | backups/20261215_scripts_retirement/unused_originals/scripts/runners/plot_ablation_charts.py |

## 验证

补充工具10个帮助入口、新主流程25个预览以及配对统计与配对差图重绘2项真实执行通过；原scripts、outputs、final_outputs未重建。没有执行补充工具的计算或任何写库/模型调用。旧备份脚本不可直接从归档目录执行；需要复用旧功能时应恢复到隔离工作目录并重新核对路径及依赖。
