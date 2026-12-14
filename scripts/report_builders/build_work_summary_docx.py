# -*- coding: utf-8 -*-
"""构建《工作总结报告》Word 版。

读取 project/工作报告/工作总结报告.md，
输出 project/工作报告/【工作总结】多源空间数据与AI协同驱动国土空间品质提升与优化关键技术.docx
支持：封面、编写/审核页、目录域、标题层级（##章 ###节 ####小节）、粗体行内、
管道表格（表头底纹、隔行底纹、跨页重复表头）、首行缩进正文、页眉页脚页码。
"""
from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

PROJECT = Path(__file__).resolve().parents[1]
SRC = PROJECT / "工作报告" / "工作总结报告.md"
DST = PROJECT / "工作报告" / "【工作总结】多源空间数据与AI协同驱动国土空间品质提升与优化关键技术.docx"

GRAY = RGBColor(0x59, 0x59, 0x59)
BLACK = RGBColor(0, 0, 0)
NAVY = RGBColor(0x1F, 0x38, 0x64)
BODY_PT = 12.0
TABLE_PT = 9.0
INLINE_RE = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`")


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


def shade_cell(cell, fill):
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tcpr.append(shd)


def para_bottom_border(par, color="BFBFBF", sz=4):
    ppr = par._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(sz))
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color)
    borders.append(bottom)
    ppr.append(borders)


def add_field(par, instr, placeholder=""):
    run = par.add_run()
    b = OxmlElement("w:fldChar")
    b.set(qn("w:fldCharType"), "begin")
    run._r.append(b)
    run2 = par.add_run()
    instr_el = OxmlElement("w:instrText")
    instr_el.set(qn("xml:space"), "preserve")
    instr_el.text = instr
    run2._r.append(instr_el)
    run3 = par.add_run()
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    run3._r.append(sep)
    if placeholder:
        r = par.add_run(placeholder)
        set_run_font(r, size=9, color=GRAY)
    run4 = par.add_run()
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run4._r.append(end)


def add_inline(par, text, size=BODY_PT, base_bold=False):
    pos = 0
    for m in INLINE_RE.finditer(text):
        if m.start() > pos:
            r = par.add_run(text[pos:m.start()])
            set_run_font(r, size=size, bold=base_bold)
        if m.group(1) is not None:
            r = par.add_run(m.group(1))
            set_run_font(r, size=size, bold=True)
        else:
            r = par.add_run(m.group(2))
            set_run_font(r, ascii_font="Consolas", size=size - 1, bold=base_bold)
        pos = m.end()
    if pos < len(text):
        r = par.add_run(text[pos:])
        set_run_font(r, size=size, bold=base_bold)


def add_body(doc, text, size=BODY_PT, indent=True):
    par = doc.add_paragraph()
    pf = par.paragraph_format
    pf.line_spacing = 1.4
    pf.space_before = Pt(0)
    pf.space_after = Pt(3)
    if indent:
        pf.first_line_indent = Pt(size * 2)
    par.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    add_inline(par, text, size=size)
    return par


def _plain_len(text):
    return len(re.sub(r"\*\*|`", "", text or "").strip())


def _column_widths(rows, n_cols, total_cm=15.6):
    body = rows[1:] if len(rows) > 1 else rows
    stats = []
    for j in range(n_cols):
        lens = sorted((_plain_len(r[j]) for r in body if j < len(r)), reverse=True)
        top = lens[:2] if len(lens) >= 2 else lens
        stats.append(sum(top) / len(top) if top else 1.0)
    weights = [max(3.0, min(48.0, s)) ** 0.8 for s in stats]
    min_cm = 1.5 if n_cols >= 5 else (1.8 if n_cols == 4 else 2.2)
    fixed = {}
    remaining = total_cm
    while True:
        free = [j for j in range(n_cols) if j not in fixed]
        s = sum(weights[j] for j in free) or 1.0
        cand = {j: remaining * weights[j] / s for j in free}
        small = [j for j in free if cand[j] < min_cm]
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
    fs = 8.5 if n_cols >= 5 else TABLE_PT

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
            par = cell.paragraphs[0]
            par.paragraph_format.space_before = Pt(1)
            par.paragraph_format.space_after = Pt(1)
            par.paragraph_format.line_spacing = 1.15
            if i == 0:
                par.alignment = WD_ALIGN_PARAGRAPH.CENTER
                add_inline(par, txt, size=fs, base_bold=True)
                shade_cell(cell, "D9E2F3")
            else:
                add_inline(par, txt, size=fs)
                if i % 2 == 0:
                    shade_cell(cell, "F2F5FA")

    for j in range(n_cols):
        table.columns[j].width = Cm(widths[j])

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_after = Pt(2)
    spacer.paragraph_format.line_spacing = 1.0


def configure_styles(doc):
    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(BODY_PT)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")

    specs = [("Heading 1", "黑体", 16, BLACK), ("Heading 2", "黑体", 14, BLACK),
             ("Heading 3", "黑体", 12.5, BLACK)]
    for name, cn, size, color in specs:
        st = doc.styles[name]
        st.font.name = "Times New Roman"
        st.font.size = Pt(size)
        st.font.bold = True
        st.font.color.rgb = color
        st.element.rPr.rFonts.set(qn("w:eastAsia"), cn)
        st.paragraph_format.keep_with_next = True
        st.paragraph_format.space_before = Pt(10)
        st.paragraph_format.space_after = Pt(6)


def add_header_footer(section):
    header = section.header
    hp = header.paragraphs[0]
    hp.text = ""
    r = hp.add_run("多源空间数据与AI协同驱动国土空间品质提升与优化关键技术项目工作总结报告")
    text_size = 8.5
    set_run_font(r, size=text_size, color=GRAY)
    para_bottom_border(hp)

    footer = section.footer
    fp = footer.paragraphs[0]
    fp.text = ""
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r1 = fp.add_run("第 ")
    set_run_font(r1, size=9, color=GRAY)
    add_field(fp, "PAGE", "1")
    r2 = fp.add_run(" 页")
    set_run_font(r2, size=9, color=GRAY)


def add_cover(doc):
    for _ in range(3):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("湖北省空间规划研究院2026年度开放课题")
    set_run_font(r, cn_font="楷体", size=14, bold=True)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    r = p.add_run("课题编号：HBKGY2026KF03")
    set_run_font(r, cn_font="楷体", size=12)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(34)
    r = p.add_run("多源空间数据与AI协同驱动\n国土空间品质提升与优化关键技术")
    set_run_font(r, cn_font="黑体", size=18, bold=True, color=NAVY)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(26)
    r = p.add_run("工 作 总 结 报 告")
    set_run_font(r, cn_font="黑体", size=26, bold=True)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(30)
    r = p.add_run("—" * 28)
    set_run_font(r, size=10, color=RGBColor(0xBF, 0xBF, 0xBF))

    for _ in range(3):
        doc.add_paragraph()

    meta = [("委 托 单 位", "湖北省空间规划研究院"),
            ("承 担 单 位", "武汉大学"),
            ("项 目 负 责 人", "焦利民")]
    table = doc.add_table(rows=len(meta), cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, (k, v) in enumerate(meta):
        c0 = table.cell(i, 0)
        c1 = table.cell(i, 1)
        set_cell_text(c0, k, size=14, bold=True,
                      align=WD_ALIGN_PARAGRAPH.RIGHT)
        set_cell_text(c1, v, size=14)
    table.autofit = True

    for _ in range(4):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("武汉大学资源与环境科学学院")
    set_run_font(r, cn_font="黑体", size=14)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("2026 年 11 月")
    set_run_font(r, cn_font="黑体", size=14)


def set_cell_text(cell, text, size=BODY_PT, bold=False, align=None):
    cell.text = ""
    par = cell.paragraphs[0]
    par.paragraph_format.space_before = Pt(1)
    par.paragraph_format.space_after = Pt(1)
    par.paragraph_format.line_spacing = 1.0
    if align is not None:
        par.alignment = align
    add_inline(par, text, size=size, base_bold=bold)


def add_signoff(doc):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(40)
    r = p.add_run("编写单位（盖章）：武汉大学")
    set_run_font(r, size=14, bold=True)

    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(24)
    r = p.add_run("编 写 人：")
    set_run_font(r, size=12)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r = p.add_run("年　　月　　日")
    set_run_font(r, size=12)

    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(36)
    r = p.add_run("审核意见：")
    set_run_font(r, size=12, bold=True)
    for _ in range(6):
        doc.add_paragraph()

    p = doc.add_paragraph()
    r = p.add_run("审 核 人：　　　　　　　　　年　　月　　日")
    set_run_font(r, size=12)

    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(36)
    r = p.add_run("审 定 人：　　　　　　　　　年　　月　　日")
    set_run_font(r, size=12)


def add_toc_page(doc):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("目　　录")
    set_run_font(r, cn_font="黑体", size=16, bold=True)
    p.paragraph_format.space_after = Pt(12)
    par = doc.add_paragraph()
    add_field(par, 'TOC \\o "1-2" \\h \\z \\u',
              "目录将在打开文档后自动生成；如未显示，请全选后按 F9 更新域。")


def parse_table_block(lines):
    rows = []
    for line in lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        rows.append(cells)
    return rows


def render_markdown(doc, lines):
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if not stripped:
            i += 1
            continue
        if stripped == "---":
            i += 1
            continue
        if stripped.startswith("|"):
            block = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                block.append(lines[i])
                i += 1
            add_table(doc, parse_table_block(block))
            continue
        # 图片
        m = re.match(r"^!\[[^\]]*\]\(([^)]+)\)$", stripped)
        if m:
            img = (SRC.parent / m.group(1)).resolve()
            if img.exists():
                doc.add_picture(str(img), width=Cm(15.5))
                doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
            else:
                add_body(doc, "[缺图：" + m.group(1) + "]")
            i += 1
            continue
        # 图题（居中加粗小字）
        if re.match(r"^图\d+", stripped):
            par = doc.add_paragraph()
            par.alignment = WD_ALIGN_PARAGRAPH.CENTER
            par.paragraph_format.space_before = Pt(2)
            par.paragraph_format.space_after = Pt(8)
            add_inline(par, stripped, size=10.5, base_bold=True)
            i += 1
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m:
            level = len(m.group(1))
            title = m.group(2).strip()
            if level == 1:
                i += 1
                continue
            par = doc.add_paragraph(style="Heading %d" % (level - 1))
            par.paragraph_format.first_line_indent = Pt(0)
            add_inline(par, title, size={2: 16.0, 3: 14.0, 4: 12.5}[level],
                       base_bold=True)
            i += 1
            continue
        add_body(doc, stripped)
        i += 1


def build():
    lines = SRC.read_text(encoding="utf-8").splitlines()

    doc = Document()
    configure_styles(doc)
    section = doc.sections[0]
    section.page_height = Cm(29.7)
    section.page_width = Cm(21.0)
    section.top_margin = Cm(2.8)
    section.bottom_margin = Cm(2.5)
    section.left_margin = Cm(2.6)
    section.right_margin = Cm(2.6)
    add_header_footer(section)

    doc.core_properties.title = "多源空间数据与AI协同驱动国土空间品质提升与优化关键技术项目工作总结报告"
    doc.core_properties.subject = "湖北省空间规划研究院2026年度开放课题 HBKGY2026KF03"
    doc.core_properties.author = "武汉大学课题组"

    add_cover(doc)
    doc.add_page_break()
    add_signoff(doc)
    doc.add_page_break()
    add_toc_page(doc)
    doc.add_page_break()
    render_markdown(doc, lines)

    doc.save(str(DST))
    d = Document(str(DST))
    print(f"→ {DST.name} 段落 {len(d.paragraphs)} 表格 {len(d.tables)}")


if __name__ == "__main__":
    build()
