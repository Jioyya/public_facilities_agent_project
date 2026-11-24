"""导出街道/区边界 GeoJSON（天地图 WGS84 直连，坐标无需变换）。

产出：
- webapp/frontend/public/geo/streets_172.geojson（172 街道，simplify 0.0008°）
- webapp/frontend/public/geo/districts.geojson（13 区 dissolve）

校验：要素数==172 且与诊断 CSV 街道名集合一致。
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))

from synplan.db.postgis_client import PostGISClient  # noqa: E402

OUT_DIR = PROJECT / "webapp" / "frontend" / "public" / "geo"
RUN_DIR = PROJECT / "experiments" / "run_20261115_baseline"
SIMPLIFY_STREET = 0.0008
SIMPLIFY_DISTRICT = 0.0015


def main() -> None:
    client = PostGISClient()
    gdf = client.gdf(
        "SELECT district_name, county_name, geom FROM data.data_boundaries "
        "ORDER BY county_name, district_name"
    )
    assert len(gdf) == 172, f"边界要素数异常: {len(gdf)}"

    streets = gdf.copy()
    streets["geometry"] = streets.geometry.simplify(SIMPLIFY_STREET, preserve_topology=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    streets.to_file(OUT_DIR / "streets_172.geojson", driver="GeoJSON", encoding="utf-8")
    print(f"streets_172.geojson: {len(streets)} features")

    districts = gdf.dissolve(by="county_name", as_index=False)[["county_name", "geometry"]]
    districts["geometry"] = districts.geometry.simplify(SIMPLIFY_DISTRICT, preserve_topology=True)
    districts.to_file(OUT_DIR / "districts.geojson", driver="GeoJSON", encoding="utf-8")
    print(f"districts.geojson: {len(districts)} features")

    # 校验：街道名与诊断 CSV 集合一致
    csv_names: set[str] = set()
    for f in RUN_DIR.glob("diagnosis/street_diagnostics_v2_*.csv"):
        with f.open("r", encoding="utf-8-sig", newline="") as fh:
            csv_names.update(row["street_name"] for row in csv.DictReader(fh))
    geo_names = set(streets["district_name"])
    missing = csv_names - geo_names
    extra = geo_names - csv_names
    assert not missing, f"GeoJSON 缺街道: {missing}"
    assert not extra, f"GeoJSON 多余街道: {extra}"
    print(f"校验通过：诊断 CSV {len(csv_names)} 街道与 GeoJSON 完全一致")


if __name__ == "__main__":
    main()
