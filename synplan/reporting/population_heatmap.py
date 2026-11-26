"""Population demand heat layer for street maps (visual context only)."""
from __future__ import annotations

import math

import matplotlib.pyplot as plt
import numpy as np
from pyproj import Transformer
from scipy.ndimage import gaussian_filter
from shapely import contains_xy

from .cartography import MAP_CRS


def add_population_heatmap(ax, cells: dict, boundary, *, demand_col: str,
                           cell_m: float = 250, sigma_m: float = 450,
                           max_alpha: float = .42) -> bool:
    """Draw a smoothed, street-relative demand layer below facility markers.

    Color intensity is normalized by the within-street 95th percentile. It is
    intended for locating demand clusters, not comparing absolute intensity
    between streets.
    """
    weights = np.asarray(cells.get(demand_col, []), dtype=float)
    if weights.size == 0 or not np.any(weights > 0):
        return False
    px, py = Transformer.from_crs("EPSG:4326", MAP_CRS, always_xy=True).transform(
        np.asarray(cells["lon"], dtype=float), np.asarray(cells["lat"], dtype=float))
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    nx = max(20, min(500, math.ceil((x1 - x0) / cell_m)))
    ny = max(20, min(500, math.ceil((y1 - y0) / cell_m)))
    grid, _, _ = np.histogram2d(py, px, bins=(ny, nx),
                                 range=((y0, y1), (x0, x1)), weights=weights)
    sx = sigma_m / ((x1 - x0) / nx)
    sy = sigma_m / ((y1 - y0) / ny)
    smooth = gaussian_filter(grid, sigma=(sy, sx), mode="constant")
    xc = x0 + (np.arange(nx) + .5) * (x1 - x0) / nx
    yc = y0 + (np.arange(ny) + .5) * (y1 - y0) / ny
    inside = contains_xy(boundary, xc[None, :], yc[:, None])
    positive = smooth[inside & (smooth > 0)]
    if positive.size == 0:
        return False
    peak = float(np.percentile(positive, 95))
    intensity = np.clip(smooth / max(peak, 1e-9), 0, 1)
    rgba = plt.get_cmap("YlOrRd")(.22 + .72 * intensity)
    rgba[:, :, 3] = np.where(inside, max_alpha * intensity ** .7, 0)
    ax.imshow(rgba, extent=(x0, x1, y0, y1), origin="lower",
              interpolation="bilinear", zorder=.5)
    return True
