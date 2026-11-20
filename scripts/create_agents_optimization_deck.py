from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
from pptx.oxml.xmlchemy import OxmlElement

OUT = r"E:\公共服务设施布局优化项目\project\report\多智能体结构与空间优化实验设计_5页.pptx"
prs = Presentation()
prs.slide_width = Inches(13.3333)
prs.slide_height = Inches(7.5)
blank = prs.slide_layouts[6]
NAVY = RGBColor(24, 61, 101)
BLUE = RGBColor(45, 94, 142)
MUTED = RGBColor(91, 112, 137)
PALE = RGBColor(242, 246, 250)
PALE2 = RGBColor(230, 237, 245)
LINE = RGBColor(190, 207, 224)
INK = RGBColor(30, 48, 68)
WHITE = RGBColor(255, 255, 255)
FONT = 'Microsoft YaHei'

def textbox(slide, x, y, w, h, text, size=16, color=INK, bold=False, align=PP_ALIGN.LEFT, margin=0.03):
    sh=slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf=sh.text_frame; tf.clear(); tf.word_wrap=True
    tf.margin_left=Inches(margin); tf.margin_right=Inches(margin); tf.margin_top=Inches(margin); tf.margin_bottom=Inches(margin)
    tf.vertical_anchor=MSO_ANCHOR.MIDDLE
    p=tf.paragraphs[0]; p.alignment=align
    r=p.add_run(); r.text=text; r.font.name=FONT; r.font.size=Pt(size); r.font.bold=bold; r.font.color.rgb=color
    return sh

def rect(slide,x,y,w,h,fill=PALE,line=None, radius=False):
    sh=slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.fill.solid(); sh.fill.fore_color.rgb=fill
    sh.line.color.rgb=line or fill
    if radius:
        sh.adjustments[0]=0.05
    return sh

def line(slide,x1,y1,x2,y2,color=BLUE,width=1.4,arrow=True):
    sh=slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    sh.line.color.rgb=color; sh.line.width=Pt(width)
    if arrow:
        ln = sh._element.spPr.get_or_add_ln()
        end = OxmlElement('a:tailEnd'); end.set('type','triangle'); end.set('w','med'); end.set('len','med')
        ln.append(end)
    return sh

def base(section,title,subtitle,page,banner=None):
    s=prs.slides.add_slide(blank)
    textbox(s,.55,.24,5.7,.28,section,12,MUTED)
    textbox(s,.55,.56,12.1,.55,title,27,NAVY,True,PP_ALIGN.CENTER)
    textbox(s,.58,1.18,12.15,.38,subtitle,15,MUTED)
    if banner:
        rect(s,.57,1.69,12.2,.48,PALE)
        textbox(s,.75,1.72,11.8,.4,banner,15,NAVY,True)
    # repeated source-style footer
    s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(.57), Inches(7.16), Inches(12.77), Inches(7.16)).line.color.rgb=LINE
    textbox(s,.58,7.20,10.8,.2,'多智能体结构与空间优化实验设计  /  武汉公共服务设施示范',9,MUTED)
    textbox(s,12.25,7.20,.45,.2,str(page),9,MUTED,align=PP_ALIGN.RIGHT)
    return s

def card(slide,x,y,w,h,tag,title,body,accent=False):
    rect(slide,x,y,w,h,NAVY if accent else PALE)
    c=WHITE if accent else NAVY; b=WHITE if accent else MUTED
    textbox(slide,x+.14,y+.08,w-.28,.25,tag,12,b)
    textbox(slide,x+.14,y+.35,w-.28,.43,title,18,c,True)
    textbox(slide,x+.14,y+.83,w-.28,h-.9,body,13,b)

# 1. Overall architecture
s=base('01  /  系统结构','从政策规则到空间决策：确定性内核承载双层智能体','系统分层：规则与空间计算提供可复核基础，智能体负责价值协商、情景检验与方案选择',1,'当前主链：规则知识库 → 诊断与候选 → 规则约束优化 → 智能体协商与仿真 → 决策输出')
# stacked layers
rect(s,.62,2.42,12.08,.65,NAVY)
textbox(s,.82,2.48,2.15,.48,'确定性计算内核',18,WHITE,True)
textbox(s,3.0,2.48,9.35,.48,'规则库 / 十步消歧 / 100m 需求格网 / 步行路网矩阵 / Greedy 与 NSGA-II',14,WHITE)
rect(s,.62,3.27,12.08,.8,PALE2)
textbox(s,.82,3.32,2.15,.6,'第一层  四维价值协商',17,NAVY,True)
textbox(s,3.0,3.30,9.3,.62,'底线、规模：一票否决    |    支撑、空间品质：覆盖 / 半径 / 均衡 / 脆弱群体让步',14,INK)
rect(s,.62,4.25,12.08,.82,PALE)
textbox(s,.82,4.31,2.15,.62,'第二层  仿真闭环',17,NAVY,True)
textbox(s,3.0,4.28,9.3,.68,'居民分配需求 → 设施容量状态 → 规划者比较方案    |    R0 → R1 → R2',14,INK)
rect(s,.62,5.24,12.08,.62,RGBColor(250,251,253),LINE)
textbox(s,.82,5.28,2.15,.5,'可选 LLM 辅助',16,NAVY,True)
textbox(s,3.0,5.28,9.3,.5,'条款 grounding 与结构化提案；确定性校验、审计留痕，失败回退；数值不由 LLM 生成',13,MUTED)
rect(s,.62,6.08,12.08,.48,NAVY)
textbox(s,.82,6.1,11.65,.4,'输出：可追溯诊断  ·  合规选址方案  ·  仿真比较  ·  规划者理由链',15,WHITE,True)

# 2. Agent structure
s=base('02  /  智能体机制','协商层守住底线，仿真层检验点位后果','四维价值不是四个平行聊天机器人：硬约束不让步，软维度围绕可达边界逐轮协调',2)
# left voting block
card(s,.65,2.03,2.65,1.34,'不可协商','底线管控','出行硬界；空间违规=0',True)
card(s,.65,3.63,2.65,1.34,'不可协商','规模总量','n_cap 与千人合规约束',True)
card(s,3.82,2.03,3.0,1.34,'软维智能体 A','支撑能力','覆盖下界 / 服务半径上界')
card(s,3.82,3.63,3.0,1.34,'软维智能体 B','空间品质','可达性均衡 / 脆弱群体覆盖')
rect(s,7.36,2.55,2.05,1.8,PALE2)
textbox(s,7.52,2.72,1.73,.42,'Mediator',18,NAVY,True,PP_ALIGN.CENTER)
textbox(s,7.52,3.19,1.73,.94,'公布张力\n互惠让步\n合成约束界',14,INK,False,PP_ALIGN.CENTER)
rect(s,10.03,2.55,2.55,1.8,NAVY)
textbox(s,10.2,2.73,2.2,.42,'规则 + NSGA-II',17,WHITE,True,PP_ALIGN.CENTER)
textbox(s,10.22,3.22,2.15,.88,'逐代检查约束\n可行解与 knee 方案',13,WHITE,False,PP_ALIGN.CENTER)
line(s,3.3,2.7,3.72,2.7); line(s,3.3,4.3,3.72,4.3); line(s,6.85,3.2,7.28,3.2); line(s,9.45,3.45,9.95,3.45)
# closed-loop swimlane: the decision gate and the feedback path are explicit
textbox(s,.69,5.03,4.2,.31,'仿真闭环：方案逐轮接受主体检验',15,NAVY,True)
flow=[(.68,5.48,2.15,.64,'R0 规则基线','≤8 个新增点'),(3.35,5.48,2.55,.64,'R1 居民分配','有效覆盖重搜'),(6.42,5.48,2.45,.64,'设施容量检查','溢出率 > 1%？'),(9.38,5.48,2.95,.64,'R2 补候选重搜','上限 8 → 10')]
for i,(x,y,w,h,t,sub) in enumerate(flow):
    rect(s,x,y,w,h,NAVY if i==0 else (PALE2 if i<3 else PALE))
    textbox(s,x+.1,y+.04,w-.2,.28,t,14,WHITE if i==0 else NAVY,True,PP_ALIGN.CENTER)
    textbox(s,x+.1,y+.34,w-.2,.23,sub,11,WHITE if i==0 else MUTED,False,PP_ALIGN.CENTER)
line(s,2.86,5.8,3.26,5.8); line(s,5.95,5.8,6.33,5.8); line(s,8.92,5.8,9.28,5.8)
textbox(s,9.42,6.17,2.85,.25,'否：停止迭代，交规划者比较 Pareto top-3',10,MUTED,False,PP_ALIGN.CENTER)
line(s,11.85,6.56,1.15,6.56,color=BLUE,width=1.1,arrow=True)
textbox(s,3.35,6.18,5.4,.24,'复盘记忆 AAR：误差归因写入记忆，反馈下一轮协商',10,BLUE,True,PP_ALIGN.CENTER)

# 3. Optimization workflow
s=base('03  /  空间优化','候选点、路网评估与规则约束共同决定方案','主配置：多目标 NSGA-II + 规则界；评估单位为 100m 需求格网，距离采用步行路网',3)
steps=[('01','需求与供给','年龄分层人口\n现状设施容量'),('02','候选三源','盲区栅格\n人口重心\n教育 POI 锚点'),('03','空间过滤','街道范围\n最小间距\n底线规则'),('04','多目标搜索','NSGA-II\n40 个体 × 60 代\n新增上限 8'),('05','路网评估','5 km/h 步行\n覆盖 / E2SFCA\n基尼 / 脆弱覆盖')]
xs=[.65,3.12,5.59,8.06,10.53]
for i,(num,title,body) in enumerate(steps):
    rect(s,xs[i],2.33,2.13,1.85,PALE if i!=3 else PALE2)
    textbox(s,xs[i]+.12,2.43,1.9,.28,num,13,MUTED)
    textbox(s,xs[i]+.12,2.78,1.9,.38,title,17,NAVY,True)
    textbox(s,xs[i]+.12,3.22,1.9,.84,body,12,INK)
    if i<4: line(s,xs[i]+2.14,3.23,xs[i+1]-.08,3.23)
rect(s,.65,4.55,5.8,1.02,NAVY)
textbox(s,.86,4.65,1.6,.33,'规则约束',17,WHITE,True)
textbox(s,2.4,4.62,3.8,.74,'硬底线违规=0；规模合规；可达界取严格值；半径通道约束服务半径外未覆盖人口',13,WHITE)
rect(s,6.75,4.55,5.91,1.02,PALE)
textbox(s,6.96,4.65,1.62,.33,'目标权衡',17,NAVY,True)
textbox(s,8.55,4.62,3.85,.74,'最大化覆盖与脆弱覆盖；兼顾出行时间、可达均衡和规则合规；保留覆盖代价',13,INK)
rect(s,.65,5.88,12.01,.62,PALE2)
textbox(s,.86,5.96,11.5,.44,'配置提示：步行 5 km/h  |  服务半径锚点：幼儿园/小学/中学 500m、医疗 1000m；高中 1000m 为人工冻结锚，需单独复核',13,NAVY,True)

# 4. Experiment design
s=base('04  /  实验设计','用消融回答“规则与智能体分别带来什么”','评估链分为机制面板、闭环案例和全域尺度验证；每个假设对应可观测指标与审计材料',4)
# 4 arms
arms=[('M0','Greedy','无规则贪覆盖'),('M1','NSGA-II','多目标，无规则'),('M2','Rules + NSGA-II','静态规则界'),('M3','完整主方法','协商 + 诊断感知 + 半径维 + LLM 提案')]
for i,(m,t,b) in enumerate(arms):
    x=.65+i*3.02
    rect(s,x,2.07,2.75,1.08,NAVY if i==3 else PALE)
    col=WHITE if i==3 else NAVY; sub=WHITE if i==3 else MUTED
    textbox(s,x+.12,2.12,.48,.28,m,12,sub)
    textbox(s,x+.63,2.1,2.0,.34,t,16,col,True)
    textbox(s,x+.14,2.52,2.48,.5,b,12,sub)
textbox(s,.68,3.43,11.9,.34,'E3 机制面板：24 个组合 × 4 臂；检查规则纳入、合规—覆盖权衡、M3 相对 M2 的咬合率与改善方向',15,NAVY,True)
rect(s,.65,3.88,12.0,.66,PALE)
textbox(s,.83,3.93,11.65,.54,'E4 闭环：12 个组合 + 4 个案例；对比静态解与 R0→R1→R2，追踪居民分配、设施超载、候选新增和规划者排序',13,INK)
rect(s,.65,4.75,12.0,.66,PALE)
textbox(s,.83,4.8,11.65,.54,'E5 全市：172 街道 × 5 类设施 × 3 方法 = 1,445 条计划结果；比较面板与全域量级，核验点位来源—轮次—约束可追溯',13,INK)
rect(s,.65,5.68,12.0,.65,NAVY)
textbox(s,.84,5.75,11.55,.5,'实验纪律：seed=42  ·  require-network  ·  DB 零落库守卫  ·  默认开关逐比特回归  ·  规则 / 协商 / 半径锚审计',13,WHITE,True)

# 5. Findings and validation status
s=base('05  /  实证结果','半径规则锚点让协商约束真正作用于全域方案','已完成证据：四类设施全市优化复核；五类设施（初高中拆分）为 11 月 20 日的后续设计口径',5)
# metrics left
rect(s,.65,2.02,5.9,2.55,PALE)
textbox(s,.88,2.12,5.35,.4,'全市验证  ·  585 个有优化方案的组合',16,NAVY,True)
textbox(s,.9,2.63,2.25,.67,'1.0% → 55.9%',25,NAVY,True)
textbox(s,3.17,2.62,2.92,.75,'协商界咬合率\n基线增强 → 半径通道',13,MUTED)
textbox(s,.9,3.42,2.1,.53,'+4.40 pp',23,NAVY,True)
textbox(s,3.17,3.38,2.95,.65,'咬合组合平均覆盖变化\n中位数为 0',13,MUTED)
rect(s,6.82,2.02,5.83,2.55,PALE2)
textbox(s,7.05,2.12,5.3,.4,'收益与代价并列呈现',16,NAVY,True)
textbox(s,7.08,2.65,5.15,.55,'净正 133  ·  净负 48  ·  中性 146',18,NAVY,True)
textbox(s,7.08,3.22,5.15,.89,'覆盖提升最高：五里墩中学 +43.8pp\n覆盖代价最大：青山镇中学 −11.1pp\n多数咬合为重排；老城饱和组合未新增建议',13,INK)
rect(s,.65,4.85,12.0,.65,NAVY)
textbox(s,.85,4.9,11.6,.52,'结论：真实规则半径锚点将咬合率从 gen1 的 1.0% 提升到 55.9%；覆盖收益与半径合规之间的代价可量化、可审计',14,WHITE,True)
textbox(s,.72,5.72,11.8,.82,'已验证：全市 688 组合运行无失败；通道全市优化 157.1 分钟、require-network、零落库；73/73 回归通过。\n待验证：初中 / 高中拆分后的 5 类全市主实验与 E3/E4 新面板；高中 1000m 冻结锚需规则复核。',12,MUTED)

prs.save(OUT)
print(OUT)
