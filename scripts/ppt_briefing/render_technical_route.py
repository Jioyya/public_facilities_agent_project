from PIL import Image, ImageDraw, ImageFont

OUT = r"E:\公共服务设施布局优化项目\project\report\技术路线图.png"
W,H=1800,1060
im=Image.new('RGB',(W,H),'white'); d=ImageDraw.Draw(im)
NAVY='#173f68'; BLUE='#315b80'; INK='#233b53'; MUTED='#60778e'; PALE='#f3f6f9'; PALE2='#e7eef5'; BORDER='#c5d2df'; WHITE='#ffffff'
FONT=r'C:\Windows\Fonts\msyh.ttc'; BOLD=r'C:\Windows\Fonts\msyhbd.ttc'
def f(sz,bold=False): return ImageFont.truetype(BOLD if bold else FONT,sz)
def txt(x,y,s,size=17,color=INK,anchor=None,bold=False):
    d.text((x,y),s,font=f(size,bold),fill=color,anchor=anchor)
def box(x,y,w,h,fill=PALE,outline=BORDER,r=14):
    d.rounded_rectangle((x,y,x+w,y+h),r,fill=fill,outline=outline,width=2)
def arrow(points,color=BLUE,width=3,head=12,dash=False):
    if dash:
        for (x1,y1),(x2,y2) in zip(points,points[1:]):
            import math
            dx,dy=x2-x1,y2-y1; L=math.hypot(dx,dy); ux,uy=dx/L,dy/L
            at=0
            while at<L-head:
                end=min(at+10,L-head); d.line((x1+ux*at,y1+uy*at,x1+ux*end,y1+uy*end),fill=color,width=width); at+=16
        x1,y1=points[-2]; x2,y2=points[-1]
    else:
        d.line(points,fill=color,width=width,joint='curve'); x1,y1=points[-2]; x2,y2=points[-1]
    import math
    a=math.atan2(y2-y1,x2-x1); p1=(x2-head*math.cos(a-.48),y2-head*math.sin(a-.48)); p2=(x2-head*math.cos(a+.48),y2-head*math.sin(a+.48))
    d.polygon([(x2,y2),p1,p2],fill=color)

txt(900,35,'多源空间数据与AI协同驱动的公共服务设施优化技术路线',38,NAVY,'ma',True)
txt(900,82,'规则可追溯 · 空间计算可复核 · 决策过程可解释',20,MUTED,'ma')
# inputs and normalization
box(60,132,345,132,PALE); txt(84,153,'多源空间数据',15,BLUE,None,True); txt(84,184,'人口 · 设施 · 路网 · 地形',22,NAVY,None,True); txt(84,224,'100m需求格网｜容量｜步行网络',16,MUTED)
box(485,132,350,132,PALE2); txt(510,153,'空间数据处理',15,BLUE,None,True); txt(510,184,'统一空间单元与服务口径',21,NAVY,None,True); txt(510,224,'坐标校正 · 需求分层 · 路网矩阵',16,MUTED)
box(965,132,350,132,PALE2); txt(990,153,'规则知识组织',15,BLUE,None,True); txt(990,184,'结构化规则与运行时绑定',21,NAVY,None,True); txt(990,224,'阈值 · 硬约束 · 优先方向 · 审计',16,MUTED)
box(1393,132,345,132,PALE); txt(1417,153,'规划标准与政策文本',15,BLUE,None,True); txt(1417,184,'国家 · 省 · 市规则条款',21,NAVY,None,True); txt(1417,224,'规则抽取｜范围适配｜条款溯源',16,MUTED)
arrow([(405,198),(470,198)]); arrow([(1393,198),(1330,198)])
# diagnosis
box(365,309,1070,120,NAVY,NAVY)
txt(900,327,'评估与问题识别',15,'#d7e2ec','ma',True)
txt(900,358,'四维设施诊断：底线管控  |  规模总量  |  支撑能力  |  空间品质',22,WHITE,'ma',True)
txt(900,397,'覆盖与出行 · E2SFCA可达性 · 基尼与脆弱群体 · 供需缺口 · CDI严重度',17,WHITE,'ma')
arrow([(660,264),(660,291),(710,291),(710,301)],'#8298ad',2); arrow([(1140,264),(1140,291),(1090,291),(1090,301)],'#8298ad',2)
# three parallel blocks
box(62,478,510,228); txt(90,498,'第一层智能体',15,BLUE,None,True); txt(90,528,'四维价值协商',22,NAVY,None,True)
box(90,571,211,58,PALE2,'#9fb3c7',8); txt(195,579,'底线 + 规模',17,NAVY,'ma',True); txt(195,606,'硬约束｜一票否决',14,MUTED,'ma')
box(322,571,220,58,WHITE,BORDER,8); txt(432,579,'支撑 + 空间品质',17,NAVY,'ma',True); txt(432,606,'覆盖 / 半径 / 均衡 / 脆弱',13,MUTED,'ma')
txt(90,646,'Mediator：公布张力 → 互惠让步 → 合成可行界',16,INK); txt(90,678,'严重度调节让步；逐轮审计与收敛留痕',14,MUTED)
box(655,478,510,228,PALE2,'#9fb3c7'); txt(683,498,'空间搜索与确定性评估',15,BLUE,None,True); txt(683,528,'候选点生成 + 规则约束 NSGA-II',21,NAVY,None,True)
txt(683,570,'盲区格网 · 人口重心 · POI锚点',16,INK); txt(683,604,'建设 / 坡度 / 间距过滤；新增数受限',16,INK); txt(683,638,'覆盖、出行、均衡、脆弱覆盖多目标',16,INK); txt(683,678,'路网矩阵评估｜规则与候选来源可追溯',14,MUTED)
box(1248,478,490,228,PALE); txt(1276,498,'可选语言模型辅助',15,BLUE,None,True); txt(1276,528,'条款检索与结构化提案',21,NAVY,None,True)
txt(1276,570,'检索真实条款｜输出约束提案',16,INK); txt(1276,604,'白名单、规则ID、数值区间确定性校验',16,INK); txt(1276,638,'失败回退；模型不生成评估数字',16,INK); txt(1276,678,'辅助入口不改变规则与计算事实源',14,MUTED)
arrow([(720,429),(720,452),(320,452),(320,470)],'#8298ad',2); arrow([(900,429),(900,470)]); arrow([(1080,429),(1080,452),(1490,452),(1490,470)],'#8298ad',2, dash=True)
arrow([(572,593),(645,593)]); arrow([(1248,593),(1175,593)],'#8298ad',2,dash=True)
# simulation band
txt(64,739,'第二层智能体：仿真检验与方案裁决',17,BLUE,None,True)
box(62,777,1676,145,'#f8fafc',BORDER)
nodes=[(95,260,NAVY,'R0 规则基线','协商约束下生成方案P0'),(430,300,PALE,'居民智能体','E2SFCA分配 → 有效覆盖 / 溢出'),(805,300,PALE,'设施智能体','容量状态 → 拥挤 / 饱和识别')]
for x,w,c,t,sub in nodes:
    box(x,806,w,82,c,NAVY if c==NAVY else BORDER,10); txt(x+w/2,821,t,19,WHITE if c==NAVY else NAVY,'ma',True); txt(x+w/2,855,sub,15,WHITE if c==NAVY else INK,'ma')
arrow([(355,847),(420,847)]); arrow([(730,847),(795,847)]); arrow([(1105,847),(1180,847)])
d.polygon([(1285,798),(1380,847),(1285,896),(1190,847)],fill=PALE2,outline='#9fb3c7'); txt(1285,830,'溢出率',16,NAVY,'ma',True); txt(1285,855,'> 1%？',16,NAVY,'ma',True)
box(1450,806,245,82,PALE2,'#9fb3c7',10); txt(1572,821,'R2 条件重搜',19,NAVY,'ma',True); txt(1572,855,'补候选｜上限 8→10',15,INK,'ma')
txt(1400,812,'是',14,MUTED); arrow([(1380,847),(1440,847)])
arrow([(1285,896),(1285,944)],'#8298ad',2); txt(1300,914,'否',14,MUTED)
box(62,950,1676,58,PALE2,BORDER,10); txt(86,964,'规划者智能体',18,NAVY,None,True); txt(285,966,'四维效益 + 规则合规 → Pareto top-3 与理由链 → 管理者裁决',16,INK); txt(1050,966,'AAR：偏差归因 → 下一轮协商界',15,NAVY,None,True)
arrow([(1572,888),(1572,944)],'#8298ad',2)
arrow([(1040,1008),(1040,1024),(30,1024),(30,600),(55,600)],'#8298ad',2,dash=True); txt(670,1032,'复盘记忆反馈后续协商与优化，形成可审计闭环',14,MUTED,'ma')
im.save(OUT,dpi=(180,180))
print(OUT)
