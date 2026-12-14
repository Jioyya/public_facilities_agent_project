"""Shared print-ready map furniture. Distances require a metric map CRS."""
from __future__ import annotations

import math
import matplotlib.pyplot as plt
from matplotlib.offsetbox import AnnotationBbox, DrawingArea
from matplotlib.patches import Polygon, Rectangle
from matplotlib.font_manager import FontProperties
from matplotlib import patheffects
from matplotlib.text import Text

MAP_CRS = "EPSG:32650"  # Wuhan UTM zone 50N, metres
INK = "#30343a"
BOUNDARY = "#42464a"
INNER = "#aeb4b8"
LAND = "#edf2f5"

def set_map_fonts() -> None:
    plt.rcParams.update({"font.family": ["Times New Roman", "SimSun", "Microsoft YaHei"],
        "axes.unicode_minus": False, "pdf.fonttype": 42, "svg.fonttype": "none",
        "figure.facecolor": "white", "savefig.facecolor": "white"})

def cn_font(size: float = 10, bold: bool = False) -> FontProperties:
    return FontProperties(family="Microsoft YaHei" if bold else "SimSun",
                          size=size, weight="bold" if bold else "normal")

def number_font(size: float = 10, bold: bool = False) -> FontProperties:
    return FontProperties(family="Times New Roman", size=size, weight="bold" if bold else "normal")

def nice_distance_km(target_km: float) -> float:
    """Pick a legible 1/2/5 × 10^n distance no longer than target."""
    if not math.isfinite(target_km) or target_km <= 0:
        raise ValueError("target_km must be positive")
    power = 10 ** math.floor(math.log10(target_km))
    return max(v * power for v in (0.1, 0.2, 0.5, 1, 2, 5, 10) if v * power <= target_km)

def add_north_arrow(ax, x: float = .93, y: float = .82, size: float = .09) -> None:
    """Fixed-size compass glyph; DrawingArea prevents axes-ratio distortion."""
    scale = size / .12
    height = 46 * scale
    width = 34 * scale
    cx = width / 2
    base, tip, notch = 4 * scale, 34 * scale, 17 * scale
    glyph = DrawingArea(width, height, clip=False)
    glyph.add_artist(Polygon([(cx,tip),(cx-width*.32,base),(cx,notch)],
                             closed=True,facecolor=INK,edgecolor=INK,lw=.8))
    glyph.add_artist(Polygon([(cx,tip),(cx+width*.32,base),(cx,notch)],
                             closed=True,facecolor="white",edgecolor=INK,lw=.8))
    glyph.add_artist(Text(cx,height-1,"N",ha="center",va="top",
                          fontproperties=number_font(13 * scale),color=INK))
    ax.add_artist(AnnotationBbox(glyph,(x,y),xycoords=ax.transAxes,
                                 box_alignment=(.5,.5),frameon=False,
                                 pad=0,zorder=20))

def add_scale_bar(ax, *, x: float = .06, y: float = .06,
                  target_fraction: float = .21) -> float:
    """Two-tone scale bar; map axis must be metric with equal aspect."""
    span_m = abs(ax.get_xlim()[1] - ax.get_xlim()[0])
    km = nice_distance_km(span_m * target_fraction / 1000)
    fraction = km * 1000 / span_m
    for i, face in enumerate((INK,"white")):
        ax.add_patch(Rectangle((x+i*fraction/2,y),fraction/2,.012,
            transform=ax.transAxes,facecolor=face,edgecolor=INK,
            linewidth=1.0,zorder=20,clip_on=False))
    ax.text(x,y-.011,"0",transform=ax.transAxes,ha="center",va="top",
        fontproperties=number_font(11),color=INK)
    ax.text(x+fraction,y-.011,f"{km:g} km",transform=ax.transAxes,
        ha="center",va="top",fontproperties=number_font(11),color=INK)
    return km

def plot_outer_exteriors(ax, geometry, *, color: str = BOUNDARY,
                         linewidth: float = 1.0, zorder: int = 5) -> int:
    """Plot polygon exteriors only; union holes are not city outer boundaries."""
    if geometry.geom_type == "Polygon":
        polygons = [geometry]
    elif geometry.geom_type == "MultiPolygon":
        polygons = list(geometry.geoms)
    else:
        raise TypeError(f"expected polygonal geometry, got {geometry.geom_type}")
    for polygon in polygons:
        x, y = polygon.exterior.xy
        ax.plot(x, y, color=color, linewidth=linewidth, zorder=zorder)
    return len(polygons)

def label_named_points(ax, points, *, fontsize: float = 8.5,
                       color: str = INK, zorder: int = 10,
                       connectors: bool = True,
                       max_distance: int = 60) -> int:
    """Place facility names near points with a small collision search."""
    items = [(float(x), float(y), str(name)) for x, y, name in points if name]
    if not items:
        return 0
    ax.figure.canvas.draw()
    dpi = ax.figure.dpi
    px_per_pt = dpi / 72
    axes = ax.get_window_extent()
    placed = []
    offsets = tuple((sx * distance, sy * distance)
                    for distance in tuple(d for d in (7, 17, 29, 43, 60)
                                          if d <= max_distance)
                    for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)))
    for x, y, name in sorted(items, key=lambda row: -len(row[2])):
        px, py = ax.transData.transform((x, y))
        chars = sum(1 if ord(ch) > 127 else .55 for ch in name)
        width = chars * fontsize * px_per_pt * 1.05
        height = fontsize * px_per_pt * 1.35
        best = None
        for dx, dy in offsets:
            left = px + dx * px_per_pt if dx >= 0 else px + dx * px_per_pt - width
            bottom = py + dy * px_per_pt if dy >= 0 else py + dy * px_per_pt - height
            box = (left, bottom, left + width, bottom + height)
            overlap = sum(max(0, min(box[2], b[2]) - max(box[0], b[0])) *
                          max(0, min(box[3], b[3]) - max(box[1], b[1])) for b in placed)
            outside = (max(0, axes.x0 + 3 - box[0]) + max(0, box[2] - axes.x1 + 3) +
                       max(0, axes.y0 + 3 - box[1]) + max(0, box[3] - axes.y1 + 3))
            score = overlap * 5 + outside * height * 12 + (abs(dx) + abs(dy)) * .8
            if best is None or score < best[0]:
                best = (score, dx, dy, box)
        _, dx, dy, box = best
        connector = ({"arrowstyle": "-", "color": "#59616a", "lw": .55,
                      "shrinkA": 2, "shrinkB": 3, "alpha": .7}
                     if connectors and max(abs(dx), abs(dy)) >= 29 else None)
        ax.annotate(name, (x, y), xytext=(dx, dy), textcoords="offset points",
                    ha="left" if dx >= 0 else "right",
                    va="bottom" if dy >= 0 else "top",
                    fontproperties=cn_font(fontsize), color=color, zorder=zorder,
                    arrowprops=connector,
                    path_effects=[patheffects.withStroke(linewidth=2.5,
                                                          foreground="white")])
        placed.append(box)
    return len(items)

def map_extent(ax, bounds, *, side_pad: float = .04, bottom_pad: float = .07,
               top_pad: float = .04) -> None:
    x0,y0,x1,y1 = bounds
    dx,dy = x1-x0,y1-y0
    ax.set_xlim(x0-dx*side_pad,x1+dx*side_pad)
    ax.set_ylim(y0-dy*bottom_pad,y1+dy*top_pad)
    ax.set_aspect("equal",adjustable="box")
    ax.set_axis_off()
