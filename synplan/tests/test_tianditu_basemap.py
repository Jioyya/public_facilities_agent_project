"""Offline checks for static WMTS mosaic geometry and reprojection."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image

from synplan.reporting import tianditu_basemap as tdt


def test_fill_axes_extent_preserves_metric_aspect():
    fig = plt.figure(figsize=(6, 8))
    ax = fig.add_axes([.05, .05, .90, .90])
    try:
        ax.set_xlim(0, 10_000)
        ax.set_ylim(0, 30_000)
        x0, y0, x1, y1 = tdt.fill_axes_extent(ax)
        assert x0 < 0 and x1 > 10_000
        assert y0 == 0 and y1 == 30_000
        assert abs((x1-x0)/(y1-y0) - 6/8) < 1e-10
    finally:
        plt.close(fig)


def test_street_basemap_reprojects_cached_style_without_network(monkeypatch, tmp_path):
    monkeypatch.setattr(tdt, "_tile", lambda cache, layer, zoom, x, y, key:
                        Image.new("RGBA", (256, 256),
                                  (20, 110, 180, 255) if layer == "vec" else (0, 0, 0, 0)))
    result, zoom = tdt.street_basemap((240_000, 3_385_000, 245_000, 3_392_000),
                                     key="test", cache_dir=tmp_path,
                                     width_px=200, max_tiles=16)
    assert result.shape == (280, 200, 3)
    assert result[:, :, 2].mean() < 255
    assert 9 <= zoom <= 15
