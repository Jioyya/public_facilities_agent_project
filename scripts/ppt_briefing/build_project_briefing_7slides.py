from pathlib import Path
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
from PIL import Image

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'report'/'多智能体技术与实验_七页学术汇报'
OUT.mkdir(exist_ok=True)
REF=Path(r'E:\py_dataprocess\medical\trade_off\patent_application\output\20261120_专利五页汇报\政策规则提取专利_五页学术汇报.pptx')
P=Presentation(str(REF))
for sid in list(P.slides._sldIdLst):
    P.part.drop_rel(sid.rId); P.slides._sldIdLst.remove(sid)
N='173F68'; TXT='253C53'; M='5D7189'; L='C8D6E5'; PALE='F2F5FA'; WHITE='FFFFFF'; BLUE='6A89A9'
def rgb(c): return RGBColor.from_string(c)
def text(s,x,y,w,h,t,sz=16,b=False,c=TXT,align=PP_ALIGN.LEFT):
    q=s.shapes.add_textbox(Inches(x),Inches(y),Inches(w),Inches(h)); tf=q.text_frame
    tf.margin_left=tf.margin_right=Inches(.01); tf.margin_top=tf.margin_bottom=Inches(.015)
    tf.word_wrap=True
    for i,ln in enumerate(t.split('\n')):
        p=tf.paragraphs[0] if i==0 else tf.add_paragraph(); p.alignment=align
        p.space_after=Pt(5); p.space_before=Pt(0)
        r=p.add_run(); r.text=ln; r.font.name='Microsoft YaHei'; r.font.size=Pt(sz); r.font.bold=b; r.font.color.rgb=rgb(c)
    return q
def rect(s,x,y,w,h,c=PALE):
    q=s.shapes.add_shape(MSO_SHAPE.RECTANGLE,Inches(x),Inches(y),Inches(w),Inches(h)); q.fill.solid(); q.fill.fore_color.rgb=rgb(c); q.line.fill.background(); return q
def line(s,x,y,w=0,h=0,c=L):
    q=s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT,Inches(x),Inches(y),Inches(x+w),Inches(y+h)); q.line.color.rgb=rgb(c); q.line.width=Pt(.8)
def base(num,tag,title,sub):
    s=P.slides.add_slide(P.slide_layouts[0]); s.background.fill.solid(); s.background.fill.fore_color.rgb=rgb(WHITE)
    text(s,.57,.34,12,.28,f'{num:02d}  /  {tag}',11,c=M)
    text(s,.57,.77,12.2,.55,title,27,True,N)
    text(s,.59,1.44,12.13,.42,sub,15.2,c=M)
    line(s,.57,7.12,12.19)
    text(s,.58,7.2,11.6,.17,'公共服务设施品质诊断与协同优化  /  技术体系与实验设计',8,c=M)
    text(s,12.4,7.18,.32,.22,str(num),9,c=M,align=PP_ALIGN.RIGHT)
    return s
def band(s,y,label,body,dark=False,h=.5):
    rect(s,.58,y,12.16,h,N if dark else PALE)
    text(s,.75,y+.09,1.42,h-.12,label,13.5,True,WHITE if dark else N)
    text(s,2.2,y+.09,10.3,h-.12,body,13.5,c=WHITE if dark else M)
def table(s,x,y,widths,headers,rows,rowh=.74,sz=13):
    tab=s.shapes.add_table(len(rows)+1,len(headers), Inches(x),Inches(y), Inches(sum(widths)),Inches(rowh*(len(rows)+1))).table
    for j,w in enumerate(widths): tab.columns[j].width=Inches(w)
    for i,row in enumerate([headers]+rows):
        tab.rows[i].height=Inches(rowh)
        for j,value in enumerate(row):
            cell=tab.cell(i,j); cell.fill.solid(); cell.fill.fore_color.rgb=rgb(PALE if i%2==0 else WHITE)
            cell.margin_left=Inches(.12); cell.margin_right=Inches(.1); cell.margin_top=Inches(.08); cell.margin_bottom=Inches(.04)
            cell.vertical_anchor=MSO_ANCHOR.MIDDLE
            p=cell.text_frame.paragraphs[0]; p.text=value
            for r in p.runs:
                r.font.name='Microsoft YaHei'; r.font.size=Pt(sz if i else sz-.3); r.font.bold=(i==0 or j==0); r.font.color.rgb=rgb(N if i==0 or j==0 else TXT)
    return tab
def fig(s,name,box=(.64,1.97,12.05,4.72)):
    src=ROOT/'report'/'技术路线图组_20261120'/f'{name}.png'
    im=Image.open(src); w,h=im.size
    # Preserve all diagram content while removing its duplicate title and source footer.
    crop=im.crop((int(w*.015),int(h*110/960),int(w*.985),int(h*903/960)))
    dst=OUT/f'{name}_排版图.png'; crop.save(dst)
    x,y,bw,bh=box; ar=crop.width/crop.height
    ww=min(bw,bh*ar); hh=ww/ar
    s.shapes.add_picture(str(dst),Inches(x+(bw-ww)/2),Inches(y+(bh-hh)/2),width=Inches(ww),height=Inches(hh))
def notes(s,t):
    from pptx.oxml import parse_xml
    from pptx.oxml.ns import nsdecls
    ns=s.notes_slide
    if ns.notes_text_frame is None:
        ns._element.spTree.append(parse_xml('<p:sp '+nsdecls('p','a')+'><p:nvSpPr><p:cNvPr id="99" name="Notes Text"/><p:cNvSpPr/><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody></p:sp>'))
    ns.notes_text_frame.text=t

s=base(1,'项目目标与总体路线','围绕四维品质目标，贯通数据、诊断、优化与决策','项目书要求：形成指标规则体系、自动评估诊断方法，以及典型街区或规划单元的示范成果')
fig(s,'01_全局技术路线')
band(s,6.63,'考核成果','指标与规则体系 1 套  ·  数据说明 / 评价结果 / 问题清单 / 专题图 / 优化建议',True,.39)
notes(s,'依据：项目书.docx第五部分研究目标、预期成果与考核指标；技术路线以当前synplan实现为依据。图为此前确认的01_全局技术路线，去除重复标题与脚注后完整嵌入。项目书要求的改扩建、复合利用、存量置换尚未作为完整决策变量实现。')

s=base(2,'空间数据与计算口径','用统一需求单元连接人口、设施与步行网络','示范范围：武汉市13区172街道；当前需求格网与供给点跨界服务，统一进入同一路网评估器')
table(s,.59,2.03,[2.0,3.5,3.6,3.05],['空间数据','所需字段与粒度','在技术链中的作用','现状与完善重点'],[
 ['人口与年龄','100m格网；总人口、分龄人口\n教育按学段匹配需求列','构建设施类型需求与脆弱群体\n核算覆盖、竞争与需求缺口','年龄整段映射含代理假设\n高中15–19岁需求需校准'],
 ['设施与服务能力','点位、类别、学段、容量\n允许街道边界外供给参与','现状供给、规模合规\n居民需求分配与设施超载','POI已分类整合\n真实学位/床位待核验'],
 ['路网与街道边界','OSM步行网络、街道面\n距离矩阵：需求×现有/候选','步行5 km/h；Dijkstra\n覆盖/出行/均衡统一口径','正式实验require-network\n失败不混用直线结果'],
 ['地形、用地与管控','DEM、坡度；规划地块\n建设条件、禁限建范围','支撑候选可实施性审查\n落实项目书底线与用地要求','DEM具备；真实地块缺口\n现候选过滤主要为边界/间距'],
 ],.88,13)
band(s,6.64,'数据边界','候选点为研究方案；POI与默认容量不能替代真实地块、建设许可及实测服务能力。',False,.39)
notes(s,'来源：dataio/loaders.py、optimization/candidates.py、network/matrix.py、config.py；智能体设计与空间优化实验设计报告.md。候选过滤_apply_filters当前仅现有设施间距、边界、候选相互间距及池截断；本页未将建设用地、坡度过滤宣称为已执行。医疗供给数及教育各类数量随导入版本变化，避免复用过期133条OSM试跑数据。')

s=base(3,'评价指标与规则体系','四维指标同时服务现状诊断、优化约束与方案比较','项目书要求每项指标明确评价对象、适用范围、计算方法、判定依据和规则来源')
table(s,.59,2.04,[1.65,4.05,3.25,3.2],['评价维度','核心指标及计算逻辑','规则与数据依据','进入优化和决策的方式'],[
 ['底线管控','空间冲突/硬界违反量\n出行时间硬上限与空间关系检查','可执行硬规则、边界与管控数据\n缺少空间数据的条款单列待补','硬界保留，不参与让步\n违规量进入约束占优'],
 ['规模总量','千人学位/床位、容量缺口\n现状供给与目标需求比较','分学段指标、容量与人口规模\n条款按设施类别和学段消歧','约束新增数量与规模要求\n容量状态用于仿真反馈'],
 ['支撑能力','人口覆盖率、平均步行时间\nE2SFCA有效服务与溢出率','人口加权路网距离/需求分配\n可达阈值、服务半径锚点','覆盖与出行目标；半径界\nR1以有效覆盖修正搜索'],
 ['空间品质','可达性基尼、脆弱群体覆盖\n多源可达比、单点失效损失','公平与重点群体指标核算\n韧性为方法学扩展，单独标注','均衡与脆弱覆盖目标\n韧性作为辅助方案比较'],
 ],.85,13)
band(s,6.43,'可追溯链','规划条款 → 指标定义与适用范围 → 阈值/规则绑定 → 数值结果与审计记录',True,.45)
notes(s,'项目书第五部分主要技术指标；synplan/knowledge/dimensions.py、diagnosis/engine.py、standards.py、optimization/evaluator.py、loop/closed_loop.py。评价以CDI和分维缺口组织；规则默认和方法学值需显式标记，不得把所有品质指标都表述为法规硬性标准。复合共享是项目书要求的拓展项，当前未将其写成已完成量化优化目标。')

s=base(4,'空间优化算法设计','把候选点编码为组合，在规则可行域内搜索多目标方案','主方法Rules + NSGA-II；对照为Greedy覆盖贪心与无规则NSGA-II，保持数据、候选池和评估器一致')
steps=[('候选合成','路网盲区格网\n人口加权k-medoids\n可选POI锚点'),('编码与初始化','M维二进制 xⱼ∈{0,1}\n随机个体 + Greedy种子\n候选池上限 M=30'),('多目标评估','max 覆盖 / 脆弱覆盖\nmin 基尼 / 出行时间\n路网矩阵列切片核算'),('进化与修复','非支配排序 + 拥挤距离\n锦标赛 → 均匀交叉\n位变异1/M；数量修复'),('输出方案','约束占优、保留前沿\n可行集取规则加权分最优\n无可行解时显式报告差距')]
for i,(title,body) in enumerate(steps):
    x=.59+i*2.47
    rect(s,x,2.04,2.24,1.78)
    text(s,x+.12,2.17,2,.34,title,17,True,N)
    text(s,x+.12,2.66,2,1.04,body,12.5,c=M)
    if i<4: text(s,x+2.24,2.73,.22,.3,'→',17,c=BLUE)
rect(s,.59,4.14,12.13,.55)
text(s,.79,4.25,11.7,.35,'目标：max [ C(x), −G(x), V(x), −T(x) ]        约束：1 ≤ Σxⱼ ≤ 8；规则违反量约束',19,True,N)
text(s,.65,5.03,5.75,.34,'约束处理：Deb约束占优',18,True,N)
text(s,.65,5.49,5.75,.76,'可行解优先；不可行解比较违反量；\n目标占优与拥挤距离维持方案多样性。',15,c=M)
line(s,6.63,4.98,0,1.22)
text(s,7.0,5.03,5.5,.34,'固定配置：40个体 × 60代，seed=42',18,True,N)
text(s,7.0,5.49,5.5,.76,'R2扩容上限为10；协商界写入规则约束；\n当前优化动作以新增点位组合为主。',15,c=M)
band(s,6.58,'待拓展动作','改扩建 / 功能复合 / 存量置换需地块、容量与成本数据，并增加动作变量与预算约束。',False,.43)
notes(s,'来源：optimization/nsga2.py的nsga2_select、_dominates、_repair、_tournament；config.py。均匀交叉mask概率0.5，逐位变异概率1/M；超cap修复实际为随机删除，非按权重删除（源码docstring与实现有差异，以实现为准）。有规则时在第一前沿中优先可行解并按rule_weighted_score选方案，无可行则选第一前沿中的最佳权衡，不能宣称总是获得硬界全满足解。')

s=base(5,'四维价值协商机制','硬界不让步，软目标根据诊断与可达参考调整约束','四维框架映射为底线/规模守门 + 覆盖、半径、均衡、脆弱四个软目标载体；协商调界，优化器选点')
fig(s,'02_四维协商智能体机制')
band(s,6.63,'协商参数','最多3轮  ·  步长0.25  ·  张力阈值0.02  ·  严重度/复盘记忆调制  ·  逐轮审计',False,.39)
notes(s,'来源：agents4d/negotiation.py。tension为当前界相对Greedy探针的不可行量；超过eps才向floor让步；全维张力低于eps或达到轮次上限即停止。图中循环是界值循环，不表示每轮重新求解NSGA-II。半径通道是max_unmet_radius政策锚，而非直接替换所有步行时间阈值。底线和规模以硬边界身份保留，不存在四个同等可让步的价值agent。')

s=base(6,'居民—设施—规划者闭环','用服务分配和容量反馈检验点位，再由规划者比较方案','R0是规则方案；R1始终按仿真指标重搜；仅当R1溢出率>1%且有可补候选时扩大搜索空间')
fig(s,'03_三类主体智能体闭环')
band(s,6.63,'闭环输出','R0/R1/R2点位与指标  ·  有效覆盖 / 溢出 / 韧性  ·  四维评分top-3  ·  规则理由链',False,.39)
notes(s,'来源：loop/closed_loop.py、simulation/resident_agent.py、facility_agent.py、planner_agent.py。R1适应度使用规则加权分减溢出惩罚，四目标中的覆盖改有效覆盖、出行用分配期望时间。R2检查R1溢出；无候选维持R1，未超阈值则记converged。planner_agent按四维综合分排序，不应等同严格Pareto非支配排序。AAR反馈的是后续协商，不是无限迭代同一轮。')

s=base(7,'机制检验与全域验证','按规则、协商、闭环三层消融，报告收益与覆盖代价','已完成：四类设施全市验证；后续设计：初中/高中拆分后的五类设施面板、闭环案例与全域主实验')
text(s,.65,2.0,7.0,.3,'实验对照与检验问题',18,True,N)
table(s,.59,2.44,[1.1,2.8,3.45],['实验','对照 / 规模','观察指标与假设'],[
 ['E3','24组合 × 4臂\nM0贪心 / M1无规则\nM2静态规则 / M3协商','规则纳入与合规代价；\nM3相对M2解变化率、\n覆盖/基尼与收敛轨迹'],
 ['E4','12组合 + 4典型案例\nM3静态解 vs R0→R2','有效覆盖、溢出与韧性；\n点位→候选源/轮次/约束\n的可解释链'],
 ['E5','172街道 × 5类 × 3法\n=2,580次计划评估','面板与全域量级一致性；\n有效输出数按候选与\n可行性状态统计'],
 ],.89,12.4)
line(s,8.23,2.0,0,3.75)
text(s,8.57,2.0,3.95,.35,'已有证据：半径通道全市验证',17,True,N)
text(s,8.57,2.62,3.95,.6,'1.0% → 55.9%',30,True,N)
text(s,8.57,3.23,3.95,.43,'解变化率：6/585 → 327/585',13,c=M)
rect(s,8.57,3.86,3.95,.57)
text(s,8.7,3.98,3.7,.3,'净正133  /  净负48  /  中性146',14,True,N)
text(s,8.57,4.69,4,.74,'在327个变化组合中：\n覆盖变化均值+4.40pp，中位数0',13.5,c=M)
text(s,8.57,5.54,3.95,.64,'最大提升 +43.8pp；最大代价 −11.1pp\n解变化不等于每个目标都改善。',12.4,c=M)
band(s,6.35,'统一控制','同数据 / 同候选 / 同距离矩阵 / seed=42；规则、协商、半径与LLM提案分别留审计。',True,.46)
text(s,.64,6.89,12,.17,'待完成验收证据：真实用地与容量复核、专家判读、阈值敏感性、项目书所列多动作情景扩展。',9,c=M)
notes(s,'来源：experiments/ablation_20261115.md表H\'以及智能体设计与空间优化实验设计报告.md第4节。解变化率即原文咬合率，不等同合规通过率。净正/净负阈值为±1pp。327变化组合中Δcov均值+4.40pp，不是全市585组合均值。旧全市4类为688组合，585有新增方案、103无优化行。E3半径敏感性：高中12组合×3设置=36次运行，如已含1000m主设置则额外24次。后续E5原报告写172×5×3=1445有误，此处按2,580次计划评估纠正；实际输出可能少于2580。LLM与半径开关需按实验臂显式冻结，不能直接以系统默认关闭状态称为完整主方法。项目书还要求论文/知识产权成果，本页仅涵盖技术与实验设计。')

path=OUT/'多智能体技术与空间优化实验设计_七页学术汇报.pptx'
P.save(path)
print(path)
