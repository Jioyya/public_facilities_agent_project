"""Fetch and reproject Tianditu WMTS tiles for static street maps.

The server-side key is read by callers from TIANDITU_SERVER_KEY. Cached tile
paths never contain the key. The browser key is intentionally not used here.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from io import BytesIO
import math
import os
from pathlib import Path

import numpy as np
from PIL import Image
from pyproj import Transformer
import requests
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_bounds
from rasterio.warp import reproject

from .cartography import MAP_CRS

_WEB_MERCATOR_HALF = 20037508.342789244
_TILE_SIZE = 256


@contextmanager
def _rasterio_proj_data():
    """Keep an unrelated PostGIS PROJ_LIB from overriding Rasterio's proj.db."""
    data_dir = str(Path(rasterio.__file__).parent / "proj_data")
    previous = {name: os.environ.get(name) for name in ("PROJ_LIB", "PROJ_DATA")}
    os.environ["PROJ_LIB"] = data_dir
    os.environ["PROJ_DATA"] = data_dir
    try:
        yield
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def tile_range(bounds_3857: tuple[float, float, float, float], zoom: int) -> tuple[int, int, int, int]:
    """Inclusive XYZ tile indices for a projected bounding box."""
    x0, y0, x1, y1 = bounds_3857
    n = 1 << zoom
    tile_m = 2 * _WEB_MERCATOR_HALF / n
    col0 = max(0, min(n - 1, math.floor((x0 + _WEB_MERCATOR_HALF) / tile_m)))
    col1 = max(0, min(n - 1, math.floor((x1 + _WEB_MERCATOR_HALF) / tile_m)))
    row0 = max(0, min(n - 1, math.floor((_WEB_MERCATOR_HALF - y1) / tile_m)))
    row1 = max(0, min(n - 1, math.floor((_WEB_MERCATOR_HALF - y0) / tile_m)))
    return col0, row0, col1, row1


def choose_zoom(bounds_3857: tuple[float, float, float, float],
                max_tiles: int = 30, high: int = 15, low: int = 9) -> int:
    """Use the sharpest zoom within a per-layer request budget."""
    for zoom in range(high, low - 1, -1):
        x0, y0, x1, y1 = tile_range(bounds_3857, zoom)
        if (x1 - x0 + 1) * (y1 - y0 + 1) <= max_tiles:
            return zoom
    raise ValueError("map extent is too large for the tile budget")


def _tile(cache_dir: Path, layer: str, zoom: int, x: int, y: int, key: str) -> Image.Image:
    path = cache_dir / f"{layer}_w" / str(zoom) / str(x) / f"{y}.png"
    if path.exists():
        try:
            with Image.open(path) as img:
                return img.convert("RGBA")
        except (OSError, ValueError):
            path.unlink()
    params = {
        "SERVICE": "WMTS", "REQUEST": "GetTile", "VERSION": "1.0.0",
        "LAYER": layer, "STYLE": "default", "TILEMATRIXSET": "w",
        "FORMAT": "tiles", "TILEMATRIX": zoom, "TILEROW": y,
        "TILECOL": x, "tk": key,
    }
    try:
        response = requests.get(f"https://t0.tianditu.gov.cn/{layer}_w/wmts",
                                params=params, timeout=15)
        response.raise_for_status()
        with Image.open(BytesIO(response.content)) as img:
            tile = img.convert("RGBA")
    except (requests.RequestException, OSError, ValueError) as exc:
        # Never include the request URL: it contains the server key.
        raise RuntimeError(f"天地图瓦片读取失败：{layer}/{zoom}/{x}/{y}") from None
    if tile.size != (_TILE_SIZE, _TILE_SIZE):
        raise RuntimeError(f"天地图瓦片尺寸异常：{layer}/{zoom}/{x}/{y}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tile.save(path)
    return tile


def fill_axes_extent(ax) -> tuple[float, float, float, float]:
    """Expand map bounds to the axes' physical aspect without stretching geography."""
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    rect = ax.get_position(original=True)
    ratio = (rect.width * ax.figure.get_figwidth()) / (rect.height * ax.figure.get_figheight())
    xmid, ymid = (x0 + x1) / 2, (y0 + y1) / 2
    width, height = x1 - x0, y1 - y0
    if width / height < ratio:
        width = height * ratio
    else:
        height = width / ratio
    bounds = (xmid - width / 2, ymid - height / 2,
              xmid + width / 2, ymid + height / 2)
    ax.set_xlim(bounds[0], bounds[2])
    ax.set_ylim(bounds[1], bounds[3])
    return bounds


def street_basemap(bounds_utm: tuple[float, float, float, float], *, key: str,
                   cache_dir: Path, max_tiles: int = 90,
                   width_px: int = 1100, fade: float = .36) -> tuple[np.ndarray, int]:
    """Return lightened RGB image in the supplied EPSG:32650 map extent."""
    if not key:
        raise ValueError("TIANDITU_SERVER_KEY 未配置")
    x0, y0, x1, y1 = bounds_utm
    if not (x0 < x1 and y0 < y1):
        raise ValueError("invalid map bounds")
    bounds_web = Transformer.from_crs(MAP_CRS, "EPSG:3857", always_xy=True).transform_bounds(
        x0, y0, x1, y1, densify_pts=21)
    zoom = choose_zoom(bounds_web, max_tiles=max_tiles)
    # Prefer a complete cached level when the ideal level is only partly cached.
    # This keeps a genuine Tianditu basemap available during network outages.
    def cached_level(z):
        a, b, c, d = tile_range(bounds_web, z)
        return all((cache_dir / f'{layer}_w' / str(z) / str(x) / f'{y}.png').is_file()
                   for layer in ('vec', 'cva') for x in range(a, c + 1)
                   for y in range(b, d + 1))
    if not cached_level(zoom):
        fallback = next((z for z in range(zoom - 1, 8, -1) if cached_level(z)), None)
        if fallback is not None:
            zoom = fallback
    col0, row0, col1, row1 = tile_range(bounds_web, zoom)
    cols, rows = col1 - col0 + 1, row1 - row0 + 1
    base = Image.new("RGBA", (cols * _TILE_SIZE, rows * _TILE_SIZE), "white")
    tasks = [(layer, x, y) for layer in ("vec", "cva")
             for y in range(row0, row1 + 1) for x in range(col0, col1 + 1)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        loaded = list(pool.map(lambda t: _tile(cache_dir, t[0], zoom, t[1], t[2], key), tasks))
    for layer in ("vec", "cva"):
        for (layer_i, x, y), tile in zip(tasks, loaded):
            if layer_i == layer:
                base.alpha_composite(tile, ((x - col0) * _TILE_SIZE,
                                            (y - row0) * _TILE_SIZE))
    source = np.asarray(base.convert("RGB"))
    height_px = max(256, round(width_px * (y1 - y0) / (x1 - x0)))
    destination = np.full((height_px, width_px, 3), 255, dtype=np.uint8)
    tile_m = 2 * _WEB_MERCATOR_HALF / (1 << zoom)
    west = -_WEB_MERCATOR_HALF + col0 * tile_m
    east = -_WEB_MERCATOR_HALF + (col1 + 1) * tile_m
    north = _WEB_MERCATOR_HALF - row0 * tile_m
    south = _WEB_MERCATOR_HALF - (row1 + 1) * tile_m
    source_transform = from_bounds(west, south, east, north, source.shape[1], source.shape[0])
    target_transform = from_bounds(x0, y0, x1, y1, width_px, height_px)
    with _rasterio_proj_data():
        for band in range(3):
            reproject(source=source[:, :, band], destination=destination[:, :, band],
                      src_transform=source_transform, src_crs="EPSG:3857",
                      dst_transform=target_transform, dst_crs=MAP_CRS,
                      resampling=Resampling.bilinear, init_dest_nodata=False)
    white = np.full_like(destination, 255)
    destination = np.uint8(destination * (1 - fade) + white * fade)
    return destination, zoom
