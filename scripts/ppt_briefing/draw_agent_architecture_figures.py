from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Circle, Polygon, Rectangle
from matplotlib.font_manager import FontProperties

OUT=Path(__file__).resolve().parents[2]/'report'/'技术路线图组_20261120'
OUT.mkdir(exist_ok=True)
F=FontProperties(fname=r'C:\Windows\Fonts\msyh.ttc')
FB=FontProperties(fname=r'C:\Windows\Fonts\msyhbd.ttc')
N='#243b53'; B='#dceaf6'; Y='#fff1c9'; G='#e7f1e9'; P='#f7e5e8'; GR='#f2f5f8'; BLUE='#426d99'
plt.rcParams['svg.fonttype']='none'

def start(title,sub):
    fig,ax=plt.subplots(figsize=(16,9.6)); fig.subplots_adjust(0,0,1,1)
    ax.set(xlim=(0,1600),ylim=(960,0)); ax.axis('off')
    text(800,38,title,25,True,ha='center'); text(800,78,sub,11,c='#64778a',ha='center')
    return fig
def text(x,y,t,size=13,bold=False,c=N,ha='left'):
    plt.gca().text(x,y,t,fontproperties=FB if bold else F,fontsize=size,color=c,ha=ha,va='center',linespacing=1.65)
def box(x,y,w,h,fill='white',dash=False,lw=1.5,r=13):
    p=FancyBboxPatch((x,y),w,h,boxstyle=f'round,pad=0,rounding_size={r}',facecolor=fill,edgecolor=N,linewidth=lw,linestyle=(0,(5,4)) if dash else '-'); plt.gca().add_patch(p)
def arr(points,label=None,lpos=None,dash=False,color=N):
    ax=plt.gca()
    for a,b in zip(points[:-2],points[1:-1]): ax.plot([a[0],b[0]],[a[1],b[1]],color=color,lw=1.5,ls='--' if dash else '-')
    ax.add_patch(FancyArrowPatch(points[-2],points[-1],arrowstyle='-|>',mutation_scale=15,lw=1.5,color=color,linestyle='--' if dash else '-'))
    if label: text(*lpos,label,10,c=color)
def icon(x,y,kind='agent',c=BLUE):
    ax=plt.gca()
    if kind=='agent':
        ax.add_patch(FancyBboxPatch((x,y+8),33,25,boxstyle='round,pad=0,rounding_size=4',fill=False,edgecolor=c,lw=1.6))
        ax.plot([x+16,x+16],[y,y+8],c=c,lw=1.6)
        for xx in [9,24]: ax.add_patch(Circle((x+xx,y+20),2.5,color=c))
        ax.plot([x+8,x+25],[y+38,y+38],c=c,lw=1.6)
    elif kind=='people':
        for dx,dy in [(0,6),(18,0),(36,6)]:
            ax.add_patch(Circle((x+dx,y+dy+8),6,fill=False,edgecolor=c,lw=1.7)); ax.plot([x+dx-7,x+dx-7,x+dx+7,x+dx+7],[y+dy+35,y+dy+23,y+dy+23,y+dy+35],c=c,lw=1.7)
    elif kind=='building':
        ax.add_patch(Rectangle((x,y),34,38,fill=False,edgecolor=c,lw=1.6))
        for dx in [7,20]:
            for dy in [8,20]: ax.add_patch(Rectangle((x+dx,y+dy),5,6,color=c))
    elif kind=='layers':
        for dy in [24,12,0]: ax.add_patch(Polygon([(x,y+dy+10),(x+22,y+dy),(x+44,y+dy+10),(x+22,y+dy+20)],facecolor='white',edgecolor=c,lw=1.6))
    elif kind=='rule':
        ax.add_patch(Rectangle((x,y),31,40,fill=False,edgecolor=c,lw=1.6))
        for dy in [10,19,28]: ax.plot([x+6,x+25],[y+dy,y+dy],c=c,lw=1.6)
    elif kind=='network':
        pts=[(x,y+25),(x+22,y),(x+45,y+25),(x+22,y+40)]
        for a,b in [(0,1),(1,2),(2,3),(3,0),(0,2)]: ax.plot([pts[a][0],pts[b][0]],[pts[a][1],pts[b][1]],c=c,lw=1.4)
        for pp in pts: ax.add_patch(Circle(pp,4,color=c))
def card(x,y,w,h,title,body,fill=B,kind='agent',fs=12):
    box(x,y,w,h,fill); icon(x+22,y+20,kind); text(x+78,y+40,title,16,True)
    plt.gca().text(x+24,y+76,body,fontproperties=F,fontsize=fs,color=N,va='top',linespacing=1.65)
def foot(t): text(60,927,t,9,c='#64778a')
def save(fig,name):
    for ext in ['png','svg','pdf']: fig.savefig(OUT/f'{name}.{ext}',dpi=240,facecolor='white')
    plt.close(fig)

# A: deliberately keep the global view at module level.
fig=start('公共服务设施品质诊断与多智能体协同优化：总体技术路线','数据与规则双源驱动 → 四维诊断 → 价值协商与空间搜索 → 主体仿真 → 可解释决策')
box(40,116,1520,190,G,True)
card(62,135,340,148,'多源空间数据','人口与年龄 · 设施与容量\n步行路网 · DEM与街道边界',G,'layers')
card(442,135,340,148,'规划规则知识库','条款原文 → 规则消歧 → 绑定\n阈值 / 约束 / 优先导向',G,'rule')
card(822,135,340,148,'统一空间计算','100m需求单元 · 供给预筛\n路网矩阵 · 指标核算',G,'network')
card(1202,135,334,148,'四维诊断','底线 / 规模 / 支撑 / 品质\n输出缺口、严重度与规则依据',G,'agent')
for x in [782,1162]: arr([(x,210),(x+40,210)])
arr([(232,283),(232,318),(990,318),(990,284)])
arr([(1368,306),(1368,355),(240,355),(240,385)])
box(40,385,1520,270,'white',True)
card(62,410,430,216,'四维价值协商层','底线与规模：不可让步\n支撑与品质：四个软目标载体\n协调器合成约束，逐轮记录审计',Y,'agent',12)
card(582,410,430,216,'规则约束空间优化','盲区 / 人口重心 / POI候选合成\nRules + NSGA-II 多目标搜索\n覆盖 · 均衡 · 脆弱覆盖 · 出行',P,'network',12)
card(1102,410,434,216,'候选空间方案','新增点位组合 + 规则审计\n现状 / 优化后指标对照\n点位来源与选入依据可追溯',B,'layers',12)
arr([(492,520),(582,520)],'协商界',(505,497)); arr([(1012,520),(1102,520)],'空间搜索',(1022,497))
arr([(1320,655),(1320,675),(540,675),(540,699)])
card(62,700,950,171,'居民—设施—规划者主体闭环','R0规则基线 → R1有效覆盖重搜 → R2条件补候选\n居民分配需求，设施识别超载，规划者进行四维评估与方案排序',B,'people',12)
card(1102,700,434,171,'决策成果','问题清单 · 优化点位 · 专题图\n方案排序 + 规则引用理由链',Y,'rule',12)
arr([(1012,790),(1102,790)],'推荐',(1026,765))
arr([(230,872),(230,895),(24,895),(24,520),(61,520)],dash=True,color=BLUE)
text(265,895,'AAR复盘记忆：将仿真偏差归因反馈至后续协商',11,c=BLUE)
foot('可选LLM：条款依据检索与受校验提案；确定性工具负责规则执行、空间计算与数值输出。')
save(fig,'01_全局技术路线')

fig=start('四维价值协商智能体：从诊断缺口到可执行约束','四维是组织框架；底线与规模守住硬界，支撑与空间品质通过软目标载体协商')
card(45,125,340,166,'感知与依据','规则阈值与半径条款\n诊断现状 / 缺口 / 严重度\n同形态街道AAR复盘记忆',G,'rule',12)
card(430,125,1125,166,'四维价值框架','① 底线管控：出行硬界、空间约束　　② 规模总量：新增上限、容量与规模要求\n③ 支撑能力：覆盖、服务半径　　　　④ 空间品质：可达均衡、脆弱群体保障',G,'layers',13)
arr([(385,208),(430,208)])
box(45,342,1510,278,'white',True)
text(73,365,'不可协商的硬边界',12,True)
card(65,391,310,203,'底线 + 规模','保留规则硬约束\n不参与让步\n作为优化可行性条件',Y,'rule',12)
text(437,365,'可让步的软目标载体（半径通道启用时为四个）',12,True)
items=[('支撑·覆盖','min_coverage\n提高人口覆盖'),('支撑·半径','max_unmet_radius\n压低R外未覆盖'),('品质·均衡','max_gini\n降低可达不均'),('品质·脆弱','min_vulnerable\n保障重点人群')]
for i,(t,b) in enumerate(items): card(430+i*278,391,255,203,t,b,B,'agent',11)
arr([(800,291),(800,335)])
for i in range(4): arr([(557+i*278,620),(557+i*278,667)])
box(430,667,1090,94,P)
text(975,695,'Mediator协调器：评估张力 → 向可谈底线让步 → 更新约束界',16,True,ha='center')
text(975,735,'Greedy探针提供可达参考；严重度与记忆只调节让步速度和底线',11,ha='center')
arr([(220,620),(220,806),(430,806)])
box(430,793,1090,82,Y)
text(975,820,'收敛 / 达轮次上限 → 合成 RuleConstraints → Rules + NSGA-II',16,True,ha='center')
text(975,853,'输出每轮界值、张力、让步、规则ID与收敛状态；形成完整审计记录',11,ha='center')
arr([(975,761),(975,791)])
arr([(1520,711),(1572,711),(1572,642),(975,642),(975,620)],dash=True,color=BLUE)
text(67,706,'硬界全程保留',12,True)
foot('示例配置：最多3轮，步长0.25，张力阈值0.02；协商界只约束优化器，不直接移动设施点位。')
save(fig,'02_四维协商智能体机制')

fig=start('三类主体智能体：居民需求分配、设施承载反馈与规划者裁决','仿真改变适应度与候选空间；规划者比较方案，管理者做最终决策')
card(50,125,450,185,'居民智能体','距离衰减 + 容量感知需求分配\n输出有效覆盖、溢出率与期望出行\n作用：把“画圈覆盖”改为可获得服务',B,'people',12)
card(575,125,450,185,'设施智能体','容量状态：open / crowded / saturated\n识别超载设施与高分配需求单元\n作用：为条件补候选提供空间反馈',B,'building',12)
card(1100,125,450,185,'规划者智能体','底线、规模、支撑与品质四维评估\n综合评分、top-3排序与规则理由链\n作用：推荐方案，交管理者裁决',Y,'agent',12)
arr([(500,220),(575,220)],'容量反馈',(505,195)); arr([(1025,220),(1100,220)])
box(50,366,1500,360,'white',True)
text(75,390,'优化—仿真执行流程',13,True)
card(75,424,330,188,'R0 规则基线','协商约束 + NSGA-II\n得到新增点位组合P0\n对方案进行需求分配仿真',P,'network',12)
card(465,424,350,188,'R1 仿真修正重搜','有效覆盖替代二值覆盖目标\n规则加权分 − λ×溢出率\n得到重选方案P1并再次仿真',P,'network',12)
arr([(405,515),(465,515)])
ax=plt.gca(); ax.add_patch(Polygon([(945,444),(1055,515),(945,586),(835,515)],fill=True,facecolor=Y,edgecolor=N,lw=1.5))
text(945,501,'R1溢出率',12,True,ha='center'); text(945,534,'> 1%？',12,True,ha='center')
arr([(815,515),(835,515)])
card(1130,424,390,188,'R2 条件反馈重搜','超载需求单元聚合为补充候选\n新增上限 8 → 10，再优化\n无可补候选时维持R1方案',P,'network',12)
arr([(1055,515),(1130,515)],'是',(1077,490))
box(75,650,1445,53,G)
text(800,677,'记录R0 / R1 / R2指标与点位 → 规划者评估排序 → 规则引用理由链 → 管理者选择',14,True,ha='center')
arr([(945,586),(945,643)],'否：维持R1并记为收敛',(957,620))
arr([(1325,612),(1325,644)])
box(50,788,1500,86,G)
text(800,815,'AAR复盘记忆：对预测覆盖与仿真表现的偏差归因',16,True,ha='center')
text(800,850,'capacity_binding / network_spatial等归因 → 同形态街道后续协商的让步速度调制',11,ha='center')
arr([(800,726),(800,786)])
foot('规划者当前实现为四维综合评分排序；不将综合评分top-3等同于严格Pareto非支配前沿。韧性作为辅助指标报告。')
save(fig,'03_三类主体智能体闭环')
print(OUT)
