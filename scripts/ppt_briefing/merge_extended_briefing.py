from pathlib import Path
import runpy, copy, io
from pptx import Presentation
from pptx.util import Inches
from pptx.oxml.ns import qn

ROOT=Path(__file__).resolve().parents[2]
g=runpy.run_path(str(Path(__file__).with_name('build_project_briefing_7slides.py')))
P=g['P']; base=g['base']; text=g['text']; table=g['table']; band=g['band']; rect=g['rect']; notes=g['notes']; line=g['line']
N=g['N']; M=g['M']; PALE=g['PALE']

s=base(9,'指标代码与计算方法（1/3）','把覆盖、半径和出行指标落实为需求人口的加权计算','符号：pᵢ为需求人口，vᵢ为脆弱人口；dᵢ为最近设施路网距离；D为步行捕获阈值，R为政策半径')
table(s,.59,2.06,[2.6,2.0,4.8,2.75],['代码 / 含义','数学记号','计算方法','方向 / 注意事项'],[
 ['coverage_rate / coverage\n人口覆盖率','C = ΣpᵢIᵢ / P','Iᵢ = 1[dᵢ ≤ D]；P = Σpᵢ\n诊断字段coverage_rate；优化字段coverage','越大越好；[0,1]\n取现有+选中新增设施'],
 ['vulnerable_coverage\n脆弱群体覆盖','V = ΣvᵢIᵢ / Σvᵢ','医疗：<10岁 + ≥65岁\n教育：child整组；与适龄需求列区分','越大越好；[0,1]\n约束键min_vulnerable'],
 ['unmet_radius\n半径外未覆盖占比','Uᴿ = Σpᵢ1[dᵢ>R] / P','R来自服务半径条款；D来自步行阈值\nR和D分别记录，不能混为一个服务圈','越小越好；[0,1]\n约束键max_unmet_radius'],
 ['avg_travel_time_min\n平均出行指标','T；速度s=83.33m/min','诊断：Σpᵢmin(dᵢ,D)/(sP)\n优化：ΣpᵢIᵢdᵢ/(sP)，无覆盖为∞','越小越好；分钟\n两阶段未覆盖处理不同'],
 ],.89,12.7)
band(s,6.54,'口径提示','优化出行项未计未覆盖人口的时间惩罚；报告覆盖、未覆盖与出行三项，避免孤立解释T。',False,.45)
notes(s,'核对源码：network/matrix.py compute_coverage_from_matrix、optimization/evaluator.py EvalContext.evaluate、config.py vulnerable_col_for。诊断T未覆盖按D计时；优化T仅加总被覆盖单元但分母为总需求P，非被覆盖人口均值。极端未覆盖全部返回inf，落表时999仅为哨兵须单列。半径通道在optimizer中必须RADIUS_CHANNEL=1且NEGOTIATION_ROUNDS>0才解析radius_m；未启用时unmet_radius字段默认0不表示所有需求已达标。R如大于矩阵截止D则需扩展距离矩阵再作严谨审计。')

s=base(10,'指标代码与计算方法（2/3）','先计算服务机会可达性，再评价人口之间的可达差异','当前优化评估器以单位供给机会计算E2SFCA；真实设施容量另在居民仿真中参与配给')
for x,w,t,b in [(.61,3.65,'① 距离衰减','wᵢⱼ = exp[−2(dᵢⱼ / D)²]\ndᵢⱼ > D时，wᵢⱼ = 0'),(4.83,3.65,'② 供需比与机会可达性','rⱼ = 1 / max(Σpᵢwᵢⱼ, 1)\nAᵢ = Σⱼ rⱼwᵢⱼ'),(9.02,3.65,'③ 人口加权基尼','μ = ΣpᵢAᵢ / P\nG = ΣᵢΣₖpᵢpₖ|Aᵢ−Aₖ| / (2P²μ)')]:
 rect(s,x,2.04,w,1.52); text(s,x+.13,2.19,w-.26,.3,t,17,True,N); text(s,x+.13,2.7,w-.25,.68,b,14,c=M)
table(s,.59,3.99,[2.75,3.6,3.1,2.7],['代码 / 对象','含义与计算','进入模型的方式','解释边界'],[
 ['access_i（内部数组）\nAᵢ：单元可达性','供需竞争和高斯距离衰减共同作用\n并非二值覆盖，也非设施容量总数','用于生成accessibility_gini\n不是当前独立输出目标列','当前每设施供给权重为1\n不解释为实际获得学位/床位'],
 ['accessibility_gini\nG：人口加权可达性基尼','按pᵢ加权的两两可达差绝对值\n实现为排序法，复杂度O(n log n)','优化目标min G\n协商上界max_gini','越小越均衡；全零A时\n代码返回0，须标注不可达'],
 ],.77,12.6)
band(s,6.57,'术语区分','E2SFCA机会可达性Aᵢ用于分布评价；effective_coverage是容量配给后的服务满足率。',True,.43)
notes(s,'计算依据：metrics/kernels.py weighted_gini、distance_decay；optimization/evaluator.py。P=sum p_i；A_i为内部access_i，没有独立EvalResult.accessibility字段。实际供给比例1/max(demand_j,1)；通用E2SFCA可写cap_j/需求，但当前优化内核cap_j=1，不可把该处宣称为实测容量。全零可达性G=0为退化返回，不能作公平改善证据。人群总量≤0等边界处理另行标注。')

s=base(11,'指标代码与计算方法（3/3）','用容量配给计算有效服务，并区分综合诊断与韧性指标','居民仿真：πᵢⱼ = wᵢⱼ/Σⱼwᵢⱼ；设施负荷Lⱼ=Σpᵢπᵢⱼ；配给份额qⱼ=min(1,Sⱼ/Lⱼ)')
table(s,.59,2.04,[3.05,5.85,3.25],['代码 / 指标','计算方法（零分母等边界由程序处理）','用途 / 方向'],[
 ['effective_coverage\n有效覆盖E','zᵢ = Σⱼπᵢⱼqⱼ；E = Σpᵢzᵢ / P\nSⱼ为设施容量；不可达需求zᵢ=0','R1替代二值覆盖目标\n越大越好'],
 ['overflow_ratio\n容量溢出O','O = Σⱼ max(0,Lⱼ−Sⱼ) / P\n不包含“无可达设施”的全部空间未服务需求','R1惩罚；R2触发O>1%\n越小越好'],
 ['avg_assigned_travel_min\n仿真出行Tsim','Ps=Σpᵢzᵢ；d̄ᵢ=Σⱼπᵢⱼdᵢⱼ\nTsim=Σpᵢzᵢd̄ᵢ/(sPs)+(D/s)(P−Ps)/Ps','出行+未服务惩罚项\nPs=0时返回D/s'],
 ['cdi_4d / scale_gap\n综合诊断 / 规模缺口','CDI=0.50gC+0.30gG+0.20gV\ngC=[C*−C]₊；gG=[G−G*]₊；gV=[V*−V]₊\n教育规模缺口=[需求学位−假设供给学位]₊/需求学位','*为规则阈值；[a]₊=max(0,a)\n规模与底线分别报告\n底线违规另触发critical'],
 ['resilience_pair_share\nsingle_point_max_loss','至少2设施可达的人口占比；\n逐一移除设施后的最大覆盖损失','前者↑、后者↓\n方法学扩展、辅助比较'],
 ],.75,11.8)
band(s,6.64,'量纲','比例字段统一为0–1；Δ×100为百分点pp；不得将相对提升百分比与百分点混写。',False,.4)
notes(s,'源码：simulation/resident_agent.py simulate；diagnosis/engine.py；config.CDI_BASE_WEIGHTS；loop/closed_loop.py resilience_metrics。gC=max(0,Cstd−C)，gG=max(0,G−Gstd)且无有效可达时置0，gV=max(0,Vstd−V)。教育scale_gap=max(0,(required_seats−actual_seats)/required_seats)，required_seats=适龄需求×千人指标/1000；实际容量目前以每设施方法学容量×本地设施数估计。医疗scale_gap基于单设施服务人口超过标准的相对超额。CDI不含scale_gap或底线分量，overall严重度另行处理。仿真出行公式直接据实现，第二项分母Ps导致其不等于按总人口平均出行；跨阶段比较需单独说明。')

s=base(15,'消融设计：定位变量作用环节','逐项增加技术模块，避免把多个开关的效果混作单一贡献','新增待执行设计：同一街道×设施类型配对；固定数据、候选池、路网矩阵、容量和seed，只切换表内因素')
table(s,.59,2.05,[.7,2.45,1.25,1.4,1.2,1.2,3.95],['实验臂','搜索器','规则','协商轮次','诊断感知','半径/LLM','相邻比较要回答的问题'],[
 ['B0','Greedy','无','0','关','关 / 关','B0→B1：覆盖贪心改为多目标搜索'],
 ['B1','NSGA-II','无','0','关','关 / 关','B1→B2：加入规则约束+规则选核'],
 ['B2','Rules+NSGA-II','有','0','关','关 / 关','B2→B3：静态界改为多轮协商'],
 ['B3','Rules+NSGA-II','有','3','关','关 / 关','B3→B4：加入诊断感知调制'],
 ['B4','Rules+NSGA-II','有','3','开','关 / 关','B4→B5：只增加政策半径通道'],
 ['B5','Rules+NSGA-II','有','3','开','开 / 关','B5→B6：只增加受校验LLM提案'],
 ['B6','Rules+NSGA-II','有','3','开','开 / 开','完整主方法；记录提案接纳/回退'],
 ],.47,11.8)
text(s,.7,6.02,11.9,.56,'每对报告：Δ覆盖 / Δ基尼 / Δ有效覆盖 / Δ新增数；同时报告约束违反量、半径未覆盖、耗时与审计完整率。',13.5,c=M)
band(s,6.66,'可执行条件','半径与LLM实际消费均依赖协商轮次>0；B1→B2检验“规则模块整体”，不声称只检验单一硬约束。',True,.36)
notes(s,'此7臂为澄清机制后的新增建议实验，不代表已经执行。NEGOTIATION_ROUNDS、DIAGNOSTIC_AGENTS、RADIUS_CHANNEL、LLM_IN_LOOP为实际代码开关；规则轴由调用nsga2_select时是否提供constraints区分；Greedy为greedy_select。当前optimizer.py只在ROUNDS>0时解析半径和LLM，原设计M2若ROUNDS=0，即使开半径与LLM也不实际消费，故不沿用“同开”描述。B2→B4对应已完成的gen1配置束，不能单独归因于协商或诊断感知；B4→B5对应已完成gen2半径通道增量。比较固定同Greedy探针、候选排序、政策版本、seed和复盘记忆快照。LLM比较冻结模型、温度、提示词和条款包，缓存提案，记录失败回退，避免把服务波动当技术收益；拟追加多种子配对验证，不提供虚构显著性。')

s=base(16,'消融设计：闭环反馈与证据状态','区分目标函数变化、候选扩充与数量上限放宽','R0→R1检验居民分配目标；R2同时改变候选和上限，应补充2×2实验以分离两类贡献')
table(s,.59,2.05,[1.4,2.2,2.05,6.5],['闭环实验臂','评价目标','候选池 / 新增上限','变量变化与解释'],[
 ['S0 = R0','二值覆盖','原候选 / 8','规则与优化参数固定；记录居民仿真指标作为对照'],
 ['S1 = R1','有效覆盖−溢出惩罚','原候选 / 8','相对S0只切换仿真适应度，检验居民分配反馈整体'],
 ['S2a（新增）','同S1','扩充候选 / 8','相对S1只增加超载反馈候选，检验“补点在哪里”'],
 ['S2b（新增）','同S1','原候选 / 10','相对S1只放宽新增数，检验数量/资源上限贡献'],
 ['S2c = R2','同S1','扩充候选 / 10','完整R2；与S2a/S2b对照，分析候选×上限交互'],
 ],.6,12.5)
text(s,.68,5.89,5.6,.67,'规划者固定方案集，对照专家排序；\n评价排序一致性、理由溯源与推荐可行性。',12.5,c=M)
text(s,6.75,5.89,5.95,.67,'已完成：gen1配置束对比、半径通道增量。\n待执行：B3单独协商、B6在环LLM、R2的2×2拆分。',12.5,c=M)
band(s,6.66,'公平比较','先用固定S1确定溢出>1%的触发样本，再对同一批样本做2×2试验；未触发者单列。',True,.36)
notes(s,'R0/R1/R2是现有闭环阶段；S2a/S2b为新建议，不称为现成运行产物。2×2候选变量：原候选/超载反馈扩充候选；数量变量8/10。各臂重用同一个R1确定的超载位置与补点池，避免选择偏差。约束、容量与有效覆盖适应度固定。S0→S1同时替换覆盖目标、出行定义并引入overflow惩罚，是居民仿真反馈模块整体消融，若需归因某一函数还需更细子消融。规划者现为四维综合评分top-3而非严格Pareto排序；因此不能把排序模块独立声称为覆盖提升机制。')

# Clarify the old E3 summary to match the expanded design.
t=P.slides[6].shapes
for sh in t:
 if sh.has_table:
  tb=sh.table
  tb.cell(1,1).text='24组合 × 7臂（新设计）\nB0贪心至B6完整方法'
  tb.cell(1,2).text='规则、协商、诊断感知、\n半径、LLM逐项对照；\n记录指标与约束审计'
  tb.cell(2,1).text='12组合 + 4典型案例\nS0/S1及R2的2×2拆分'
  for ri,ci in [(1,1),(1,2),(2,1)]:
   for pp in tb.cell(ri,ci).text_frame.paragraphs:
    for r in pp.runs:
     r.font.name='Microsoft YaHei'; r.font.size=g['Pt'](12.4); r.font.color.rgb=g['rgb'](g['TXT'])

dest=Presentation(str(g['REF']))
for sh in dest.slides[0].shapes:
 if sh.has_text_frame and Inches(.7)<sh.top<Inches(1.4):
  runs=[r for pp in sh.text_frame.paragraphs for r in pp.runs]
  if runs:
   runs[0].text='从政策证据到可执行的空间规则'
   for r in runs[1:]: r.text=''
 if sh.has_text_frame and Inches(1.4)<sh.top<Inches(1.9):
  runs=[r for pp in sh.text_frame.paragraphs for r in pp.runs]
  if runs:
   runs[0].text='一种面向公共服务设施布局优化的政策规则提取与空间计算绑定方法'
   for r in runs[1:]: r.text=''
for n,sl in enumerate(dest.slides):
 # Unify source footer while preserving the five policy slides and quantitative evidence.
 for sh in sl.shapes:
  if sh.has_text_frame and sh.top>Inches(7.12) and sh.left<Inches(11):
   if '公共服务' in sh.text or '/' in sh.text:
    for pp in sh.text_frame.paragraphs:
     for r in pp.runs: r.text='政策规则—品质诊断—多智能体协同优化  /  项目技术与实验汇报'

def clone_slide(src):
 dst=dest.slides.add_slide(dest.slide_layouts[0])
 for ph in list(dst.shapes): dst.shapes._spTree.remove(ph._element)
 remap={}
 for rel in src.part.rels.values():
  if rel.reltype.endswith('/image'):
   part,rid=dst.part.get_or_add_image_part(io.BytesIO(rel.target_part.blob)); remap[rel.rId]=rid
  elif rel.reltype.endswith('/hyperlink'):
   remap[rel.rId]=dst.part.relate_to(rel.target_ref,rel.reltype,True)
 for sh in src.shapes:
  el=copy.deepcopy(sh.element)
  for item in el.iter():
   for key in [qn('r:embed'),qn('r:link'),qn('r:id')]:
    if item.get(key) in remap: item.set(key,remap[item.get(key)])
  dst.shapes._spTree.insert_element_before(el,'p:extLst')
 nt=src.notes_slide.notes_text_frame
 if nt: notes(dst,nt.text)
 return dst

order=[0,1,2,7,8,9,3,4,5,10,11,6]
for j in order: clone_slide(P.slides[j])
for i,sl in enumerate(dest.slides,1):
 for sh in sl.shapes:
  if sh.has_text_frame and sh.left>Inches(12) and sh.top>Inches(7.1):
   for pp in sh.text_frame.paragraphs:
    for r in pp.runs: r.text=str(i)
  if sh.has_text_frame and sh.left<Inches(1) and sh.top<Inches(.7) and ' / ' in sh.text:
   for pp in sh.text_frame.paragraphs:
    if pp.runs: pp.runs[0].text=f'{i:02d}  /  '+sh.text.split(' / ',1)[-1].strip()
    for r in list(pp.runs)[1:]: r.text=''
  if sh.has_text_frame and sh.top>Inches(7.12) and sh.left<Inches(11) and '/' in sh.text:
   runs=[r for pp in sh.text_frame.paragraphs for r in pp.runs]
   if runs:
    runs[0].text='政策规则—品质诊断—多智能体协同优化  /  项目技术与实验汇报'
    for r in runs[1:]: r.text=''

out=ROOT/'report'/'项目技术与实验_合并扩展汇报'
out.mkdir(exist_ok=True)
path=out/'政策规则与多智能体空间优化_合并扩展学术汇报.pptx'
dest.save(path)
print(path)
print('SLIDES',len(dest.slides))
