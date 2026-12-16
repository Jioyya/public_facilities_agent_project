# 数据导入与基础预处理脚本

本目录与boundary、dem、eco、land、poi、pop等原始数据目录并列。2026-12-15从原scripts移动13个脚本，不是重复副本。基础输入的识别、清洗、入库、路网预构建和基础回归工具集中在这里；正式实验与制图仍使用experiments和results。

## 使用前说明

- 从project根目录运行，使用原空间计算环境；示例解释器为C:/Users/qiaoy/AppData/Local/Programs/Python/Python313/python.exe。
- 日志默认写data/preprocess/logs；原始数据仍在data各主题目录，路网缓存仍在project/cache。若进程已显式设置SYNPLAN_OUTPUT_DIR，则尊重该设置。
- 修正了5份导入/来源脚本原有的PROJ根定位错误；其余脚本保持两层目录深度，parents[2]仍是project。导入登记中的脚本路径已更新。
- 本次只移动脚本、修改路径和核对接口，没有执行数据导入、TRUNCATE、UPDATE、--apply或全量缓存构建。
- 本目录文件可能更新数据库，必须按各脚本的真实功能选择使用；尤其不能把不支持--help的直接入库脚本当帮助命令试运行。

## 脚本、输入与执行方式

| 脚本 | 作用 | 输入 | 输出及写库行为 |
| --- | --- | --- | --- |
| import_edu_shp.py | 教育POI入库 | data/poi/education/wuhan_education.shp | 直接执行会写入/更新数据库教育设施及导入审计；未知分类清单由底层导入器写到日志根下 |
| import_pop_age.py | 总人口与分年龄人口栅格入库 | data/pop下的各年龄段及男女总人口栅格 | 直接执行会处理栅格并写库；支持--skip-clip，须明确输入已正确裁剪 |
| import_dem_30m.py | DEM入库与派生地形指标 | data/dem/dem_wuhan_30m.tif | 直接执行会注册/使用指定SRID并写入DEM及相关统计；路网密度导入前置步骤之一 |
| import_road_density_100m.py | 路网密度栅格与街道统计 | 按脚本所列原始路网及边界；使用DEM脚本注册的SRID | 直接执行有空间计算与写库；源文件路径和SRID须先核对 |
| import_eco_constraints.py | 生态约束图层导入 | data/eco下的约束图层 | 直接执行会更新生态约束及来源登记 |
| create_source_record.py | 数据来源总登记 | 数据库各数据集与脚本内的登记配置 | 直接执行会TRUNCATE并重登记data.source_record；它不是无副作用查询脚本，也没有--help保护 |
| classify_junior_senior.py | 初中/高中识别 | data/poi/education/初中.csv及数据库教育设施 | 不加--apply仅核对并输出审计；加--apply写分类字段。名录优先、名称规则辅助，审计edu_split_classify.md |
| apply_split_verdicts.py | 写入人工复核的初高中判定 | 脚本中的既定判定表及数据库按指定顺序查询的设施 | 默认预览，加--apply写库；复核序号依赖特定原始名单，数据变化后不得盲目套用。输出edu_split_verdicts_applied.md |
| deactivate_edu_noise.py | 教育噪声点剔除 | 脚本内已核验名称及数据库教育设施 | 默认预览，加--apply更新有效状态；输出edu_split_deactivate.md |
| deactivate_edu_pending7.py | 待复核7个教育点的定向处理 | 脚本内精确名称清单及数据库中学池 | 默认预览，加--apply写库；命中数不符会跳过/报告，输出edu_split_deactivate_pending7.md |
| build_graph_cache.py | 典型街道路网缓存 | 数据库边界、cache/osm/hubei-latest.osm.pbf | 生成/复用cache/osmnx的GraphML；可传逗号分隔街道名单，不生成实验结果 |
| build_graph_cache_all.py | 全市路网缓存 | 数据库全部街道与本地PBF | 生成/复用cache/osmnx；--limit只限制缓存构建范围，不是正式实验配置 |
| validate_network.py | 网络矩阵基础回归校验 | 数据库optimization.street_optimization_v2存量方案、路网缓存 | 重算与库内存量结果比较并导出日志根下的校验CSV；不是对experiments正式批次JSONL的检验 |

## 初中和高中识别示例

先只核对，默认不写分类字段：

```powershell
Set-Location -LiteralPath 'E:\公共服务设施布局优化项目\project'
python data/preprocess/classify_junior_senior.py
```

核对审计记录后，如确需写入数据库，再显式使用--apply：

```powershell
python data/preprocess/classify_junior_senior.py --apply
```

分类以初中名录L1为首要依据，名称推断L2仅为辅助并保留置信度/复核标记；不是仅依据名称把所有中学直接一分为二。人工判定脚本依赖既有序号名单，不能因重新导入教育POI后仍有相同数量就认为序号仍一致。

## 其他执行命令

以下为实际执行命令参考，除标注默认预览的教育维护脚本外，可能产生空间计算、文件或数据库写入，不是批量建议立即执行的步骤。

### import_edu_shp.py

```powershell
python -I data/preprocess/import_edu_shp.py
```

### import_pop_age.py

```powershell
python -I data/preprocess/import_pop_age.py
```

### import_dem_30m.py

```powershell
python -I data/preprocess/import_dem_30m.py
```

### import_road_density_100m.py

```powershell
python -I data/preprocess/import_road_density_100m.py
```

### import_eco_constraints.py

```powershell
python -I data/preprocess/import_eco_constraints.py
```

### create_source_record.py

```powershell
python -I data/preprocess/create_source_record.py
```

### classify_junior_senior.py

```powershell
python data/preprocess/classify_junior_senior.py
```

### apply_split_verdicts.py

```powershell
python data/preprocess/apply_split_verdicts.py
```

### deactivate_edu_noise.py

```powershell
python data/preprocess/deactivate_edu_noise.py
```

### deactivate_edu_pending7.py

```powershell
python data/preprocess/deactivate_edu_pending7.py
```

### build_graph_cache.py

```powershell
python data/preprocess/build_graph_cache.py 关东街道
```

### build_graph_cache_all.py

```powershell
python data/preprocess/build_graph_cache_all.py --limit 2
```

### validate_network.py

```powershell
python data/preprocess/validate_network.py --methods greedy,nsga2,rules_nsga2
```

## 校验与迁移记录

13个脚本均通过语法与根路径检查；4个教育分类/剔除脚本、全市建图及网络校验共6个--help入口通过，未查询或改写业务数据。初中名录、教育SHP、DEM和本地PBF路径检查存在，不代表所有输入内容和数据库时点已经重验。

迁移前完整压缩备份及逐文件前后SHA256记录在backups/20261215_scripts_migration。原scripts已完成清理；20个重复原副本已删除，其余脚本去向见backups/20261215_scripts_retirement/处置计划与记录.json。数据库source_record里先前保存的旧import_script路径未在本次直接更新，下次重新登记时再使用新路径。
