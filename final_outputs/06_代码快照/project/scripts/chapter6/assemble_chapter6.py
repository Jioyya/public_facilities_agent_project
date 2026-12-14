"""Assemble the validated chapter into a copy of the acceptance report."""
import csv
import json
import re
from copy import deepcopy
from pathlib import Path
from statistics import median

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / '验收章节合编/项目技术报告_完整文稿_修订版.docx'
DATA = ROOT / 'outputs/chapter6_twofacility'
TARGET = BASE.with_name('项目技术报告_完整文稿_第六章图文合编.docx')
TYPES = {'primary': '小学', 'medical': '基层医疗'}


def rows(kind, name):
    with (DATA / kind / f'table_{name}.csv').open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def fmt(value, decimals=2, factor=1):
    return f'{float(value)*factor:.{decimals}f}' if value not in ('', None) else '—'


def build(doc, standalone=False):
    paragraphs = doc.paragraphs
    start = next(i for i, p in enumerate(paragraphs) if p.style.name == 'Heading 1' and p.text.startswith('第6章'))
    stop = next(i for i, p in enumerate(paragraphs[start+1:], start+1)
                if p.style.name == 'Heading 1')
    headings = [p for p in paragraphs[start:stop] if p.style.name.startswith('Heading')]
    following = paragraphs[stop]._p
    table_properties = deepcopy(doc.tables[-1]._tbl.tblPr)
    keep = {p._p for p in headings}
    body = doc._element.body
    children = list(body)
    for el in children[children.index(headings[0]._p):children.index(following)]:
        if el not in keep:
            body.remove(el)
    if standalone:
        for el in list(body):
            if el not in keep and el.tag != qn('w:sectPr'):
                body.remove(el)
        following = body.sectPr
        for section in doc.sections:
            section.header.paragraphs[0].clear()
    anchors = dict(zip((p.text.split()[0] for p in headings), [p._p for p in headings[1:]] + [following]))
    anchor = None
    fig_n = 0
    table_n = 0

    def at(key):
        nonlocal anchor
        anchor = anchors[key]

    def para(s, style='Normal'):
        p = doc.add_paragraph(s, style)
        anchor.addprevious(p._p)
        return p

    def caption(s):
        p = para(s, 'Caption')
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.first_line_indent = Pt(0)
        return p

    def figure(kind, number, title):
        nonlocal fig_n
        fig_n += 1
        path = DATA / kind / f'fig_{number}.png'
        with Image.open(path) as im:
            width = min(15.3, 16.0 * im.width / im.height)
        p = para('')
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.first_line_indent = Pt(0)
        p.paragraph_format.keep_with_next = True
        p.paragraph_format.line_spacing = 1.0
        shape = p.add_run().add_picture(str(path), width=Cm(width))
        shape._inline.docPr.set('descr', title)
        caption(f'图 6-{fig_n}  {title}')

    def table(title, headers, data):
        nonlocal table_n
        table_n += 1
        caption(f'表 6-{table_n}  {title}').paragraph_format.keep_with_next = True
        t = doc.add_table(rows=0, cols=len(headers))
        t._tbl.replace(t._tbl.tblPr, deepcopy(table_properties))
        t.autofit = False
        width = Cm(15.4 / len(headers))
        for col in t.columns:
            col.width = width
        for i, values in enumerate([headers, *data]):
            row = t.add_row()
            trpr = row._tr.get_or_add_trPr()
            trpr.append(OxmlElement('w:cantSplit'))
            if i == 0:
                trpr.append(OxmlElement('w:tblHeader'))
            for c, v in zip(row.cells, values):
                c.width = width
                p = c.paragraphs[0]
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.first_line_indent = Pt(0)
                p.paragraph_format.line_spacing = 1.15
                p.paragraph_format.space_after = Pt(3)
                p.paragraph_format.space_before = Pt(3)
                r = p.add_run(str(v))
                r.font.size = Pt(9)
                r.bold = i == 0
                if i == 0:
                    borders = OxmlElement('w:tcBorders')
                    bottom = OxmlElement('w:bottom')
                    bottom.set(qn('w:val'), 'single')
                    bottom.set(qn('w:sz'), '4')
                    borders.append(bottom)
                    c._tc.get_or_add_tcPr().append(borders)
        anchor.addprevious(t._tbl)

    at('第6章')
    para('本章以武汉市小学和基层医疗卫生机构为验证对象，检验人口、设施和路网能否联算，政策条款能否进入四维诊断与方案求解，以及方案能否按统一口径比较并回查点位变化。验证对应项目面向详细规划评估、修编和动态管控的需求。街道诊断提供问题清单，市域复评衡量跨街道服务，安山街道案例追溯决策过程。')

    at('6.1')
    para('实验沿用第2章的数据底座、第3章的规则绑定、第4章的诊断指标及第5章的求解与反馈方法。两类设施采用同样的分析流程，分别设置需求人群和服务尺度。')
    at('6.1.1')
    para('研究范围为项目边界覆盖的武汉市172个街道级单元。小学需求取格网小学适龄人口，供给涵盖小学及九年一贯制学校的小学学段。基层医疗以格网常住人口为需求，供给按项目设施分类纳入。图6-1和图6-2分别展示两类设施现状分布及街道人口总量。')
    for kind, name in TYPES.items():
        figure(kind, '6-1', f'武汉市{name}现状供给与需求分布')
    para('街道任务统计本街道需求，允许街道外同类设施参与服务。供给查询范围取步行阈值换算距离与规则半径的较大值，服务覆盖由步行路网计算。安山街道两类任务均以15分钟和5 km/h计算步行阈值，对应1,250 m供给查询缓冲。')
    at('6.1.2')
    para('正式批次固定随机种子42，采用步行网络模式，NSGA-II种群40、迭代60。诊断和市域复评为报告期统一补算，历史求解与审计仍按批次回查。表6-1列出类型参数。历史基础库缺少可对照的快照编号，容量结果按情景估算解释。')
    table('设施类型与计算口径', ['项目','小学','基层医疗卫生机构'], [
        ('需求','小学适龄人口','常住人口'), ('重点人群','冻结的现状未覆盖适龄人口','10岁以下儿童与65岁及以上人口'),
        ('案例步行阈值／规则半径','15分钟／500 m','15分钟／1,000 m'),
        ('市域需求人口权重','约53.46万','约1,260.53万'),
        ('市域现状供给','1,141处','1,027处'),
        ('现状容量来源','方法学默认，含学段容量缺失处理','规则或方法学默认'),
        ('Pass A 批次','wuhan-formal-a-pilot','wuhan-formal-a-med'),
        ('Pass B 批次','wuhan-formal-v1','wuhan-formal-v1')])
    at('6.1.3')
    para('Pass A、Pass B为运行批次，A0—A3为比较方案，R0—R2为A3的内部反馈轮次。表6-2给出各方案和轮次的职责，现状以已建设施单列。A3每街道只计一次终选。')
    table('方案组和反馈轮次', ['编号','设置与用途'], [
        ('A0','Pass B贪婪覆盖对照'), ('A1','Pass B多目标优化，未启用实验规则模块'),
        ('A2','Pass B静态规则多目标优化'), ('A3','Pass A完整协商与反馈，以唯一终选参加组间比较'),
        ('R0','协商形成目标界后初始求解'), ('R1','主体仿真修正，允许保留原点集'),
        ('R2','按触发条件反馈再优化或沿用前轮')])
    at('6.1.4')
    para('街道比较按设施类型、街道和指标配对，报告后组减前组的中位差与四分位区间。两侧均有有效值才纳入，比例差用百分点表示。市域复评合并推荐点，与现状设施一起重新计算跨街道路网服务，分母涵盖空方案街道的需求。表6-3定义共同指标。')
    table('评价指标及解释', ['指标','定义','读法'], [
        ('C 覆盖率','步行阈值内的需求人口占比','高值表示覆盖更多'),
        ('G 可达性基尼','按需求人口加权的可达性分布基尼系数','低值表示分布较均衡'),
        ('V 重点人群覆盖率','表6-1所列重点人群中获覆盖的比例','同类型内比较'),
        ('T 出行时间','已覆盖人口到最近设施的加权平均步行时间','单位为分钟'),
        ('Uᴿ 半径外占比','最近同类设施路网距离超过规则半径的需求人口占比','按类型规则半径评价'),
        ('EC／OF','容量折减后的有效覆盖率／超容量分配量占需求人口比例','依赖容量假设'),
        ('N 拟建数','纳入方案的新增点数','结合服务收益和投入判断'),
        ('Q／F','共同静态界的超限差总量／达标标记','临界舍入判定单列')])

    at('6.2')
    para('本节追踪第3章规则库在两类任务中的实际调用，以及规则进入第4章诊断和第5章求解时的不同作用。')
    at('6.2.1')
    para('系统按设施类型、指标、适用范围及调用阶段筛选条款。存在多个可用条款时，根据运行配置消歧，并记录规则编号、条款及阈值来源。图6-3展示诊断、空间准入、求解及复核之间的传递关系。')
    figure('primary','6-8','政策规则进入诊断与优化的执行机制')
    at('6.2.2')
    para('底线管控记录空间筛查证据，需保留提示项的复核状态。规模总量考察学位供需或医疗配置量及容量口径。支撑能力考察步行覆盖和耗时，空间品质考察均衡与重点人群覆盖。缺少可适用条款时，系统保留方法学默认及来源。求解阶段另外保存静态约束及协商后的目标界，供不同方案按同一口径复核。')
    at('6.2.3')
    para('表6-4以两个安山任务为例记录规则半径。该半径用于评价半径外人口，协商调整的是半径外占比的目标界。需凭候选点空间筛查记录与规划资料核验地块条件。')
    rule_rows = []
    for kind, name in TYPES.items():
        a = json.loads((DATA / kind / 'case_audit.json').read_text(encoding='utf8'))
        r = a['radius_rule']
        rule_rows.append((name, f"{r['R_m']:.0f} m", r['rule_id'], r['source_clause_id']))
    table('安山街道服务半径的规则溯源', ['设施','半径','规则编号','条款标识'], rule_rows)
    para('表中两条记录的政策来源均为项目规则库收录的《城市居住区规划设计标准》。两类市域复评均有大量候选点保留空间提示，规划实施时需结合具体地块、法定边界和适用条款复核。')

    at('6.3')
    para('全市结果先核对任务完成与可用方案，再解释不同街道的服务短板，并通过统一路网复评考察整体方案。')
    at('6.3.1')
    para('两类设施各完成172个街道诊断。小学各组有139个有效方案，基层医疗各组有154个。空方案属于运行结果状态，仍可纳入市域现状服务统计。图6-4、图6-5和表6-5给出街道执行及终选情况。')
    table('任务状态与终选轮次', ['设施','计划／诊断','每组有效／空方案','终选R0／R1／R2'],
          [('小学','172／172','139／33','50／1／88'), ('基层医疗','172／172','154／18','56／7／91')])
    for kind,name in TYPES.items():
        figure(kind,'6-2',f'武汉市{name}街道任务状态')
    at('6.3.2')
    para('图6-6和图6-7分别展示两类设施的四维诊断，表6-6按维度汇总高或严重缺口的街道数。按街道等权平均，小学在江汉区的覆盖率为92.93%，江夏区为26.34%。基层医疗在江汉区为83.93%，黄陂区为29.69%，江夏区为31.27%。街道诊断适合定位复核片区，市域人口加权结果见表6-7。')
    diag = []
    for kind,name in TYPES.items():
        d = rows(kind,'diagnosis')
        diag.append([name, *[sum(r[f'{dim}_severity'] in ('high','critical') for r in d)
                              for dim in ('bottomline','scale','access','quality')]])
        figure(kind,'6-3',f'武汉市{name}四维诊断空间分布')
    table('按维度判定为高或严重的街道数', ['设施','底线管控','规模总量','支撑能力','空间品质'], diag)
    para('底线问题数受已纳入图层和证据覆盖限制。小学以基线未覆盖适龄人口为重点人群，其现状重点覆盖由指标定义固定为零，因此空间品质图采用可区分街道的均衡缺口。容量相关诊断应结合学位和基层医疗实际服务能力核验。')
    at('6.3.3')
    para('图6-8和图6-9分别给出两类A3拟建点及街道覆盖变化。各组的推荐点数、坐标去重数和纳入市域复评数一致。表6-7提供统一路网结果，拟建点数用于表征供给投入规模。')
    for kind,name in TYPES.items():
        figure(kind,'6-4',f'武汉市{name}A3拟建点与街道覆盖变化')
    city = []
    for kind,name in TYPES.items():
        for r in rows(kind,'6-8'):
            city.append((name,r['arm'],r['admitted'],fmt(r['coverage'],2,100),fmt(r['gini'],4),
                         fmt(r['average_served_travel_min']),fmt(r['radius_unmet'],2,100),
                         fmt(r['effective_coverage'],2,100)))
    table('现状与四组方案的市域路网复评', ['设施','方案','拟建（处）','C（%）','G','T（分钟）','Uᴿ（%）','EC（%）'],city)
    para('A3较现状分别提高小学和基层医疗覆盖率22.28和27.53个百分点。相较A2，小学A3覆盖率增加2.29个百分点，拟建点增加198处。基层医疗覆盖率增加2.46个百分点，拟建点增加208处。两类A3的市域基尼和规则半径外占比均低于A2。增量反映点位组合和投入规模共同变化，建设与运营成本需另行估算。')
    at('6.3.4')
    para('小学与基层医疗均可用同一流程生成供需诊断及点位比选结果。小学应用需联合核验适龄人口、学段和学位，基层医疗应用需按常住人口、重点人群和机构实际承载能力复核。两类重点人群的分母及规则服务半径不同，数值用来解释各自方案的改善程度。')

    at('6.4')
    para('本节以同街道配对比较方案差异。图6-10和图6-11展示组间变化，表6-8汇总覆盖、均衡、出行与投入差值。覆盖率有效配对数与出行时间有效配对数分别列示。')
    for kind,name in TYPES.items():
        figure(kind,'6-5',f'{name}街道方案配对差')
    comparison = []
    for kind,name in TYPES.items():
        m = {(r['comparison'],r['metric']):r for r in rows(kind,'6-9')}
        for key in ('A1−A0','A2−A1','A3−A2'):
            comparison.append((name,key,f"{m[key,'C']['n']}／{m[key,'T']['n']}",
                               *[fmt(m[key,k]['median'], 4 if k=='G' else 2) for k in ('C','G','T','N')]))
    table('组间街道配对的中位差', ['设施','比较','C／T配对数','ΔC（百分点）','ΔG','ΔT（分钟）','ΔN（处）'],comparison)
    at('6.4.1')
    para('A1相对A0，两类设施的覆盖率中位差均为负，出行时间中位差均为负。该比较同时改变搜索方法和目标组合。由于出行时间只统计已覆盖人口，时间缩短还需结合覆盖人口变化解读。')
    at('6.4.2')
    para('A2相对A1，小学和基层医疗的覆盖率中位差分别为+0.40和+0.81个百分点，同时平均步行时间的街道中位差为正。共同静态界用来衡量方案对同一组目标的满足程度。现场空间准入和千人配置还需适用范围、准确地块以及实测容量资料。')
    at('6.4.3')
    para('图6-12说明四维角色如何提交提案、校验依据并协调目标界，随后由求解器生成可供主体仿真评价的初始点集。A3相对A2的街道覆盖率中位差为小学+0.95、基层医疗+2.12个百分点，两类的拟建点中位差均为+2处。比较同时包含目标协商与主体反馈的变化。')
    figure('primary','6-9','四维价值协商与三类主体反馈机制')
    for kind, name in TYPES.items():
        schemes = {(r['street_name'], r['record']): r for r in rows(kind, 'schemes')
                   if r['status'] == 'ok' and r['metric_basis'] == 'network'}
        same_street = [(r, schemes[street, 'A2']) for (street, phase), r in schemes.items()
                       if phase == 'R0' and (street, 'A2') in schemes]
        delta = [100 * (float(a['C']) - float(b['C'])) for a, b in same_street
                 if a['C'] and b['C']]
        para(f'{name}在R0与A2的{len(delta)}个同街道覆盖率配对中，中位差为{median(delta):+.2f}个百分点。'
             '该比较追踪协商后的初始方案，综合反映批次条件和求解结果。')
    para('按照同一街道的A2静态评价界，小学79个A2达标街道均保持达标。基层医疗88个A2达标街道中87个保持，1个失去达标。共同界达标反映计算口径下的约束表现，规划复核仍需追溯原始条款和空间证据。')
    at('6.4.4')
    para('R1将居民服务分配与设施容量纳入评价，R2按反馈需要扩展候选并可沿用前轮。图6-13和图6-14展示轮次差值。R2较R1的覆盖率中位差为小学+1.23、基层医疗+1.31个百分点。轮次配对包含沿用记录，终选轮次按实际选择统计。')
    for kind,name in TYPES.items():
        figure(kind,'6-6',f'{name}R0—R2轮次变化')

    at('6.5')
    para('在同一街道对照两类设施，有助于在相近地理背景下解释需求、规则和反馈的差异。案例地图均使用一致的街道范围、比例尺和供给查询边界。实心方块表示街道内现状供给，空心方块表示进入供给查询的街道外设施，候选代号对应点位底表。')
    for kind, key, figure_number, table_number in [('medical','6.5.1',15,9),('primary','6.5.2',16,10)]:
        name = TYPES[kind]
        at(key)
        if kind == 'medical':
            para('安山街道基层医疗现状覆盖率为36.20%。查询范围内纳入6条街道内和3条街道外供给记录。运行采用1,000 m规则半径，现状约67.70%的需求人口处于半径之外。协调过程同时记录重点人群目标与半径外占比目标的调整。A2、R0、R1均采用同一组8处点位，覆盖率均为54.36%。')
            para('R1之后，居民主体记录5个优先需求格网，设施主体未提出优先设施，规划主体允许扩展并设置10处上限。R2保留8处，增加两处来自盲区格网的候选P01、P02，并被采用为终选。独立复算覆盖率为55.65%，半径外占比降至51.52%，但基尼升至0.7221，步行时间增至7.72分钟。两新增点均带空间复核标记。')
        else:
            para('安山街道小学现状覆盖率为22.63%。供给集合含3条街道内记录及河垴小学、武汉市江夏区金水武当新村小学两条街道外记录。运行采用500 m规则半径。覆盖目标提案经条款证据核验后取约49.39%，协调器另对半径外占比目标逐轮调整。A2和R0各选8处，重合7处，覆盖率均为49.39%，R0基尼由0.7133降至0.6861。R1沿用R0点集。')
            para('R1之后，居民主体记录5个优先需求格网，设施主体未提出优先设施，规划主体允许扩展至10处。R2保留8处，并加入居民优先候选P01与盲区格网候选P02。独立复算覆盖率为50.14%，重点人群覆盖增至35.55%，平均步行时间缩短至7.88分钟。两个新增点均需复核空间提示。')
        para(f'图6-{figure_number}展示四轮点位对照，表6-{table_number}列示现状与各轮指标。两类案例在R1、R2均未出现模拟容量溢出，扩展应结合未满足需求与主体动作理解。')
        figure(kind,'6-7',f'安山街道{name}方案与点位演变')
        case = [(r['code']+('（终选）' if r['final_selection']=='True' else ''),r['N'],fmt(r['C'],2,100),
                 fmt(r['G'],4),fmt(r['V'],2,100),fmt(r['T']),fmt(r['UR'],2,100))
                for r in rows(kind,'6-11')]
        table(f'安山街道{name}现状及逐轮指标', ['方案','点数','C（%）','G','V（%）','T（分钟）','Uᴿ（%）'],case)

    at('6.6')
    para('表6-11将本章证据对应至课题对详细规划评估、修编与动态管控的需求。诊断结果可以建立短板清单，方案配对和市域复评可以安排比选，案例审计可以解释入选点位的形成过程。')
    table('项目需求与应用证据', ['项目需求','本章验证证据','规划工作接口'], [
        ('融合多源数据','两类172街道任务以人口格网、设施及步行路网联算','按规划单元核对人口与服务入口'),
        ('规则计算与短板诊断','规则半径溯源、四维诊断及街道差异','以实测容量、最新用地和法定条款逐项复核'),
        ('布局优化与情景比选','四组市域复评、街道配对、安山两类反馈案例','结合新增规模与收益开展分期、选址及成本比选'),
        ('过程追溯与动态管控','提案、反馈、点位及终选复算记录','保存阈值和数据版本，供复评与复核')])
    para('两类应用验证共同覆盖现状诊断、规则对照、候选优化和复评。现有方案属于新增设施情景，改扩建、复合共享与存量置换需增加相应候选条件和实施成本。实际应用宜先核查低覆盖街道的路网入口与跨界供给，再结合学位、医疗服务容量和地块准入安排分期比选。')
    doc.add_comment(headings[0].runs, '本章以项目正式批次和双设施复评底表为依据，图表按首次引用顺序编排。市域复评、街道配对及安山案例的统计尺度分别标注。', author='编制说明', initials='编')
    setting = doc.settings.element.find(qn('w:updateFields'))
    if setting is None:
        setting = OxmlElement('w:updateFields')
        doc.settings.element.append(setting)
    setting.set(qn('w:val'), 'true')
    return fig_n, table_n


if __name__ == '__main__':
    full = Document(BASE)
    print('full figures and tables:', build(full))
    full.save(TARGET)
    chapter = Document(BASE)
    print('chapter figures and tables:', build(chapter, standalone=True))
    chapter.save(DATA / '第六章_武汉市公共服务设施应用验证.docx')
