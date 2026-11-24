"""导出设施 POI GeoJSON（webapp/static_data/facilities_*.geojson）。

- 教育按 type_level3 分文件：幼儿园/小学/初中/高中（其余活跃设施归入 other，供细查）
- 医疗单文件（含 type_level2_zh/type_level3_zh 属性，前端按基层口径过滤）
坐标：wgs84_lon/lat 直出（天地图无偏移）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))

from synplan.db.postgis_client import PostGISClient  # noqa: E402

OUT_DIR = PROJECT / "webapp" / "frontend" / "public" / "data"

EDU_MAIN_TYPES = ("幼儿园", "小学", "初中", "高中")


def _feature(fac_id, name, lon, lat, props: dict) -> dict:
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
        "properties": {"id": fac_id, "name": name, **props},
    }


def _clean_addr(addr: str | None) -> str:
    return (addr or "").strip()[:60]


def main() -> None:
    client = PostGISClient()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # -- 教育 -----------------------------------------------------------------
    rows = client.query(
        "SELECT facility_id, name, type_level2, type_level3, county_name, street_name, "
        "address, wgs84_lon, wgs84_lat "
        "FROM data.data_facilities_edu "
        "WHERE is_active AND wgs84_lon IS NOT NULL AND wgs84_lat IS NOT NULL "
        "AND type_level3 IS NOT NULL"
    )
    grouped: dict[str, list] = {}
    for r in rows:
        t3 = r["type_level3"]
        key = t3 if t3 in EDU_MAIN_TYPES else "other"
        grouped.setdefault(key, []).append(
            _feature(r["facility_id"], r["name"], r["wgs84_lon"], r["wgs84_lat"],
                     {"t3": t3, "t2": r["type_level2"], "county": r["county_name"],
                      "street": r["street_name"], "address": _clean_addr(r.get("address"))})
        )
    for key, feats in grouped.items():
        fc = {"type": "FeatureCollection", "features": feats}
        (OUT_DIR / f"facilities_edu_{key}.geojson").write_text(
            json.dumps(fc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
        print(f"facilities_edu_{key}.geojson: {len(feats)} 点")

    # -- 医疗 -----------------------------------------------------------------
    rows = client.query(
        "SELECT facility_id, name, type_level2_zh, type_level3_zh, address, "
        "wgs84_lon, wgs84_lat "
        "FROM data.data_facilities_health "
        "WHERE is_active AND wgs84_lon IS NOT NULL AND wgs84_lat IS NOT NULL"
    )
    feats = [
        _feature(r["facility_id"], r["name"], r["wgs84_lon"], r["wgs84_lat"],
                 {"t2": r["type_level2_zh"], "t3": r["type_level3_zh"],
                  "address": _clean_addr(r.get("address"))})
        for r in rows
    ]
    fc = {"type": "FeatureCollection", "features": feats}
    (OUT_DIR / "facilities_medical.geojson").write_text(
        json.dumps(fc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    print(f"facilities_medical.geojson: {len(feats)} 点")


if __name__ == "__main__":
    main()
