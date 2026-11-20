from pathlib import Path
import runpy, json
from pptx import Presentation
from pptx.util import Inches, Pt

ROOT=Path(__file__).resolve().parents[1]
h=runpy.run_path(str(Path(__file__).with_name('build_project_briefing_7slides.py')))
old=ROOT/'report'/'项目技术与实验_合并扩展汇报'/'政策规则与多智能体空间优化_合并扩展学术汇报.pptx'
p=Presentation(old)
for fn in ['base','text','table','band','fig','notes','line','rect']:
 h[fn].__globals__['P']=p
base,text,table,band,fig,notes,line,rect=[h[n] for n in ['base','text','table','band','fig','notes','line','rect']]
N,M,TXT=h['N'],h['M'],h['TXT']
replacements={}
def record(idx,s,note):
 replacements[idx]=len(p.slides)-1
 notes(s,note)

# Replace the vague framework list with a concrete metric inventory.
s=base(8,'四维指标清单','先明确评价什么：指标名称、字段、单位和模型作用','C=人口覆盖率；G=可达性基尼；V=脆弱群体覆盖率；T=平均出行指标——四个字母贯穿后续优化目标')
table(s,.59,2.03,[1.3,4.0,3.65,3.2],['评价维度','具体指标（中文名称与单位）','代码 / 输出字段','进入模型的方式'],[
 ['底线管控','现状服务人口超限违规数［处］\n候选点越界 / 间距不足［通过或剔除］','bottomline_count\noutside_boundary\nmin_separation_existing / peer','违规影响严重度判定\n候选先做边界与间距筛选\n其他禁限建条件待数据补齐'],
 ['规模总量','现状设施数［处］、千人设施数［处/千人］\n教育学位缺口率［比例］\n医疗单设施服务人口［人/处］','facility_count\nfacility_density_per_1k\nscale_gap / pop_per_facility','规模缺口单独报告\n新增上限n_new≤8\n设施容量进入服务分配'],
 ['支撑能力','C 人口覆盖率［比例］；T 出行［分钟］\nUᴿ 政策半径外未覆盖人口占比［比例］\nE 容量配给后的有效覆盖率［比例］','coverage_rate / coverage\navg_travel_time_min\nunmet_radius / effective_coverage','C↑、T↓为优化目标\nUᴿ进入半径约束\nR1用E替换C重搜'],
 ['空间品质','G 人口加权可达性基尼［0–1］\nV 脆弱群体覆盖率［比例］\n多设施可达占比、单点失效损失［比例］','accessibility_gini\nvulnerable_coverage\nresilience_pair_share\nsingle_point_max_loss','G↓、V↑为优化目标\n后两项为韧性辅助评价\n韧性不作为当前四目标之一'],
 ],.86,12)
band(s,6.56,'阅读顺序','本页列指标 → 后三页说明计算依据 → 算法页使用max[C,−G,V,−T]；比例×100后显示为%。',True,.45)
record(7,s,'依据实际输出字段：diagnosis/engine.py、optimization/evaluator.py、simulation/resident_agent.py、loop/closed_loop.py、optimization/candidates.py。pop_per_facility为规模诊断headline，记录于scale_detail，不是顶层CSV独立字段。outside_boundary/min_separation_existing/min_separation_peer为候选过滤原因，不是连续评价指标。当前底线违规诊断主要由医疗单设施服务人口>10万触发，不得把全面空间叠置冲突审查宣称为已完成。当前RuleConstraints.violation含C/G/V/U_R，不含T，T上限目前被解析记录，未进入该约束违反量。')

# Retain the verified mathematics, but define scope and denominators directly.
for sh in p.slides[8].shapes:
 if sh.has_text_frame and '符号：' in sh.text:
  tf=sh.text_frame; tf.paragraphs[0].runs[0].text='P=Σpᵢ；pᵢ为需求人口，vᵢ为脆弱人口；dᵢ为最近路网距离；D为步行阈值，R为政策服务半径'

# Add symbols to the existing algorithm visual before it is used.
for sh in p.slides[11].shapes:
 if sh.has_text_frame:
  val=sh.text
  if val.startswith('主方法Rules'):
   sh.text_frame.paragraphs[0].runs[0].text='C覆盖率↑、G基尼↓、V脆弱覆盖↑、T出行↓；保持数据、候选、路网与随机种子一致，再比较搜索方案'
  if 'max 覆盖 / 脆弱覆盖' in val:
   vals=['max C覆盖 / V脆弱覆盖','min G基尼 / T出行','同一路网矩阵核算']
   for pp,v in zip(sh.text_frame.paragraphs,vals): pp.runs[0].text=v
  if '约束：1 ≤' in val:
   sh.text_frame.paragraphs[0].runs[0].text='目标：max [C(x), −G(x), V(x), −T(x)]       数量上限8；规则违反量由C/G/V/Uᴿ计算'
  if '可行解优先；' in val:
   vals=['可行解优先；不可行解比较C/G/V/Uᴿ违反量；','T当前作为目标与审查值，不进入该违反量。']
   for pp,v in zip(sh.text_frame.paragraphs,vals): pp.runs[0].text=v

# Agent page explains the same letters, rather than introducing another notation.
for sh in p.slides[12].shapes:
 if sh.has_text_frame and sh.top>Inches(1.3) and sh.top<Inches(1.9):
  sh.text_frame.paragraphs[0].runs[0].text='协商载体：覆盖C下界、半径Uᴿ上界、均衡G上界、脆弱V下界；T与数量上限不参与软目标让步'
 if sh.has_text_frame and sh.text.startswith('最多3轮'):
  sh.text_frame.paragraphs[0].runs[0].text='当前执行：数量修复、边界与间距过滤；T上限未接入违反量；容量用于诊断和仿真。'
 if sh.has_text_frame and sh.text=='协商参数':
  sh.text_frame.paragraphs[0].runs[0].text='执行范围'
notes(p.slides[12],'agents4d/negotiation.py：实际协商载体coverage/accessibility_gini/vulnerable及启用时max_unmet_radius。C/G/V是四目标的三个；T是第四目标但不参与软目标让步。图为四维框架示意，底线/规模仍应核验具体实施：N_NEW_CAP由repair执行，T阈值虽解析但未进入RuleConstraints.violation；千人学位未作为独立决策变量被优化。不可用图中“硬约束”概括所有项目书底线已执行。')

# LLM is its own page: invocation, validation and current evidence.
s=base(14,'LLM接入位置与证据','LLM提出可核验的约束建议，规则与空间计算仍由程序执行','optimizer.py负责提案入环；llm_proposer.py负责JSON解析、指标白名单、规则编号存在性与区间检查')
for i,(title,body) in enumerate([
 ('输入依据','条款原文与真实规则ID\n现状诊断、Greedy可达探针\n各指标允许协商的数值区间'),
 ('提案与校验','模型输出metric / value / rule_id\n校验器接纳或拒绝提案\n接纳提案仅改变协商初始界'),
 ('执行与审计','经协商合成RuleConstraints\n由NSGA-II和路网评估器执行\n保存接纳、拒绝和条款依据'),
 ]):
  x=.61+i*4.18; rect(s,x,2.11,3.77,2.02); text(s,x+.15,2.26,3.47,.34,title,19,True,N); text(s,x+.15,2.84,3.47,1.17,body,14,c=M)
text(s,.69,4.57,5.8,.35,'两种调用模式由配置明确区分',18,True,N)
text(s,.69,5.08,5.65,1.0,'可选模式：调用失败后返回空提案。\n必需模式：有效provider调用失败会抛错；\n跑批需中止并按检查点恢复。',14,c=M)
line(s,6.65,4.52,0,1.55)
text(s,7.02,4.57,5.3,.35,'现有证据属于单案例冒烟审核',18,True,N)
text(s,7.02,5.08,5.55,1.0,'蔡店中学：3条提案被接纳；龙泉医疗：0条。\n被接纳≠政策语义正确，需复核条款适配。\n尚不能据此宣称全市LLM提升优化性能。',14,c=M)
band(s,6.61,'接线条件','LLM_IN_LOOP=1且NEGOTIATION_ROUNDS>0；“必需模式”不等于每行都有非空、有效提案。',True,.4)
llm_index=len(p.slides)-1
notes(s,'源码agents4d/llm_proposer.py propose_constraints(required=...)及validate_proposals，optimization/optimizer.py。必需模式有效provider下异常抛出，但合法JSON的空proposals仍可返回[]，或所有提案被拒绝，故不宣称“所有主栈结果都有有效提案”。现有outputs/llm_loop_review.md中蔡店coverage引用毛入园率条款、gini引用15分钟生活圈条款，编号存在不代表目标指标语义匹配；本页直说需复核。主批次数据不可由该冒烟审核推断LLM有效。问答nl/llm_enhancer只润色，不能改数字或编号。')

# Correct the diagram caption to describe the actual closed-loop implementation.
for sh in p.slides[13].shapes:
 if sh.has_text_frame and Inches(1.3)<sh.top<Inches(1.9):
  sh.text_frame.paragraphs[0].runs[0].text='R0规则选址；R1用有效覆盖E与分配出行重搜；R1溢出>1%且有补候选时，R2扩候选并放宽上限'
 if sh.has_text_frame and sh.text.startswith('R0/R1/R2点位'):
  sh.text_frame.paragraphs[0].runs[0].text='当前闭环未透传optimizer中的半径上下文与LLM提案；完整主栈闭环仍需接线并重新验证。'
 if sh.has_text_frame and sh.text=='闭环输出':
  sh.text_frame.paragraphs[0].runs[0].text='当前接线'
notes(p.slides[13],'以loop/closed_loop.py实际为准：run_loop直接构建ctx并merge规则，多轮协商调用未传radius_ctx或external_proposals。R1的_objectives_sim用effective_coverage替换coverage、avg_assigned_travel_min替换T；_sim_fitness用于选择规则缺口与overflow权衡。R2ctx2也未透传radius_m，仿真违反量调用只传C/G/V。因此旧表述“完整半径+LLM主栈下的闭环结果”证据不成立。此处展示的是实际已有的规则—仿真闭环，而非额外声称接线已完成。')

# Replace generic labels with explicit pairwise comparisons and the changed variable.
s=base(16,'实验一：分别检验搜索、规则与智能体模块','每组对照只回答一个问题，并列出改变与固定的条件','配对单位为同一街道×设施类型；数据版本、候选点、路网矩阵、容量、复盘记忆快照与seed固定')
table(s,.59,2.03,[1.85,4.4,3.25,2.65],['检验对象','对照方案 → 处理方案','唯一新增因素 / 固定条件','报告哪些结果'],[
 ['多目标搜索','覆盖贪心 → 无规则NSGA-II','只换搜索器；均无规则\n共用候选池、数量上限和评估器','C / G / V / T、耗时\n新增点位数与点位差异'],
 ['规则模块','无规则NSGA-II → 静态规则NSGA-II','加约束占优+规则加权选解\n协商、半径和LLM均关闭','规则违反量、C的变化\n可行方案比例、规则溯源'],
 ['多轮协商','静态规则界 → 3轮协商界','诊断感知关闭，半径关闭\nLLM关闭；只改变界值协商','最终约束界、收敛轨迹\n变化方案数、ΔC / ΔG'],
 ['诊断感知','3轮机械协商 → 3轮诊断感知协商','加入严重度、缺口与记忆调制\n规则、轮数、半径和LLM固定','让步速度与底线变化\n按critical/high分层比较'],
 ['政策半径','诊断感知协商 → 再加入半径通道','轮数=3、诊断感知开\n只改变radius_ctx与Uᴿ约束','半径未覆盖Uᴿ与ΔC\n点位变化及新增数'],
 ['LLM提案','上述确定性主方法 → 再加入LLM提案','其余开关相同；冻结模型/提示\n校验空提案、拒绝与回退状态','接纳率、规则适配审核\n指标增量、耗时、失败率'],
 ],.62,12)
band(s,6.59,'证据状态','规则对照、首版协商组合对照和半径增量已有产物；协商/诊断感知单独拆分及LLM性能待验证。',True,.42)
record(14,s,'当前compare有规则方法与无规则方法，是约束+加权选择整体模块实验，不是硬约束单因素实验。旧gen1同时开启NEGOTIATION_ROUNDS=3和DIAGNOSTIC_AGENTS=1，不能声称两者贡献已分开。半径只在ROUNDS>0下消费。报告指标统一在共同规则尺度和共同D/R审计（不以各自松弛后的界简单算合规率）。LLM提案和条款语义复核需单列；建议重复种子作配对分布但不伪造显著性。以上表是变量清单，不以B/S等额外编号增加理解负担。')

s=base(17,'实验二：居民分配目标与设施反馈','R0→R1检验仿真目标，R2拆分候选扩充与数量上限放宽','R表示闭环轮次（round）：R0规则基线；R1仿真目标重搜；R2超载触发的候选与数量反馈')
table(s,.59,2.04,[2.1,3.45,3.55,3.05],['检验内容','对照条件','处理条件','如何解释'],[
 ['居民分配目标\nR0 → R1','原候选；新增上限8\n目标：C、−G、V、−T','候选/上限固定；目标改为\nE、−G、V、−Tsim；加入溢出惩罚','检验仿真反馈模块整体\n报告ΔE、Δ溢出、Δ韧性'],
 ['只补候选\n新增待执行对照','固定R1结果与超载区域\n原候选；新增上限8','加入同批超载反馈候选\n新增上限仍为8','回答：点位放得更好\n是否在同样上限下受益'],
 ['只放宽上限\n新增待执行对照','固定R1结果与超载区域\n原候选；新增上限8','保留原候选\n新增上限从8改为10','回答：允许增建设施\n本身带来多少改善'],
 ['完整容量反馈\n当前R2组合操作','上述“只补候选”或\n“只放宽上限”方案','扩候选 + 新增上限10\n构成候选×上限的2×2对照','比较两因素主效应与交互\n未触发或无候选者单列'],
 ['规划者排序\n不改变方案点位','固定R0/R1/R2方案集\n邀请专家独立排序','规划者按四维综合分排序\n输出规则引用与推荐理由','评价排序一致性、依据\n完整性和推荐可行性'],
 ],.75,12)
band(s,6.66,'同批比较','先用同一个R1确定溢出>1%的触发街道，再运行2×2对照；不能让各组自行筛选不同样本。',True,.36)
record(15,s,'R0/R1/R2对应run_loop的round_id。没有S变量。R1目标和终选标量均按实际代码描述，不能把其仅说成E2SFCA单一算法效应。R2现行实现扩候选和cap8→10一起变化；新增2×2试验未执行，不能复用旧数据证明独立主效应。规划者通过simulation/planner_agent.py综合加权分而非严格Pareto排序。应先完成半径/LLM上下文向run_loop的传递，再开展“完整主方法闭环”对照。')

s=base(18,'已完成实验：政策半径通道的独立增量','仅增加半径通道，325/585个选址方案改变','2026-11-19全市验证：同一585个有候选结果的街道×类型组合；与2026-11-15首版协商配置配对对照')
table(s,.59,2.06,[2.5,4.25,3.8,1.6],['对照配置','保持相同的设置','改变的变量','样本数'],[
 ['首版协商（11月15日）','NSGA-II 40×60；协商3轮\n诊断感知开启；LLM不参与数值跑批','半径通道关闭\n没有Uᴿ协商上界','585'],
 ['增加半径（11月19日）','同数据/候选/路网/seed\n同诊断感知与新增上限8','半径通道开启\n加入政策R与Uᴿ约束','585'],
 ],.79,13)
text(s,.69,4.85,5.65,.38,'相对首版协商：55.6%的方案改变',18,True,N)
text(s,.69,5.42,5.65,.61,'325 / 585',29,True,N)
text(s,.69,6.04,5.65,.32,'固定其余开关；只改变政策半径通道。',13,c=M)
line(s,6.65,4.78,0,1.53)
text(s,7.0,4.85,5.5,.38,'325个变化组合：覆盖收益与损失',18,True,N)
text(s,7.0,5.42,5.55,.9,'覆盖提升>1pp：132个；下降>1pp：48个\n|ΔC|≤1pp：145个；均值+4.34pp，中位数0\n最大提升+43.8pp，最大下降−11.1pp。',14,c=M)
band(s,6.64,'参照说明','本页收益均相对首版协商；历史“6/585→327/585”相对静态规则基线，是另一种参照。',True,.38)
record(16,s,'数据：experiments/run_20261115_baseline/optimization/street_optimization_v2.csv、run_20261115_agents对应CSV、run_20261119_radius对应CSV；ablation_20261115.md表H\'。327相对静态baseline变化，gen1相对baseline6变化；gen2-vs-gen1为325变化（并非327-6=321）。gen1六处均保留不丢失，部分其中还继续变化，须按配对键计算。覆盖133/48/146及均值+4.40pp是327组gen2-vs-static的分布，不是327组gen2-vs-gen1，更不是全市585组平均。旧概括“按规则协商闭环三层消融”去掉，用本页明确处理变量和参照结果。')

# Keep the five policy-extraction slides and the global/data pages; replace the
# requested pages and insert the LLM page. Renumber in one pass.
old_ids=list(p.slides._sldIdLst)
order=[replacements.get(i,i) for i in range(17)]
order.insert(13,llm_index)
chosen=[old_ids[i] for i in order]
for sid in list(p.slides._sldIdLst): p.slides._sldIdLst.remove(sid)
for sid in chosen: p.slides._sldIdLst.append(sid)
for num,sl in enumerate(p.slides,1):
 for sh in sl.shapes:
  if not sh.has_text_frame: continue
  if sh.top<Inches(.7) and ' / ' in sh.text:
   runs=[r for pp in sh.text_frame.paragraphs for r in pp.runs]
   val=f'{num:02d}  /  '+sh.text.split(' / ',1)[-1].strip()
   if runs:
    runs[0].text=val
    for r in runs[1:]:r.text=''
  if sh.top>Inches(7.1) and sh.left>Inches(12):
   for pp in sh.text_frame.paragraphs:
    for r in pp.runs:r.text=str(num)
  if sh.top>Inches(7.12) and sh.left<Inches(11) and '/' in sh.text:
   runs=[r for pp in sh.text_frame.paragraphs for r in pp.runs]
   if runs:
    runs[0].text='政策规则—品质诊断—多智能体协同优化  /  项目技术与实验汇报'
    for r in runs[1:]:r.text=''

OUT=ROOT/'report'/'项目技术与实验_内容核对修订版'
OUT.mkdir(exist_ok=True)
path=OUT/'政策规则与多智能体空间优化_内容核对修订版.pptx'
p.save(path)
print(path); print('slides',len(p.slides))
