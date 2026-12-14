from copy import deepcopy
from pathlib import Path
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

root = Path(__file__).resolve().parents[2]
doc = Document(root / "261205【研究报告】修改（加附件）.docx")
body = doc._element.body
active = False
finished = False
for el in list(body):
    text = "".join(n.text or "" for n in el.iter(qn("w:t")))
    if el.tag == qn("w:p") and text == "结论与应用展望":
        active = True
    if active and el.tag == qn("w:p") and text == "局限与后续工作":
        finished = True
    if (not active or finished) and el.tag != qn("w:sectPr"):
        body.remove(el)
assert active and finished

def replace(p, text):
    if p.runs:
        p.runs[0].text = text
        for run in p.runs[1:]:
            run.text = ""
    else:
        p.add_run(text)

def explicit_heading(p, text):
    replace(p, text)
    pr = p._p.get_or_add_pPr()
    old = pr.find(qn("w:numPr"))
    if old is not None:
        pr.remove(old)
    num = OxmlElement("w:numPr")
    ident = OxmlElement("w:numId")
    ident.set(qn("w:val"), "0")
    num.append(ident)
    pr.append(num)
    p.paragraph_format.keep_with_next = True
    p.paragraph_format.page_break_before = False

for p in doc.paragraphs:
    if p.text == "结论与应用展望":
        explicit_heading(p, "第7章 结论与应用展望")
    elif p.text == "主要结论":
        explicit_heading(p, "7.1 结论")
    elif p.text.startswith("本课题以公共服务设施布局优化为切入点"):
        replace(p, "本课题以公共服务设施布局优化为切入点，围绕多源空间数据与人工智能协同支撑国土空间品质提升，开展了数据底座构建、政策知识与规则组织、四维评估诊断及多智能体协商优化研究，并以武汉市小学和基层医疗卫生机构进行应用验证。本章综合技术研发与应用验证成果，总结主要结论，阐述研究的学术价值和行业应用价值，并结合现有条件提出后续研究方向。")
    elif "诊断因此将其列为本期未进入新增选址搜索的任务" in p.text:
        replace(p, p.text.replace("诊断因此将其列为本期未进入新增选址搜索的任务", "规模门控据此将其列为本期未进入新增选址搜索的任务"))
    if p.text.startswith(("（一）", "（二）", "（三）", "（四）", "（五）", "（六）")):
        p.paragraph_format.keep_with_next = True

normal = next(p for p in doc.paragraphs if p.text.startswith("课题采用PostgreSQL"))
h2 = next(p for p in doc.paragraphs if p.text == "7.1 结论")
# 使用报告原三级标题模板，延续字体、字号和段落间距。
source = Document(root / "261205【研究报告】修改（加附件）.docx")
h3 = next(p for p in source.paragraphs if p.style.style_id == "31" and p.text.strip())

def add_heading(text, template):
    el = deepcopy(template._p)
    body.insert(len(body) - 1, el)
    from docx.text.paragraph import Paragraph
    p = Paragraph(el, doc._body)
    explicit_heading(p, text)

def add_body(text):
    el = deepcopy(normal._p)
    body.insert(len(body) - 1, el)
    from docx.text.paragraph import Paragraph
    p = Paragraph(el, doc._body)
    replace(p, text)
    p.paragraph_format.keep_with_next = False

add_heading("7.2 应用拓展", h2)
add_heading("7.2.1 学术价值", h3)
for text in [
    "本研究将自然语言政策知识、空间分析和多目标优化纳入统一的设施配置研究框架，建立了从条款依据到指标标准、诊断任务和空间方案的关联关系。政策规则通过适用性匹配和计算表达参与评价与求解，空间计算结果又为目标调整和方案复核提供证据。该方法为研究规划规范如何影响空间决策提供了可追溯的分析路径，也为大语言模型与传统地理计算方法的协同应用积累了案例。",
    "研究区分设施规模、空间可达与容量配给后的服务效果，使设施配置问题能够从总量、位置和承载三个层次展开。武汉应用显示，规模满足要求与空间覆盖不足可能同时存在，覆盖改善也受到容量和服务分配方式影响。将这些差异纳入统一诊断，有助于解释设施配置评价中数量达标与实际服务获得之间的关系，并为不同性质问题选择相应优化措施提供方法依据。",
    "两层智能体协作进一步将价值目标与服务行为连接起来。价值层围绕规则和诊断证据形成目标建议，主体层依据需求分配与容量反馈检验方案，空间求解承担位置组合与指标权衡。各环节保留中间结果，使研究能够同时观察方案效果和形成过程，为分析目标冲突、条件反馈及模型辅助决策的作用方式提供可检查的研究对象。现有方法对照和案例支持对过程关联及方案差异的解释，独立模块贡献可在此基础上继续开展受控验证。",
]:
    add_body(text)
add_heading("7.2.2 行业应用价值", h3)
for text in [
    "本研究可为详细规划评估、公共服务设施专项规划和社区生活圈配置分析提供技术支撑。统一需求单元、分类设施数据与规则依据能够支持街道内部的服务测算，帮助识别规模不足、覆盖盲区和分布不均等问题。规划人员可据此形成分类型短板清单，结合实际学位、医疗服务能力及道路条件，确定需要重点复核的区域和设施。",
    "在方案编制与比选中，研究形成的街道候选、市级入选清单和统一评价结果，可用于比较不同位置组合的服务收益及投入规模。规模门控帮助明确本期新增配置条件，市级整理支持检查跨街道间距和重复覆盖，协商与反馈记录则说明方案调整的依据。上述成果能够辅助规划人员开展选址、分期和多方案比较，并在地块、权属、建设成本与运营资料补充后进一步深化。",
    "研究还提供了支持规划成果复核与更新的组织方式。规则来源、计算配置、诊断结果和方案过程按任务关联保存，便于在政策、人口或设施条件变化后定位受影响内容并开展复评。结合现有网页工具，可逐步完善规则查询、诊断展示、方案比较和过程解释功能，形成面向规划编制、评估与管理人员的辅助分析流程。",
    "向其他设施类型或地区拓展时，可沿用数据组织、规则装配、诊断和求解的总体框架，分别补充当地政策依据、服务对象、供给能力和评价参数。新增类型应经过独立的数据核查和应用验证，再形成相应的规划使用范围。",
]:
    add_body(text)
add_heading("7.3 研究展望", h2)
for text in [
    "当前研究主要受到数据精度、验证范围和实验条件的限制。小学学位与基层医疗容量采用情景假设，实际服务能力资料仍需补充。规则的适用条件、空间准入依据及部分指标数据也有待完善。后续应优先核实实际容量、服务对象、路网入口和地块条件，更新诊断与优化输入，并通过参数敏感性分析检验结果稳定性。",
    "方法验证主要围绕小学和基层医疗的新增选址展开，现有对照同时包含部分配置与投入变化，模型过程证据仍需进一步完整记录。下一步可固定候选、评价器和搜索预算，开展单模块对照及多随机种子实验，完善模型调用、提案采纳和结果复算记录，增强对各环节贡献与运行成本的判断。",
    "在应用深化方面，可逐步纳入改扩建、迁建、功能复合、共享使用及交通衔接等情景，结合费用、建设时序和运营资源开展综合比选。在此基础上，将诊断清单、方案评价和规则追溯衔接规划业务流程，随人口、设施和政策更新持续复评，推进技术成果的实际应用。",
]:
    add_body(text)

# 独立章节无图片，解除主文档的未用图像关系，避免携带整份报告素材。
outlook = False
short_texts = iter([
    "当前研究受数据精度、验证范围和实验条件限制。小学学位与基层医疗容量采用情景假设，规则适用和空间准入证据仍需完善。后续应补充实际容量、服务对象、路网入口及地块资料，更新诊断与优化输入，并开展参数敏感性分析。",
    "现有验证聚焦小学和基层医疗新增选址，部分对照同时包含配置与投入变化，模型过程证据仍需完善。下一步应固定候选、评价器和搜索预算，开展单模块对照及多随机种子实验，补齐模型调用、提案采纳和结果复算记录，检验各环节贡献及稳定性。",
    "后续可纳入改扩建、迁建、功能复合、共享使用和交通衔接等情景，结合费用、建设时序及运营条件开展比选，并将诊断、方案评价与规则追溯衔接规划业务，随人口、设施和政策更新持续复评。",
])
for p in doc.paragraphs:
    if p.text == "7.3 研究展望":
        outlook = True
    elif outlook and p.text.strip():
        replace(p, next(short_texts))
for key, rel in list(doc.part.rels.items()):
    if rel.reltype.endswith("/image"):
        doc.part.drop_rel(key)
path = root / "第七章_结论与应用展望_完整修订版.docx"
doc.save(path)
print(path)
