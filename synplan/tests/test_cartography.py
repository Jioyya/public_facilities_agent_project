"""Protect the physical meaning of printed map scale bars."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pytest

from shapely.geometry import MultiPolygon, Polygon
from pyproj import Transformer

from synplan.reporting.cartography import (add_north_arrow, add_scale_bar,
                                           label_named_points, nice_distance_km,
                                           plot_outer_exteriors)
from synplan.reporting.population_heatmap import add_population_heatmap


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


def test_named_existing_facilities_are_drawn():
    fig, ax = plt.subplots(figsize=(8, 4))
    try:
        ax.set_xlim(0, 100)
        ax.set_ylim(0, 100)
        count = label_named_points(ax, [(30, 50, "第一小学"),
                                        (32, 50, "第二小学"), (35, 50, "")])
        assert count == 2
        assert {a.get_text() for a in ax.texts} == {"第一小学", "第二小学"}
    finally:
        plt.close(fig)


def test_population_heatmap_uses_requested_demand_column():
    tx = Transformer.from_crs("EPSG:4326", "EPSG:32650", always_xy=True)
    x, y = tx.transform(114.4, 30.5)
    boundary = Polygon([(x-1500, y-1500), (x+1500, y-1500),
                        (x+1500, y+1500), (x-1500, y+1500)])
    cells = {"lon": [114.4], "lat": [30.5], "pop": [100], "age_b3": [0]}
    fig, ax = plt.subplots()
    try:
        ax.set_xlim(x-2000, x+2000)
        ax.set_ylim(y-2000, y+2000)
        assert not add_population_heatmap(ax, cells, boundary, demand_col="age_b3")
        assert add_population_heatmap(ax, cells, boundary, demand_col="pop")
        rgba = ax.images[-1].get_array()
        assert rgba[:, :, 3].max() > 0
        assert rgba[0, 0, 3] == 0
    finally:
        plt.close(fig)
