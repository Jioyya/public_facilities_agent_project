"""Protect the physical meaning of printed map scale bars."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pytest

from shapely.geometry import MultiPolygon, Polygon

from synplan.reporting.cartography import (add_north_arrow, add_scale_bar,
                                           nice_distance_km, plot_outer_exteriors)


def test_scale_bar_length_matches_metric_axis():
    fig, ax = plt.subplots()
    try:
        ax.set_xlim(0, 100_000)  # 100 km map width
        ax.set_ylim(0, 50_000)
        km = add_scale_bar(ax, target_fraction=.22)
        assert km == 20
        assert sum(p.get_width() for p in ax.patches) == pytest.approx(.20)
    finally:
        plt.close(fig)


def test_scale_bar_rejects_nonpositive_target():
    with pytest.raises(ValueError):
        nice_distance_km(0)


def test_city_outline_does_not_draw_interior_holes():
    outer = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)],
                    holes=[[(3, 3), (7, 3), (7, 7), (3, 7)]])
    island = Polygon([(12, 0), (13, 0), (13, 1), (12, 1)])
    fig, ax = plt.subplots()
    try:
        assert plot_outer_exteriors(ax, MultiPolygon([outer, island])) == 2
        assert len(ax.lines) == 2
        assert len(ax.lines[0].get_xdata()) == len(outer.exterior.coords)
    finally:
        plt.close(fig)


def test_north_arrow_uses_compact_fixed_proportions():
    fig, ax = plt.subplots(figsize=(8, 4))
    try:
        add_north_arrow(ax, x=.89, y=.90, size=.12)
        glyph = ax.artists[-1].offsetbox
        assert glyph.width / glyph.height == pytest.approx(34 / 46)
        assert ax.artists[-1].xy == (.89, .90)
    finally:
        plt.close(fig)
