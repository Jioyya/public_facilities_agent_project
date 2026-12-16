# results图表与复现说明

本目录保存正式批次quota-citywide-20261126的制图、制表和来源说明。计算入口在draw，正式原始记录在../experiments/outputs；不读取已删除的project/outputs、final_outputs或scripts。

## 文件组织与命名

- fig/quota-citywide-20261126/chapter6_quota/primary、medical：小学和基层医疗的完整组图。单幅地图统一在其子图目录，典型街道按街道保存完整组图和轮次子图。
- fig/quota-citywide-20261126/chapter6_freeze/figures：市级核验图、机制图和两设施对照组图。
- fig/quota-citywide-20261126/batch_figures：市级布局、入选落选、轮次和汇总图。
- tab/quota-citywide-20261126/chapter6_quota、chapter6_freeze：机器统计表和核验底表。
- 验收报告原图、验收报告原表：报告核对档案，保留报告图表编号；其他图表采用内容命名，不再使用fig_6-4等编号名。

完整图与子图不是重复文件。独立地图与终稿裁切子图表达同一主题时优先保留独立地图；原来的路径已合并到规范路径。单幅map_city_coverage_change等地图不再散放在medical或primary根目录。内容命名与合并记录见data/图表内容命名与合并清单.csv。不同指标、设施或轮次的图不因外观相似而合并。

## 从draw生成输出的两种含义

**按数据重新计算**：01—23号脚本从experiments正式批次记录、规则/诊断快照、数据库及路网缓存生成分析图表。先做01/02市级筛选，再03统一复评，再04/05设施导出；06—10核验；11—20统计与绘图；14之后可做21/23，22登记输入指纹。相关数据库、规则、字体和底图权限需可用。重算不保证图件与历史文件逐字节一致。

**精确恢复归档图表**：24号脚本从保留的不可变压缩备份恢复原始结果，或从报告定稿图按原像素裁切子图。它不读取现存fig/tab作输入，不重新计算模型指标，不调用数据库或模型。小学最终品质组图及六幅街道案例的独立制图工程尚未找回，所以这些定稿图只能明确列为归档恢复/裁切，不能声称已从原始点位完整重绘。

本次在空目录实际执行24，全部180项图表输出与现存规范文件SHA256一致；另实际执行08、09、10，从实验记录重新生成4张核验表并保持原结果。没有重新运行172街道全量优化，也没有在本次验证全部数据库制图脚本。

所有输出的输入、模式、入口和SHA256见[data/draw输出复现清单.csv](data/draw输出复现清单.csv)。若要求所有最终图件都必须从原始数据重新绘制，仍需找回或重建上述七幅图的独立制图工程。

## 执行命令

以下命令从project目录运行，使用已安装项目依赖的Python。

```powershell
python results/draw/24_定稿图表恢复与子图提取.py --dry-run
python results/draw/24_定稿图表恢复与子图提取.py
```

第二条按清单恢复现有规范图表，会覆盖同一路径；仅针对原正式批次归档，不支持用此脚本伪造新批次结果。测试到一个独立目录：

```powershell
python results/draw/24_定稿图表恢复与子图提取.py --output-root results/data/_work/定稿图表独立恢复核验
```

24依赖backups/20261215_outputs_retirement/outputs.zip和final_outputs.zip，请保留压缩备份。data/图表恢复与子图提取清单.csv登记每项输入成员、裁切框及指纹；修改数据后要用01—23重新计算，而非恢复旧图表。

## 数据计算与绘图入口

下表列出每项计算脚本的命令及实际输入。运行前可添加--dry-run查看计划；该参数不证明数据库查询或实际绘图已经完成。工作文件在data/_work/批次/outputs，发布到fig/tab后按内容命名与合并清单映射；不要直接调用_source中的旧脚本。

### 01_市级筛选_A0-A1-A2

```powershell
python results/draw/01_市级筛选_A0-A1-A2.py --run-id quota-citywide-20261126
```

读取：PassB/results.jsonl、manifest.json；规则规模及间距配置。

批次：quota-citywide-20261126/PassB: A0,A1,A2。

生成：data/_work/编号/outputs/experiments/编号/citywide-selection-A0/A1/A2-设施.json及选择器汇总CSV。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

该步骤不直接查询数据库，仍须项目依赖。

### 02_市级筛选_A3

```powershell
python results/draw/02_市级筛选_A3.py --run-id quota-citywide-20261126
```

读取：PassA/results.jsonl中的final_selection记录、manifest.json。

批次：quota-citywide-20261126/PassA: A3与适用轮次。

生成：citywide-selection-A3-设施.json；市级入选、落选、边际覆盖和原因。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

该步骤不直接查询数据库，仍须项目依赖。

### 03_全市统一路网复评

```powershell
python results/draw/03_全市统一路网复评.py --run-id quota-citywide-20261126
```

读取：01/02生成的八份市级selection JSON；两阶段manifest；数据库全市人口、现状供给、路网及容量配置。

批次：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

生成：merged-review-A0/A1/A2/A3.json：全市现状与新增方案覆盖、基尼、有效覆盖和溢出等。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

需要数据库。

### 04_小学图表导出

```powershell
python results/draw/04_小学图表导出.py --run-id quota-citywide-20261126
```

读取：PassA/PassB的manifest、status、results及PassA审计；市级复评；诊断快照或数据库现算；边界、供给和人口。

批次：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

生成：小学table_*.csv；fig_6-1至6-9及map_*：供需、任务状态、四维诊断、布局、配对差、单案例和机制图。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

需要数据库。

### 05_基层医疗图表导出

```powershell
python results/draw/05_基层医疗图表导出.py --run-id quota-citywide-20261126
```

读取：同04，设施切换基层医疗；默认案例粮道街街道。

批次：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

生成：基层医疗table_*.csv及fig_*.png、map_*；机器内部编号不等于报告编号。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

需要数据库。

### 06_街道任务与规模底表

```powershell
python results/draw/06_街道任务与规模底表.py --run-id quota-citywide-20261126
```

读取：PassB A2结果、PassA审计、两设施diagnosis_recomputed.json。

批次：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

生成：street_reconciliation.csv：街道任务、规模上限与审计对账。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

该步骤不直接查询数据库，仍须项目依赖。

### 07_市级数量和点集对账

```powershell
python results/draw/07_市级数量和点集对账.py --run-id quota-citywide-20261126
```

读取：八份citywide-selection JSON与四份merged-review JSON。

批次：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

生成：selection_reconciliation.csv：各组输入、入选、落选原因、复评点数、数量平衡及点集一致。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

该步骤不直接查询数据库，仍须项目依赖。

### 08_配对统计与点位流转底表

```powershell
python results/draw/08_配对统计与点位流转底表.py --run-id quota-citywide-20261126
```

读取：两阶段results.jsonl；A2、A3_R0、A3终选和R1/R2点集。

批次：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

生成：paired_recheck.csv、point_transitions.csv：配对检验及各街道保留/新增/移除点数。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

该步骤不直接查询数据库，仍须项目依赖。

### 09_LLM配置与提案审计表

```powershell
python results/draw/09_LLM配置与提案审计表.py --run-id quota-citywide-20261126
```

读取：PassA的manifest、status、audit，六项LLM白名单。

批次：quota-citywide-20261126/PassA: A3与适用轮次。

生成：model_task_evidence.csv：五街道六任务的配置、过程记录及采纳标识，不等于成功请求日志。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

该步骤不直接查询数据库，仍须项目依赖。

### 10_对照可比性核验表

```powershell
python results/draw/10_对照可比性核验表.py --run-id quota-citywide-20261126
```

读取：PassB A2、PassA R0及审计。

批次：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

生成：comparability.csv：候选池数量、上限、计算口径；不能由数量相同证明候选身份一致。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

该步骤不直接查询数据库，仍须项目依赖。

### 11_市级和轮次汇总图

```powershell
python results/draw/11_市级和轮次汇总图.py --run-id quota-citywide-20261126
```

读取：PassB/status；PassA审计与results；四组merged-review与A3市级selection。

批次：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

生成：summary_status、summary_arms、summary_ks、summary_sankey_设施、summary_reject_A3_设施.png。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

该步骤不直接查询数据库，仍须项目依赖。

### 12_全市拟建点位地图

```powershell
python results/draw/12_全市拟建点位地图.py --run-id quota-citywide-20261126
```

读取：merged-review-A0至A3.json的new_points；数据库街道和现状设施。

批次：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

生成：city_layout_A0至A3_设施.png：市级方案点位与现状设施分布。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

需要数据库。

### 13_市级入选落选地图

```powershell
python results/draw/13_市级入选落选地图.py --run-id quota-citywide-20261126
```

读取：citywide-selection-A2/A3-设施.json；数据库街道边界。

批次：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

生成：selection_map_A2/A3_设施.png：入选/落选点与边际人口。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

需要数据库。

### 14_典型街道四联图

```powershell
python results/draw/14_典型街道四联图.py --run-id quota-citywide-20261126
```

读取：PassA/PassB逐轮结果和审计；A3市级selection；数据库街道、人口、供给；可选天地图服务端密钥。

批次：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

生成：关东/慈惠/沌口/武东/安山小学、安山/慈惠医疗共7项案例的A2/R0/R1/R2四联图，points.csv、supply.csv、map_config.json；原脚本任务列表不含粮道街。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

需要数据库。

### 15_单街道点位轨迹图

```powershell
python results/draw/15_单街道点位轨迹图.py --run-id quota-citywide-20261126
```

读取：PassA/results.jsonl按--case和--facility筛选；数据库边界/供给；可选天地图。

批次：quota-citywide-20261126/PassA: A3与适用轮次。

生成：case_街道_设施_trajectory*.png：R0/R1/R2和终选点位变化；可用于粮道街医疗。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

需要数据库。

### 16_配对差分布重绘

```powershell
python results/draw/16_配对差分布重绘.py --run-id quota-citywide-20261126
```

读取：两设施table_6-9.csv（配对指标汇总），不是原始results直接成图。

批次：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

生成：两设施fig_6-5.png：覆盖、基尼、重点群体、出行、半径外占比、点数的中位差及四分位区间。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

该步骤不直接查询数据库，仍须项目依赖。

### 17_任务规模与轮次统计图

```powershell
python results/draw/17_任务规模与轮次统计图.py --run-id quota-citywide-20261126
```

读取：street_reconciliation.csv、point_transitions.csv；原脚本F09固定绘制7项间距冲突与8项零边际。

批次：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

生成：F05_status、F06_ks、F12_rounds、F09_rejection.png；F09是固定正式批次数值，仅允许原正式编号。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

该步骤不直接查询数据库，仍须项目依赖。

### 18_实验与规则路径示意图

```powershell
python results/draw/18_实验与规则路径示意图.py --run-id quota-citywide-20261126
```

读取：脚本中的研究流程文字，不读取实验指标。

批次：研究流程文字，无定量批次消费；统一入口仍准备正式两阶段。

生成：F01_experiment、F02_rules.png：总体流程、规则进入诊断与优化路径。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

该步骤不直接查询数据库，仍须项目依赖。

### 19_四维诊断组图

```powershell
python results/draw/19_四维诊断组图.py --run-id quota-citywide-20261126
```

读取：两设施map_city_bottomline/scale/access/quality.png。

批次：quota-citywide-20261126派生图件或案例配置；详见inputs字段。

生成：F07_primary、F07_medical.png：已有四幅地图的拼接，不重新计算诊断。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

该步骤不直接查询数据库，仍须项目依赖。

### 20_全市地图对照组图

```powershell
python results/draw/20_全市地图对照组图.py --run-id quota-citywide-20261126
```

读取：两设施map_city_status；city_layout_A3；selection_map_A3。

批次：quota-citywide-20261126派生图件或案例配置；详见inputs字段。

生成：paired_status、paired_city_layout、paired_city_selection.png：小学/医疗左右对照。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

该步骤不直接查询数据库，仍须项目依赖。

### 21_案例缓冲区图层导出

```powershell
python results/draw/21_案例缓冲区图层导出.py --run-id quota-citywide-20261126
```

读取：14生成的案例map_config.json；数据库街道边界。

批次：quota-citywide-20261126派生图件或案例配置；详见inputs字段。

生成：buffers.geojson：街道界、规则半径几何外扩、供给查询外扩；不是步行服务区。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

需要数据库。

### 22_输入文件指纹与清单

```powershell
python results/draw/22_输入文件指纹与清单.py --run-id quota-citywide-20261126
```

读取：两阶段原始运行文件及其参数；只登记文件，不冻结数据库。

批次：quota-citywide-20261126/PassB: A0,A1,A2；quota-citywide-20261126/PassA: A3/R0,R1,R2。

生成：input_inventory.json：参数、完成状态、任务数与文件指纹；不冻结数据库，保留data工作区，不属于论文图表。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

该步骤不直接查询数据库，仍须项目依赖。

### 23_典型案例图核验

```powershell
python results/draw/23_典型案例图核验.py --run-id quota-citywide-20261126
```

读取：14的points.csv、map_config与原始轮次、市级selection。

批次：quota-citywide-20261126派生图件或案例配置；详见inputs字段。

生成：检查信息；核验输出以脚本实际记录为准，不生成新的地图。内部编号属于源脚本工作文件；最终发布位置以data/draw输出复现清单.csv及内容命名清单为准。

该步骤不直接查询数据库，仍须项目依赖。

## 重要口径

诊断快照与机器表继续保留原计算含义；小学最终品质展示使用均衡缺口口径。旧过程诊断图不能替换最终报告图。F09原源脚本含7、8固定数量，仅用于原正式批次。LLM配置为五街道六项设施任务，配置记录、实际调用证据、采纳标识分别解释。完整图和子图采用同批次来源，不改点位、数值或轮次。

报告完整图与分类副本按检索用途同时保留，不再按全局哈希删除这类必要副本。终稿覆盖清单在data/报告对应关系；其中指向独立地图的子图路径不再意味着该文件来自裁切，实际生成方式以draw输出复现清单为准。

典型街道图片统一采用“街道拼音_case_设施类型_内容.png”命名，例如anshan_case_medical_layout_comparison.png、anshan_case_primary_A3_R2_反馈再优化.png。关东为guandong、沌口为zhuankou、粮道街为liangdaojie、武东为wudong；恢复与裁切清单已同步。
