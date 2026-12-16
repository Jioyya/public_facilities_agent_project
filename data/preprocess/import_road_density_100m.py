"""路网交叉口密度 v2：OSM pbf 拓扑 → 100m 分辨率 → data.road_intersection_density_tiled 重建。

口径（与旧版 500m 一致，仅分辨率升级）：
- 源：cache/osm/hubei-latest.osm.pbf（Geofabrik hubei-latest，与旧版同源同版本）；
- highway 可通行道路类过滤（motorway~residential+living_street+link，不含
  footway/path/cycleway/steps/track/proposed/construction/pedestrian）；
- 拓扑相交点：Wuhan bbox 内道路 unary_union 节点化后，坐标出现 ≥3 次的点
  （=3 条及以上路段交汇，即交叉口；十字=4、丁字=3）；
- 密度 = 每格网眼交叉口数 / 面积(km²)，100m 眼 × 0.01km² → n/0.01；
- SRID 990001（Albers China），100m×100m 眼，单波段；
- 替换 street_isf.road_int_density_per_km2（街道内眼均值，眼中心归属）。

用法：python -I data/preprocess/import_road_density_100m.py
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
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

# 易复发坑：PostGIS 安装的 PROJ 库会经 PROJ_LIB/PROJ_DATA 环境变量污染 rasterio/pyproj，
# 必须在导入 rasterio/pyogrio 之前清掉
os.environ.pop("PROJ_LIB", None)
os.environ.pop("PROJ_DATA", None)

import numpy as np
import pyogrio
import rasterio
from rasterio.crs import CRS as RioCRS
from shapely import from_wkt
from shapely.geometry import box
from shapely.ops import unary_union

PROJ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJ))

from synplan import config  # noqa: E402
from synplan.db.postgis_client import PostGISClient  # noqa: E402

PBF = config.OSM_PBF_PATH
R2P = Path(r"D:\PostgreSQL\18\bin\raster2pgsql.exe")
PSQL = Path(r"D:\PostgreSQL\18\bin\psql.exe")
SRID = 990001
PROJ4 = ("+proj=aea +lat_1=25 +lat_2=47 +lat_0=0 +lon_0=105 "
         "+x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs")
RES_M = 100
CELL_KM2 = (RES_M / 1000.0) ** 2
TABLE = "road_intersection_density_tiled"

KEEP_HIGHWAY = {
    "motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link",
    "secondary", "secondary_link", "tertiary", "tertiary_link",
    "unclassified", "residential", "living_street", "service",
}
_HW_RE = re.compile(r'"highway"\s*=>\s*"([^"]+)"')


def read_lines() -> "geopandas.GeoDataFrame":
    print(f"[pbf] 读取 lines 层：{PBF}（{PBF.stat().st_size/1e6:.0f} MB）")
    g = pyogrio.read_dataframe(PBF, layer="lines")
    n_total = len(g)
    # GDAL OSM 驱动已将 highway 提升为独立字段（不在 other_tags 里）
    if "highway" in g.columns:
        g = g[g["highway"].isin(KEEP_HIGHWAY)]
    else:
        hw = g["other_tags"].fillna("").str.extract(_HW_RE)[0]
        g = g[g.assign(highway=hw)["highway"].isin(KEEP_HIGHWAY)]
    print(f"[pbf] lines 总数 {n_total:,}，highway 可通行类保留 {len(g):,}")
    return g


def junction_points(client) -> Counter:
    rows = client.query(
        "SELECT ST_Extent(geom) e FROM data.data_boundaries WHERE city_name='武汉市'")
    x0, y0, x1, y1 = map(float, rows[0]["e"].replace("BOX(", "").replace(")", "").replace(",", " ").split())
    bbox = box(x0 - 0.02, y0 - 0.02, x1 + 0.02, y1 + 0.02)
    lines = read_lines()
    lines = lines[lines.intersects(bbox)]
    print(f"[clip] 武汉 bbox 内路段 {len(lines)}")
    import shapely
    geoms = shapely.from_wkb(lines.geometry.to_wkb())
    merged = unary_union(list(geoms))
    print("[node] unary_union 节点化完成")
    pts = Counter()
    for gm in merged.geoms if hasattr(merged, "geoms") else [merged]:
        for x, y in gm.coords:
            pts[(round(x, 3), round(y, 3))] += 1
    junctions = [(p, c) for p, c in pts.items() if c >= 3]
    print(f"[topo] 节点总数 {len(pts):,}，交叉口（≥3 路段）{len(junctions):,}")
    return Counter(dict(junctions))


def main() -> None:
    client = PostGISClient()
    reg = client.query_one("SELECT proj4text FROM spatial_ref_sys WHERE srid=%s", [SRID])
    if not (reg and reg["proj4text"]):
        raise RuntimeError("SRID 990001 未注册——请先运行 data/preprocess/import_dem_30m.py")
    srs = f"EPSG:{SRID}"

    junctions = junction_points(client)
    t = __import__("pyproj").Transformer.from_crs(
        4326, "EPSG:4326", always_xy=True)  # 源坐标（下面用 PROJ4 定义到 Albers）
    t = __import__("pyproj").Transformer.from_crs(4326, PROJ4, always_xy=True)
    xs, ys, cs = [], [], []
    for (x, y), c in junctions.items():
        X, Y = t.transform(x, y)
        xs.append(X); ys.append(Y); cs.append(c)

    # 100m 眼（Albers），原点对齐 100m 倍数，武汉 bbox + 1km 边
    rows = client.query(
        "SELECT ST_Extent(ST_Transform(geom, %s)) e FROM data.data_boundaries WHERE city_name='武汉市'",
        [SRID])
    x0, y0, x1, y1 = map(float, rows[0]["e"].replace("BOX(", "").replace(")", "").replace(",", " ").split())
    gx0, gy0 = np.floor((x0 - 1000) / RES_M) * RES_M, np.floor((y0 - 1000) / RES_M) * RES_M
    gx1, gy1 = np.ceil((x1 + 1000) / RES_M) * RES_M, np.ceil((y1 + 1000) / RES_M) * RES_M
    W = int((gx1 - gx0) / RES_M); H = int((gy1 - gy0) / RES_M)
    print(f"[grid] {W}×{H} 眼 @100m（Albers）")
    dens = np.zeros((H, W), dtype=np.float32)
    cols = ((np.asarray(xs) - gx0) / RES_M).astype(int)
    rws = ((gy1 - np.asarray(ys)) / RES_M).astype(int)
    ok = (cols >= 0) & (cols < W) & (rws >= 0) & (rws < H)
    np.add.at(dens, (rws[ok], cols[ok]), 1.0)
    dens /= CELL_KM2
    print(f"[dens] 交叉口入格 {int(ok.sum()):,}，max {dens.max():.0f}/km2，"
          f"非零眼 {int((dens > 0).sum()):,}")

    # GeoTIFF → ASCII 临时目录
    out_dir = Path(tempfile.gettempdir()) / "road100_ascii"
    out_dir.mkdir(parents=True, exist_ok=True)
    tif = out_dir / "road_int_density_100m_990001.tif"
    tr = rasterio.Affine(RES_M, 0, gx0, 0, -RES_M, gy1)
    with rasterio.open(tif, "w", driver="GTiff", height=H, width=W, count=1,
                       dtype="float32", crs=RioCRS.from_proj4(PROJ4), transform=tr,
                       nodata=-3.4e38,
                       compress="deflate", tiled=True) as d:
        d.write(dens, 1)
        d.set_band_description(1, "junctions_per_km2")
    print(f"[tif] {tif} ({tif.stat().st_size/1e6:.1f} MB)")

    # 重建表（保留旧列结构）
    client.execute(f"DROP TABLE IF EXISTS data.{TABLE}")
    client.execute(
        f"CREATE TABLE data.{TABLE} ("
        f"rid serial PRIMARY KEY, rast raster, source jsonb, "
        f"grid_cell_m integer, network_report jsonb, imported_at timestamp)")
    conn = config.require_postgis_conn()
    m = re.match(r"postgres(?:ql)?://([^:]+):([^@]+)@([^:/]+):(\d+)/(\w+)", conn)
    env = {"PGPASSWORD": m.group(2)}
    args = ["-h", m.group(3), "-p", m.group(4), "-U", m.group(1), "-d", m.group(5)]
    cmd = [str(R2P), "-s", str(SRID), "-t", "256x256", "-P", "-I", "-C", "-M",
           "-a", "-N", "-3.4e+38", str(tif), f"data.{TABLE}"]
    r = subprocess.run(cmd, capture_output=True, text=True, check=False,
                       encoding="gbk", errors="replace", env={**os.environ, **env})
    if r.returncode != 0:
        raise RuntimeError(f"raster2pgsql 失败({r.returncode})：{r.stderr[-1500:]}")
    p = subprocess.run([str(PSQL), *args, "-v", "ON_ERROR_STOP=1", "-q"],
                       input=r.stdout, text=True, capture_output=True,
                       env={**os.environ, **env}, errors="replace")
    if p.returncode != 0:
        raise RuntimeError(f"psql 失败: {p.stderr[-1500:]}")
    client.execute(
        f"UPDATE data.{TABLE} SET source=%s, grid_cell_m=100, network_report=%s, imported_at=now()",
        [json.dumps({"pbf_path": str(PBF), "method": "unary_union 节点化 + 坐标计数≥3",
                     "highway_filter": sorted(KEEP_HIGHWAY)}, ensure_ascii=False),
         json.dumps({"n_junctions": int(ok.sum()), "note": "路网连通性见旧版复核",
                     "resolution_m": 100}, ensure_ascii=False)])
    client.execute(
        f"COMMENT ON TABLE data.{TABLE} IS "
        f"'路网交叉口密度 v2：100m 眼（OSM pbf 拓扑，交叉口=≥3 路段交汇），单位个/km²'")
    print(f"[db] data.{TABLE} 重建: {client.count('data', TABLE)} 瓦片")

    # street_isf 道路密度刷新（街道内眼均值）
    streets = client.query("SELECT district_name FROM data.data_boundaries WHERE city_name='武汉市'")
    n = 0
    for s in streets:
        row = client.query_one(
            f"""
            WITH b AS (SELECT ST_Transform(geom, {SRID}) g
                       FROM data.data_boundaries WHERE district_name=%s LIMIT 1)
            SELECT (ST_SummaryStatsAgg(ST_Clip(r.rast, 1, b.g, true), 1, TRUE, 1.0)).mean AS mean
            FROM data.{TABLE} r, b WHERE ST_Intersects(r.rast, b.g)
            """, [s["district_name"]])
        if row and row["mean"] is not None:
            client.execute(
                "UPDATE data.street_isf SET road_int_density_per_km2=%s, updated_at=now() "
                "WHERE district_name=%s",
                [round(float(row["mean"]), 4), s["district_name"]])
            n += 1
    print(f"[isf] street_isf 道路密度刷新 {n}/{len(streets)} 街道")
    client.close()


if __name__ == "__main__":
    main()
