# 原scripts目录状态（2026-12-15）

本目录不再作为新正式实验和制图的主入口。请使用：

- 数据导入、初高中识别及基础处理：data/preprocess/README.md。
- 正式与历史实验执行：experiments/README.md。
- 正式结果统计、绘图和制表：results/README.md。

本次已经将13个数据/基础处理脚本物理移动到data/preprocess，并核查其根路径和日志目录。其余49个原执行脚本尚未删除。

详细迁移、依赖与可清理清单见[迁移与清理核查.md](迁移与清理核查.md)：20个原副本已有新位置可清理；2个原副本仍被旧案例绘图链导入，暂不单独删除；27个补充实验/维护或旧稿工具未迁移，不能将其声称为重复副本。

完整迁移前备份位于backups/20261215_scripts_migration/scripts_before_migration.zip。旧脚本可能依赖已经退役的outputs/final_outputs、旧工作稿或已缺失模板，保留文件不代表现在可以直接运行。

webapp/scripts是Web程序自身的SQL等资源目录，与本目录不同，本次不移动也不清理。
