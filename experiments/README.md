# 实验复现与执行说明

本目录直接存放正式批次脚本，历史与测试脚本集中在ego，不再为每个脚本单独建文件夹。outputs只存直接运行记录，不含地图、实验统计表、报告或相应生成脚本。

操作顺序为：准备原项目环境，预览两个正式阶段配置，使用同一个新编号依次执行PassB和PassA，最后检查完成状态及方案记录。以下命令均从`project`目录执行。

**当前入口复现到街道级A0—A3求解及A3闭环原始输出。市级点位筛选、全市统一复评、统计制表、地图制图与报告生成尚未纳入本目录。执行这两个脚本不等于重新生成报告全部结果。**

## 运行前准备

### 工作目录与Python环境

在PowerShell中进入项目根目录，使用原项目已经安装依赖的Python：

```powershell
Set-Location -LiteralPath 'E:\公共服务设施布局优化项目\project'
python --version
python -c "import numpy, pandas, scipy, geopandas, shapely, psycopg2, networkx, osmnx; print('核心依赖导入通过')"
```

若使用虚拟环境，先激活；也可以用`& '实际Python解释器完整路径' 实际脚本路径 参数`指定解释器。上面的导入检查只检查所列模块，不证明版本与历史环境一致。现有`webapp/backend/requirements.txt`属于Web后端，不能作为完整科研计算依赖清单，优先使用原实验环境。

### 数据库、空间数据与路网

| 准备项 | 要求 |
| --- | --- |
| `project/synplan/` | 保留计算实现；本目录脚本依赖它，并非独立软件包 |
| PostgreSQL/PostGIS | 包含实验所需街道、人口、设施、政策规则及运行绑定等数据；172个街道全名须与内嵌名单一致 |
| `POSTGIS_CONN` | 在原`project/.env`或进程环境变量中配置数据库连接，格式为`postgresql://用户名:密码@主机:端口/数据库` |
| `project/data/` | 保留原空间数据，不能用结果JSONL替代完整输入 |
| `project/cache/` | 保留与数据版本一致的路网和矩阵；主要涉及`osm/`、`osmnx/`、`network_matrix/` |
| 本地PBF | 当前配置路径为`cache/osm/hubei-latest.osm.pbf`；仅文件存在不代表路网缓存已经完整 |

正式脚本从数据库读取输入。现有2026-11-05数据库SQL属于历史交付备份，未验证为11月26日实验时点的精确快照；不能直接把它当作正式批次的完整输入版本。

### LLM服务

PassA需要在原`.env`或环境变量中提供有效的`LLM_API_KEY`和兼容的`LLM_BASE_URL`。正式脚本恢复已保存的`LLM_PROVIDER=GLM`与`LLM_MODEL=glm-5.3-flash`，不恢复密钥或服务地址。不要将真实凭证写入README或脚本。

应核对当前服务是否支持保存的模型标识。更换模型、地址、数据库或规则属于新环境，需要另外记录；不要为了使PassA运行而关闭六项白名单，这会改变实验设计。PassB不启用LLM。

## 正式执行脚本

| 脚本 | 研究任务与范围 | 方案组与轮次 | 输出 |
| --- | --- | --- | --- |
| quota-citywide-20261126_PassB_A0-A1-A2.py | 武汉172个街道，小学与基层医疗，共344项街道×设施任务 | A0贪心覆盖、A1无规则多目标、A2静态规则多目标；三个组由同一脚本依次执行，不属于R0—R2 | outputs/新编号/PassB/ |
| quota-citywide-20261126_PassA_A3_R0-R1-R2.py | 同一范围的完整协商与反馈流程 | A3内连续执行R0初始优化、R1仿真修正、R2反馈再优化或沿用 | outputs/新编号/PassA/ |

## 实验设计与LLM启用范围

正式批次的实验单位是“街道×设施类型”，范围为武汉172个街道的小学与基层医疗卫生机构，共344项任务。PassB对每项任务设置A0、A1、A2三个组；PassA对同一任务范围执行A3。344是任务组合数，不等于有效方案数，规模达标不建及空方案须保留各自状态。

| 对照组 | 优化设置 | 价值协商与反馈设置 | LLM配置 |
| --- | --- | --- | --- |
| A0 | 贪心覆盖配置 | 不执行A3价值协商与R0—R2闭环 | 关闭 |
| A1 | 无规则多目标优化 | 不执行A3价值协商与R0—R2闭环 | 关闭 |
| A2 | 静态规则约束多目标优化 | 使用静态规则，不执行A3价值协商与R0—R2闭环 | 关闭 |
| A3 | 协商后规则约束多目标优化 | 四维价值协商与主体仿真反馈，形成R0—R2记录 | 按下表白名单启用，其余任务采用确定性路径 |

**正式PassA实际保存的是5个街道中的6项“街道×设施”LLM配置，不是6个不同街道。**慈惠街道同时配置小学和基层医疗两项任务，因此名单共6项。

| 序号 | 街道 | 设施类型 | 正式批次配置 | 归档的提案采纳审计标识 |
| --- | --- | --- | --- | --- |
| 1 | 关东街道 | 小学 | LLM启用 | 有，1项 |
| 2 | 安山街道 | 基层医疗卫生机构 | LLM启用 | 无 |
| 3 | 慈惠街道 | 基层医疗卫生机构 | LLM启用 | 无 |
| 4 | 慈惠街道 | 小学 | LLM启用 | 无 |
| 5 | 武东街道 | 小学 | LLM启用 | 有，1项 |
| 6 | 沌口街道 | 小学 | LLM启用 | 有，1项 |

依据为原`outputs/experiments/quota-citywide-20261126/PassA/manifest.json`中的`llm_mode=llm_streets`和`llm_streets`，并与`audit.jsonl`及`outputs/chapter6_freeze/model_task_evidence.csv`核对。新脚本内嵌同一白名单，执行时通过`--llm-streets`传入，按“街道×设施”逐任务切换LLM_IN_LOOP、AGENT_REASONING和LLM_REQUIRED。例如安山小学、关东基层医疗均不因同街另一类设施入选而自动启用LLM。

其余338项任务配置为确定性协商与仿真路径，不调用该LLM提案和主体推理流程；能够进入协商与闭环的任务继续执行相应步骤，规模达标不建或无有效方案的任务按原分支处理。**关闭LLM不等于关闭四维价值协商、容量仿真或反馈机制。**不能只看manifest顶层`llm_required=false`就断定全批次未启用LLM，混合模式的开关在每项任务执行前设置。

六项白名单任务均留有完成状态及价值主体过程记录，其中关东小学、武东小学和沌口小学有采纳提案的审计标识。没有采纳标识不等于没有模型执行；归档未保存独立请求响应或token日志，不能把6项配置任务写成“6次成功调用”，也不能由此确定每项任务的成功请求次数。

正式保存参数为seed=42、路网口径network、NSGA-II种群40、60代、街道数量约束policy。PassB关闭协商与LLM；PassA价值协商最多3轮。白名单模型配置为GLM / glm-5.3-flash，主体推理预算为最多8轮、12次工具调用；预算值不代表实际调用次数。

R0—R2属于主体反馈驱动的优化闭环，不能与价值协商内部三轮混同。终选按final_selection读取，不预设R2一定换点或被采用；规模达标不建、空方案可能没有完整三轮。PassA一次执行内部闭环，现有接口未提供单独启动每一轮的功能。

## 对照比较的解释范围

- A1−A0比较贪心覆盖与多目标优化的差异。
- A2−A1观察引入静态规则后的方案变化。
- A3−A2比较完整协商与反馈流程和静态规则流程，不能将全市差异全部归因于LLM。
- A3内部R0、R1、R2及实际终选的比较用于追踪仿真反馈、点位调整与方案沿用，终选和最后一轮应分别读取。

只有6项任务采用LLM配置，其余任务走确定性路径，因此当前设计不是“全市启用LLM”对“全市关闭LLM”的专门消融实验。涉及LLM的结论应结合指定任务的提案校验和过程审计说明，不据此单独推断LLM在全市的净效应。街道配对比较需统一街道、设施类型及指标口径，仅将比较两侧均有有效方案的任务纳入相应统计。

## 复现命令

### 第一步：预览两个阶段

以下示例采用同一个新编号`quota-replay-01`。先执行：

```powershell
python experiments/quota-citywide-20261126_PassB_A0-A1-A2.py --run-id quota-replay-01 --dry-run
python experiments/quota-citywide-20261126_PassA_A3_R0-R1-R2.py --run-id quota-replay-01 --dry-run
```

核对PassB的LLM模式为`disabled`，PassA为`llm_streets`且白名单街道数5、任务数6；正式配置的“待补信息”应为空。确认种子42、network、种群40、60代、policy，以及输出目录分别为`experiments/outputs/quota-replay-01/PassB/`和`PassA/`。

`--dry-run`只展示参数与路径，不连接数据库、不加载路网、不验证API是否可用。预览成功不等于实际环境已经可运行。

### 第二步：执行PassB三个对照组

```powershell
python experiments/quota-citywide-20261126_PassB_A0-A1-A2.py --run-id quota-replay-01
```

该脚本逐项处理街道×设施任务，对每项任务执行A0、A1、A2。三个组由同一入口执行，没有单独选择某一组的参数；此阶段不产生A3的R0—R2闭环记录。

### 第三步：执行PassA完整协商与反馈

```powershell
python experiments/quota-citywide-20261126_PassA_A3_R0-R1-R2.py --run-id quota-replay-01
```

该脚本按相同范围执行A3，依据白名单切换LLM，内部依次组织R0、R1、R2。两条正式命令使用同一个新编号，以便后续配对；两阶段之间应保持数据库、规则与路网等环境一致。

PassA本身不依赖先读取新PassB结果才能启动；建议依次执行是为了批次组织与过程检查。不要同时运行两个重负载阶段。**不加`--dry-run`就会真实执行，无需再加`--execute`。**

### 参数、覆盖及中断处理

| 参数或行为 | 当前入口的实际支持范围 |
| --- | --- |
| `--run-id` | 新运行编号，最长80字符，仅含字母、数字、点、短横线和下划线；两阶段应一致 |
| 不传`--run-id` | 默认`quota-citywide-20261126-replay-YYYYMMDD`；同日重复运行同一阶段会遇到目录已存在 |
| 对应Pass目录已存在 | 拒绝覆盖，包括只保留部分结果的中断目录 |
| `--cap-mode`、`--streets` | 仅补齐旧manifest缺失信息；正式脚本已有模式和名单，不能用这两个参数覆盖 |
| `--resume`、`--limit`、`--llm-off`等 | 当前封装入口未开放，不要直接追加 |

中断后先保留部分记录并检查原因，再换新编号重跑。当前入口不支持断点续跑；不要仅删除status文件后继续写同一目录。原底层runner存在的参数不等于此处封装入口已经支持。

## 输出文件

以上示例将产生以下目录，不写回原`project/outputs/experiments/`：

```text
experiments/outputs/quota-replay-01/
  PassB/
    manifest.json
    status.jsonl
    results.jsonl
    results.csv
  PassA/
    manifest.json
    status.jsonl
    results.jsonl
    results.csv
    audit.jsonl
```

这是正常产生结果时的主要文件示意，具体文件是否出现取决于运行进度与分支，不能用示意目录替代完整性检查。

| 文件 | 含义 |
| --- | --- |
| manifest.json | run_id、phase、设施类型、街道名单、planned_combos、搜索参数、LLM配置及起止信息；先确认批次口径 |
| status.jsonl | 每行记录一项街道×设施任务的完成状态，检查completed和stage_status；唯一键为street_name与facility_type |
| results.jsonl | PassB按arm=A0/A1/A2区分，PassA按arm=A3_R0/A3_R1/A3_R2及round_id区分；字段随阶段、分支不同 |
| results.csv | runner直接导出的原始方案记录，包含点数、覆盖率、基尼、步行时间、违反量等字段；不是统计分析表 |
| audit.jsonl | PassA过程审计，回查规则、协商、容量假设、主体反馈与终选；嵌套audit中的negotiation_rounds、value_agent_reasoning、subject_agent_reasoning等为过程证据；PassB不保证存在 |

已将原正式批次上述直接输出复制到outputs/quota-citywide-20261126/。历史测试的原始输出在outputs/ego/原批次名/。这里只复制了原来实际存在的文件；部分测试没有results或audit，不补造缺失记录。新执行正式结果写入outputs/新编号/，历史脚本写入outputs/ego/新编号/。未复制市级筛选、合并复评、地图、统计底表或报告文件。

上段路径相对于`experiments`；正式与历史合计复制83个原始记录文件，约231MB。原编号目录保存历史副本，新编号保存重跑结果，不应混合统计。

PassA的街道级代表方案按`final_selection=true`提取，不能固定取R2或最后一行。点集保存在`selected`或`selected_json`，按具体文件字段读取。CSV空单元格不能自动填0，尤其是未搜索或不适用指标。

规模达标不建可能记录在`pool_out_no_new`或`policy_gate/no_build`等字段，空方案可能记录为`empty`。PassA某些`status=ok`记录仍属于本期不建分支，不能只凭ok判断为有效选址方案，也不要强求每项任务都有三轮记录。

## 完成状态与结果核对

真实命令退出后，在PowerShell中检查`$LASTEXITCODE`。非0时先查看控制台错误；退出码0也不能代替任务完整性检查。下面命令只读取结果、打印数量，不生成统计表。将第一行的编号改成实际编号：

```powershell
@'
from pathlib import Path
import json

run_id = 'quota-replay-01'
base = Path('experiments/outputs') / run_id
for phase in ('PassB', 'PassA'):
    folder = base / phase
    mp, sp = folder / 'manifest.json', folder / 'status.jsonl'
    if not mp.exists() or not sp.exists():
        print(phase, '缺少manifest或status，尚不能确认完成')
        continue
    manifest = json.loads(mp.read_text(encoding='utf-8-sig'))
    rows = [json.loads(s) for s in sp.read_text(encoding='utf-8-sig').splitlines() if s.strip()]
    keys = {(x['street_name'], x['facility_type']) for x in rows}
    completed = sum(x.get('completed') is True for x in rows)
    planned = manifest['planned_combos']
    print(phase, '计划=', planned, '记录=', len(rows), '唯一任务=', len(keys), '完成=', completed)
    print('任务状态完整=', len(rows) == len(keys) == completed == planned)
    print('finished_at=', manifest.get('finished_at', '未记录'))
'@ | python -X utf8 -
```

正式两阶段的计划任务数应分别为344。状态完整表示未发现状态缺项、重复或未完成，不表示344项都形成有效方案。之后仍应核对各组记录、终选标记、空方案、本期不建与失败说明。

历史正式批次分类参考为小学32项有效方案、13项空方案、127项本期不建；基层医疗分别为138、23、11。这些是历史结果，不是强制新运行必须满足的输入条件。结果不同时应检查数据、规则、容量假设、路网、代码与模型响应，不能修改输出去匹配历史数字。

本目录未运行市级筛选和统一复评，因此不能仅据这些原始记录判定报告中的市级点数、覆盖增量及全部统计结论已被复现。

## 历史测试的执行

详细批次、范围与LLM配置见`ego/README.md`。例如预览旧版小学PassA：

```powershell
python experiments/ego/wuhan-formal-a-pilot_PassA_A3_R0-R1-R2.py --run-id pilot-replay-01 --cap-mode fixed8 --dry-run
```

`fixed8`仅演示补齐参数的语法，不证明该批次的真实数量模式；应先查历史依据。旧manifest缺数量模式时必须提供`--cap-mode`；14项早期测试还缺街道名单，需用`--streets`补齐准确名单，数量应一致，不能扩大为全市。正式两个脚本无需补这些信息。

预览“待补信息”非空时不能真实执行。历史配置要求LLM但未保存白名单的批次，不能套用正式批次的六项白名单。信息确认后，去掉`--dry-run`才开始执行，输出在`experiments/outputs/ego/新编号/`下。

## 复现边界与常见问题

| 情况 | 检查与处理 |
| --- | --- |
| No module named ... | 确认Python解释器和原项目依赖环境，补齐缺失模块 |
| 数据库连接失败或街道不存在 | 检查POSTGIS_CONN、PostGIS、所需数据及172街道全名 |
| 模型鉴权、地址或模型标识报错 | 核对LLM_API_KEY、LLM_BASE_URL、模型支持和网络，不擅自关闭白名单 |
| 输出目录已存在 | 使用新run-id，不覆盖历史副本或中断记录 |
| dry-run通过但实际失败 | 预览只验证计划构造，不验证数据库、路网和模型服务 |
| 新结果与历史不同 | 核对未冻结的数据库、规则、代码、路网、依赖和模型响应，不把同种子等同于跨环境精确一致 |

本次README更新仅进行静态与命令预览核对，未连接数据库、调用模型或重新执行实验。

## 公共执行文件

_batch_runner.py负责读取各脚本内嵌的批次配置、设置参数和输出目录；_batch_engine.py来自原scripts/runners/run_ablation_panel.py。计算逻辑未改动，仅适配项目根目录深度，并去掉输出路径中多余的experiments层，使结果直接进入本目录的outputs。两份公共文件需与正式脚本一同保留。

本目录保存的是当前代码与已存manifest重建的执行入口，不冒充历史原始命令或当时的精确代码版本。旧批次未记录的参数须补齐；相同种子不保证在不同数据库、规则或LLM服务下得到完全相同结果。原scripts、outputs和final_outputs均未改动。

## 2026-12-15旧目录隔离验证与退役

原project/outputs与project/final_outputs均已删除，压缩备份保存在project/backups/20261215_outputs_retirement/outputs.zip与final_outputs.zip。两个压缩包通过CRC及逐文件SHA256检查，删除前再次核对隔离原目录与备份完全一致。

两个旧目录被移开且读取被拦截时，先完成13项实际验证（统计、图件、全市布局、粮道街医疗地图及关东小学A0—A2）。经用户明确授权，再将关东小学所需上下文发送到已配置的open.bigmodel.cn，A3实际执行完成，R0/R1/R2及唯一终选记录通过检查。共14项有效代表性验证通过；先前网络受限失败记录保留并标记为被已授权重试替代。模型核验日志仅记录主机、HTTP状态和响应情况，不保存密钥或请求正文。

这不是172街道×两类设施的全量重跑，也不表示当前外部模型必然复现历史数字。用于验证的单任务输出单独保存在experiments/outputs/independence-20261215，不能混入正式批次。

新入口已修复导入配置前的输出路径初始化，避免重新创建旧outputs。请使用experiments下的批次入口及results/draw编号入口；原scripts中固定读旧路径的旧命令不在本次新入口验证范围，需要追溯时从压缩包恢复到独立目录。

来源记录中的旧outputs/final_outputs路径仅是生成时来源，已在results/data/图表来源清单.json中补充对应压缩包成员与SHA256。新图表执行从experiments/outputs与results归档副本读取，不回读被删除的目录。验证日志与删除证据见backups/20261215_outputs_retirement/隔离验证结果.json及删除前核验.json。

## 2026-12-15原scripts目录已退役

已删除20个核验过的重复原脚本；10个补充实验/规则审计工具迁入experiments/ego；19个旧稿、旧图、旧归档及原共享依赖脚本保存到backups/20261215_scripts_retirement/unused_originals。原scripts目录已清空并移除。

13个数据导入与基础处理脚本已在data/preprocess。正式实验仍用experiments根目录入口，正式制图制表仍用results/draw编号入口和内部_source副本，不使用备份目录中的旧脚本。原始源文件路径仅保留作追溯，已在来源清单中登记对应压缩包。

10个迁入工具--help、25个正式入口预览及2个实际统计/绘图任务通过，未重跑实验、调用模型或写入数据库。完整去向与校验记录见backups/20261215_scripts_retirement/处置计划与记录.json。
