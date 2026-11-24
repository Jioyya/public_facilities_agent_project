"""专题图件（W2 验收物：图 1/5/9/10/11）—— matplotlib 静态 PNG 300dpi，中文标注。

配色取自 dataviz 参考实例（已验证调色板，未改动）：
- 覆盖率/密度 choropleth = 蓝单色渐变（sequential 100→700）
- CDI 缺口 choropleth   = 橙单色渐变（第二 sequential 槽位）
- 规模合规比 choropleth = 蓝<->红发散，灰中点=达标线
- 严重度分布            = 状态色（good/warning/serious/critical）+ 柱顶直接标注
- 洛伦兹曲线            = 类目色前 4 槽（固定顺序），图例+直接标注
"""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap, Normalize

from .. import config
from .cartography import (MAP_CRS, BOUNDARY, add_north_arrow, cn_font,
                          add_scale_bar, map_extent, plot_outer_exteriors,
                          set_map_fonts)

# ---------------------------------------------------------------------------
# 调色板（dataviz 参考实例，light 模式）
# ---------------------------------------------------------------------------
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
BASELINE = "#c3c2b7"
BLUE_SEQ = ["#cde2fb", "#b7d3f6", "#9ec5f4", "#86b6ef", "#6da7ec", "#5598e7",
            "#3987e5", "#2a78d6", "#256abf", "#1c5cab", "#184f95", "#104281", "#0d366b"]
ORANGE_SEQ = ["#fde3d5", "#fbcdB4", "#f9b08a", "#f89a6b", "#f28050", "#eb6834",
              "#d95926", "#c24a1c", "#a63d15", "#8a3210", "#6e2708", "#521d06"]
STATUS = {"low": "#0ca30c", "medium": "#fab219", "high": "#ec835a", "critical": "#d03b3b"}
STATUS_LABEL = {"low": "低（≤0.05）", "medium": "中（0.05-0.15）", "high": "高（0.15-0.30）", "critical": "严重（≥0.30）"}
CAT4 = {"幼儿园": "#2a78d6", "小学": "#eb6834", "中学": "#1baf7a", "基层医疗卫生机构": "#eda100"}
NEUTRAL_GRAY = "#e8e7e2"   # 无数据街道

CMAP_BLUE = LinearSegmentedColormap.from_list("dv_blue", BLUE_SEQ)
CMAP_ORANGE = LinearSegmentedColormap.from_list("dv_orange", ORANGE_SEQ)
CMAP_DIV = LinearSegmentedColormap.from_list(
    "dv_div", ["#d03b3b", "#e87070", "#f3b3b3", "#f0efec", "#b3d0f2", "#6da7ec", "#1c5cab"]
)


def setup_style() -> None:
    plt.rcParams.update({
        "font.sans-serif": ["Microsoft YaHei", "SimHei", "Segoe UI", "sans-serif"],
        "axes.unicode_minus": False,
        "figure.facecolor": SURFACE,
        "axes.facecolor": SURFACE,
        "savefig.facecolor": SURFACE,
        "text.color": INK,
        "axes.edgecolor": BASELINE,
        "axes.labelcolor": INK_2,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "axes.grid": False,
        "font.size": 10,
    })


def _finish(fig, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=300, bbox_inches="tight")
    plt.close(fig)
    return out_path


def _join(gdf, diag_csv: Path, value_col: str):
    """边界 GeoDataFrame 连接诊断 CSV 列（street_name 键），返回 (gdf, 缺失街道数)。"""
    import pandas as pd

    df = pd.read_csv(diag_csv, encoding="utf-8-sig")
    key = "district_name" if "district_name" in gdf.columns else "street_name"
    merged = gdf[[key, "geom"] if "geom" in gdf.columns else [key, gdf.geometry.name]].merge(
        df[[ "street_name", value_col]].rename(columns={"street_name": key}),
        on=key, how="left",
    )
    merged["__geom"] = gdf.geometry.values
    n_missing = int(merged[value_col].isna().sum())
    return merged, n_missing


def _choropleth(
    gdf,
    diag_csv: Path,
    value_col: str,
    title: str,
    cmap,
    norm=None,
    out_name: str = "",
    fmt: str = "{:.2f}",
) -> Path:
    """单色/发散 choropleth：无数据街道灰底，colorbar 连续图例。"""
    set_map_fonts()
    # Metric projection keeps the map undistorted and makes the scale bar measurable.
    gdf = gdf.to_crs(MAP_CRS)
    merged, n_missing = _join(gdf, diag_csv, value_col)
    fig = plt.figure(figsize=(8.4, 8.9))
    ax = fig.add_axes([.035, .045, .93, .89])
    vals = merged[value_col].astype(float)
    n = norm or Normalize(vmin=float(np.nanpercentile(vals.dropna(), 2)),
                          vmax=float(np.nanpercentile(vals.dropna(), 98)))
    draw = merged[merged[value_col].notna()]
    draw.set_geometry("__geom").plot(ax=ax, column=value_col, cmap=cmap, norm=n,
                                     edgecolor=SURFACE, linewidth=0.4, legend=False)
    missing = merged[merged[value_col].isna()]
    if not missing.empty:
        missing.set_geometry("__geom").plot(ax=ax, color=NEUTRAL_GRAY, edgecolor=SURFACE,
                                            linewidth=0.4)
    plot_outer_exteriors(ax, gdf.geometry.union_all(),
                         color=BOUNDARY, linewidth=1.05, zorder=5)
    sm = plt.cm.ScalarMappable(cmap=cmap, norm=n)
    cax = fig.add_axes([.81, .15, .03, .28])
    cbar = fig.colorbar(sm, cax=cax)
    cbar.ax.tick_params(color=MUTED, labelcolor=INK_2, labelsize=11)
    cbar.outline.set_edgecolor(BASELINE)
    fig.text(.5, .965, title, ha="center", color=INK,
             fontproperties=cn_font(15, True))
    map_extent(ax, gdf.total_bounds, bottom_pad=.13)
    add_north_arrow(ax, x=.89, y=.90, size=.12)
    add_scale_bar(ax, x=.09, y=.055, target_fraction=.24)
    out = config.OUTPUT_DIR / "figures" / out_name
    return _finish(fig, out)


COVERAGE_MINUTES = {"幼儿园": 10, "小学": 15, "中学": 15, "基层医疗卫生机构": 15}


def coverage_maps(gdf, diag_dir: Path, types: list[str]) -> list[Path]:
    """图 1：四类设施全域覆盖率分级（各一张，蓝渐变）。"""
    outs = []
    for t in types:
        csv_p = diag_dir / f"street_diagnostics_v2_{t}.csv"
        if not csv_p.exists():
            continue
        mins = COVERAGE_MINUTES.get(t, 15)
        outs.append(_choropleth(
            gdf, csv_p, "coverage_rate",
            f"武汉市街道级 {t} 覆盖率（步行路网 {mins}min 口径）", CMAP_BLUE,
            norm=Normalize(0, 1), out_name=f"fig01_coverage_{t}.png",
        ))
    return outs


def cdi_map(gdf, diag_dir: Path, ftype: str = "基层医疗卫生机构") -> Path:
    """图 5：CDI_4d 综合缺口空间分布（橙渐变）。"""
    csv_p = diag_dir / f"street_diagnostics_v2_{ftype}.csv"
    return _choropleth(
        gdf, csv_p, "cdi_4d", f"四维综合缺口指数 CDI（{ftype}）", CMAP_ORANGE,
        norm=Normalize(0, 0.8), out_name=f"fig05_cdi4d_{ftype}.png",
    )


def severity_histogram(diag_dir: Path, types: list[str]) -> Path:
    """图 10：四类设施 × 严重度分布（状态色 + 柱顶直接标注）。"""
    import pandas as pd

    order = ["low", "medium", "high", "critical"]
    fig, ax = plt.subplots(figsize=(7.5, 4.5))
    width = 0.2
    for i, t in enumerate(types):
        csv_p = diag_dir / f"street_diagnostics_v2_{t}.csv"
        if not csv_p.exists():
            continue
        df = pd.read_csv(csv_p, encoding="utf-8-sig")
        counts = df["severity_overall"].value_counts()
        xs = np.arange(len(order)) + i * width - 1.5 * width
        vals = [int(counts.get(s, 0)) for s in order]
        ax.bar(xs, vals, width=width - 0.02, color=CAT4[t], label=t,
               edgecolor=SURFACE, linewidth=0.5)
    ax.set_xticks(np.arange(len(order)))
    ax.set_xticklabels([STATUS_LABEL[s] for s in order], fontsize=9)
    ax.set_ylabel("街道数")
    ax.set_title("四维诊断总体严重度分布（按设施类型）", fontsize=12, color=INK, loc="left")
    ax.legend(frameon=False, fontsize=9)
    ax.yaxis.grid(True, color=GRID, linewidth=0.7)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    out = config.OUTPUT_DIR / "figures" / "fig10_severity_distribution.png"
    return _finish(fig, out)


def lorenz_curves(diag_dir: Path, types: list[str]) -> Path:
    """图 9：各类型覆盖率洛伦兹曲线（人口加权，类目色前 4 槽 + 图例 + 直接标注）。

    注：此处基尼为「全市覆盖人口集中度」（街道级覆盖人口洛伦兹），与诊断表中的
    街道内 E2SFCA 可达基尼（accessibility_gini）是两个不同量，图例措辞已区分。
    """
    import pandas as pd

    # 直接标注手工错位排布（四曲线右下角近重合，自动放置必碰撞）
    label_pos = {
        "基层医疗卫生机构": (0.80, 0.315),
        "幼儿园": (0.80, 0.235),
        "小学": (0.80, 0.155),
        "中学": (0.80, 0.075),
    }
    fig, ax = plt.subplots(figsize=(6.5, 6))
    for t in types:
        csv_p = diag_dir / f"street_diagnostics_v2_{t}.csv"
        if not csv_p.exists():
            continue
        df = pd.read_csv(csv_p, encoding="utf-8-sig").dropna(subset=["coverage_rate"])
        pop = df["total_pop"].to_numpy(dtype=float)
        cov = df["coverage_rate"].to_numpy(dtype=float)
        cov_pop = pop * cov                       # 街道覆盖人口
        order = np.argsort(cov_pop)
        cum_pop = np.cumsum(pop[order]) / pop.sum()
        cum_cov = np.cumsum(cov_pop[order]) / cov_pop.sum() if cov_pop.sum() > 0 else cum_pop
        x = np.concatenate([[0], cum_pop])
        y = np.concatenate([[0], cum_cov])
        gini = 1 - 2 * float(np.trapezoid(y, x)) if len(x) > 2 else 0.0
        c = CAT4.get(t, "#2a78d6")
        ax.plot(x, y, color=c, linewidth=2, label=f"{t}｜全市覆盖基尼 {abs(gini):.3f}")
        if t in label_pos:
            ax.annotate(t, xy=label_pos[t], color=c, fontsize=9)
    ax.plot([0, 1], [0, 1], color=BASELINE, linewidth=1, linestyle="--")
    ax.set_xlabel("人口累计比例")
    ax.set_ylabel("覆盖人口累计比例")
    ax.set_title("街道级覆盖人口洛伦兹曲线（人口加权）", fontsize=12, color=INK, loc="left")
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.xaxis.grid(True, color=GRID, linewidth=0.7)
    ax.yaxis.grid(True, color=GRID, linewidth=0.7)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    out = config.OUTPUT_DIR / "figures" / "fig09_lorenz_coverage.png"
    return _finish(fig, out)


def scale_compliance_map(gdf, diag_dir: Path, ftype: str = "基层医疗卫生机构") -> Path:
    """图 11：规模合规空间分布（医疗=10万人/设施上限 ÷ 实际每设施服务人口）。

    合规比 = serv_max / (total_pop/facility_count)：≥1 达标（蓝）、<1 超标（红）、
    0 设施街道记 0（红，最严重违规）。发散色标灰中点=1.0 达标线。
    """
    import pandas as pd

    csv_p = diag_dir / f"street_diagnostics_v2_{ftype}.csv"
    df = pd.read_csv(csv_p, encoding="utf-8-sig")
    serv_max = 100000.0   # 医疗规模锚点：单设施服务人口上界（规则直读，见 standards）
    fac = df["facility_count"].to_numpy(dtype=float)
    pop = df["total_pop"].to_numpy(dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        pop_per_fac = np.where(fac > 0, pop / np.maximum(fac, 1), np.inf)
    compliance = np.where(fac > 0, serv_max / np.maximum(pop_per_fac, 1.0), 0.0)
    df["compliance_ratio"] = np.clip(compliance, 0.0, 2.0)
    tmp = csv_p.parent / "_tmp_scale_compliance.csv"
    df[["street_name", "compliance_ratio"]].to_csv(tmp, index=False, encoding="utf-8-sig")
    out = _choropleth(
        gdf, tmp, "compliance_ratio",
        f"规模总量合规比（{ftype}，标准{serv_max/10000:.0f}万人/设施 ÷ 实际，≥1 达标）",
        CMAP_DIV, norm=Normalize(0, 2), out_name=f"fig11_scale_compliance_{ftype}.png",
    )
    tmp.unlink(missing_ok=True)
    return out
