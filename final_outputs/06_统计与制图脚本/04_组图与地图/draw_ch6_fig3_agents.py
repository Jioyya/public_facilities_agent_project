# -*- coding: utf-8 -*-
"""第六章增补：A3 多智能体协商与反馈优化机制图（居中单列版）。"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
import os

plt.rcParams["font.family"] = ["Microsoft YaHei"]
plt.rcParams["axes.unicode_minus"] = False
OUT = r"E:\公共服务设施布局优化项目\project\outputs\chapter6_twofacility"

BLUE = "#2E5F8A"; LBLUE = "#EAF1F8"; GREEN = "#4E7A3A"; LGREEN = "#EBF3E8"
ORANGE = "#C55A11"; LORANGE = "#FBEEE6"; GREY = "#5A5A5A"; LGREY = "#F2F2F2"
NL = chr(10)

def box(ax, x, y, w, h, text, fc, ec, fs=9.5):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.012",
                                fc=fc, ec=ec, lw=1.1))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center",
            fontsize=fs, linespacing=1.35)

def band(ax, x, y, w, h, text, fc, fs=11):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.012",
                                fc=fc, ec="none"))
    ax.text(x + 0.9, y + h / 2, text, ha="left", va="center",
            fontsize=fs, weight="bold", color="white")

def arrow(ax, x1, y1, x2, y2, lw=1.2, color=GREY, ls="-"):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>",
                                 mutation_scale=13, lw=lw, color=color, linestyle=ls))

def label(ax, x, y, text, fs=8.5, ha="center"):
    ax.text(x, y, text, ha=ha, va="center", fontsize=fs, color=GREY)

fig, ax = plt.subplots(figsize=(10.2, 8.8))
ax.set_xlim(0, 100); ax.set_ylim(0, 86); ax.axis("off")
ax.text(50, 83.5, "A3 多智能体协商与反馈优化机制", ha="center", fontsize=14, weight="bold")

band(ax, 3, 76.5, 13, 3.2, "价值协商", BLUE)
roles = [("底线管控" + NL + "审查意见", 18.5),
         ("规模总量" + NL + "审查意见", 32.0),
         ("支撑能力" + NL + "覆盖提案", 45.5),
         ("空间品质" + NL + "均衡·群体提案", 59.0)]
for txt, x in roles:
    box(ax, x, 76, 12.5, 4.8, txt, LBLUE, BLUE, 8.8)
box(ax, 74.5, 76, 22.5, 4.8, "提案校验器" + NL + "规则编号·权限·可谈区间", "white", BLUE, 9)
for _, x in roles:
    arrow(ax, x + 6.2, 76.6, 78.5, 75.6, lw=0.8)

box(ax, 38, 68.6, 24, 4.2, "确定性调解（≤3轮）" + NL + "张力 → 让步 → 界值", LBLUE, BLUE, 9)
arrow(ax, 84.5, 76, 61, 71.4, lw=1.1)

box(ax, 38, 60.4, 24, 4.2, "R0 规则基线（名义目标）", LGREEN, GREEN, 9.5)
arrow(ax, 50, 68.6, 50, 64.6)
box(ax, 38, 52.2, 24, 4.2, "R1 仿真修正（有效服务）", LGREEN, GREEN, 9.5)
arrow(ax, 50, 60.4, 50, 56.4)

band(ax, 3, 43.5, 13, 3.2, "主体会议", GREEN)
subj = [("居民主体" + NL + "优先单元", 24.0),
        ("设施主体" + NL + "超载清单", 44.0),
        ("规划主体" + NL + "扩展判断", 64.0)]
for txt, x in subj:
    box(ax, x, 43, 13, 4.8, txt, LGREEN, GREEN, 8.8)
arrow(ax, 50, 52.2, 50, 48.6, lw=1.3)
label(ax, 52.8, 50.3, "R1后执行一次")
box(ax, 28, 34.8, 44, 4.6,
    "程序合成补点候选（超载关联｜居民优先）" + NL + "复筛 + 上限夹逼（8 → 10）", LGREY, GREY, 9)
for _, x in subj:
    arrow(ax, x + 6.5, 43, 50, 39.6, lw=0.8)

box(ax, 38, 26.4, 24, 4.2, "R2 条件再优化（触发）", LGREEN, GREEN, 9.5)
arrow(ax, 50, 34.8, 50, 30.6, lw=1.3)
box(ax, 15, 26.4, 13, 4.2, "沿用R1", "white", GREY, 9)
arrow(ax, 38, 28.5, 28, 28.5, ls=(0, (3, 2)))
label(ax, 31.5, 31.0, "未触发")

box(ax, 32, 16.4, 36, 5.0,
    "终选与独立复算" + NL + "强制规则 → 共同约束 → 有效覆盖 → 基尼 → 点数 → 出行",
    LORANGE, ORANGE, 9)
arrow(ax, 50, 26.4, 50, 21.4, lw=1.6)
box(ax, 72, 16.4, 21, 5.0, "轮次与审计记录" + NL + "（2.4 口径）", LGREY, GREY, 8.5)
arrow(ax, 68, 18.9, 72, 18.9, lw=1.0)
label(ax, 3, 10.5, "注：R0、R1 为确定性计算轮次；三类主体仅在 R1 后共同执行一次主体会议。",
      ha="left")

fig.savefig(os.path.join(OUT, "fig_6_mech_agents.png"), dpi=200, bbox_inches="tight",
            facecolor="white")
fig.savefig(os.path.join(OUT, "fig_6_mech_agents.pdf"), bbox_inches="tight", facecolor="white")
print("fig_6_mech_agents rebuilt")
