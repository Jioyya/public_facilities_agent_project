# 历史批次与测试脚本说明

本目录将历史脚本直接平铺，不为每个批次建子文件夹。以下范围与参数依据原manifest；测试用途描述按批次命名及所存配置归纳，不据名称推定功能已验证成功。这些记录不与11月26日正式验收批次合并统计。

| 脚本 | 批次用途 | 范围 | 组别与轮次 |
| --- | --- | --- | --- |
| acceptance-final-20261124_PassA_A3_R0-R1-R2.py | 单街道幼儿园完整流程的小参数验收测试 | 1街道，幼儿园；小参数测试 | PassA / A3 / R0—R2 |
| interrupt-check-20261124_PassB_A0-A1-A2.py | 单街道五类设施的中断流程测试 | 1街道，幼儿园、小学、初中、高中、基层医疗卫生机构；小参数测试 | PassB / A0、A1、A2 |
| local-acceptance-20261124_PassB_A0-A1-A2.py | 单街道幼儿园对照组的小参数验收测试 | 1街道，幼儿园；小参数测试 | PassB / A0、A1、A2 |
| local-five-20261124_PassB_A0-A1-A2.py | 单街道五类设施的小参数对照测试 | 1街道，幼儿园、小学、初中、高中、基层医疗卫生机构；小参数测试 | PassB / A0、A1、A2 |
| merged-two-streets-20261124_PassB_A0-A1-A2.py | 两个街道幼儿园的小参数对照测试 | 2街道，幼儿园；小参数测试 | PassB / A0、A1、A2 |
| preflightA-smoke-20261124_PassA_A3_R0-R1-R2.py | PassA单街道幼儿园启动预演 | 1街道，幼儿园；小参数测试 | PassA / A3 / R0—R2 |
| preflightA-smoke-20calls-20261124_PassA_A3_R0-R1-R2.py | PassA工具调用预算相关预演；具体预算以manifest为准 | 1街道，幼儿园；小参数测试 | PassA / A3 / R0—R2 |
| preflightA-smoke-fixedsat-20261124_PassA_A3_R0-R1-R2.py | PassA容量超载处理相关预演；名称不能作为修复成功证据 | 1街道，幼儿园；小参数测试 | PassA / A3 / R0—R2 |
| preflightA-smoke-rulesafe-20261124_PassA_A3_R0-R1-R2.py | PassA规则校验相关预演 | 1街道，幼儿园；小参数测试 | PassA / A3 / R0—R2 |
| preflightA-smoke-shortloop-20261124_PassA_A3_R0-R1-R2.py | PassA短闭环启动预演 | 1街道，幼儿园；小参数测试 | PassA / A3 / R0—R2 |
| preflightB-smoke-20261124_PassB_A0-A1-A2.py | PassB对照组启动预演 | 1街道，幼儿园；小参数测试 | PassB / A0、A1、A2 |
| preflightB-smoke-final-20261124_PassB_A0-A1-A2.py | PassB后续启动预演 | 1街道，幼儿园；小参数测试 | PassB / A0、A1、A2 |
| recovery-process-20261124-v2_PassB_A0-A1-A2.py | 单街道五类设施的过程恢复测试v2 | 1街道，幼儿园、小学、初中、高中、基层医疗卫生机构；小参数测试 | PassB / A0、A1、A2 |
| recovery-process-20261124-v3_PassB_A0-A1-A2.py | 单街道五类设施的过程恢复测试v3 | 1街道，幼儿园、小学、初中、高中、基层医疗卫生机构；小参数测试 | PassB / A0、A1、A2 |
| verify-final-review-20261124_PassA_A3_R0-R1-R2.py | 单街道幼儿园完整流程的验证测试 | 1街道，幼儿园；小参数测试 | PassA / A3 / R0—R2 |
| wuhan-formal-a-med_PassA_A3_R0-R1-R2.py | 旧版172个街道基层医疗完整流程 | 172街道，基层医疗卫生机构；正式参数旧批次 | PassA / A3 / R0—R2 |
| wuhan-formal-a-pilot_PassA_A3_R0-R1-R2.py | 旧版172个街道小学完整流程；名称pilot并不表示只执行少量街道 | 172街道，小学；正式参数旧批次 | PassA / A3 / R0—R2 |
| wuhan-formal-v1_PassB_A0-A1-A2.py | 旧版172个街道五类设施对照组，共860项任务 | 172街道，幼儿园、小学、初中、高中、基层医疗卫生机构；正式参数旧批次 | PassB / A0、A1、A2 |

## 各历史测试的LLM配置

下表逐项抄录历史manifest中的启用要求和协商轮数。未记录llm_streets的历史配置不能套用11月26日正式批次的六项白名单，也不能从llm_required=True推定每项任务实际成功请求次数。

| 执行脚本 | LLM配置依据 | 价值协商轮数 |
| --- | --- | --- |
| acceptance-final-20261124_PassA_A3_R0-R1-R2.py | llm_required=True，未记录白名单；当前重建入口按全任务要求LLM | 3 |
| interrupt-check-20261124_PassB_A0-A1-A2.py | PassB关闭LLM | 0 |
| local-acceptance-20261124_PassB_A0-A1-A2.py | PassB关闭LLM | 0 |
| local-five-20261124_PassB_A0-A1-A2.py | PassB关闭LLM | 0 |
| merged-two-streets-20261124_PassB_A0-A1-A2.py | PassB关闭LLM | 0 |
| preflightA-smoke-20261124_PassA_A3_R0-R1-R2.py | llm_required=True，未记录白名单；当前重建入口按全任务要求LLM | 3 |
| preflightA-smoke-20calls-20261124_PassA_A3_R0-R1-R2.py | llm_required=True，未记录白名单；当前重建入口按全任务要求LLM | 3 |
| preflightA-smoke-fixedsat-20261124_PassA_A3_R0-R1-R2.py | llm_required=True，未记录白名单；当前重建入口按全任务要求LLM | 3 |
| preflightA-smoke-rulesafe-20261124_PassA_A3_R0-R1-R2.py | llm_required=True，未记录白名单；当前重建入口按全任务要求LLM | 3 |
| preflightA-smoke-shortloop-20261124_PassA_A3_R0-R1-R2.py | llm_required=True，未记录白名单；当前重建入口按全任务要求LLM | 3 |
| preflightB-smoke-20261124_PassB_A0-A1-A2.py | PassB关闭LLM | 0 |
| preflightB-smoke-final-20261124_PassB_A0-A1-A2.py | PassB关闭LLM | 0 |
| recovery-process-20261124-v2_PassB_A0-A1-A2.py | PassB关闭LLM | 0 |
| recovery-process-20261124-v3_PassB_A0-A1-A2.py | PassB关闭LLM | 0 |
| verify-final-review-20261124_PassA_A3_R0-R1-R2.py | llm_required=True，未记录白名单；当前重建入口按全任务要求LLM | 3 |
| wuhan-formal-a-med_PassA_A3_R0-R1-R2.py | llm_required=True，未记录白名单；当前重建入口按全任务要求LLM | 3 |
| wuhan-formal-a-pilot_PassA_A3_R0-R1-R2.py | llm_required=True，未记录白名单；当前重建入口按全任务要求LLM | 3 |
| wuhan-formal-v1_PassB_A0-A1-A2.py | PassB关闭LLM | 0 |

历史测试的命名反映开发用途，实际过程与完成情况仍应核对对应status.jsonl及audit.jsonl；本文不将配置要求当作成功执行证明。

## 使用方式

直接执行对应脚本，输出进入experiments/outputs/ego/新编号/PassA或PassB。加--dry-run仅预览，不启动实验。例如：

```powershell
python experiments/ego/wuhan-formal-a-pilot_PassA_A3_R0-R1-R2.py --run-id pilot-replay-01 --cap-mode fixed8 --dry-run
```

示例中的fixed8仅演示显式传参，不代表已证明该历史批次使用此口径。旧manifest未记录数量约束模式时，必须根据历史资料确认后用--cap-mode提供，不能沿用当前默认值冒充旧配置。14项早期测试还缺少街道名单，执行时须用--streets补齐准确名单，数量必须与记录一致；入口不会将小样本擅自扩大为全市。

原始配置已内嵌到各脚本BATCH变量，并注明原manifest位置；未记录的信息不补造。PassA内部的R0—R2和价值协商轮次须区分，配置为LLM并不证明每项请求成功。正式参数旧批次的运行范围仍按manifest为准。

## 保存的原始结果

已将现存批次runner直接产生的manifest.json、status.jsonl、results.jsonl、results.csv和audit.jsonl复制到experiments/outputs/ego/原批次名/对应Pass/，仅复制实际存在文件。没有复制图片、统计表、复评文件或文档，也没有恢复先前已删除的测试批次。

脚本依赖上一级_batch_runner.py和_batch_engine.py，以及原project/synplan和运行环境。此目录用于追溯与重新执行旧批次，不保证当前代码、数据库和外部模型能够逐项重现历史数字。

## 2026-12-15迁入的补充实验与维护工具（10个）

这些是可复用的通用工具，不是新建历史批次，也不属于正式quota-citywide-20261126的执行入口。原先缺失的面板/基线改为显式必填参数；不编造历史输入。除帮助检查外，本次未运行计算、写库或模型调用。

| 脚本 | 用途 | 需要的数据及执行行为 |
| --- | --- | --- |
| audit_radius_rules.py | 服务半径规则与绑定审计 | 数据库knowledge规则与绑定表；只读查询 |
| probe_radius_resolve.py | 服务半径规则解析探查 | 数据库规则表；按源脚本设施列表解析 |
| compare_citywide_radius.py | 三套市域结果CSV对照 | 必须显式提供--baseline、--agents、--radius；CSV包含street_name、facility_type、method、n_new及after_*指标 |
| compare_radius_panel.py | 面板参数/半径通道的三组CSV对照 | 必须显式提供--baseline、--agents、--radius；不自动复用缺失的20261115历史文件 |
| run_citywide.py | 通用诊断/优化/仿真跑批 | 数据库与空间/路网数据；真实执行可能持久化诊断、优化或闭环结果，不等同只读正式配对批次 |
| run_loop_panel.py | 指定任务面板闭环 | --combos CSV至少含street_name、facility_type；真实运行会persist_loop写入数据库 |
| run_param_sweep.py | 协商参数响应面扫描 | --combos面板CSV、--ref基线优化CSV均必填；可用--limit限制范围 |
| run_radius_panel.py | 半径通道面板试验 | --combos CSV必填；按源程序启用半径/诊断智能体配置，不是正式A3白名单批次 |
| smoke_llm_loop.py | 原机制LLM在环冒烟工具 | --panel基线面板CSV必填；源代码保留蔡店中学与龙泉医疗两个测试组合，不是关东小学授权验证；真实执行会访问配置的外部模型 |
| smoke_radius_channel.py | 单任务半径通道开关测试 | --street和--facility必填；数据库与路网，不默认擅自使用旧中学组合 |

### 补充工具的命令与输出

从project根目录运行，使用已配置依赖的Python。每个工具均支持--help；没有共同的--dry-run或--run-id参数，须以各脚本帮助为准。下列命令除--help外可能实际计算、写库或调用外部服务，不是建议批量立即执行的操作。

#### audit_radius_rules.py

```powershell
python experiments/ego/audit_radius_rules.py
```

日志和结果根目录：`experiments/outputs/ego/supplementary/audit_radius_rules/`。

#### probe_radius_resolve.py

```powershell
python experiments/ego/probe_radius_resolve.py
```

日志和结果根目录：`experiments/outputs/ego/supplementary/probe_radius_resolve/`。

#### compare_citywide_radius.py

```powershell
python experiments/ego/compare_citywide_radius.py --baseline 原始基线.csv --agents 协商结果.csv --radius 半径结果.csv
```

日志和结果根目录：`experiments/outputs/ego/supplementary/compare_citywide_radius/`。

#### compare_radius_panel.py

```powershell
python experiments/ego/compare_radius_panel.py --baseline 原始基线.csv --agents 参数结果.csv --radius 半径结果.csv
```

日志和结果根目录：`experiments/outputs/ego/supplementary/compare_radius_panel/`。

#### run_citywide.py

```powershell
python experiments/ego/run_citywide.py --help
```

日志和结果根目录：`experiments/outputs/ego/supplementary/run_citywide/`。批次状态位于其citywide子目录；数据库表写入仍按原执行阶段发生。

#### run_loop_panel.py

```powershell
python experiments/ego/run_loop_panel.py --combos 面板.csv --limit 1
```

日志和结果根目录：`experiments/outputs/ego/supplementary/run_loop_panel/`。闭环导出位于其loop子目录，并可能写入数据库。

#### run_param_sweep.py

```powershell
python experiments/ego/run_param_sweep.py --combos 面板.csv --ref 基线.csv --limit 1
```

日志和结果根目录：`experiments/outputs/ego/supplementary/run_param_sweep/`。扫描点CSV与summary.txt直接写入该根目录。

#### run_radius_panel.py

```powershell
python experiments/ego/run_radius_panel.py --combos 面板.csv --limit 1
```

日志和结果根目录：`experiments/outputs/ego/supplementary/run_radius_panel/`。面板输出为该目录的radius_panel.csv。

#### smoke_llm_loop.py

```powershell
python experiments/ego/smoke_llm_loop.py --panel 半径基线面板.csv
```

日志和结果根目录：`experiments/outputs/ego/supplementary/smoke_llm_loop/`。

#### smoke_radius_channel.py

```powershell
python experiments/ego/smoke_radius_channel.py --street 关东街道 --facility 小学
```

日志和结果根目录：`experiments/outputs/ego/supplementary/smoke_radius_channel/`。

路径、日志和输入参数经过适配，计算公式及工具用途未改成正式批次口径。原始版本和前后SHA256保存在backups/20261215_scripts_migration及scripts_retirement。源程序对CLI设施名称和旧数据库表的兼容性仍需按实际数据确认，帮助检查通过不表示已重跑这些补充试验。
