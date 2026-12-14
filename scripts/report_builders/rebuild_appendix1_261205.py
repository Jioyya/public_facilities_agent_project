from copy import deepcopy
from pathlib import Path
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "261205【研究报告】修改（加附件）.docx"
OUTPUT = ROOT / "附件一_公共服务设施综合评估指标体系与智能化评价规则体系_261205.docx"
doc = Document(SOURCE)
body = doc._element.body
keep = False
ended = False
for el in list(body):
    text = "".join(n.text or "" for n in el.iter(qn("w:t")))
    if el.tag == qn("w:p") and text.startswith("附件一 ") and len(text) < 100:
        keep = True
    if el.tag == qn("w:p") and text.startswith("附件二 ") and len(text) < 100:
        ended = True
    if (not keep or ended) and el.tag != qn("w:sectPr"):
        body.remove(el)
assert keep and ended

def put(p, text):
    if p.runs:
        p.runs[0].text = text
        for r in p.runs[1:]:
            r.text = ""
    else:
        p.add_run(text)

replacements = {
    "评价体系由六项通用指标":
    "评估指标按照底线管控、规模总量、支撑能力和空间品质四维组织，并衔接优化投入、容量仿真及共同规则复核。规则库指标目录用于表达全类型设施的配置要求，实际计算指标按设施类型、数据条件和运行阶段装配。本轮小学与基层医疗采用的核心指标见附表1-2。规则数量、目录指标数量和参与本轮计算的指标数量分别统计，规则入库及绑定状态与任务实际调用记录共同说明适用范围。",
    "领域特有指标经扩展字段读取":
    "领域特有指标用于承接不同设施的专业配置要求。教育类包括生均用地、生均建筑面积、班额和师生比，医疗类包括床位、医护配置及建筑用地指标。此类指标需同时具备适用规则、单位、分母及评价数据，才能生成结果。本轮未具备完整数据的项目作为扩展核查项保留，其目录及规则覆盖不能直接计入已完成评价的指标范围。实际调用以研究报告第六章及运行审计为依据。",
    "以下按领域列举典型规则":
    "以下典型规则用于展示设施类型、专业指标和政策要求的对应关系。具体阈值沿用研究报告的规则库示例，使用时核对条款原文、效力、适用地域、设施层级与建设情景。各示例的入库、绑定与实际执行分别登记。武汉应用使用的小学和基层医疗参数以第2节及研究报告第六章为准，其余设施示例用于说明规则组织与扩展方式。",
    "服务半径方面，小学":
    "小学本轮使用500米规则服务半径，来源条款与适用条件随规则溯源记录。覆盖评价采用15分钟步行阈值，诊断覆盖率下限0.90按方法学默认登记。规则半径外占比与步行覆盖率分别计算，两者的距离阈值及用途不同。班额、师生比和生均用地等指标保留专业规则示例，实际执行需有对应容量、师生或用地资料，且需复核具体条款与比较方向。",
    "生均用地面积的阈值":
    "规则库保留不同区位和办学形式下的小学生均用地要求示例，包括中心城区、远城区、完全小学和寄宿制小学。使用时按规则来源、地域、办学形式与单位筛选，结合实测用地面积及学生数计算。相关数值、条件和条款经核验后方可用于具体判断，本轮布局验证未据此形成全市生均用地达标统计。",
    "按领域分布，教育域":
    "按研究报告采用的规则快照，教育、文体、应急、政务和医疗分别为448、299、272、111和246条，五领域合计1376条，另有通用记录37条，合计1413条规则及知识记录。设施词表的类别数量与已有规则覆盖类别数量分别说明。附表1-3列出领域分布，分类丰富程度不能直接用于判断实际计算覆盖或规则质量。",
    "调用路径方面":
    "规则调用以设施适用性、指标语义、执行阶段和数据条件为依据。诊断环节装配阈值与方向，协商环节读取可谈目标的依据，优化环节使用数量限制、候选准入及排序要求，方案复核采用相应固定评价标准。规则记录依次核查来源、适用条件、绑定与编译状态，再核实任务是否实际使用。知识备查、缺数据和缺算子的记录保留状态，更新后重新检查。",
}
for p in doc.paragraphs:
    for prefix, text in replacements.items():
        if p.text.startswith(prefix):
            put(p, text)
            break
    if p.text.startswith("附表1-2"):
        put(p, "附表1-2 四维评价及方案复核核心指标")
    if p.style.style_id in ("1", "21", "31"):
        p.paragraph_format.keep_with_next = True
    if p.text.startswith("附件一 "):
        p.paragraph_format.page_break_before = False

table = doc.tables[1]
rows = [
    ["维度／用途", "指标", "计算定义与统计对象", "方向及单位", "本轮配置与来源"],
    ["底线管控", "现状触发与候选准入", "现状按已实现条件记录问题数，候选另查空间约束及间距", "问题数、条件状态", "结果附检查范围；0.5公里间距为项目设定"],
    ["规模总量", "学位相对缺口", "需求S=Pq/1000，供给E=na，缺口max(0,S−E)/S；P为服务人口", "越小越好；比例", "小学q=65席/千人，a=1080席/处容量假设"],
    ["规模总量", "平均服务人口", "街道服务人口除有效同类设施数，与类型上限比较", "人/处", "医疗10万人/处为本次规则化口径，补点门控另述"],
    ["支撑能力", "步行覆盖率C", "ΣwᵢI(tᵢ≤τ)/Σwᵢ，wᵢ为该设施需求人口", "越高越好；%", "τ=15分钟；诊断下限小学0.90、医疗0.65为默认值"],
    ["支撑能力", "步行时间T", "最近设施时间按对应人口加权；方案统计仅已覆盖人口", "越低越好；分钟", "5 km/h换算；诊断未覆盖处理与方案统计分别标注"],
    ["空间品质", "可达性基尼G", "对扩展两步移动搜索法的单元可达性按需求人口加权", "越低越均衡；无量纲", "本轮诊断上限0.40，方法学默认"],
    ["空间品质", "重点群体覆盖V", "Σuᵢhᵢ/Σuᵢ，群体权重uᵢ在任务开始冻结", "越高越好；%", "小学为基线未覆盖适龄人口；医疗为注册儿童老年群体"],
    ["规则复核", "半径外占比Uᴿ", "需求人口中最近同类设施路网距离超过规则半径的比例", "越低越好；%", "小学500米、医疗1000米；来源与适用条件随任务记录"],
    ["容量仿真", "有效覆盖率EC", "容量配给后有效服务份额的人口加权平均", "越高越好；%", "容量情景指标，现有实测容量不足须披露"],
    ["容量仿真", "溢出率OF", "设施超容量分配人数之和占需求人口的比例", "越低越好；%", "触发阈值0.01为方法学设定，依赖容量配置"],
    ["优化投入", "新增上限K与点数N", "K约束单任务搜索，N为实际输出点；市级整理另计入选", "处", "小学缺口折算且封顶3，医疗门控后封顶3"],
    ["共同复核", "违反量与达标状态", "同一类型同街道按固定共同界计算，强制违反另列", "违反量及达标状态", "保留构成、单位和适用规则；分母为可核验任务"],
]
template_row = deepcopy(table.rows[1]._tr)
for row in list(table._tbl.tr_lst):
    table._tbl.remove(row)
for i, values in enumerate(rows):
    tr = deepcopy(template_row)
    table._tbl.append(tr)
    row = table.rows[-1]
    for c, value in zip(row.cells, values):
        put(c.paragraphs[0], value)
        for extra in c.paragraphs[1:]:
            c._tc.remove(extra._p)
    if i == 0:
        header = OxmlElement("w:tblHeader")
        tr.get_or_add_trPr().append(header)
        for cell in row.cells:
            for run in cell.paragraphs[0].runs:
                run.bold = True

normal = next(p for p in doc.paragraphs if p.text.startswith("领域特有指标用于"))
extra = [
    "本体系采用政策依据、方法学默认和实验情景三类来源标记。指标阈值由规则绑定、规范规则读取及已登记默认配置依次确定。每项记录设施类型、人口基数、供给范围、计算尺度、单位、方向、来源和适用条件。表中的本轮参数适用于小学及基层医疗案例，其他设施需按自身规则与数据装配。",
    "规模评价与空间服务评价采用相应分母。小学规模标准以街道服务人口核算，覆盖与服务分配采用适龄人口近似。基层医疗覆盖使用常住人口，重点群体由年龄波段登记。街道内供给用于规模统计，界外设施经查询及路网判断参与可达分析，需求始终归属本街道。零需求、无供给、缺资料和未搜索分别记录。",
    "空间品质由均衡与群体保障两部分组成，分别输出分项与综合缺口。小学基线弱服务群体在现状布局下覆盖率按定义为零，其缺口可能主导等级。各类型重点群体定义和分母应单独解释，适用阈值以装配记录为准。",
    "人均面积、生均用地、床位配置及功能空间达标等属于专业扩展核查项。须有面积、容量、服务对象或要素清单才能计算。配置达标率的分子为满足核验条件的对象数，分母为资料完整且适用规则明确的对象数，按核查事项分别汇总。当前资料不足的项目登记未计算，不预设全类型统一达标阈值。",
    "方法组比较使用共同现状、冻结人群与固定评价依据。比例变化以百分点表示，时间以分钟表示，基尼保留原尺度。街道配对仅计两侧有效样本，市域复评将实际入选点与现状供给合并后统一重算。共同规则达标、容量情景表现与实施合规分别保留证据。附表1-2与研究报告第四至六章及附件二的公式和参数相互对应。",
]
for text in extra:
    p = normal.insert_paragraph_before(text)
    if normal._p.pPr is not None:
        p._p.insert(0, deepcopy(normal._p.pPr))
    if normal.runs[0]._r.rPr is not None:
        p.runs[0]._r.insert(0, deepcopy(normal.runs[0]._r.rPr))

# 统一典型规则表与本轮默认值的来源，其他条目保留为原库示例。
for row in doc.tables[-1].rows:
    if len(row.cells) >= 6 and row.cells[1].text == "小学" and row.cells[2].text == "覆盖率":
        put(row.cells[4].paragraphs[0], "本轮方法学默认")
        put(row.cells[5].paragraphs[0], "诊断阈值；适用范围见第2节")

for table in doc.tables:
    header = OxmlElement("w:tblHeader")
    table.rows[0]._tr.get_or_add_trPr().append(header)
    for row in table.rows:
        nosplit = OxmlElement("w:cantSplit")
        row._tr.get_or_add_trPr().append(nosplit)

doc.save(OUTPUT)
print(OUTPUT)
