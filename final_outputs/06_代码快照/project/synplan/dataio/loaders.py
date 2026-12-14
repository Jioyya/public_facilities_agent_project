"""诊断数据装载：需求单元（格网像素裁剪）、供给设施（跨界缓冲）、街道元信息。

口径（v3 适龄化，2026-11-11 决策；结题报告数据说明章需同步引用）：
- 需求 = data.pop_all（总人口，1 波段）+ data.pop_age（20 年龄段，注册表
  data.pop_age_bands，[lo,hi) 半开区间），像素中心归属街道。像素 ~83m（0.000833° WGS84）。
  返回列（全列超集，单次装载服务 5 类型）：
    pop         = 总人口（pop_all 波段 1；医疗需求口径）
    age_b2      = 1-5 岁适龄（band2；幼儿园需求）
    age_b3      = 5-10 岁适龄（band3；小学需求）
    age_b4      = 10-15 岁适龄（band4；初中需求）
    age_b5      = 15-20 岁适龄（band5；高中需求）
    child       = 1-14 岁整组（band2+3+4；教育脆弱群体维）
    elderly     = 65+ 岁（band15-20，国家基本公卫口径，报告统计用）
    vul_medical = <10 岁 + 65+ 岁（band1+2+3+15..20；医疗脆弱群体维）
- 供给 = 街道边界 + catchment 直线缓冲内设施（ST_DWithin geography 口径，冻结包一致），
  需求始终归属本街道、供给允许跨界（覆盖计算的供给侧上界预筛；
  路网距离 ≥ 直线距离，故直线预筛不会漏掉路网可达设施）。
"""
from __future__ import annotations

import pickle
from pathlib import Path

import numpy as np

from .. import config
from ..db.postgis_client import PostGISClient

MEDICAL_TYPE_MATCH_SQL = """
    (f.type_level2 = %s OR f.type_level2_zh = %s OR f.type_level3 = %s
     OR f.type_level3_zh = %s OR f.type = %s)
"""

_MEDICAL_L2 = "基层医疗卫生机构"

_CELL_KEYS = ("lon", "lat", "pop", "age_b2", "age_b3", "age_b4", "age_b5",
              "child", "elderly", "vul_medical")

# 按列→波段映射一次登记（列索引见 _arr_cols）
_AGE_BAND_TARGETS: dict[int, list[int]] = {}
for _ft, _bands in config.EDU_DEMAND_BANDS.items():
    _col = {"幼儿园": 3, "小学": 4, "初中": 5, "高中": 6, "中学": 5}[_ft]
    for _b in _bands:
        _AGE_BAND_TARGETS.setdefault(_b, []).append(_col)
for _b in config.EDUCATION_VULNERABLE_BANDS:
    _AGE_BAND_TARGETS.setdefault(_b, []).append(7)   # child (after age_b5)
for _b in config.POP_ELDERLY_BANDS:
    _AGE_BAND_TARGETS.setdefault(_b, []).append(8)   # elderly
for _b in config.MEDICAL_VULNERABLE_BANDS:
    _AGE_BAND_TARGETS.setdefault(_b, []).append(9)   # vul_medical


def _cache_path(street: str) -> Path:
    safe = street.replace("/", "_").replace("\\", "_")
    return config.CACHE_DIR / "diag_cells" / f"{safe}.v4_five_types.pkl"


def _pixel_centroids(client: PostGISClient, table: str, rids: list[int], band: int,
                     street: str) -> list[dict]:
    """表内指定波段的像素中心点（裁剪到街道内）。"""
    return client.query(
        f"""
        SELECT ST_X((p).geom) AS lon, ST_Y((p).geom) AS lat, (p).val
        FROM (
            SELECT ST_PixelAsCentroids(t.rast, {band}) AS p
            FROM data.{table} t
            WHERE t.rid = ANY(%s)
        ) q, data.data_boundaries b
        WHERE b.district_name = %s AND ST_Contains(b.geom, (p).geom)
        """,
        [rids, street],
    )


def load_street_cells(
    client: PostGISClient, street: str, use_cache: bool = True
) -> dict[str, np.ndarray]:
    """街道内需求单元（v3 全列超集，ndarray）。带磁盘缓存（.v3_agebands.pkl）。

    列语义见模块 docstring；需求列/脆弱列按设施类型经
    config.demand_col_for / vulnerable_col_for 取用。
    """
    path = _cache_path(street)
    if use_cache and path.exists():
        with path.open("rb") as f:
            return pickle.load(f)

    rids = [r["rid"] for r in client.query(
        """
        SELECT t.rid FROM data.pop_all t, data.data_boundaries b
        WHERE b.district_name = %s AND ST_Intersects(ST_Envelope(t.rast), b.geom)
        """,
        [street],
    )]
    if not rids:
        return {k: np.array([]) for k in _CELL_KEYS}

    cells: dict[tuple[float, float], list[float]] = {}
    # 1) 总人口（pop_all 波段 1）
    for r in _pixel_centroids(client, "pop_all", rids, 1, street):
        k = (round(r["lon"], 7), round(r["lat"], 7))
        cells[k] = [r["lon"], r["lat"], float(r["val"] or 0.0)] + [0.0] * 7

    # 2) 年龄段列（pop_age 多波段累加；键必须已在 pop_all 格网中出现）
    band_cache: dict[int, list[dict]] = {}
    for band in sorted(_AGE_BAND_TARGETS):
        band_cache[band] = _pixel_centroids(client, "pop_age", rids, band, street)

    # 按波段流式累加（每波段一次查询，目标列见 _AGE_BAND_TARGETS）
    for band, rows in band_cache.items():
        for r in rows:
            k = (round(r["lon"], 7), round(r["lat"], 7))
            cell = cells.get(k)
            if cell is None:
                continue
            val = float(r["val"] or 0.0)
            for idx in _AGE_BAND_TARGETS[band]:
                cell[idx] += val

    arr = np.array(list(cells.values()), dtype=float)
    data = {k: arr[:, i] for i, k in enumerate(_CELL_KEYS)}
    if use_cache:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as f:
            pickle.dump(data, f)
    return data


def load_supply_medical(
    client: PostGISClient, street: str, buffer_m: float = 1250
) -> list[dict]:
    """基层医疗供给：边界+缓冲内 data_facilities_health（五列类型匹配，冻结包口径）。

    2026-11-26 增加 subtype 名称规则分型（库内 type_level3 不全，仅 52 中心）：
    center=社区卫生服务中心 / station=社区卫生服务站 / village_clinic=村卫生室 /
    township_center=卫生院（乡镇）/ unverified=待核验。
    """
    return client.query(
        f"""
        SELECT f.facility_id, f.name, ST_X(f.geom) AS lon, ST_Y(f.geom) AS lat,
               f.bed_count, f.staff_count,
               CASE
                   WHEN f.name LIKE '%%社区卫生服务中心%%' THEN 'center'
                   WHEN f.name LIKE '%%社区卫生服务站%%' THEN 'station'
                   WHEN f.name LIKE '%%卫生室%%' THEN 'village_clinic'
                   WHEN f.name LIKE '%%卫生院%%' THEN 'township_center'
                   ELSE 'unverified'
               END AS subtype
        FROM data.data_facilities_health f, data.data_boundaries b
        WHERE b.district_name = %s
          AND f.is_active
          AND ST_DWithin(f.geom::geography, b.geom::geography, %s)
          AND {MEDICAL_TYPE_MATCH_SQL}
        """,
        [street, buffer_m, _MEDICAL_L2, _MEDICAL_L2, _MEDICAL_L2, _MEDICAL_L2, _MEDICAL_L2],
    )


def load_supply_edu(
    client: PostGISClient, street: str, facility_type: str, buffer_m: float = 1250
) -> list[dict]:
    """教育供给：按设施学段路由，复合学校只进入实际覆盖的学段。"""
    if facility_type not in ("幼儿园", "小学", "初中", "高中", "中学"):
        raise ValueError(f"未知教育设施类型：{facility_type}")
    type_level2 = "中学" if facility_type in ("初中", "高中", "中学") else facility_type
    rows = client.query(
        """
        SELECT e.facility_id, e.name, ST_X(e.geom) AS lon, ST_Y(e.geom) AS lat,
               e.type_level2, e.type_level3, e.capacity_seats, e.class_count
        FROM data.data_facilities_edu e, data.data_boundaries b
        WHERE b.district_name = %s
          AND e.is_active
          AND ST_DWithin(e.geom::geography, b.geom::geography, %s)
          AND (e.type_level2 = %s OR e.type_level3 = ANY(%s))
        """,
        [street, buffer_m, type_level2,
         ["九年一贯制"] if facility_type == "小学" else
         (["九年一贯制", "完全中学"] if facility_type == "初中" else
          (["完全中学"] if facility_type == "高中" else []))],
    )
    if facility_type == "小学":
        return [r for r in rows if r["type_level2"] == "小学" or r["type_level3"] == "九年一贯制"]
    if facility_type == "初中":
        return [r for r in rows if r["type_level3"] == "九年一贯制"
                or (r["type_level2"] == "中学"
                    and r["type_level3"] in ("初中", "完全中学"))]
    if facility_type == "高中":
        return [r for r in rows if r["type_level2"] == "中学"
                and r["type_level3"] in ("高中", "完全中学")]
    if facility_type == "中学":  # 旧调用兼容；正式实验不使用此合并类型
        return [r for r in rows if r["type_level2"] == "中学"]
    return [r for r in rows if r["type_level2"] == facility_type]


def load_supply(client: PostGISClient, street: str, facility_type: str, buffer_m: float = 1250) -> list[dict]:
    domain = config.FACILITY_TYPES[facility_type]["domain"]
    if domain == "medical":
        return load_supply_medical(client, street, buffer_m)
    return load_supply_edu(client, street, facility_type, buffer_m)


def load_local_supply(client: PostGISClient, street: str, facility_type: str) -> list[dict]:
    """街道内（buffer=0）供给，用于 facility_count/密度/千人指标。"""
    return load_supply(client, street, facility_type, buffer_m=0)


def baseline_vulnerable_weights(
    facility_type: str,
    demand: np.ndarray,
    dist_exist: np.ndarray | None,
    catchment_m: float,
    demographic_vulnerable: np.ndarray,
) -> np.ndarray:
    """冻结基线弱服务人群权重；教育按学段适龄人口，医疗按人口脆弱组。

    教育 V 不应把所有适龄人口都重复计为脆弱人口。以现状设施服务范围外的
    学段适龄人口作为“基线低可达学龄人口”，再评估其新增覆盖。基线矩阵在
    各实验臂/闭环轮次间复用。无设施时全体适龄人口进入基线弱服务组；若调用方
    未提供距离矩阵，则保留人口学脆弱组作为显式回退并由调用方记录口径。
    """
    demand = np.asarray(demand, dtype=float)
    demographic_vulnerable = np.asarray(demographic_vulnerable, dtype=float)
    if config.FACILITY_TYPES[facility_type]["domain"] != "edu" or dist_exist is None:
        return demographic_vulnerable.copy()
    dist = np.asarray(dist_exist, dtype=float)
    if dist.ndim != 2 or dist.shape[0] != demand.size:
        raise ValueError("dist_exist 必须为 cells × existing_facilities 距离矩阵")
    covered = np.any(dist <= float(catchment_m), axis=1) if dist.shape[1] else np.zeros(demand.size, dtype=bool)
    return np.where(covered, 0.0, demand)


def street_meta(client: PostGISClient, street: str) -> dict:
    """街道元信息：面积/区县/ISF（不透水面占比）。"""
    row = client.query_one(
        """
        SELECT b.county_name, ST_Area(b.geom::geography) / 1000000.0 AS area_km2,
               s.isf
        FROM data.data_boundaries b
        LEFT JOIN data.street_isf s ON s.district_name = b.district_name
        WHERE b.district_name = %s LIMIT 1
        """,
        [street],
    )
    if not row:
        raise ValueError(f"街道不存在：{street}")
    return {
        "street": street,
        "county": row["county_name"] or "",
        "area_km2": float(row["area_km2"] or 0.0),
        "isf": float(row["isf"]) if row["isf"] is not None else None,
    }


def street_boundary_geom(client: PostGISClient, street: str):
    """街道边界几何（WKB hex；路网引擎内部 shapely 解码）。

    供 network.matrix 构图/提路网用；诊断与优化共用（避免 diagnosis→optimization
    反向 import）。街道不存在返回 None（调用方走直线回退并留痕）。
    """
    row = client.query_one(
        "SELECT geom FROM data.data_boundaries WHERE district_name = %s LIMIT 1",
        [street],
    )
    return row["geom"] if row else None


def all_street_names(client: PostGISClient) -> list[str]:
    rows = client.query(
        "SELECT district_name FROM data.data_boundaries ORDER BY district_name"
    )
    return [r["district_name"] for r in rows]
