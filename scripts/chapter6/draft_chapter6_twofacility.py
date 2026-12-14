from pathlib import Path
import csv
from docx import Document
from docx.shared import Pt, Cm

root = Path(__file__).resolve().parents[2]
out = root / 'outputs/chapter6_twofacility'
source = (root / 'outputs/chapter6_primary_revised/第六章_武汉市小学应用验证.md').read_text(encoding='utf8')
source = source.replace('本章以武汉市小学为完整验证对象。实验包括街道现状诊断、四种方法的拟建方案对照，以及跨街道服务网络的合并复评。安山街道案例进一步追踪规则、协商及主体反馈如何改变候选点。医疗小节保留在本章结构中，跨类型效果比较随相同口径的证据补入。', '本章以武汉市小学和基层医疗卫生机构为验证对象，采用街道诊断、方法对照、主体反馈和市域统一网络复评，检验前述技术方法在不同服务对象下的应用。典型案例追踪规则、协商与反馈对方案的作用。')
source = source.replace('保留“现状短板、规则依据、反馈动作、点位变化、独立复算”的结构。医疗批次达到与小学一致的证据要求后，补入适配的服务人口和容量定义以及点位证据图。', '安山街道基层医疗现状覆盖率为36.20%。静态规则方案和协商后初始方案均选取8处点位，覆盖率为54.36%；主体仿真修正后沿用该点集。反馈后再优化保留8处并增加2处，形成10处终选点位，覆盖率升至55.65%，规则服务半径外人口占比由52.71%降至51.52%；可达性基尼由0.7085升至0.7221，已覆盖人口平均出行时间由7.71分钟升至7.72分钟。该案例说明覆盖收益伴随均衡和出行指标的变化，终选点集的整体效果应结合容量假设及空间筛查记录解读。')
source = source.replace('本章的完整统计只覆盖小学。不同类型的效果比较，应在各自完成同口径覆盖、容量及规则核验后进行。', '两类设施分别按适龄人口与常住人口组织需求，重点人群及供给容量口径并不相同，解释结果时应分别说明。')
source = source.replace('医疗小节保留在本章结构中，跨类型效果比较随相同口径的证据补入。', '')

additions = {
'### 6.1.2 数据版本与计算口径': '基层医疗卫生机构以常住人口为需求，重点人群权重和容量按该类设施配置计算。两个设施类型各自在统一市域网络内复评，市域结果与街道配对结果分别报告。现有历史基础库缺少可直接核对的快照标识，报告期补算需与历史运行记录区别。',
'### 6.3.1 街道级任务完成情况': '基层医疗的两批实验均覆盖172个计划街道，A0、A1、A2各有154个有效方案和18个空方案；A3有154个唯一终选，其中56个来自R0、7个来自R1、91个来自R2。空方案应按运行状态解释，不能直接视为没有服务需求。',
'### 6.3.3 空间优化结果': '基层医疗市域统一网络复评使用约1260.53万需求人口及1027处现状设施。现状覆盖率为51.84%；A0、A1、A2和A3分别为77.52%、75.23%、76.92%和79.37%，对应新增点位分别为930、965、969和1177处。A3较A2提高覆盖率2.46个百分点，增加208处点位；基尼由0.6908降至0.6832，规则半径外占比由36.20%降至32.74%。这些结果反映整组方案和投入共同变化；现状设施容量采用规则或方法学默认值，实施前需补充实测资料。',
'### 6.4.1 多目标方法对照': '基层医疗154个有效配对中，A1相对A0的覆盖率中位差为−1.30个百分点；出行时间有153个有效配对，中位差为−0.23分钟。搜索方法和目标组合同时改变，结果说明出行改善可能伴随覆盖下降。',
'### 6.4.2 规则模块效应': '基层医疗154个覆盖率有效配对中，A2相对A1的中位差为+0.81个百分点；出行时间153个配对的中位差为+0.13分钟。规则组比较涉及运行设置的实际差异，达标情况需以共同评价界和可用证据单独核验。',
'### 6.4.3 完整协商栈效应': '基层医疗终选相对A2的154个覆盖率配对中，中位差为+2.12个百分点，基尼中位差为−0.0123，新增点数中位差为+2处；该比较反映协商和反馈的组合结果，不代表单一环节的独立效应。',
'### 6.4.4 三主体反馈效应': '基层医疗154个轮次配对中，R1相对R0的覆盖率中位差为零；R2相对R1的覆盖率中位差为+1.305个百分点、基尼中位差为−0.00205，新增点数中位差为1处。该统计包含沿用方案，应结合实际触发动作和评价口径解释。',
}
for heading, text in additions.items():
    source = source.replace(heading, heading+'\n\n'+text, 1)

doc = Document()
base = Document(root / '验收章节合编/项目技术报告_完整文稿_修订版.docx')
normal = doc.styles['Normal']; normal.font.name = '宋体'; normal.font.size = Pt(10.5)
section = doc.sections[0]; section.top_margin = Cm(2.54); section.bottom_margin = Cm(2.54)
table = None
for line in source.splitlines():
    line = line.strip()
    if not line:
        table = None
        continue
    if line.startswith('|'):
        cells = [x.strip() for x in line.strip('|').split('|')]
        if all(set(x) <= set('-: ') for x in cells): continue
        if table is None:
            table = doc.add_table(rows=0, cols=len(cells))
            table.style = 'Table Grid'
        row = table.add_row().cells
        for cell, value in zip(row, cells): cell.text = value
        continue
    table = None
    if line.startswith('# '): doc.add_heading(line[2:], level=1)
    elif line.startswith('## '): doc.add_heading(line[3:], level=2)
    elif line.startswith('### '): doc.add_heading(line[4:], level=3)
    else: doc.add_paragraph(line.replace('**',''))
doc.save(out / '第六章_双设施验证_文本工作稿.docx')
(out / '第六章_双设施验证_文本工作稿.md').write_text(source, encoding='utf8')
print('saved', len(doc.paragraphs), 'paragraphs', 'reference paragraphs', len(base.paragraphs))
