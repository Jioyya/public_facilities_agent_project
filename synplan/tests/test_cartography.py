"""Protect the physical meaning of printed map scale bars."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pytest

from synplan.reporting.cartography import add_scale_bar, nice_distance_km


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
