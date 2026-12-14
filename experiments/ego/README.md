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
