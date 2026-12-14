"""构建《项目报告撰写框架与大纲》Word 版。

用法：
    python project/scripts/report_builders/build_report_outline_docx.py

读取 project/report/项目报告撰写框架与大纲.md，输出同名 .docx。
支持：封面、文档信息、自动目录域、标题层级、正文首行缩进、项目符号、
编号列表、管道表格（深色表头/隔行底纹/跨页表头重复）、代码块、引用块、
页眉页脚与页码。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

PROJECT = Path(__file__).resolve().parents[2]
SRC = PROJECT / "report" / "项目报告撰写框架与大纲.md"
DST = PROJECT / "report" / "项目报告撰写框架与大纲.docx"

NAVY = RGBColor(0x1F, 0x38, 0x64)
GRAY = RGBColor(0x59, 0x59, 0x59)
BODY_PT = 10.5
TABLE_PT = 8.5

CONFIG = {
    "title": "项目报告撰写框架与大纲",
    "subtitle": "结题研究报告的编制方案 · 章节大纲 · 证据链设计",
    "version": "V1.1",
    "date": "2026 年 11 月 24 日",
    "scope": "武汉市 13 区 172 街道 × 5 类公共服务设施",
    "nature": "报告编制方案（不替代报告正文）",
    "org": "课 题 组",
    "header": "项目报告撰写框架与大纲",
    "intro": "本文件用于统一报告的结构、口径与证据标准，不替代报告正文。第 1—2 部分回答“项目书要什么、工作怎么拆”，第 3—4 部分给出报告章节树与逐章大纲，第 5—7 部分锁定三个证明目标的证据链、实验联动与图表清单，第 8—11 部分管执行、排期、风险与交稿自检。实验完成后以本文件为基线升版 V2.0，只更新状态与数值，不改章节结构。",
    "doc_rows": [
        ["V1.1", "2026-11-24", "在 V1.0 基础上增补：与现有九章框架的衔接、三层研究范围、申请与实施差异、十一条写作纪律；修正表格排版与自检清单", "现行"],
        ["V1.0", "2026-11-24", "首版：项目书承接矩阵、章节大纲、三目标证据链、2×4×3 实验矩阵、图表清单、排期与自检", "已被 V1.1 替代"],
    ],
    "reader_rows": [
        ["项目负责人 / 统稿人", "第 1、3、6、9、11 部分；据此排期与验收"],
        ["方法撰写人", "第 4 部分第 2—5、9 章 + 第 5 部分；据此写方法与消融"],
        ["数据与实验执行人", "第 2、6、8 部分；据此改造代码与跑批"],
        ["案例与成果撰写人", "第 4 部分第 8、10 章 + 第 7 部分；据此出案例与图件"],
    ],
}


def set_run_font(run, ascii_font="Times New Roman", cn_font="宋体", size=BODY_PT,
                 bold=None, color=None):
    run.font.name = ascii_font
    run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), cn_font)
    rfonts.set(qn("w:ascii"), ascii_font)
    rfonts.set(qn("w:hAnsi"), ascii_font)


def shade(element, fill):
    tcpr = element.get_or_add_tcPr() if hasattr(element, "get_or_add_tcPr") else None
    if tcpr is None:
        return
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tcpr.append(shd)


def _insert_after_style(ppr, el):
    """按 OOXML 顺序把 pBdr/shd 放在 pStyle 之后、spacing 之前。"""
    pstyle = ppr.find(qn("w:pStyle"))
    if pstyle is not None:
        pstyle.addnext(el)
    else:
        ppr.insert(0, el)


def para_shade(par, fill):
    ppr = par._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    _insert_after_style(ppr, shd)


def para_border_left(par, color="1F3864", size=12):
    ppr = par._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    left = OxmlElement("w:left")
    left.set(qn("w:val"), "single")
    left.set(qn("w:sz"), str(size))
    left.set(qn("w:space"), "6")
    left.set(qn("w:color"), color)
    borders.append(left)
    pstyle = ppr.find(qn("w:pStyle"))
    if pstyle is not None:
        pstyle.addnext(borders)
    else:
        ppr.insert(0, borders)


def para_bottom_border(par, color="1F3864", size=8):
    ppr = par._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color)
    borders.append(bottom)
    pstyle = ppr.find(qn("w:pStyle"))
    if pstyle is not None:
        pstyle.addnext(borders)
    else:
        ppr.insert(0, borders)


def add_field(par, instr, placeholder="", size=8.5):
    run = par.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    run._r.append(fld_begin)
    run2 = par.add_run()
    instr_el = OxmlElement("w:instrText")
    instr_el.set(qn("xml:space"), "preserve")
    instr_el.text = instr
    run2._r.append(instr_el)
    run3 = par.add_run()
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    run3._r.append(fld_sep)
    if placeholder:
        r = par.add_run(placeholder)
        set_run_font(r, size=size, color=GRAY)
    run4 = par.add_run()
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run4._r.append(fld_end)


def add_toc(doc):
    par = doc.add_paragraph()
    par.paragraph_format.space_before = Pt(6)
    par.paragraph_format.space_after = Pt(6)
    levels = CONFIG.get("toc_levels", "1-2")
    add_field(par, f'TOC \\o "{levels}" \\h \\z \\u', "目录将在打开文档后自动生成；如未显示，请全选后按 F9 更新域。")


INLINE_RE = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`")


def add_inline(par, text, size=BODY_PT, color=None, base_bold=False):
    pos = 0
    for m in INLINE_RE.finditer(text):
        if m.start() > pos:
            r = par.add_run(text[pos:m.start()])
            set_run_font(r, size=size, bold=base_bold, color=color)
        if m.group(1) is not None:
            r = par.add_run(m.group(1))
            set_run_font(r, size=size, bold=True, color=color)
        else:
            r = par.add_run(m.group(2))
            set_run_font(r, ascii_font="Consolas", cn_font="宋体", size=size - 1,
                         bold=base_bold, color=color)
        pos = m.end()
    if pos < len(text):
        r = par.add_run(text[pos:])
        set_run_font(r, size=size, bold=base_bold, color=color)


def add_body(doc, text, indent=True):
    par = doc.add_paragraph()
    pf = par.paragraph_format
    pf.line_spacing = 1.35
    pf.space_before = Pt(0)
    pf.space_after = Pt(3)
    if indent:
        pf.first_line_indent = Pt(BODY_PT * 2)
    par.alignment = (WD_ALIGN_PARAGRAPH.LEFT if "`" in text
                     else WD_ALIGN_PARAGRAPH.JUSTIFY)
    add_inline(par, text)
    return par


def add_bullet(doc, text):
    par = doc.add_paragraph()
    pf = par.paragraph_format
    pf.left_indent = Pt(BODY_PT * 2)
    pf.first_line_indent = Pt(-BODY_PT)
    pf.line_spacing = 1.3
    pf.space_after = Pt(2)
    add_inline(par, "• " + text)


def add_numbered(doc, text):
    par = doc.add_paragraph()
    pf = par.paragraph_format
    pf.left_indent = Pt(BODY_PT * 2.4)
    pf.first_line_indent = Pt(-BODY_PT * 1.2)
    pf.line_spacing = 1.3
    pf.space_after = Pt(2)
    add_inline(par, text)


def add_check(doc, text):
    par = doc.add_paragraph()
    pf = par.paragraph_format
    pf.left_indent = Pt(BODY_PT * 2)
    pf.first_line_indent = Pt(-BODY_PT)
    pf.line_spacing = 1.3
    pf.space_after = Pt(2)
    add_inline(par, "☐ " + text)


def add_code(doc, lines):
    for line in lines:
        par = doc.add_paragraph()
        pf = par.paragraph_format
        pf.left_indent = Pt(10)
        pf.line_spacing = 1.0
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)
        r = par.add_run(line if line else " ")
        set_run_font(r, ascii_font="Consolas", cn_font="宋体", size=8.5)
        para_shade(par, "F2F2F2")


def add_quote(doc, text):
    par = doc.add_paragraph()
    pf = par.paragraph_format
    pf.left_indent = Pt(14)
    pf.right_indent = Pt(6)
    pf.line_spacing = 1.3
    pf.space_before = Pt(4)
    pf.space_after = Pt(6)
    para_shade(par, "F7F7F7")
    para_border_left(par, "8EA9DB", 18)
    add_inline(par, text, size=BODY_PT - 0.5, color=GRAY)


def set_cell_text(cell, text, bold=False, color=None, size=TABLE_PT, align=None):
    cell.text = ""
    par = cell.paragraphs[0]
    par.paragraph_format.space_before = Pt(1)
    par.paragraph_format.space_after = Pt(1)
    par.paragraph_format.line_spacing = 1.0
    if align is not None:
        par.alignment = align
    add_inline(par, text, size=size, color=color, base_bold=bold)


def _plain_len(text):
    t = re.sub(r"\*\*|`", "", text or "")
    return len(t.strip())


def _column_widths(rows, n_cols, total_cm=15.9):
    body = rows[1:] if len(rows) > 1 else rows
    stats = []
    for j in range(n_cols):
        lens = sorted((_plain_len(r[j]) for r in body if j < len(r)), reverse=True)
        top = lens[:2] if len(lens) >= 2 else lens
        stats.append(sum(top) / len(top) if top else 1)
    weights = [max(4.0, min(48.0, s)) ** 0.8 for s in stats]
    min_cm = 2.2 if n_cols >= 5 else (2.4 if n_cols == 4 else 2.6)
    fixed = {}
    remaining = total_cm
    while True:
        free = [j for j in range(n_cols) if j not in fixed]
        s = sum(weights[j] for j in free) or 1
        cand = {j: remaining * weights[j] / s for j in free}
        small = [j for j in cand if cand[j] < min_cm]
        if not small:
            fixed.update(cand)
            break
        for j in small:
            fixed[j] = min_cm
            remaining -= min_cm
    return [fixed[j] for j in range(n_cols)]


def add_table(doc, rows):
    n_cols = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=n_cols)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False

    tblpr = table._tbl.tblPr
    tblw = tblpr.find(qn("w:tblW"))
    if tblw is None:
        tblw = OxmlElement("w:tblW")
        tblpr.append(tblw)
    tblw.set(qn("w:w"), "0")
    tblw.set(qn("w:type"), "auto")

    widths = _column_widths(rows, n_cols)
    fs = 8.2 if n_cols >= 6 else TABLE_PT

    for i, row in enumerate(rows):
        tr = table.rows[i]
        trpr = tr._tr.get_or_add_trPr()
        cant = OxmlElement("w:cantSplit")
        trpr.append(cant)
        if i == 0:
            th = OxmlElement("w:tblHeader")
            trpr.append(th)
        for j in range(n_cols):
            cell = table.cell(i, j)
            cell.width = Cm(widths[j])
            txt = row[j] if j < len(row) else ""
            if i == 0:
                set_cell_text(cell, txt, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF),
                              size=fs, align=WD_ALIGN_PARAGRAPH.CENTER)
                shade(cell._tc, "1F3864")
            else:
                set_cell_text(cell, txt, size=fs, align=WD_ALIGN_PARAGRAPH.LEFT)
                if i % 2 == 0:
                    shade(cell._tc, "F2F5FA")

    for j in range(n_cols):
        table.columns[j].width = Cm(widths[j])

    # 表后留白
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.line_spacing = 1.0


def configure_styles(doc):
    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(BODY_PT)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")

    specs = [("Heading 1", "黑体", 16, NAVY), ("Heading 2", "黑体", 13.5, NAVY),
             ("Heading 3", "黑体", 11.5, RGBColor(0, 0, 0))]
    for name, cn, size, color in specs:
        st = doc.styles[name]
        st.font.name = "Times New Roman"
        st.font.size = Pt(size)
        st.font.bold = True
        st.font.color.rgb = color
        st.element.rPr.rFonts.set(qn("w:eastAsia"), cn)
        st.paragraph_format.keep_with_next = True
        st.paragraph_format.space_before = Pt(10 if name != "Heading 1" else 6)
        st.paragraph_format.space_after = Pt(6)


def add_header_footer(section):
    header = section.header
    hp = header.paragraphs[0]
    hp.text = ""
    r1 = hp.add_run(CONFIG["header"])
    set_run_font(r1, size=8.5, bold=True, color=NAVY)
    r2 = hp.add_run("　｜　多源空间数据与AI协同驱动国土空间品质提升与优化关键技术")
    set_run_font(r2, size=8, color=GRAY)
    para_bottom_border(hp, "BFBFBF", 4)

    footer = section.footer
    fp = footer.paragraphs[0]
    fp.text = ""
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = fp.add_run("第 ")
    set_run_font(r, size=8.5, color=GRAY)
    add_field(fp, "PAGE", "1")
    r = fp.add_run(" 页 / 共 ")
    set_run_font(r, size=8.5, color=GRAY)
    add_field(fp, "NUMPAGES", "1")
    r = fp.add_run(" 页")
    set_run_font(r, size=8.5, color=GRAY)


def add_cover(doc):
    for _ in range(3):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("湖北省空间规划研究院开放课题")
    set_run_font(r, cn_font="楷体", size=12, color=GRAY)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(10)
    r = p.add_run("多源空间数据与AI协同驱动\n国土空间品质提升与优化关键技术")
    set_run_font(r, cn_font="黑体", size=17, bold=True, color=NAVY)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(28)
    r = p.add_run(CONFIG["title"])
    set_run_font(r, cn_font="黑体", size=28, bold=True)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    r = p.add_run(CONFIG["subtitle"])
    set_run_font(r, cn_font="楷体", size=12.5, color=GRAY)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(24)
    r = p.add_run("—" * 30)
    set_run_font(r, size=10, color=RGBColor(0xBF, 0xBF, 0xBF))

    for _ in range(2):
        doc.add_paragraph()

    meta = [("版　　本", CONFIG["version"]),
            ("编制日期", CONFIG["date"]),
            ("适用范围", CONFIG["scope"]),
            ("文档性质", CONFIG["nature"])]
    table = doc.add_table(rows=len(meta), cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, (k, v) in enumerate(meta):
        c0, c1 = table.cell(i, 0), table.cell(i, 1)
        set_cell_text(c0, k, bold=True, size=11, align=WD_ALIGN_PARAGRAPH.RIGHT)
        set_cell_text(c1, v, size=11)
    table.autofit = True

    for _ in range(4):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(CONFIG["org"])
    set_run_font(r, cn_font="黑体", size=12)


def add_doc_control(doc):
    p = doc.add_paragraph()
    r = p.add_run("文档说明")
    set_run_font(r, cn_font="黑体", size=12, bold=True, color=NAVY)
    para_bottom_border(p, "1F3864", 6)

    rows = [["版本", "日期", "修订内容", "状态"]] + [list(r) for r in CONFIG["doc_rows"]]
    add_table(doc, rows)

    add_body(doc, CONFIG["intro"], indent=True)

    rows2 = [["阅读对象", "建议读法"]] + [list(r) for r in CONFIG["reader_rows"]]
    add_table(doc, rows2)


def parse_table(lines):
    rows = []
    for line in lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        rows.append(cells)
    return rows


def build():
    text = SRC.read_text(encoding="utf-8")
    lines = text.splitlines()

    doc = Document()
    configure_styles(doc)
    section = doc.sections[0]
    section.page_height = Cm(29.7)
    section.page_width = Cm(21.0)
    section.top_margin = Cm(2.4)
    section.bottom_margin = Cm(2.2)
    section.left_margin = Cm(2.5)
    section.right_margin = Cm(2.2)
    add_header_footer(section)

    # 文档属性
    doc.core_properties.title = CONFIG["title"]
    doc.core_properties.subject = "多源空间数据与AI协同驱动国土空间品质提升与优化关键技术"
    doc.core_properties.author = "课题组"
    doc.core_properties.comments = "V1.1 2026-11-24"

    add_cover(doc)
    doc.add_page_break()
    add_doc_control(doc)
    doc.add_page_break()

    # 目录
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("目　　录")
    set_run_font(r, cn_font="黑体", size=18, bold=True, color=NAVY)
    p.paragraph_format.space_after = Pt(10)
    add_toc(doc)

    i = 0
    in_code = False
    code_buf = []
    first_h1 = True
    while i < len(lines):
        raw = lines[i]
        line = raw.rstrip()
        stripped = line.strip()

        if stripped.startswith("```"):
            if not in_code:
                in_code = True
                code_buf = []
            else:
                add_code(doc, code_buf)
                in_code = False
                spacer = doc.add_paragraph()
                spacer.paragraph_format.space_before = Pt(0)
                spacer.paragraph_format.space_after = Pt(0)
                spacer.paragraph_format.line_spacing = 1.0
                sr = spacer.add_run("")
                set_run_font(sr, size=4)
            i += 1
            continue
        if in_code:
            code_buf.append(line)
            i += 1
            continue

        if not stripped:
            i += 1
            continue

        if stripped == "---":
            i += 1
            continue

        # 表格
        if stripped.startswith("|"):
            block = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                block.append(lines[i])
                i += 1
            add_table(doc, parse_table(block))
            continue

        # 标题
        m = re.match(r"^(#{1,3})\s+(.*)$", stripped)
        if m:
            level = len(m.group(1))
            title = m.group(2).strip()
            par = doc.add_paragraph(style=f"Heading {level}")
            if level == 1:
                par.paragraph_format.page_break_before = True
                first_h1 = False
                r = par.add_run(title)
                set_run_font(r, cn_font="黑体", size=16, bold=True, color=NAVY)
                para_bottom_border(par, "1F3864", 8)
            elif level == 2:
                r = par.add_run(title)
                set_run_font(r, cn_font="黑体", size=13.5, bold=True, color=NAVY)
            else:
                r = par.add_run(title)
                set_run_font(r, cn_font="黑体", size=11.5, bold=True)
            i += 1
            continue

        # 引用
        if stripped.startswith(">"):
            add_quote(doc, stripped.lstrip("> ").strip())
            i += 1
            continue

        # 复选框
        if stripped.startswith("- [ ]"):
            add_check(doc, stripped[5:].strip())
            i += 1
            continue

        # 项目符号
        if stripped.startswith("- "):
            add_bullet(doc, stripped[2:].strip())
            i += 1
            continue

        # 编号列表
        if re.match(r"^\d+\.\s", stripped):
            add_numbered(doc, stripped)
            i += 1
            continue

        add_body(doc, stripped)
        i += 1

    # 让 Word 打开时更新目录与页码域（按 OOXML 顺序放在 w:compat 之前）
    settings = doc.settings.element
    update = OxmlElement("w:updateFields")
    update.set(qn("w:val"), "true")
    compat = settings.find(qn("w:compat"))
    if compat is not None:
        compat.addprevious(update)
    else:
        settings.append(update)

    doc.save(str(DST))
    print(f"OK -> {DST}")
    print(f"paragraphs={len(doc.paragraphs)} tables={len(doc.tables)}")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        DST = Path(sys.argv[1]).resolve()
    if len(sys.argv) > 2:
        SRC = Path(sys.argv[2]).resolve()
    if len(sys.argv) > 3:
        cfg = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
        CONFIG.update(cfg)
    build()
