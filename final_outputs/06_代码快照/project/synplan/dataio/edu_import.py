"""教育设施导入管线：csv/xlsx/geojson/shp + OSM 试跑 → data.data_facilities_edu（幂等）。

导入约定：
- 幂等：按 source 批次先删后插（同 source 重跑行数不变、不重复）；
- 坐标：wgs84 直入；gcj02 经 coords 纠偏后入库；
- 空间关联：ST_Contains 关联 data_boundaries 补 street/区县，边界外点位丢弃并计数；
- 去重：名称前 6 字 + ~50m 网格去重（同格同名保留置信度最高者）；
- 分类：显式类别字段 > 名称推断 > unknown（人工清单，不参与诊断）；
- 审计：每批次写 data.edu_import_audit（分布/丢弃/去重统计），并导出 outputs CSV。
"""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pandas as pd

from .. import config
from ..db.postgis_client import PostGISClient
from .coords import gcj02_to_wgs84
from .edu_classify import classify_explicit, classify_name

EDU_TABLE = "data_facilities_edu"

# 去重网格尺寸（度）≈ 50m
_GRID = 0.0005
_NAME_PREFIX = 6


@dataclass
class ImportStats:
    source: str = ""
    total_in: int = 0
    inserted: int = 0
    dropped_outside_boundary: int = 0
    dedup_removed: int = 0
    unknown_for_review: int = 0
    level3_distribution: dict[str, int] = field(default_factory=dict)
    level2_distribution: dict[str, int] = field(default_factory=dict)
    batch_id: str = ""

    def to_dict(self) -> dict:
        return self.__dict__.copy()


DDL = """
CREATE TABLE IF NOT EXISTS data.data_facilities_edu (
    facility_id text PRIMARY KEY,
    name text,
    type_level2 text,
    type_level3 text,
    classify_method text,
    classify_confidence double precision,
    capacity_seats integer,
    class_count integer,
    address text,
    source text,
    observed_at timestamp,
    wgs84_lon double precision,
    wgs84_lat double precision,
    street_name text,
    county_name text,
    is_active boolean DEFAULT TRUE,
    import_batch text,
    geom geometry(Point, 4326),
    raw_data jsonb
)
"""
DDL_INDEX = [
    "CREATE INDEX IF NOT EXISTS idx_dfe_l2 ON data.data_facilities_edu (type_level2)",
    "CREATE INDEX IF NOT EXISTS idx_dfe_geom ON data.data_facilities_edu USING GIST (geom)",
]

AUDIT_DDL = """
CREATE TABLE IF NOT EXISTS data.edu_import_audit (
    batch_id text PRIMARY KEY,
    source text NOT NULL,
    stats jsonb NOT NULL,
    created_at timestamptz DEFAULT now()
)
"""

_INSERT = """
INSERT INTO data.data_facilities_edu
    (facility_id, name, type_level2, type_level3, classify_method, classify_confidence,
     capacity_seats, class_count, address, source, observed_at,
     wgs84_lon, wgs84_lat, street_name, county_name, is_active, import_batch, raw_data, geom)
VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
        ST_SetSRID(ST_MakePoint(%s, %s), 4326))
"""


def ensure_tables(client: PostGISClient) -> None:
    client.execute(DDL)
    for stmt in DDL_INDEX:
        client.execute(stmt)
    client.execute(AUDIT_DDL)


def _spatial_enrich(client: PostGISClient, lon: float, lat: float) -> tuple[str | None, str | None]:
    row = client.query_one(
        """
        SELECT b.district_name AS street, b.county_name AS county
        FROM data.data_boundaries b
        WHERE b.city_name = '武汉市' AND ST_Contains(b.geom,
              ST_SetSRID(ST_MakePoint(%s, %s), 4326))
        LIMIT 1
        """,
        [lon, lat],
    )
    if not row:
        return None, None
    return row["street"], row["county"]


def _dedup(rows: list[dict]) -> tuple[list[dict], int]:
    """名称前 6 字 + 50m 网格去重；同组保留 classify_confidence 最高者。"""
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        name = (r.get("name") or "")[:_NAME_PREFIX]
        key = (name, round(r["wgs84_lon"] / _GRID), round(r["wgs84_lat"] / _GRID))
        groups.setdefault(key, []).append(r)
    kept, removed = [], 0
    for group in groups.values():
        best = max(group, key=lambda r: (r.get("classify_confidence") or 0.0))
        kept.append(best)
        removed += len(group) - 1
    return kept, removed


def import_rows(
    client: PostGISClient,
    rows: list[dict],
    source: str,
    batch_id: str | None = None,
    drop_unknown: bool = False,
) -> ImportStats:
    """rows 字段：facility_id, name, lon, lat（wgs84）, category(可选), address(可选),
    capacity_seats(可选), class_count(可选), observed_at(可选), raw(可选 dict)。"""
    batch = batch_id or f"{source}_{datetime.now():%Y%m%d_%H%M%S}"
    ensure_tables(client)
    stats = ImportStats(source=source, total_in=len(rows), batch_id=batch)

    prepared: list[dict] = []
    for r in rows:
        lon, lat = float(r["lon"]), float(r["lat"])
        category = r.get("category")
        if category:
            l3, l2, method, conf = classify_explicit(category, r.get("name") or "")
        else:
            l3, l2, method, conf = classify_name(r.get("name") or "")
        street, county = _spatial_enrich(client, lon, lat)
        if street is None:
            stats.dropped_outside_boundary += 1
            continue
        prepared.append({
            "facility_id": str(r["facility_id"]),
            "name": r.get("name"),
            "type_level2": l2,
            "type_level3": l3,
            "classify_method": method,
            "classify_confidence": conf,
            "capacity_seats": r.get("capacity_seats"),
            "class_count": r.get("class_count"),
            "address": r.get("address"),
            "source": source,
            "observed_at": r.get("observed_at"),
            "wgs84_lon": lon,
            "wgs84_lat": lat,
            "street_name": street,
            "county_name": county,
            "raw_data": json.dumps(r.get("raw") or {}, ensure_ascii=False, default=str),
        })

    prepared, stats.dedup_removed = _dedup(prepared)

    if drop_unknown:
        dropped = [r for r in prepared if r["type_level3"] == "unknown"]
        stats.unknown_for_review = len(dropped)
        prepared = [r for r in prepared if r["type_level3"] != "unknown"]

    # 幂等：同 source 先删后插
    client.execute("DELETE FROM data.data_facilities_edu WHERE source = %s", [source])
    for r in prepared:
        client.execute(
            _INSERT,
            [
                r["facility_id"], r["name"], r["type_level2"], r["type_level3"],
                r["classify_method"], r["classify_confidence"], r["capacity_seats"],
                r["class_count"], r["address"], r["source"], r["observed_at"],
                r["wgs84_lon"], r["wgs84_lat"], r["street_name"], r["county_name"],
                True, batch, r["raw_data"], r["wgs84_lon"], r["wgs84_lat"],
            ],
        )
    stats.inserted = len(prepared)
    for r in prepared:
        stats.level3_distribution[r["type_level3"]] = stats.level3_distribution.get(r["type_level3"], 0) + 1
        stats.level2_distribution[r["type_level2"]] = stats.level2_distribution.get(r["type_level2"], 0) + 1

    client.execute(
        "INSERT INTO data.edu_import_audit (batch_id, source, stats) VALUES (%s,%s,%s) "
        "ON CONFLICT (batch_id) DO UPDATE SET stats = EXCLUDED.stats, created_at = now()",
        [batch, source, json.dumps(stats.to_dict(), ensure_ascii=False, default=str)],
    )
    return stats


def import_osm_trial(client: PostGISClient) -> ImportStats:
    """OSM education POI 试跑（示范口径：数据量不足，结题报告标注）。"""
    rows = client.query(
        """
        SELECT poi_id AS facility_id, name, lon, lat, observed_at
        FROM data.data_poi WHERE poi_class = 'education'
        """
    )
    for r in rows:
        r["raw"] = {"poi_id": r.get("facility_id"), "origin": "osm_trial"}
    return import_rows(client, rows, source="osm", batch_id="osm_trial_20261109")


def import_user_file(
    client: PostGISClient,
    path: str | Path,
    source: str = "user_file",
    coord: str = "wgs84",
    name_col: str = "name",
    lon_col: str = "lon",
    lat_col: str = "lat",
    category_col: str | None = None,
    id_col: str | None = None,
) -> ImportStats:
    """用户提供文件（csv/xlsx）导入。geojson/shp 先经 geopandas 转表。"""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix in {".geojson", ".shp", ".gpkg"}:
        import geopandas as gpd

        g = gpd.read_file(p)
        g["lon"] = g.geometry.x
        g["lat"] = g.geometry.y
        df = pd.DataFrame(g.drop(columns=g.geometry.name))
    elif suffix in {".csv", ".xlsx"}:
        df = pd.read_csv(p) if suffix == ".csv" else pd.read_excel(p)
    else:
        raise ValueError(f"不支持的文件类型：{suffix}（支持 csv/xlsx/geojson/shp/gpkg）")

    rows: list[dict] = []
    for i, rec in df.iterrows():
        lon, lat = float(rec[lon_col]), float(rec[lat_col])
        if coord == "gcj02":
            lon, lat = gcj02_to_wgs84(lon, lat)
        fid = str(rec[id_col]) if id_col and id_col in rec else f"{source}_{i:06d}"
        rows.append({
            "facility_id": fid,
            "name": str(rec.get(name_col) or ""),
            "lon": lon,
            "lat": lat,
            "category": rec.get(category_col) if category_col else None,
            "address": str(rec.get("address")) if rec.get("address") is not None else None,
            "capacity_seats": int(rec["capacity_seats"]) if rec.get("capacity_seats") is not None else None,
            "class_count": int(rec["class_count"]) if rec.get("class_count") is not None else None,
            "raw": {k: (v if pd.notna(v) else None) for k, v in rec.items()},
        })
    return import_rows(client, rows, source=source)


def export_review_list(client: PostGISClient, out_dir: Path | None = None) -> Path:
    """unknown 人工清单导出（48h 确认流程入口）。"""
    out_dir = out_dir or (config.OUTPUT_DIR / "edu_import")
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = client.query(
        "SELECT facility_id, name, street_name, county_name, wgs84_lon, wgs84_lat "
        "FROM data.data_facilities_edu WHERE type_level3 = 'unknown' ORDER BY county_name, street_name"
    )
    path = out_dir / "unknown_for_review.csv"
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["facility_id", "name", "street_name", "county_name", "lon", "lat", "manual_type_level3"])
        for r in rows:
            writer.writerow([r["facility_id"], r["name"], r["street_name"], r["county_name"],
                             r["wgs84_lon"], r["wgs84_lat"], ""])
    return path
