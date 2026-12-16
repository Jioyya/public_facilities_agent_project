"""DEM v2 导入：data/dem/dem_wuhan_30m.tif（30m 高程）→ data.dem_slope_tiled 重建。

与旧表（Copernicus GLO-30 480m 4 波段）兼容性设计：
- SRID 990001（自定义 Albers 等积圆锥 lat_1=25/lat_2=47/lon_0=105，与既有
  landuse/road 栅格原点对齐，误差 ~10m；本次在 spatial_ref_sys 补注册 proj4 定义）；
- 分辨率 30m（用户指定），像素 = 精确 30m×30m（Albers 米制）；
- 波段结构保持 4 波段（下游 backend/suitability_model 硬编码）：
    band1 = 该像素坡度（°，Horn 法）
    band2 = 所在 480m 区块（16×16 像素）坡度 p95
    band3 = 所在 480m 区块坡度 max
    band4 = 区块内有效像素数 cov
- 替换 street_isf 的 slope_mean_deg/slope_p95_deg/slope_max_deg（band1 街道分区统计）；
- factor_catalog.dem_slope 更新为 v2。

用法：python -I data/preprocess/import_dem_30m.py
"""
from __future__ import annotations

# 2026-12-15: input preparation logs stay with data, before importing project config.
import os as _preprocess_os
from pathlib import Path as _PreprocessPath
_preprocess_root = _PreprocessPath(__file__).resolve().parents[2]
_preprocess_os.environ.setdefault("SYNPLAN_OUTPUT_DIR", str(_preprocess_root / "data/preprocess/logs"))

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# 防止环境变量 PROJ_LIB/PROJ_DATA 指向 PostgreSQL 自带 proj.db 污染 rasterio 的 PROJ
for k in ("PROJ_LIB", "PROJ_DATA"):
    os.environ.pop(k, None)

import numpy as np
import rasterio
from rasterio.crs import CRS as RCrs
from rasterio.warp import Resampling, calculate_default_transform, reproject

PROJ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJ))

from synplan import config  # noqa: E402
from synplan.db.postgis_client import PostGISClient  # noqa: E402

DEM_TIF = PROJ / "data" / "dem" / "dem_wuhan_30m.tif"
R2P = Path(r"D:\PostgreSQL\18\bin\raster2pgsql.exe")
PSQL = Path(r"D:\PostgreSQL\18\bin\psql.exe")
SRID = 990001
PROJ4 = ("+proj=aea +lat_1=25 +lat_2=47 +lat_0=0 +lon_0=105 "
         "+x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs")
ALBERS = RCrs.from_proj4(PROJ4)  # 990001 非 EPSG 码，rasterio 侧用 proj4 串
RES_M = 30
BLOCK = 16  # 480m 区块 = 16×16 个 30m 像素
TABLE = "dem_slope_tiled"


def register_srid(client: PostGISClient) -> None:
    row = client.query_one("SELECT proj4text FROM spatial_ref_sys WHERE srid=%s", [SRID])
    if row and row["proj4text"]:
        print(f"[srid] {SRID} 已注册: {row['proj4text']}")
        return
    client.execute(
        "INSERT INTO spatial_ref_sys (srid, auth_name, auth_srid, srtext, proj4text) "
        "VALUES (%s,'project',%s,%s,%s)",
        [SRID, SRID,
         f'PROJCS["Albers_Conical_Equal_Area_China",GEOGCS["GCS_WGS_1984",'
         f'DATUM["WGS_1984",SPHEROID["WGS_1984",6378137,298.257223563]],'
         f'PRIMEM["Greenwich",0],UNIT["Degree",0.0174532925199433]],'
         f'PROJECTION["Albers_Conic_Equal_Area"],'
         f'PARAMETER["latitude_of_center",0],PARAMETER["longitude_of_center",105],'
         f'PARAMETER["standard_parallel_1",25],PARAMETER["standard_parallel_2",47],'
         f'PARAMETER["false_easting",0],PARAMETER["false_northing",0],'
         f'UNIT["Meter",1]]', PROJ4])
    print(f"[srid] 990001 注册为 Albers China（WGS84）")


def horn_slope(dem: np.ndarray, res: float, nodata_mask: np.ndarray) -> np.ndarray:
    """Horn 法坡度（度）。nodata 像素及 3×3 邻域含 nodata → NaN。"""
    z = np.where(nodata_mask, np.nan, dem)
    kernel_bad = nodata_mask.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            kernel_bad |= np.roll(np.roll(nodata_mask, dy, 0), dx, 1)
    kernel_bad[0, :] = kernel_bad[-1, :] = True
    kernel_bad[:, 0] = kernel_bad[:, -1] = True

    a = np.where(np.isnan(z), 0.0, z)
    # Horn 3×3：a b c / d e f / g h i（row 向下为 +y）
    up_l = np.roll(np.roll(a, -1, 0), -1, 1);  up = np.roll(a, -1, 0);  up_r = np.roll(np.roll(a, -1, 0), 1, 1)
    left = np.roll(a, 1, 1);                                             right = np.roll(a, -1, 1)
    dn_l = np.roll(np.roll(a, 1, 0), -1, 1);   dn = np.roll(a, 1, 0);   dn_r = np.roll(np.roll(a, 1, 0), 1, 1)
    dz_dx = ((up_r + 2 * right + dn_r) - (up_l + 2 * left + dn_l)) / (8 * res)
    dz_dy = ((up_l + 2 * up + up_r) - (dn_l + 2 * dn + dn_r)) / (8 * res)
    slope = np.degrees(np.arctan(np.hypot(dz_dx, dz_dy)))
    slope[kernel_bad] = np.nan
    return slope


def block_stats(slope: np.ndarray, valid: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """480m 区块聚合：p95 / max / 有效像素数。"""
    h, w = slope.shape
    H, W = h + (-h % BLOCK), w + (-w % BLOCK)
    s = np.full((H, W), np.nan, dtype=np.float64)
    v = np.zeros((H, W), dtype=bool)
    s[:h, :w], v[:h, :w] = slope, valid
    nb_h, nb_w = H // BLOCK, W // BLOCK
    s6 = s.reshape(nb_h, BLOCK, nb_w, BLOCK).swapaxes(1, 2).reshape(nb_h, nb_w, BLOCK * BLOCK)
    v6 = v.reshape(nb_h, BLOCK, nb_w, BLOCK).swapaxes(1, 2).reshape(nb_h, nb_w, BLOCK * BLOCK)
    with np.errstate(all="ignore"):
        p95 = np.nanpercentile(s6, 95, axis=2)
        vmax = np.nanmax(s6, axis=2)
    cnt = v6.sum(axis=2).astype(np.float32)
    return p95.astype(np.float32), vmax.astype(np.float32), cnt


def conn_args() -> tuple[list[str], dict]:
    conn = config.require_postgis_conn()
    m = re.match(r"postgres(?:ql)?://([^:]+):([^@]+)@([^:/]+):(\d+)/(\w+)", conn)
    user, pwd, host, port, db = m.groups()
    return ["-h", host, "-p", port, "-U", user, "-d", db], {"PGPASSWORD": pwd}


def psql_run(args, env, sql: str) -> None:
    p = subprocess.run([str(PSQL), *args, "-v", "ON_ERROR_STOP=1", "-q"],
                       input=sql, text=True, capture_output=True,
                       env={**os.environ, **env}, errors="replace")
    if p.returncode != 0:
        raise RuntimeError(f"psql 失败: {p.stderr[-1500:]}")


def street_isf_refresh(client: PostGISClient) -> None:
    """street_isf 坡度列刷新（band1 街道分区统计，Python 侧 rasterio 窗口化）。

    本库 PostGIS raster 无聚合版 ST_Quantile/ST_Percentile，故在 Python 计算 p95。
    """
    import shapely
    from pyproj import Transformer
    from rasterio.features import geometry_mask
    from shapely.ops import transform as shp_transform

    tif = Path(tempfile.gettempdir()) / "dem30_ascii" / "dem_slope_30m_990001.tif"
    if not tif.exists():
        raise FileNotFoundError(f"坡度 GeoTIFF 不存在（需先完成栅格重建步骤）：{tif}")
    src = rasterio.open(tif)
    to_albers = Transformer.from_crs(4326, ALBERS, always_xy=True)

    streets = client.query(
        "SELECT district_name, ST_AsText(geom) g FROM data.data_boundaries WHERE city_name='武汉市'")
    n = 0
    for s in streets:
        geom = shapely.from_wkt(s["g"])
        geom_a = shp_transform(lambda x, y, z=None: to_albers.transform(x, y), geom)
        b = geom_a.bounds  # Albers 米制
        gx0, gy0, gx1, gy1 = b
        win = rasterio.windows.from_bounds(min(gx0, gx1), min(gy0, gy1),
                                           max(gx0, gx1), max(gy0, gy1),
                                           transform=src.transform).round_offsets().round_lengths()
        win = win.intersection(rasterio.windows.Window(0, 0, src.width, src.height))
        if win.width <= 0 or win.height <= 0:
            continue
        arr = src.read(1, window=win)
        tr = src.window_transform(win)
        mask = geometry_mask([geom_a], out_shape=arr.shape, transform=tr,
                             invert=True, all_touched=False)
        vals = np.where(mask & (arr != src.nodata), arr, np.nan)
        vals[~np.isfinite(vals)] = np.nan
        if np.isnan(vals).all():
            continue
        client.execute(
            "UPDATE data.street_isf SET slope_mean_deg=%s, slope_p95_deg=%s, "
            "slope_max_deg=%s, updated_at=now() WHERE district_name=%s",
            [round(float(np.nanmean(vals)), 4),
             round(float(np.nanpercentile(vals, 95)), 4),
             round(float(np.nanmax(vals)), 4), s["district_name"]])
        n += 1
    src.close()
    print(f"[isf] street_isf 坡度列刷新 {n}/{len(streets)} 街道")


def catalog_update(client: PostGISClient, slope_stats: dict | None) -> None:
    client.execute(
        "UPDATE data.factor_catalog SET source=%s, version='v2_30m', "
        "quality_report=%s, coord_transform=%s, updated_at=now() WHERE factor_id='dem_slope'",
        [json.dumps("data/dem/dem_wuhan_30m.tif（用户提供的全国 30m 高程裁剪，湖北省_全国高程数据30.tif）", ensure_ascii=False),
         json.dumps({"passed": True, "resolution_m": RES_M, **(slope_stats or {})}, ensure_ascii=False),
         json.dumps({"steps": ["EPSG:4326 源", "双线性重采样至 Albers 990001 30m",
                               "Horn 坡度", "480m 区块 p95/max 聚合"]}, ensure_ascii=False)])
    print("[catalog] factor_catalog.dem_slope → v2_30m")


def main() -> None:
    client = PostGISClient()
    register_srid(client)

    # 重跑守卫：v2 已入库时跳过重建（避免重复 warp/raster2pgsql）
    already = client.query_one(
        f"SELECT 1 AS x FROM data.{TABLE} WHERE grid_cell_m = 30 LIMIT 1")
    if already:
        print("[skip] dem_slope_tiled 已是 v2（30m），跳过重建，仅刷新 street_isf/catalog")
        street_isf_refresh(client)
        catalog_update(client, None)
        client.close()
        return

    # 1) 源 DEM → Albers 30m
    with rasterio.open(DEM_TIF) as src:
        dem = src.read(1).astype(np.float64)
        src_nodata = src.nodata if src.nodata is not None else -3.4e38
        dem[dem == src_nodata] = np.nan
        dem[dem < -1000] = np.nan
        left, bottom, right, top = src.bounds
        src_transform, src_crs = src.transform, src.crs
    dst_aff, w, h = calculate_default_transform(
        src_crs, ALBERS, src.width, src.height, left, bottom, right, top,
        resolution=RES_M)
    print(f"[warp] 目标网格 {w}×{h} @30m（Albers 990001）")

    dst = np.full((h, w), np.nan, dtype=np.float64)
    reproject(
        np.nan_to_num(dem, nan=src_nodata), dst,
        src_transform=src_transform, src_crs=src_crs,
        dst_transform=dst_aff, dst_crs=ALBERS,
        src_nodata=src_nodata, dst_nodata=np.nan,
        resampling=Resampling.bilinear,
    )
    valid = ~np.isnan(dst)
    print(f"[warp] 有效像素 {valid.sum():,} / {valid.size:,}")

    # 2) 坡度 + 区块统计
    slope = horn_slope(dst, RES_M, ~valid)
    v_mask = ~np.isnan(slope)
    print(f"[slope] 坡度有效像素 {v_mask.sum():,}，均值 {np.nanmean(slope):.2f}°，"
          f"p95 {np.nanpercentile(slope, 95):.2f}°，max {np.nanmax(slope):.2f}°")
    p95, smax, cnt = block_stats(slope, v_mask)
    print(f"[block] 480m 区块网格 {p95.shape}")

    # 3) 写 GeoTIFF（4 波段）→ ASCII 临时目录（GDAL 读不了中文路径）
    out_dir = Path(tempfile.gettempdir()) / "dem30_ascii"
    out_dir.mkdir(parents=True, exist_ok=True)
    tif = out_dir / "dem_slope_30m_990001.tif"
    NOD = -3.4e38
    def f32(a):
        return np.nan_to_num(a.astype(np.float32), nan=NOD, posinf=NOD, neginf=NOD)
    profile = dict(driver="GTiff", height=h, width=w, count=4, dtype="float32",
                   crs=ALBERS, transform=dst_aff, nodata=NOD,
                   compress="deflate", tiled=True, bigtiff="YES")
    with rasterio.open(tif, "w", **profile) as d:
        d.write(f32(slope), 1)
        d.write(f32(p95), 2)
        d.write(f32(smax), 3)
        d.write(f32(cnt), 4)
        for i, name in enumerate(["slope_deg", "slope_p95_deg_480m",
                                  "slope_max_deg_480m", "valid_count_480m"], 1):
            d.set_band_description(i, name)
    print(f"[tif] {tif} ({tif.stat().st_size/1e6:.1f} MB)")

    # 4) 重建表（保留旧列结构）+ raster2pgsql 追加
    client.execute(f"DROP TABLE IF EXISTS data.{TABLE}")
    client.execute(
        f"CREATE TABLE data.{TABLE} ("
        f"rid serial PRIMARY KEY, rast raster, source jsonb, "
        f"grid_cell_m integer, dsm_caveat boolean, imported_at timestamp)")
    args, env = conn_args()
    cmd = [str(R2P), "-s", str(SRID), "-t", "256x256", "-P", "-I", "-C", "-M",
           "-a", "-N", str(NOD), str(tif), f"data.{TABLE}"]
    r = subprocess.run(cmd, capture_output=True, text=True, check=False,
                       encoding="gbk", errors="replace",
                       env={**os.environ, **env})
    if r.returncode != 0:
        raise RuntimeError(f"raster2pgsql 失败({r.returncode})：{r.stderr[-1500:]}")
    psql_run(args, env, r.stdout)
    src_meta = json.dumps({
        "file": str(DEM_TIF.relative_to(PROJ)),
        "nominal_resolution": "30m",
        "raw_sibling": "data/dem/湖北省_全国高程数据30.tif",
        "crs_source": "EPSG:4326", "crs_grid": "SRID 990001 Albers China",
        "slope_method": "Horn 3x3", "block": "480m (16x16)",
    }, ensure_ascii=False)
    client.execute(
        f"UPDATE data.{TABLE} SET source=%s, grid_cell_m=30, dsm_caveat=FALSE, "
        f"imported_at=now()", [src_meta])
    client.execute(
        f"COMMENT ON TABLE data.{TABLE} IS "
        f"'坡度栅格 v2：30m（dem_wuhan_30m.tif），band1=坡度 band2/3=480m区块p95/max band4=有效像素数'")
    print(f"[db] data.{TABLE} 重建: {client.count('data', TABLE)} 瓦片")

    # 5) street_isf 坡度列刷新
    street_isf_refresh(client)

    # 6) factor_catalog 登记
    catalog_update(client, {"slope_valid_px": int(v_mask.sum()),
                            "mean_deg": round(float(np.nanmean(slope)), 3)})
    client.close()


if __name__ == "__main__":
    main()
