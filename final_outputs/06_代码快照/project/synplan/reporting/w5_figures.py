"""W5 结题图件扩充（图 12-21）—— 消费优化/闭环/路网复核数据，与 W2 图同一调色板体系。

数据源：
- optimization.street_optimization_v2（DB selected_json + outputs/optimization/*.csv）
- optimization.street_closed_loop_v2（outputs/loop/closed_loop_compare.csv）
- outputs/optimization/network_validation_v2.csv（路网复核）
- outputs/optimization/pareto_front_*.csv（scripts/extract_pareto.py 产物）
- cache/osmnx/*_walk_cross_boundary_b1250_v1_*.graphml（等时圈）

配色沿用 dataviz 已验证实例（thematic_maps 常量），方法/轮次新增映射同样取自该调色板。
"""
from __future__ import annotations

import glob
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import Normalize
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from .. import config
from .cartography import (MAP_CRS, BOUNDARY, LAND, add_north_arrow, cn_font,
                          add_scale_bar, label_named_points, map_extent,
                          set_map_fonts)
from .thematic_maps import (
    BASELINE,
    BLUE_SEQ,
    CAT4,
    CMAP_BLUE,
    GRID,
    INK,
    INK_2,
    MUTED,
    NEUTRAL_GRAY,
    SURFACE,
    _finish,
    setup_style,
)

# 方法/轮次颜色（取自参考调色板槽位：中性灰 / 蓝 / 橙 / 青绿）
METHOD_COLORS = {
    "before": "#c3c2b7",       # 基线（中性）
    "greedy": "#898781",       # Greedy（弱化灰）
    "nsga2": "#2a78d6",        # NSGA-II（蓝）
    "rules_nsga2": "#eb6834",  # Rules+NSGA-II（橙，主打方法）
    "R0": "#c3c2b7",
    "R1": "#2a78d6",
    "R2": "#1baf7a",
}
METHOD_LABEL = {
    "greedy": "Greedy-Coverage（无规则）",
    "nsga2": "NSGA-II（无规则）",
    "rules_nsga2": "Rules+NSGA-II（规则约束）",
    "R0": "R0 规则基线",
    "R1": "R1 仿真修正",
    "R2": "R2 约束反馈",
}
SOURCE_STYLE = {  # 候选源：颜色 + 标记形（形+色双编码）
    "blind_zone_grid": ("#2a78d6", "*", "盲区栅格源"),
    "kmedoids_gravity": ("#1baf7a", "^", "重心源"),
    "poi_anchor": ("#eda100", "D", "POI 锚点源"),
    "r2_rebound": ("#d03b3b", "X", "闭环回补源"),
}

TYPE_SHORT = {"基层医疗卫生机构": "医", "小学": "小", "幼儿园": "幼", "中学": "中"}

OPT_CSV = config.OUTPUT_DIR / "optimization" / "street_optimization_v2.csv"
LOOP_CSV = config.OUTPUT_DIR / "loop" / "closed_loop_compare.csv"
NET_CSV = config.OUTPUT_DIR / "optimization" / "network_validation_v2.csv"


def _combo_label(street: str, ftype: str) -> str:
    s = street.replace("街道", "")
    if s.startswith("四新"):
        s = "四新"
    return f"{s}·{TYPE_SHORT.get(ftype, ftype)}"


def _read_csv(path: Path):
    import pandas as pd

    return pd.read_csv(path, encoding="utf-8-sig")


# ---------------------------------------------------------------------------
# 图 12/13：典型街道选址图（现状设施 + 选中新址 + 需求分布）
# ---------------------------------------------------------------------------

def site_selection_map(client, street: str, ftype: str,
                       method: str = "rules_nsga2", out_name: str = "",
                       basemap: str = "none", population_heatmap: bool = False) -> Path:
    """选址图：街道边界 + 人口需求单元（浅灰）+ 现状设施（深灰圆）+ 规则方案选中新址。"""
    import shapely
    from pyproj import Transformer
    from shapely.ops import transform as shp_transform

    from ..dataio import loaders
    from ..optimization.optimizer import street_boundary_geom

    setup_style()
    set_map_fonts()
    boundary = street_boundary_geom(client, street)
    if isinstance(boundary, shapely.geometry.GeometryCollection):
        geoms = [g for g in boundary.geoms]
        boundary = max(geoms, key=lambda g: g.area)
    xy_tf = Transformer.from_crs("EPSG:4326", MAP_CRS, always_xy=True)
    boundary = shp_transform(xy_tf.transform, boundary)

    sel_row = client.query_one(
        "SELECT selected_json, n_new FROM optimization.street_optimization_v2 "
        "WHERE street_name=%s AND facility_type=%s AND method=%s",
        [street, ftype, method],
    )
    if sel_row is None:
        raise ValueError(f"无优化结果：{street}/{ftype}/{method}")
    selected = sel_row["selected_json"]          # psycopg2 自动解码 jsonb → list[dict]
    if isinstance(selected, str):
        selected = json.loads(selected)

    supply = loaders.load_supply(client, street, ftype, buffer_m=1250)
    cells = loaders.load_street_cells(client, street, use_cache=True)

    fig = plt.figure(figsize=(8.0, 8.5))
    ax = fig.add_axes([.03, .05, .94, .89])
    marker_factor = min(1.5, max(1.0, (boundary.area / 1e6 / 50) ** .2))
    if basemap not in ("none", "tianditu"):
        raise ValueError(f"unsupported basemap: {basemap}")
    if basemap == "tianditu":
        from .tianditu_basemap import fill_axes_extent, street_basemap
        map_extent(ax, boundary.bounds, bottom_pad=.10)
        map_bounds = fill_axes_extent(ax)
        raster, _ = street_basemap(map_bounds, key=config.TIANDITU_SERVER_KEY,
                                   cache_dir=config.CACHE_DIR / "tianditu")
        ax.imshow(raster, extent=(map_bounds[0], map_bounds[2],
                                  map_bounds[1], map_bounds[3]),
                  origin="upper", zorder=-1)
    elif population_heatmap:
        map_extent(ax, boundary.bounds, bottom_pad=.10)
    if population_heatmap:
        from .population_heatmap import add_population_heatmap
        demand_col = config.demand_col_for(ftype)
        heat_drawn = add_population_heatmap(ax, cells, boundary,
                                            demand_col=demand_col)
    else:
        demand_col, heat_drawn = None, False
    face = LAND if basemap == "none" else (1, 1, 1, .12)
    # 边界底图
    gx, gy = boundary.exterior.xy if boundary.geom_type == "Polygon" else ([], [])
    if gx:
        ax.fill(gx, gy, color=face, zorder=0)
        ax.plot(gx, gy, color=BOUNDARY, linewidth=1.0, zorder=1)
    else:
        for g in boundary.geoms:
            ax.fill(*g.exterior.xy, color=face, zorder=0)
            ax.plot(*g.exterior.xy, color=BOUNDARY, linewidth=1.0, zorder=1)

    # 需求单元（点大小 ∝ 人口，浅灰，仅示意分布）
    if cells and cells["pop"].size:
        pop = cells["pop"]
        size = 1.0 + 6.0 * np.sqrt(pop / max(pop.max(), 1e-9))
        if basemap == "tianditu":
            size *= .55
        cx, cy = xy_tf.transform(cells["lon"], cells["lat"])
        ax.scatter(cx, cy, s=size, c=BASELINE,
                   alpha=.20 if basemap == "tianditu" else .45,
                   linewidths=0, zorder=2)

    # 现状设施
    if supply:
        sx, sy = xy_tf.transform([f["lon"] for f in supply], [f["lat"] for f in supply])
        ax.scatter(sx, sy,
                   s=52 * marker_factor, c=INK_2, marker="o", edgecolor=SURFACE, linewidth=0.9,
                   zorder=4, label=f"街道及邻近现状设施（{len(supply)}）")

    # 选中新址（按源着色+形）
    for src, (color, marker, label) in SOURCE_STYLE.items():
        pts = [s for s in selected if s.get("source") == src]
        if pts:
            px, py = xy_tf.transform([p["lon"] for p in pts], [p["lat"] for p in pts])
            ax.scatter(px, py,
                       s=150 * marker_factor, c=color, marker=marker, edgecolor=SURFACE,
                       linewidth=1.0, zorder=5, label=f"新增-{label}（{len(pts)}）")

    fig.text(.5, .965, f"{street} {ftype}选址方案", ha="center",
             fontproperties=cn_font(15, True), color=INK)
    if basemap == "none":
        map_extent(ax, boundary.bounds, bottom_pad=.10)
    else:
        ax.set_xlim(map_bounds[0], map_bounds[2])
        ax.set_ylim(map_bounds[1], map_bounds[3])
    if basemap == "tianditu" and supply:
        label_named_points(ax, zip(sx, sy, [f.get("name") for f in supply]),
                           fontsize=8.2)
    add_north_arrow(ax, x=.89, y=.90, size=.12)
    add_scale_bar(ax, x=.09, y=.06, target_fraction=.24)
    handles, labels = ax.get_legend_handles_labels()
    if heat_drawn:
        heat_label = "人口热度" if demand_col == "pop" else "适龄人口热度"
        handles.insert(0, Patch(facecolor="#ed8a38", alpha=.5))
        labels.insert(0, f"{heat_label}（街道内相对）")
    if basemap == "tianditu":
        handles.append(Line2D([], [], linewidth=0, label="底图：天地图"))
        labels.append("底图：天地图")
    legend = ax.legend(handles, labels, frameon=False, fontsize=10.5,
                       loc="lower right", labelspacing=.8)
    if basemap == "tianditu":
        from matplotlib import patheffects
        for label in legend.get_texts():
            label.set_path_effects([patheffects.withStroke(linewidth=2.5,
                                                            foreground="white")])
    suffix = "_tdt" if basemap == "tianditu" else ""
    if population_heatmap:
        suffix += "_pop"
    out = config.OUTPUT_DIR / "figures" / (out_name or f"fig12_site_{street}_{ftype}{suffix}.png")
    return _finish(fig, out)


# ---------------------------------------------------------------------------
# 图 14：Pareto 前沿（coverage × 可达均衡）
# ---------------------------------------------------------------------------

def pareto_front_chart(front_csv: Path, out_name: str = "fig14_pareto_front.png") -> Path:
    """前沿散点（蓝点+包络线），knee 星标；现状基线 × 标注。"""
    setup_style()
    df = _read_csv(front_csv)
    fig, ax = plt.subplots(figsize=(7.2, 5.4))

    cov = df["coverage"].to_numpy(float)
    eq = 1.0 - df["accessibility_gini"].to_numpy(float)
    is_knee = df["is_knee"].to_numpy(bool)
    order = np.argsort(cov)
    ax.plot(cov[order], eq[order], color=BLUE_SEQ[5], linewidth=1.2, alpha=0.7, zorder=2)
    ax.scatter(cov[~is_knee], eq[~is_knee], s=42, c=BLUE_SEQ[5], edgecolor=SURFACE,
               linewidth=0.8, zorder=3, label=f"Pareto 前沿（{int((~is_knee).sum())} 解）")
    ax.scatter(cov[is_knee], eq[is_knee], s=220, c="#eb6834", marker="*",
               edgecolor=SURFACE, linewidth=1.0, zorder=4, label="knee 推荐解")
    k = df[is_knee].iloc[0]
    ax.annotate(
        f"knee：覆盖 {k['coverage']:.3f}｜均衡 {1-k['accessibility_gini']:.3f}\n"
        f"脆弱 {k['vulnerable_coverage']:.3f}｜出行 {k['avg_travel_time_min']:.1f}min",
        xy=(k["coverage"], 1 - k["accessibility_gini"]),
        xytext=(10, -46), textcoords="offset points", fontsize=8.5, color=INK_2,
    )
    if "before_coverage" in df.columns:
        ax.scatter([float(df["before_coverage"].iloc[0])],
                   [1 - float(df["before_gini"].iloc[0])], s=70, c=INK_2, marker="x",
                   zorder=4, label="现状基线")

    ax.set_xlabel("人口覆盖率")
    ax.set_ylabel("可达均衡度（1 − 基尼）")
    ax.set_title(f"规则约束 NSGA-II Pareto 前沿（{df['street_name'].iloc[0]} / "
                 f"{df['facility_type'].iloc[0]}）", fontsize=12, color=INK, loc="left")
    ax.legend(frameon=False, fontsize=9, loc="lower right")
    ax.xaxis.grid(True, color=GRID, linewidth=0.7)
    ax.yaxis.grid(True, color=GRID, linewidth=0.7)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    out = config.OUTPUT_DIR / "figures" / out_name
    return _finish(fig, out)


# ---------------------------------------------------------------------------
# 图 15：三方法消融对比（11 组合 × before + 3 方法）
# ---------------------------------------------------------------------------

def ablation_bars(opt_csv: Path = OPT_CSV,
                  out_name: str = "fig15_ablation_methods.png") -> Path:
    setup_style()
    df = _read_csv(opt_csv)
    combos, labels = [], []
    for (st, ft), g in df.groupby(["street_name", "facility_type"], sort=False):
        combos.append(g)
        labels.append(_combo_label(st, ft))

    order = ["before", "greedy", "nsga2", "rules_nsga2"]
    width = 0.2
    fig, ax = plt.subplots(figsize=(11.5, 4.8))
    for i, key in enumerate(order):
        xs = np.arange(len(combos)) + (i - 1.5) * width
        vals = []
        for g in combos:
            if key == "before":
                vals.append(float(g["before_coverage"].iloc[0]))
            else:
                row = g[g["method"] == key]
                vals.append(float(row["after_coverage"].iloc[0]) if len(row) else np.nan)
        ax.bar(xs, vals, width=width - 0.02, color=METHOD_COLORS[key],
               label=("现状基线" if key == "before" else METHOD_LABEL[key]),
               edgecolor=SURFACE, linewidth=0.5)
        if key == "rules_nsga2":   # 选择性直接标注：仅主打方法
            for x, v in zip(xs, vals):
                if np.isfinite(v):
                    ax.annotate(f"{v:.2f}", xy=(x, v), xytext=(0, 2),
                                textcoords="offset points", ha="center",
                                fontsize=7, color=INK_2)
    ax.set_xticks(np.arange(len(combos)))
    ax.set_xticklabels(labels, fontsize=8.5, rotation=25, ha="right")
    ax.set_ylabel("优化后覆盖率（直线口径）")
    ax.set_ylim(0, 1.05)
    ax.set_title("三方法消融对比：现状 → Greedy / NSGA-II / Rules+NSGA-II",
                 fontsize=12, color=INK, loc="left")
    ax.legend(frameon=False, fontsize=9, ncol=4, loc="upper left")
    ax.yaxis.grid(True, color=GRID, linewidth=0.7)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    out = config.OUTPUT_DIR / "figures" / out_name
    return _finish(fig, out)


# ---------------------------------------------------------------------------
# 图 16：闭环三轮对比（有效覆盖 + 溢出率 双面板，各一轴）
# ---------------------------------------------------------------------------

def loop_compare_bars(loop_csv: Path = LOOP_CSV,
                      out_name: str = "fig16_loop_rounds.png") -> Path:
    setup_style()
    df = _read_csv(loop_csv)
    rounds = ["R0", "R1", "R2"]
    combos, labels = [], []
    for (st, ft), g in df.groupby(["street_name", "facility_type"], sort=False):
        combos.append(g.set_index("round_id"))
        labels.append(_combo_label(st, ft))

    width = 0.24
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11.5, 7.2), sharex=True)
    for i, rid in enumerate(rounds):
        xs = np.arange(len(combos)) + (i - 1) * width
        eff = [float(c.loc[rid, "effective_coverage"]) if rid in c.index else np.nan
               for c in combos]
        ov = [float(c.loc[rid, "overflow_ratio"]) if rid in c.index else np.nan
              for c in combos]
        ax1.bar(xs, eff, width=width - 0.02, color=METHOD_COLORS[rid],
                label=METHOD_LABEL[rid], edgecolor=SURFACE, linewidth=0.5)
        ax2.bar(xs, ov, width=width - 0.02, color=METHOD_COLORS[rid],
                edgecolor=SURFACE, linewidth=0.5)
        if rid == "R2":
            for x, v in zip(xs, eff):
                if np.isfinite(v):
                    ax1.annotate(f"{v:.2f}", xy=(x, v), xytext=(0, 2),
                                 textcoords="offset points", ha="center",
                                 fontsize=7, color=INK_2)
    ax1.set_ylabel("有效覆盖（E2SFCA 分配口径）")
    ax1.set_ylim(0, 1.05)
    ax1.set_title("闭环三轮对比：R0 规则基线 → R1 仿真修正 → R2 约束反馈",
                  fontsize=12, color=INK, loc="left")
    ax1.legend(frameon=False, fontsize=9, ncol=3, loc="upper left")
    ax2.set_ylabel("容量溢出率")
    ax2.set_xticks(np.arange(len(combos)))
    ax2.set_xticklabels(labels, fontsize=8.5, rotation=25, ha="right")
    for ax in (ax1, ax2):
        ax.yaxis.grid(True, color=GRID, linewidth=0.7)
        ax.set_axisbelow(True)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
    fig.text(0.01, 0.005, "医疗组合容量充足溢出为 0；教育组合受千人学位容量约束，溢出为闭环反馈主要修正对象。",
             fontsize=8, color=MUTED)
    out = config.OUTPUT_DIR / "figures" / out_name
    return _finish(fig, out)


# ---------------------------------------------------------------------------
# 图 17：韧性变化哑铃图（R0 → 末轮：多源可达比 / 单点失效损失）
# ---------------------------------------------------------------------------

def resilience_dumbbells(loop_csv: Path = LOOP_CSV,
                         out_name: str = "fig17_resilience.png") -> Path:
    setup_style()
    df = _read_csv(loop_csv)
    rows = []
    for (st, ft), g in df.groupby(["street_name", "facility_type"], sort=False):
        g = g.set_index("round_id")
        r0 = g.loc["R0"]
        last = g.iloc[-1]
        rows.append((_combo_label(st, ft),
                     float(r0["resilience_pair_share"]), float(last["resilience_pair_share"]),
                     float(r0["single_point_max_loss"]), float(last["single_point_max_loss"])))
    rows.sort(key=lambda r: r[1] - r[2])

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.5, 5.6), sharey=True)
    ys = np.arange(len(rows))
    for ax, i0, i1, xlabel, title in (
        (ax1, 1, 2, "≥2 设施可达人口占比（多源可达比）", "韧性提升：多源可达比（越高越稳健）"),
        (ax2, 3, 4, "单点失效最大覆盖率损失", "韧性提升：单点失效损失（越低越稳健）"),
    ):
        for y, r in zip(ys, rows):
            ax.plot([r[i0], r[i1]], [y, y], color=BASELINE, linewidth=2, zorder=1)
            ax.scatter([r[i0]], [y], s=48, c=METHOD_COLORS["R0"], zorder=2,
                       edgecolor=SURFACE, linewidth=0.7)
            ax.scatter([r[i1]], [y], s=48, c=METHOD_COLORS["R2"], zorder=2,
                       edgecolor=SURFACE, linewidth=0.7)
        ax.set_xlabel(xlabel, fontsize=9.5)
        ax.set_title(title, fontsize=11, color=INK, loc="left")
        ax.xaxis.grid(True, color=GRID, linewidth=0.7)
        ax.set_axisbelow(True)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
    ax1.set_yticks(ys)
    ax1.set_yticklabels([r[0] for r in rows], fontsize=8.5)
    ax1.invert_yaxis()
    handles = [
        Line2D([], [], marker="o", linestyle="", color=METHOD_COLORS["R0"], markersize=7,
               label="R0 规则基线"),
        Line2D([], [], marker="o", linestyle="", color=METHOD_COLORS["R2"], markersize=7,
               label="末轮（R1 收敛 / R2 反馈）"),
    ]
    ax2.legend(handles=handles, frameon=False, fontsize=9, loc="lower right")
    out = config.OUTPUT_DIR / "figures" / out_name
    return _finish(fig, out)


# ---------------------------------------------------------------------------
# 图 18：路网复核散点（直线口径 vs 路网口径 优化后覆盖）
# ---------------------------------------------------------------------------

def network_validation_scatter(net_csv: Path = NET_CSV, opt_csv: Path = OPT_CSV,
                               out_name: str = "fig18_network_validation.png") -> Path:
    setup_style()
    # net_csv 的 before/after_coverage 即路网口径；直线口径取 optimizer 主表合并
    net = _read_csv(net_csv)[["street_name", "facility_type", "method", "n_new",
                              "after_coverage"]]
    opt = _read_csv(opt_csv)[["street_name", "facility_type", "method", "after_coverage"]]
    df = opt.merge(net.rename(columns={"after_coverage": "network_after_coverage"}),
                   on=["street_name", "facility_type", "method"])
    fig, ax = plt.subplots(figsize=(6.6, 6.2))
    ax.plot([0, 1], [0, 1], color=BASELINE, linewidth=1, linestyle="--")
    ax.fill_between([0, 1], [0, 1], [1, 0.0], color=NEUTRAL_GRAY, alpha=0.35, zorder=0)
    ax.text(0.62, 0.56, "路网口径 < 直线口径\n（直线高估区）", fontsize=9, color=MUTED)
    for m, g in df.groupby("method"):
        ax.scatter(g["after_coverage"], g["network_after_coverage"],
                   s=58, c=METHOD_COLORS.get(m, "#2a78d6"), edgecolor=SURFACE,
                   linewidth=0.8, zorder=3, label=METHOD_LABEL.get(m, m))
    # 关键离群点标注（直线高估最严重的组合）
    df["gap"] = df["after_coverage"] - df["network_after_coverage"]
    for _, r in df.nlargest(3, "gap").iterrows():
        ax.annotate(_combo_label(r["street_name"], r["facility_type"]),
                    xy=(r["after_coverage"], r["network_after_coverage"]),
                    xytext=(6, -12), textcoords="offset points",
                    fontsize=8, color=INK_2)
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.set_xlabel("优化后覆盖率（直线口径，优化器目标）")
    ax.set_ylabel("优化后覆盖率（路网口径，复核）")
    ax.set_title("路网复核：直线口径优化效果的真实性检验（33 组合）",
                 fontsize=12, color=INK, loc="left")
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    ax.xaxis.grid(True, color=GRID, linewidth=0.7)
    ax.yaxis.grid(True, color=GRID, linewidth=0.7)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    out = config.OUTPUT_DIR / "figures" / out_name
    return _finish(fig, out)


# ---------------------------------------------------------------------------
# 图 19/20：步行等时圈（GraphML 路网缓存）
# ---------------------------------------------------------------------------

def isochrone_map(street: str, ftype: str, minutes: float = 15.0,
                  out_name: str = "", client=None) -> Path:
    """15min 步行等时圈：锚定距人口重心最近现状设施，路网最短路 ≤1250m 边着色。"""
    import pickle
    import shapely

    import networkx as nx
    from shapely.geometry import LineString

    from ..dataio import loaders
    from ..optimization.optimizer import street_boundary_geom

    setup_style()
    ox = _import_ox()
    pattern = (config.GRAPH_CACHE_DIR /
               f"{street}_walk_{config.NETWORK_GRAPH_CACHE_VERSION}_*.graphml")
    files = sorted(glob.glob(str(pattern)))
    if not files:
        raise FileNotFoundError(f"无路网缓存：{pattern}")
    graph = ox.load_graphml(files[0])
    # GraphML 缓存为投影坐标（UTM）；边界/设施从 WGS84 变换到路网 CRS
    from pyproj import Transformer
    from shapely.ops import transform as shp_transform

    crs = graph.graph.get("crs", "epsg:32649")
    tf = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    own_client = client is None
    if own_client:
        from ..db.postgis_client import PostGISClient

        client = PostGISClient()
    try:
        boundary = street_boundary_geom(client, street)
        if isinstance(boundary, shapely.geometry.GeometryCollection):
            boundary = max(boundary.geoms, key=lambda g: g.area)
        boundary = shp_transform(lambda x, y, z=None: tf.transform(x, y), boundary)

        supply = loaders.load_supply(client, street, ftype, buffer_m=1250)
        cells = loaders.load_street_cells(client, street, use_cache=True)
        # 锚点：距人口加权重心最近的现状设施
        w = np.maximum(cells["pop"], 1e-9)
        cx = float((cells["lon"] * w).sum() / w.sum())
        cy = float((cells["lat"] * w).sum() / w.sum())
        fac = min(supply, key=lambda f: (f["lon"] - cx) ** 2 + (f["lat"] - cy) ** 2)
        fx, fy = tf.transform(fac["lon"], fac["lat"])

        n_node = ox.distance.nearest_nodes(graph, X=[fx], Y=[fy])[0]
        cutoff_m = minutes / 60.0 * config.WALK_SPEED_KMH * 1000.0
        reach = set(nx.single_source_dijkstra_path_length(
            graph, n_node, cutoff=cutoff_m, weight="length"))

        fig = plt.figure(figsize=(8.0, 8.5))
        ax = fig.add_axes([.03, .05, .94, .89])
        gx, gy = boundary.exterior.xy if boundary.geom_type == "Polygon" else ([], [])
        if gx:
            ax.fill(gx, gy, color=NEUTRAL_GRAY, alpha=0.5, zorder=0)
            ax.plot(gx, gy, color=BASELINE, linewidth=1.0, zorder=1)
        else:
            for g in boundary.geoms:
                ax.fill(*g.exterior.xy, color=NEUTRAL_GRAY, alpha=0.5, zorder=0)
                ax.plot(*g.exterior.xy, color=BASELINE, linewidth=1.0, zorder=1)

        n_in = 0
        for u, v, data in graph.edges(data=True):
            geom = data.get("geometry")
            if geom is None:
                pu, pv = graph.nodes[u], graph.nodes[v]
                geom = LineString([(pu["x"], pu["y"]), (pv["x"], pv["y"])])
            xs, ys = geom.xy
            if u in reach and v in reach:
                ax.plot(xs, ys, color=BLUE_SEQ[7], linewidth=1.3, zorder=3,
                        solid_capstyle="round")
                n_in += 1
            else:
                ax.plot(xs, ys, color="#d8d7cf", linewidth=0.45, zorder=2)

        ax.scatter([fx], [fy], s=170, c=INK_2, marker="o",
                   edgecolor=SURFACE, linewidth=1.2, zorder=5)
        reach_share = len(reach) / max(len(graph.nodes), 1)
        fig.text(.5, .965, f"{street} {ftype} {minutes:.0f}min 步行等时圈",
                 ha="center", fontproperties=cn_font(15, True), color=INK)
        map_extent(ax, boundary.bounds, bottom_pad=.10)
        add_north_arrow(ax, x=.89, y=.90, size=.12)
        add_scale_bar(ax, x=.09, y=.06, target_fraction=.24)
        handles = [
            Line2D([], [], color=BLUE_SEQ[7], linewidth=2,
                   label=f"≤{minutes:.0f}min 可达路段"),
            Line2D([], [], color="#d8d7cf", linewidth=1.2, label="圈外路段"),
            Line2D([], [], marker="o", linestyle="", color=INK_2, markersize=9,
                   label="锚点设施"),
        ]
        ax.legend(handles=handles, frameon=False, fontsize=10.5,
                  loc="lower right", labelspacing=.8)
        out = config.OUTPUT_DIR / "figures" / (out_name or f"fig19_isochrone_{street}.png")
    finally:
        if own_client:
            client.close()
    return _finish(fig, out)


def _import_ox():
    try:
        import osmnx as ox

        return ox
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("osmnx 未安装，无法绘制等时圈") from e
    if isinstance(boundary, shapely.geometry.GeometryCollection):
        boundary = max(boundary.geoms, key=lambda g: g.area)

    supply = loaders.load_supply(client, street, ftype, buffer_m=1250)
    cells = loaders.load_street_cells(client, street, use_cache=True)
    # 锚点：距人口加权重心最近的现状设施
    w = np.maximum(cells["pop"], 1e-9)
    cx, cy = float((cells["lon"] * w).sum() / w.sum()), float((cells["lat"] * w).sum() / w.sum())
    fac = min(supply, key=lambda f: (f["lon"] - cx) ** 2 + (f["lat"] - cy) ** 2)

    n_node = ox.distance.nearest_nodes(graph, X=[fac["lon"]], Y=[fac["lat"]])[0]
    cutoff_m = minutes / 60.0 * config.WALK_SPEED_KMH * 1000.0
    lengths = _single_source_lengths_m(graph, n_node, cutoff_m)
    reach = set(lengths)

    fig, ax = plt.subplots(figsize=(8.5, 9))
    gx, gy = boundary.exterior.xy if boundary.geom_type == "Polygon" else ([], [])
    if gx:
        ax.fill(gx, gy, color=NEUTRAL_GRAY, alpha=0.5, zorder=0)
        ax.plot(gx, gy, color=BASELINE, linewidth=1.0, zorder=1)
    else:
        for g in boundary.geoms:
            ax.fill(*g.exterior.xy, color=NEUTRAL_GRAY, alpha=0.5, zorder=0)
            ax.plot(*g.exterior.xy, color=BASELINE, linewidth=1.0, zorder=1)

    n_in, n_out = 0, 0
    for u, v, data in graph.edges(data=True):
        geom = data.get("geometry")
        if geom is None:
            pu, pv = graph.nodes[u], graph.nodes[v]
            from shapely.geometry import LineString

            geom = LineString([(pu["x"], pu["y"]), (pv["x"], pv["y"])])
        inside = bool(shapely.intersects(geom, boundary)) or u in reach
        xs, ys = geom.xy
        if u in reach and v in reach:
            ax.plot(xs, ys, color=BLUE_SEQ[7], linewidth=1.3, zorder=3,
                    solid_capstyle="round")
            n_in += 1
        else:
            ax.plot(xs, ys, color="#d8d7cf", linewidth=0.45, zorder=2)
            if inside:
                n_out += 1

    ax.scatter([fac["lon"]], [fac["lat"]], s=170, c=INK_2, marker="o",
               edgecolor=SURFACE, linewidth=1.2, zorder=5)
    reach_share = len(reach) / max(len(graph.nodes), 1)
    ax.set_title(f"{street} {ftype} {minutes:.0f}min 步行等时圈",
                 fontsize=15, fontweight="bold", color=INK, loc="center")
    ax.set_aspect("equal")
    ax.set_axis_off()
    handles = [
        Line2D([], [], color=BLUE_SEQ[7], linewidth=2, label=f"≤{minutes:.0f}min 可达路段"),
        Line2D([], [], color="#d8d7cf", linewidth=1.2, label="圈外路段"),
        Line2D([], [], marker="o", linestyle="", color=INK_2, markersize=9,
               label="锚点设施"),
    ]
    ax.legend(handles=handles, frameon=False, fontsize=8.5, loc="lower right")
    out = config.OUTPUT_DIR / "figures" / (out_name or f"fig19_isochrone_{street}.png")
    client.close()
    return _finish(fig, out)


def _single_source_lengths_m(graph, node, cutoff_m: float) -> dict:
    """最短路长度（米）单源搜索（GraphML length 属性，米）。"""
    import networkx as nx

    return nx.single_source_dijkstra_path_length(graph, node, cutoff=cutoff_m, weight="length")


# ---------------------------------------------------------------------------
# 图 21：四维规则体系结构图（示意）
# ---------------------------------------------------------------------------

_DIMS = [
    ("① 底线管控", "#d03b3b", "违反=一票否决",
     "硬约束违规清单\n服务半径 hard 上限\n选址准入（坡度/间距）",
     "智能体：底线管控\n角色：优化硬约束"),
    ("② 规模总量", "#1baf7a", "总量缺口驱动配置",
     "千人学位/床位 [36/65/35/21]\n万人/设施（医疗 10 万）\n班数/床位规模区间",
     "智能体：规模总量\n角色：n_new 约束+报表"),
    ("③ 支撑能力", "#2a78d6", "可达缺口驱动选址",
     "覆盖率（15min/幼 10min）\n平均出行时间上界\nE2SFCA 可达度",
     "智能体：支撑能力\n角色：优化目标 max"),
    ("④ 空间品质", "#eda100", "均衡与脆弱群体再分配",
     "可达基尼 ≤ 阈值\n老年/儿童覆盖下限\n韧性多源可达比（扩展）",
     "智能体：空间品质\n角色：优化目标 min/max"),
]


def framework_diagram(out_name: str = "fig21_framework_4d.png") -> Path:
    """四维规则体系结构图：规则库 → 运行时绑定 → 四维价值层 → 应用流水线。"""
    setup_style()
    fig, ax = plt.subplots(figsize=(12.5, 9.2))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.set_axis_off()

    def box(x, y, w, h, text, fc, ec=None, fs=9, weight="normal", tc=None, alpha=1.0):
        ax.add_patch(plt.Rectangle((x, y), w, h, facecolor=fc, edgecolor=ec or fc,
                                   linewidth=1.1, alpha=alpha, zorder=2,
                                   joinstyle="round"))
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs,
                color=tc or INK, weight=weight, zorder=3, linespacing=1.45)

    def arrow(x1, y1, x2, y2, color=MUTED, lw=1.3):
        ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                    arrowprops=dict(arrowstyle="-|>", color=color, lw=lw), zorder=1)

    ax.text(50, 97.5, "规则驱动的四维指标—智能体—应用体系（教育 + 医疗示范）",
            ha="center", fontsize=14.5, color=INK, weight="bold")

    # 第一层：规则知识库
    box(3, 84, 94, 10.5, "", SURFACE, ec=BASELINE)
    ax.text(50, 92.2, "规则知识库 knowledge schema（1 413 条条款全溯源）",
            ha="center", fontsize=10.5, color=INK, weight="bold")
    kb = [("rules_norm 929", "指标区间/severity/authority"),
          ("service_requirements 391", "设施配置要求"),
          ("runtime_bindings 1383", "指标-条款运行时绑定"),
          ("priorities 48", "候选优先级偏移"),
          ("constraints 20", "硬约束可执行表达式")]
    for i, (t1, t2) in enumerate(kb):
        x = 5.5 + i * 18.6
        box(x, 85.2, 17.2, 5.4, f"{t1}\n{t2}", "#f1f0ec", ec=BASELINE, fs=7.8)
    arrow(50, 84, 50, 79.5)

    # 第二层：运行时提供器
    box(17, 74.5, 66, 5, "运行时规则提供器 RuntimeRuleProvider：绑定过滤 → 消歧决策表"
        "（位阶/强制度/最严格）→ ResolvedMetric（含审计留痕）",
        "#e7eef8", ec=BLUE_SEQ[5], fs=9.2)
    for i in range(4):
        arrow(22 + i * 19, 74.5, 22 + i * 19, 69.5)

    # 第三层：四维价值层
    for i, (name, color, slogan, metrics, agent) in enumerate(_DIMS):
        x = 3.5 + i * 24.0
        box(x, 62, 21.5, 7.5, f"{name}\n{slogan}", color, fs=10, weight="bold",
            tc="#ffffff")
        box(x, 46.5, 21.5, 14, metrics + "\n——\n" + agent, SURFACE, ec=color, fs=8.2)
        arrow(x + 10.75, 62, x + 10.75, 60.8, color=color)
    arrow(50, 46.5, 50, 41.5)

    # 第四层：应用流水线
    pipeline = [
        ("自动评估诊断", "四维 CDI\n172 街道 × 4 类", "#e7eef8", BLUE_SEQ[5]),
        ("规则约束空间优化", "Greedy / NSGA-II /\nRules+NSGA-II", "#fdeee5", "#eb6834"),
        ("仿真智能体闭环", "居民 / 设施 / 规划者\nR0→R1→R2", "#e8f6f1", "#1baf7a"),
        ("NL 报告与问答", "模板报告（条款号）\nqa_router 意图路由", "#f4f1e8", "#8a6d1f"),
    ]
    for i, (name, sub, fc, ec) in enumerate(pipeline):
        x = 3.5 + i * 24.0
        box(x, 30, 21.5, 11.5, f"{name}\n——\n{sub}", fc, ec=ec, fs=8.8)
        if i < 3:
            arrow(x + 21.5, 35.75, x + 24.0, 35.75, color=MUTED)
    ax.text(50, 25.5, "诊断缺口 → 优化目标/约束（支撑=目标、规模=约束、底线=否决、品质=目标）",
            ha="center", fontsize=9, color=INK_2)

    # 底注：数据底座与输出
    box(3, 8, 46, 12, "数据底座 data schema\n武汉 172 街道边界｜1 243 万人 100m 格网\n"
        "17 050 医疗 POI｜教育 POI（导入管线，GB/T 分类）\n"
        "OSM 湖北 pbf → 15min 步行路网（11 街道缓存）",
        "#f1f0ec", ec=BASELINE, fs=8.5)
    box(51, 8, 46, 12, "结题成果（W5 成果包）\n数据说明｜问题清单｜18 张专题图件\n"
        "优化建议（含规则引用）｜技术验证\n结题报告 + 论文/软著材料",
        "#f1f0ec", ec=BASELINE, fs=8.5)
    arrow(26, 20, 26, 30, color=BASELINE, lw=1.1)
    arrow(74, 20, 74, 30, color=BASELINE, lw=1.1)

    out = config.OUTPUT_DIR / "figures" / out_name
    return _finish(fig, out)
