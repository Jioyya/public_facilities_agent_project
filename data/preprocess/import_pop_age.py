"""人口导入 v3：data/pop/新建文件夹 全龄段栅格 → data.pop_age + data.pop_all。

口径（2026-11-10 用户决策：导入阶段不做年龄分组统计）：
- data.pop_age：20 波段分年龄段栅格（00=0岁(<1岁)、01=1-4岁(用户口径"1~5岁")、
  05=5-9岁、10=10-14岁、…、85=85-89岁、90=90岁以上），波段目录存
  data.pop_age_bands（band_no/band_code/age_lo/age_hi/note）；
- data.pop_all：1 波段总人口 = chn_T_F + chn_T_M 逐像素求和；
- 不再生成 pop/elderly/child 三波段需求表——诊断时按设施类型选取年龄段
  （如幼儿园→band01、小学→band05），由 loaders 后续按需实现；
- 裁剪：武汉界内（像素中心归属），界外 nodata（与历史口径一致）；
- 分辨率：源生 3 弧秒 ≈100m 网格（0.000833333°），EPSG:4326，256×256 瓦片；
- 幂等：raster2pgsql -d（drop+create）；跑完清 cache/diag_cells。
- 易复发坑（已内置）：GDAL/raster2pgsql 读不了中文路径 → ASCII 临时目录；
  raster2pgsql 控制台输出 GBK → gbk+replace 解码。

用法：python -I data/preprocess/import_pop_age.py
"""
from __future__ import annotations

# 2026-12-15: input preparation logs stay with data, before importing project config.
import os as _preprocess_os
from pathlib import Path as _PreprocessPath
_preprocess_root = _PreprocessPath(__file__).resolve().parents[2]
_preprocess_os.environ.setdefault("SYNPLAN_OUTPUT_DIR", str(_preprocess_root / "data/preprocess/logs"))

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# 易复发坑：PostGIS 的 PROJ 库经 PROJ_LIB/PROJ_DATA 环境变量污染 rasterio，
# 必须在导入 rasterio 之前清掉（否则写 tif 设 crs 时 proj.db 版本冲突报错）
os.environ.pop("PROJ_LIB", None)
os.environ.pop("PROJ_DATA", None)

import numpy as np
import rasterio
from rasterio.features import geometry_mask
from shapely import from_wkt
from shapely.ops import unary_union

PROJ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJ))

from synplan import config  # noqa: E402
from synplan.db.postgis_client import PostGISClient  # noqa: E402

SRC_DIR = PROJ / "data" / "pop"
R2P = Path(r"D:\PostgreSQL\18\bin\raster2pgsql.exe")
PSQL = Path(r"D:\PostgreSQL\18\bin\psql.exe")

SEX_BANDS = ["chn_T_F_2025_CN_100m_R2025A_v1.tif", "chn_T_M_2025_CN_100m_R2025A_v1.tif"]
AGE_CODES = ["00", "01", "05", "10", "15", "20", "25", "30", "35", "40",
             "45", "50", "55", "60", "65", "70", "75", "80", "85", "90"]
AGE_HI = {"00": 1, "90": None}  # 其余 hi = start+5（[lo, hi) 半开区间）
NODATA = -3.4e38
OUT_DIR = config.CACHE_DIR / "pop_age_v3"


def age_file(code: str) -> str:
    return f"chn_t_{code}_2025_CN_100m_R2025A_v1.tif"


def wuhan_union(client: PostGISClient):
    rows = client.query(
        "SELECT ST_AsText(ST_Union(geom)) g FROM data.data_boundaries WHERE city_name='武汉市'")
    if not rows:
        raise RuntimeError("data_boundaries 无 city_name='武汉市' 记录")
    return unary_union(from_wkt(rows[0]["g"]))


def stage_clip(geom) -> tuple[Path, Path]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    demand = OUT_DIR / "pop_all.tif"
    age = OUT_DIR / "pop_age.tif"
    if demand.exists() and age.exists():
        print(f"[clip] 复用已有 {demand.name} / {age.name}")
        return demand, age

    missing = [f for f in SEX_BANDS + [age_file(c) for c in AGE_CODES]
               if not (SRC_DIR / f).exists()]
    if missing:
        raise FileNotFoundError(f"源栅格缺失：{missing}")

    with rasterio.open(SRC_DIR / SEX_BANDS[0]) as s0:
        win = rasterio.windows.from_bounds(*geom.bounds, transform=s0.transform)
        win = win.round_offsets().round_lengths()
        tr = s0.window_transform(win)
        shape = (int(win.height), int(win.width))
        ref_off, ref_res = (win.col_off, win.row_off), (tr.a, tr.e)
        profile = s0.profile.copy()
    print(f"[clip] 窗口 {shape} px，分辨率 {tr.a:.9f}°（3\"≈100m）")

    mask = geometry_mask([geom], out_shape=shape, transform=tr, invert=True)
    print(f"[clip] 界内像素 {int(mask.sum()):,}")

    def read_band(path: str) -> np.ndarray:
        with rasterio.open(SRC_DIR / path) as src:
            w2 = rasterio.windows.from_bounds(*geom.bounds, transform=src.transform)
            w2 = w2.round_offsets().round_lengths()
            t2 = src.window_transform(w2)
            if (w2.col_off, w2.row_off) != ref_off or (t2.a, t2.e) != ref_res:
                raise RuntimeError(f"网格错位: {path}")
            arr = src.read(1, window=w2).astype(np.float64)
            arr[arr == src.nodata] = 0.0
            arr[np.isnan(arr)] = 0.0
            return np.where(mask, arr, 0.0)

    sex_f, sex_m = (read_band(f) for f in SEX_BANDS)
    age_arr = {c: read_band(age_file(c)) for c in AGE_CODES}
    inside = mask & ((sex_f + sex_m) > 0)
    a_sum, s_sum = sum(age_arr.values())[inside].sum(), (sex_f + sex_m)[inside].sum()
    gap = abs(float(a_sum) - float(s_sum)) / max(float(s_sum), 1.0)
    print(f"[verify] 年龄合计={a_sum:,.0f} vs 性别合计={s_sum:,.0f} 相对差={gap:.4%}")
    if gap > 0.02:
        print("[verify] 警告：>2%，请人工核对", file=sys.stderr)

    def write(path: Path, arrays: list[np.ndarray], desc: list[str]):
        # 干净 profile：必须是裁剪窗口的尺寸/transform——绝不能继承源全球栅格的
        # height/width（45337×73530），否则写出全中国范围的空栅格（v3 首跑即此坑）
        prof = {
            "driver": "GTiff", "height": shape[0], "width": shape[1],
            "count": len(arrays), "dtype": "float32", "crs": "EPSG:4326",
            "transform": tr, "nodata": NODATA, "compress": "deflate",
            "tiled": True, "blockxsize": 256, "blockysize": 256,
            "bigtiff": "YES",
        }
        with rasterio.open(path, "w", **prof) as dst:
            for i, arr in enumerate(arrays, 1):
                out = np.where(mask, arr, NODATA).astype(np.float32)
                dst.write(out, i)
                dst.set_band_description(i, desc[i - 1])
        print(f"[clip] 写出 {path.name}（{len(arrays)} 波段, {path.stat().st_size/1e6:.1f} MB）")

    write(demand, [sex_f + sex_m], ["pop_total"])
    write(age, [age_arr[c] for c in AGE_CODES], [f"age_{c}" for c in AGE_CODES])
    return demand, age


def conn_args() -> tuple[list[str], dict]:
    conn = config.require_postgis_conn()
    m = re.match(r"postgres(?:ql)?://([^:]+):([^@]+)@([^:/]+):(\d+)/(\w+)", conn)
    return ["-h", m.group(3), "-p", m.group(4), "-U", m.group(1), "-d", m.group(5)], \
        {"PGPASSWORD": m.group(2)}


def psql_run(args, env, sql: str) -> None:
    p = subprocess.run([str(PSQL), *args, "-v", "ON_ERROR_STOP=1", "-q"],
                       input=sql, text=True, capture_output=True,
                       env={**os.environ, **env}, errors="replace")
    if p.returncode != 0:
        raise RuntimeError(f"psql 失败: {p.stderr[-1500:]}")


def stage_load(demand: Path, age: Path) -> None:
    args, env = conn_args()
    tmp = Path(tempfile.gettempdir()) / "pop_age_ascii"
    tmp.mkdir(parents=True, exist_ok=True)
    for tif, table in [(age, "pop_age"), (demand, "pop_all")]:
        t2 = tmp / tif.name
        if not t2.exists() or t2.stat().st_size != tif.stat().st_size:
            shutil.copyfile(tif, t2)
        # 流式管道：raster2pgsql stdout 直接接 psql stdin。
        # 大栅格的 hex SQL 达 GB 级，绝不能 capture 进内存（v3 首跑因此耗尽内存卡死）
        r2p = subprocess.Popen(
            [str(R2P), "-s", "4326", "-t", "256x256", "-P", "-I", "-C", "-M",
             "-d", "-N", str(NODATA), str(t2), f"data.{table}"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={**os.environ, **env})
        psql = subprocess.Popen(
            [str(PSQL), *args, "-v", "ON_ERROR_STOP=1", "-q"],
            stdin=r2p.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={**os.environ, **env}, errors="replace")
        r2p.stdout.close()  # 死锁防护：本进程不再持有读端
        _, err2p = psql.communicate()
        r2p_err = r2p.stderr.read().decode("gbk", errors="replace")
        r2p.wait()
        if r2p.returncode != 0 or psql.returncode != 0:
            raise RuntimeError(
                f"导入 {table} 失败（r2p={r2p.returncode}, psql={psql.returncode}）："
                f"{r2p_err[-800:]} | {err2p.decode('gbk', errors='replace')[-800:]}")
        print(f"[load] data.{table} 完成")

    client = PostGISClient()
    client.execute("DROP TABLE IF EXISTS data.pop_age_bands")
    client.execute(
        "CREATE TABLE data.pop_age_bands ("
        "band_no int PRIMARY KEY, band_code text, age_lo int, age_hi int, note text)")
    for i, c in enumerate(AGE_CODES, 1):
        lo = int(c)
        hi = AGE_HI.get(c, lo + 5)
        note = "0岁（1岁以内）" if c == "00" else ("90岁以上（开区间）" if c == "90" else f"{lo}-{hi-1} 岁")
        client.execute("INSERT INTO data.pop_age_bands VALUES (%s,%s,%s,%s,%s)",
                       [i, c, lo, hi, note])
    client.execute("COMMENT ON TABLE data.pop_age IS "
                   "'人口分年龄段 100m 栅格（2025 R2025A，武汉界内，无分组统计），波段目录 data.pop_age_bands'")
    client.execute("COMMENT ON TABLE data.pop_all IS "
                   "'人口总栅格 = chn_T_F + chn_T_M 逐像素求和（2025 R2025A，武汉界内）'")
    client.close()
    print("[load] data.pop_age_bands 目录 20 行")


def stage_verify() -> None:
    client = PostGISClient()
    for t in ("pop_all", "pop_age"):
        info = client.query_one(
            f"SELECT count(*) n, min(ST_NumBands(rast)) nb, min(ST_SRID(rast)) srid "
            f"FROM data.{t}")
        print(f"[db] data.{t}: tiles={info['n']} bands={info['nb']} srid={info['srid']}")
    r = client.query_one(
        "SELECT (ST_SummaryStatsAgg(t.rast,1,TRUE,1.0)).sum s FROM data.pop_all t")
    print(f"[db] pop_all 总人口 = {r['s']:,.0f}")
    total = 0.0
    for b in client.query("SELECT band_no, note FROM data.pop_age_bands ORDER BY band_no"):
        s = client.query_one(
            "SELECT (ST_SummaryStatsAgg(t.rast,%s,TRUE,1.0)).sum s FROM data.pop_age t",
            [b["band_no"]])["s"]
        total += float(s)
        print(f"[db] band{b['band_no']:2d} {b['note']:12s} {s:,.0f}")
    print(f"[db] pop_age 全龄合计 = {total:,.0f}")
    client.close()


def stage_clear_cache() -> None:
    d = config.CACHE_DIR / "diag_cells"
    n = 0
    if d.exists():
        for p in d.glob("*.pkl"):
            p.unlink()
            n += 1
    print(f"[cache] 清空 diag_cells {n} 个文件")


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)  # 后台重定向也实时可见
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-clip", action="store_true")
    a = ap.parse_args()
    cl = PostGISClient()
    geom = wuhan_union(cl)
    cl.close()
    demand, age = stage_clip(geom)
    stage_load(demand, age)
    stage_verify()
    stage_clear_cache()
    print("[done] pop_age / pop_all 导入完成")
