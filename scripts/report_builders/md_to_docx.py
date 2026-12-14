"""结题报告 Markdown → Word 转换（python-docx，无 pandoc 依赖）。

用法：python scripts/report_builders/md_to_docx.py [in.md] [out.docx]
缺省转换 report/结题研究报告.md → report/结题研究报告.docx
支持：标题层级、段落、**粗体**/`代码`行内、无序/有序列表、管道表格、图片、分隔线。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

PROJECT = Path(__file__).resolve().parents[2]

BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
CODE_RE = re.compile(r"`([^`]+)`")


def _set_cn(run, ascii_font="Times New Roman", cn_font="宋体", size=12, bold=None):
    run.font.name = ascii_font
    run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), cn_font)


def _add_inline(par, text, size=12, cn_font="宋体"):
    """解析 **粗体** 与 `代码` 行内标记。"""
    tokens = []
    pos = 0
    pattern = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`")
    for m in pattern.finditer(text):
        if m.start() > pos:
            tokens.append(("t", text[pos:m.start()]))
        if m.group(1) is not None:
            tokens.append(("b", m.group(1)))
        else:
            tokens.append(("c", m.group(2)))
        pos = m.end()
    if pos < len(text):
        tokens.append(("t", text[pos:]))
    for kind, chunk in tokens:
        run = par.add_run(chunk)
        if kind == "b":
            _set_cn(run, cn_font=cn_font, size=size, bold=True)
        elif kind == "c":
            _set_cn(run, ascii_font="Consolas", cn_font=cn_font, size=size - 1)
        else:
            _set_cn(run, cn_font=cn_font, size=size)


def _add_table(doc, rows: list[list[str]]):
    n_cols = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=n_cols)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, row in enumerate(rows):
        for j in range(n_cols):
            cell = table.cell(i, j)
            cell.text = ""
            par = cell.paragraphs[0]
            txt = row[j] if j < len(row) else ""
            _add_inline(par, txt, size=10.5)
            if i == 0:
                for run in par.runs:
                    run.font.bold = True
                par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.add_paragraph()


def convert(md_path: Path, docx_path: Path):
    doc = Document()
    # 正文默认样式
    style = doc.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(12)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")

    for level, cn, size in [("Heading 1", "黑体", 16), ("Heading 2", "黑体", 14),
                            ("Heading 3", "黑体", 12.5)]:
        st = doc.styles[level]
        st.font.name = "Times New Roman"
        st.font.size = Pt(size)
        st.font.color.rgb = None  # 保持主题色由下面覆盖为黑
        from docx.shared import RGBColor
        st.font.color.rgb = RGBColor(0, 0, 0)
        st.element.rPr.rFonts.set(qn("w:eastAsia"), cn)

    lines = md_path.read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        if not line.strip():
            i += 1
            continue
        # 图片
        m = re.match(r"!\[.*\]\((.+)\)", line.strip())
        if m:
            img = (md_path.parent / m.group(1)).resolve()
            if img.exists():
                doc.add_picture(str(img), width=Cm(15))
            else:
                p = doc.add_paragraph()
                _add_inline(p, f"[缺图：{img.name}]")
            i += 1
            continue
        # 标题
        m = re.match(r"(#{1,4})\s+(.*)", line)
        if m:
            level = min(len(m.group(1)), 3)
            doc.add_heading("", level=level)
            par = doc.paragraphs[-1]
            _add_inline(par, m.group(2), size=16 if level == 1 else (14 if level == 2 else 12.5),
                        cn_font="黑体")
            for run in par.runs:
                run.font.bold = True
            if level == 1:
                par.alignment = WD_ALIGN_PARAGRAPH.CENTER
            i += 1
            continue
        # 分隔线
        if re.fullmatch(r"-{3,}", line.strip()):
            i += 1
            continue
        # 围栏代码块
        if line.strip().startswith("```"):
            i += 1
            block: list[str] = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1  # 跳过闭合围栏
            for code_line in block:
                par = doc.add_paragraph()
                run = par.add_run(code_line.rstrip())
                _set_cn(run, ascii_font="Consolas", cn_font="宋体", size=10)
                par.paragraph_format.space_after = Pt(0)
            continue
        # 表格块
        if line.lstrip().startswith("|"):
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            if rows:
                _add_table(doc, rows)
            continue
        # 列表
        m = re.match(r"(\s*)([-*]|\d+\.)\s+(.*)", line)
        if m:
            ordered = m.group(2) != "-"
            par = doc.add_paragraph(style="List Number" if ordered else "List Bullet")
            _add_inline(par, m.group(3))
            i += 1
            continue
        # 普通段落
        par = doc.add_paragraph()
        par.paragraph_format.first_line_indent = Pt(24)
        _add_inline(par, line.strip())
        i += 1

    doc.save(str(docx_path))
    return docx_path


if __name__ == "__main__":
    md = Path(sys.argv[1]) if len(sys.argv) > 1 else PROJECT / "report" / "结题研究报告.md"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else md.with_suffix(".docx")
    path = convert(md, out)
    d = Document(str(path))
    print(f"→ {path}（段落 {len(d.paragraphs)}，表格 {len(d.tables)}）")
