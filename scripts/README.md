# scripts/ 目录结构（2026-12-14 重组）

原 `scripts/` 平铺的 77 个脚本按用途分入 6 个子目录。所有脚本内的项目根定位
已从 `parents[1]` 统一改为 `parents[2]`（多了一层目录），全部通过编译检查。

## 子目录

| 目录 | 内容 | 数量 |
| --- | --- | --- |
| `data_import/` | 数据入库：人口/教育/DEM/路网密度/生态约束导入、source_record 建立（幂等，可换数据重跑） | 6 |
| `pipeline/` | 实验跑批：全市跑批、消融面板、参数扫描、半径通道、图缓存、路网校验、冒烟测试 | 17 |
| `chapter6/` | 第六章限额实验全链：冻结输入→导出→审计→绘图→docx/annex/PDF→打包备份（内部互有 import，须整体存放） | 32 |
| `report_builders/` | 通用报告生成：md→docx 转换器、报告大纲/矩阵/进度/工作总结 docx、附录重建、流程图 PPTX | 9 |
| `ppt_briefing/` | 汇报材料：项目汇报 7 页 PPT 及修订、智能体架构图、技术路线图 | 7 |
| `oneoff_maintenance/` | 一次性维护（已跑完入库）：初高中分类、教育点位剔除、split 判定写入、旧交付图重生成 | 6 |

## 已知的跨目录依赖（已修补）

- `pipeline/build_final_ablation_design.py` 文本读取
  `ppt_briefing/build_project_briefing_7slides.py`（with_name 路径已改带子目录）。
- `chapter6/` 内部：`export_chapter6` ← `review_merged_panel`；
  `draw_ch6_case_maps` / `draw_quota_case_panels` / `redraw_chapter6_paired` ← `export_chapter6`。
- `webapp` 使用的是 `webapp/scripts/`（init_app_schema.sql），与根 `scripts/` 无关。

## 修复记录

- `chapter6/draw_ch6_design_figures.py` 在重组前即有语法错误（字符串字面量内嵌
  真实换行，13 处图内两行标签），已按引号奇偶配对修复为 `\n` 转义，编译通过。

## 运行方式不变

均从**项目根目录**运行，例如：

```bash
python scripts/pipeline/run_citywide.py
python scripts/chapter6/build_chapter6_quota_docx.py
python scripts/data_import/import_edu_shp.py
```

各脚本 docstring 内的用法示例已同步为新路径。
