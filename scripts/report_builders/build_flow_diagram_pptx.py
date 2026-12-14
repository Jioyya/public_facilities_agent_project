# -*- coding: utf-8 -*-
"""构建《项目执行流程图》（工作总结报告 图1）可编辑 PPTX。

参照结题报告模板框图风格：虚线分组框 + 彩色组标题 + 实色单行小框，
纵向堆叠，末尾单框成果输出。极简、无图标、无阴影。
"""
import io
import sys
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.oxml.ns import qn

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

C_BLUE = RGBColor(0x52, 0x7B, 0x9E)
C_GOLD = RGBColor(0xAA, 0x82, 0x46)
C_GREEN = RGBColor(0x50, 0x84, 0x77)
C_PURPLE = RGBColor(0x73, 0x7E, 0xA4)
C_YELLOW = RGBColor(0xF5, 0xDF, 0xA0)
C_TEXT = RGBColor(0x26, 0x36, 0x41)
C_GRAY = RGBColor(0x78, 0x89, 0x95)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

SW, SH = 10.0, 8.35
MX = 0.55
CW = SW - 2 * MX
FONT = "微软雅黑"


def set_font(run, size, bold=False, color=C_TEXT):
    f = run.font
    f.size = Pt(size)
    f.bold = bold
    f.color.rgb = color
    f.name = FONT
    rPr = run._r.get_or_add_rPr()
    ea = rPr.find(qn("a:ea"))
    if ea is None:
        ea = rPr.makeelement(qn("a:ea"), {})
        rPr.append(ea)
    ea.set("typeface", FONT)


def fill_text(sp, text, size, bold, color):
    tf = sp.text_frame
    tf.word_wrap = False
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = Inches(0.05)
    tf.margin_top = tf.margin_bottom = Inches(0.01)
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = text
    set_font(r, size, bold, color)


def add_rect(slide, x, y, w, h, fill, line=None, line_w=1.0, dash=False,
             shape=MSO_SHAPE.RECTANGLE):
    sp = slide.shapes.add_shape(shape, Inches(x), Inches(y),
                                Inches(w), Inches(h))
    if fill is None:
        sp.fill.background()
    else:
        sp.fill.solid()
        sp.fill.fore_color.rgb = fill
    if line is None:
        sp.line.fill.background()
    else:
        sp.line.color.rgb = line
        sp.line.width = Pt(line_w)
        if dash:
            ln = sp.line._get_or_add_ln()
            pd = ln.makeelement(qn("a:prstDash"), {})
            pd.set("val", "dash")
            ln.append(pd)
    sp.shadow.inherit = False
    return sp


def add_group(slide, y, gh, color, title, boxes):
    """虚线分组框：组标题（彩色居中）+ 一行实色小框（白字）。"""
    frame = add_rect(slide, MX, y, CW, gh, WHITE, line=color, line_w=1.5, dash=True)
    tb = slide.shapes.add_textbox(Inches(MX), Inches(y + 0.08), Inches(CW), Inches(0.40))
    tf = tb.text_frame
    tf.margin_left = tf.margin_right = Inches(0.05)
    tf.margin_top = tf.margin_bottom = Inches(0)
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = title
    set_font(r, 18, True, color)
    by = y + 0.56
    bh = gh - 0.56 - 0.14
    n = len(boxes)
    gap = 0.22
    bw = (CW - 0.24 - (n - 1) * gap) / n
    for i, t in enumerate(boxes):
        bx = MX + 0.12 + i * (bw + gap)
        box = add_rect(slide, bx, by, bw, bh, color)
        fill_text(box, t, 14, False, WHITE)
    return frame


def add_arrow(slide, cx, y, w=0.26, h=0.20):
    add_rect(slide, cx - w / 2, y, w, h, C_GRAY, shape=MSO_SHAPE.DOWN_ARROW)


prs = Presentation()
prs.slide_width = Inches(SW)
prs.slide_height = Inches(SH)
slide = prs.slides.add_slide(prs.slide_layouts[6])

GH = 1.24
AG = 0.22
ys = [0.40]
for _ in range(3):
    ys.append(ys[-1] + GH + AG)

groups = [
    (C_BLUE, "多源数据搜集与数据底座构建", [
        "人口格网与分学段需求单元",
        "设施供给归并核查与名称分型",
        "步行路网阻抗矩阵与版本缓存",
    ]),
    (C_GOLD, "政策规则库构建", [
        "政策文本条款切分与登记溯源",
        "规则抽取、质量核验与人工复核",
        "规则库入库与运行时绑定",
    ]),
    (C_GREEN, "四维评估与智能诊断", [
        "评价标准三级来源装配",
        "四维诊断与缺口分级",
        "规模核算与任务三状态分流",
    ]),
    (C_PURPLE, "协商优化与反馈闭环", [
        "价值目标协商与提案校验",
        "数量上限约束下的多目标搜索",
        "仿真反馈换点修正与街道终选",
    ]),
]

for (color, title, boxes), y in zip(groups, ys):
    add_group(slide, y, GH, color, title, boxes)

for i in range(4):
    ax = SW / 2
    if i < 3:
        ay = ys[i] + GH + (AG - 0.20) / 2
    else:
        ay = ys[3] + GH + (AG - 0.20) / 2
    add_arrow(slide, ax, ay)

fy = ys[3] + GH + AG
fb = add_rect(slide, MX + 0.9, fy, CW - 1.8, 0.62, C_YELLOW)
fill_text(fb, "全市统一路网复评与成果应用（方案比选、分期安排与点位建议）",
          15, True, C_TEXT)

prs.save(r"E:\公共服务设施布局优化项目\project\工作报告\figures\图1_项目执行流程图.pptx")
print("PPTX saved")
