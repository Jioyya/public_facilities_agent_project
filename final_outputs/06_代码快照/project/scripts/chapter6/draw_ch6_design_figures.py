# -*- coding: utf-8 -*-
"""第六章增补框图：实验设计结构、规则执行机制(重绘)、A3协商反馈机制(重绘)。\n按报告框图绘制规范：白底、色带分区、一框一义、单行短语、主流程实线箭头、条件分支短词标注。"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
import os

plt.rcParams["font.family"] = ["Microsoft YaHei"]
plt.rcParams["axes.unicode_minus"] = False
OUT = r"E:\公共服务设施布局优化项目\project\outputs\chapter6_twofacility"

BLUE = "#2E5F8A"; LBLUE = "#EAF1F8"; ORANGE = "#C55A11"; LORANGE = "#FBEEE6"
GREEN = "#4E7A3A"; LGREEN = "#EBF3E8"; GREY = "#5A5A5A"; LGREY = "#F2F2F2"
RED = "#9E3A26"

def box(ax, x, y, w, h, text, fc, ec, fs=10.5, weight="normal", tc="black"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.012",
                                fc=fc, ec=ec, lw=1.1))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center",
            fontsize=fs, weight=weight, color=tc, linespacing=1.35)

def band(ax, x, y, w, h, text, fc, tc="white", fs=11):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.012",
                                fc=fc, ec="none"))
    ax.text(x + 0.012, y + h / 2, text, ha="left", va="center",
            fontsize=fs, weight="bold", color=tc)

def arrow(ax, x1, y1, x2, y2, style="-|>", lw=1.3, color=GREY, ls="-"):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle=style,
                                 mutation_scale=13, lw=lw, color=color, linestyle=ls))

def label(ax, x, y, text, fs=9, color=GREY, ha="center"):
    ax.text(x, y, text, ha=ha, va="center", fontsize=fs, color=color)

# ---------------------------------------------------------------- 图1 实验设计
fig, ax = plt.subplots(figsize=(10.6, 6.2))
ax.set_xlim(0, 100); ax.set_ylim(0, 60); ax.axis("off")

ax.text(50, 57.5, "两类设施应用验证的批次与方案组结构", ha="center",
        fontsize=14, weight="bold")
box(ax, 36, 51, 28, 4.4, "任务单元：街道 × 设施类型\n（小学172街道｜基层医疗172街道）",
    LBLUE, BLUE, 10)

# Pass B
band(ax, 1, 43, 15, 3.6, "Pass B 基础对照", BLUE)
box(ax, 19, 43, 21, 3.6, "同一候选池与静态约束", LGREY, GREY, 9.5)
box(ax, 6, 36.5, 24, 4.6, "A0 贪心覆盖", LBLUE, BLUE, 10.5)
box(ax, 33, 36.5, 24, 4.6, "A1 无规则 NSGA-II", LBLUE, BLUE, 10.5)
box(ax, 60, 36.5, 24, 4.6, "A2 静态规则 NSGA-II", LBLUE, BLUE, 10.5)
arrow(ax, 27, 43, 18, 41.3); arrow(ax, 27, 43, 45, 41.3); arrow(ax, 27, 43, 72, 41.3)

# Pass A
band(ax, 1, 30, 15, 3.6, "Pass A 完整闭环", GREEN)
box(ax, 19, 30, 21, 3.6, "协商界值＋候选池＋上限8", LGREEN, GREEN, 9.5)
chain = [("R0 规则基线\n（名义＋仿真）", 6), ("R1 有效服务目标\n同池再搜索", 28),
         ("主体会议\n居民·设施·规划", 50), ("R2 条件补点\n上限10（触发）", 72)]
for txt, x in chain:
    box(ax, x, 23.5, 18, 4.8, txt, LGREEN, GREEN, 9)
for x1, x2 in [(37, 39), (57, 59), (77, 79)]:
    arrow(ax, x1, 25.9, x2, 25.9)
arrow(ax, 29, 30, 24, 28.3)
label(ax, 88.5, 27.6, "未触发 → 沿用R1", 8.5)
# dashed branch
arrow(ax, 79, 23.5, 58, 24.0, ls=(0, (4, 3)), color=GREY)
ax.plot([], [])

# 终选
box(ax, 33, 15.5, 34, 4.8, "终选：强制规则 → 共同约束 →\n有效覆盖 → 基尼 → 新增数 → 出行", LORANGE, ORANGE, 10)
arrow(ax, 30, 23.5, 42, 20.3, lw=1.6)
arrow(ax, 85, 23.5, 60, 20.3, lw=1.6)

# 比较口径
band(ax, 1, 6, 15, 3.6, "统一评价口径", ORANGE)
box(ax, 17, 6, 24, 4.4, "街道配对中位差\n（组间消融·轮次差分）", LORANGE, ORANGE, 9.5)
box(ax, 45, 6, 24, 4.4, "市域统一路网复评\n（推荐点合并跨街道重算）", LORANGE, ORANGE, 9.5)
box(ax, 73, 6, 22, 4.4, "案例审计\n（安山街道两类逐轮）", LORANGE, ORANGE, 9.5)
arrow(ax, 50, 15.5, 50, 10.6, lw=1.6)
arrow(ax, 92, 36.5, 97, 8.2, lw=1.0, ls=(0, (4, 3)))
arrow(ax, 97, 8.2, 95, 8.2, lw=1.0, ls=(0, (4, 3)))
arrow(ax, 50, 15.5, 57, 10.6, lw=1.0, ls=(0, (4, 3)))

ax.text(98, 2.5, "虚线：按口径引用结果", ha="right", fontsize=8.5, color=GREY)
fig.savefig(os.path.join(OUT, "fig_6_exp_design.png"), dpi=200, bbox_inches="tight",
            facecolor="white")
fig.savefig(os.path.join(OUT, "fig_6_exp_design.pdf"), bbox_inches="tight",
            facecolor="white")
plt.close(fig)

# ------------------------------------------------- 图2 规则执行机制（重绘）
fig, ax = plt.subplots(figsize=(9.8, 6.8))
ax.set_xlim(0, 100); ax.set_ylim(0, 66); ax.axis("off")
ax.text(50, 63.5, "政策规则进入诊断与优化的执行机制", ha="center", fontsize=14, weight="bold")

box(ax, 30, 56, 40, 4.6, "规则库：已审核规则＋运行时绑定\n（条款出处·适用类型·消费环节）", LBLUE, BLUE, 10)

stages = [
    ("规则识别", "按类型与消费环节取绑定\n语义与单位核查；冲突择严留痕", BLUE, LBLUE),
    ("诊断阈值", "四维指标逐项取标准\n缺绑定明示方法学默认", GREEN, LGREEN),
    ("空间准入", "距离谓词与缓冲查询筛候选\n强制约束与项目设定分列", ORANGE, LORANGE),
    ("优化约束", "静态界入A2；共同静态界入A3\n协商界与半径锚点随任务登记", BLUE, LBLUE),
    ("终选复核", "重算网络指标与容量配给\n保留阈值来源与空间筛查台账", GREY, LGREY),
]
y0 = 47.5
for i, (name, desc, ec, fc) in enumerate(stages):
    y = y0 - i * 10.2
    band(ax, 6, y + 0.6, 15, 3.4, name, ec)
    box(ax, 25, y, 46, 5.2, desc, fc, ec, 9.5)
    if i < len(stages) - 1:
        arrow(ax, 13.5, y + 0.6, 13.5, y - 4.2)
        arrow(ax, 13.5, y - 1.6, 25, y - 1.6 + 0.9, lw=1.0)

box(ax, 78, 40.5, 20, 6.4, "诊断结论与缺口\n（第4章任务定义）", "white", GREEN, 9.5)
box(ax, 78, 20.0, 20, 6.4, "搜索约束与违反量\n（第5章求解输入）", "white", BLUE, 9.5)
box(ax, 78, 2.6, 20, 6.0, "复核台账与空间风险\n（批次归档）", "white", GREY, 9.5)
arrow(ax, 71, 44.0, 78, 43.5, lw=1.2)
arrow(ax, 71, 26.0, 78, 23.2, lw=1.2)
arrow(ax, 71, 7.5, 78, 5.6, lw=1.2)

fig.savefig(os.path.join(OUT, "fig_6_mech_rules.png"), dpi=200, bbox_inches="tight",
            facecolor="white")
fig.savefig(os.path.join(OUT, "fig_6_mech_rules.pdf"), bbox_inches="tight", facecolor="white")
plt.close(fig)

# ------------------------------------------------ 图3 A3 协商反馈机制（重绘）
fig, ax = plt.subplots(figsize=(10.2, 8.6))
ax.set_xlim(0, 100); ax.set_ylim(0, 84); ax.axis("off")
ax.text(50, 81.5, "A3 多智能体协商与反馈优化机制", ha="center", fontsize=14, weight="bold")

band(ax, 4, 74.5, 13, 3.2, "价值协商", BLUE)
roles = [("底线管控\n审查意见", 18.5), ("规模总量\n审查意见", 32), ("支撑能力\n覆盖提案", 45.5), ("空间品质\n均衡·群体提案", 59)]
for txt, x in roles:
    box(ax, x, 74, 12.5, 4.6, txt, LBLUE, BLUE, 8.8)
box(ax, 75, 74, 22, 4.6, "提案校验器\n规则编号·权限·可谈区间", "white", BLUE, 9)
for _, x in roles:
    arrow(ax, x + 6.2, 74, 79.5, 73.0, lw=0.8)
box(ax, 38, 66.6, 24, 4.2, "确定性调解（≤3轮）\n张力 → 让步 → 界值", LBLUE, BLUE, 9)
arrow(ax, 84, 74, 62, 69.2, lw=1.1)

box(ax, 38, 58.4, 24, 4.2, "R0 规则基线（名义目标）", LGREEN, GREEN, 9.5)
arrow(ax, 50, 66.6, 50, 62.6)
box(ax, 38, 50.2, 24, 4.2, "R1 仿真修正（有效服务）", LGREEN, GREEN, 9.5)
arrow(ax, 50, 58.4, 50, 54.4)

band(ax, 4, 41.5, 13, 3.2, "主体会议", GREEN)
subj = [("居民主体\n优先单元", 24), ("设施主体\n超载清单", 44), ("规划主体\n扩展判断", 64)]
for txt, x in subj:
    box(ax, x, 41, 13, 4.6, txt, LGREEN, GREEN, 8.8)
arrow(ax, 50, 50.2, 50, 46.6, lw=1.3)
label(ax, 52.5, 48.2, "R1后执行一次", 8.5)
box(ax, 30, 33.2, 40, 4.2, "程序合成补点候选（超载关联｜居民优先）\n复筛 + 上限夹逼（8 → 10）", LGREY, GREY, 9)
for _, x in subj:
    arrow(ax, x + 6.5, 41, 50, 37.6, lw=0.8)

box(ax, 38, 25.0, 24, 4.2, "R2 条件再优化（触发）", LGREEN, GREEN, 9.5)
arrow(ax, 50, 33.2, 50, 29.2, lw=1.3)
box(ax, 16, 25.0, 12, 4.2, "沿用R1", "white", GREY, 9)
arrow(ax, 38, 27.1, 28, 27.1, ls=(0, (3, 2)))
label(ax, 31.5, 29.3, "未触发", 8.5)

box(ax, 33, 15.6, 34, 4.8, "终选与独立复算\n强制规则 → 共同约束 → 有效覆盖 → 基尼 → 点数 → 出行", LORANGE, ORANGE, 9)
arrow(ax, 50, 25.0, 50, 20.4, lw=1.6)
box(ax, 71, 15.6, 22, 4.8, "轮次与审计记录\n（2.4口径）", LGREY, GREY, 8.5)
arrow(ax, 67, 18.0, 71, 18.0, lw=1.0)
label(ax, 4, 11, "注：R0、R1为确定性计算轮次；三类主体仅在R1后共同执行一次主体会议。", 8.5, ha="left")

fig.savefig(os.path.join(OUT, "fig_6_mech_agents.png"), dpi=200, bbox_inches="tight",
            facecolor="white")
fig.savefig(os.path.join(OUT, "fig_6_mech_agents.pdf"), bbox_inches="tight", facecolor="white")
plt.close(fig)
print("fig3 rebuilt")
