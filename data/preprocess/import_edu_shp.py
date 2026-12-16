"""教育 POI shp 导入：data/poi/education/POI_wuhan_education.shp → data.data_facilities_edu。

口径：
- 源为高德(+百度) POI，cat1/cat2/cat3 显式三级类别，geometry 与 wgs_lon/wgs_lat 一致
  （已是 WGS84，无需纠偏）；
- 分类走 edu_classify.classify_explicit（cat3 显式类别 > 名称推断 > unknown 人工清单），
  噪声 pipe 值（如 "培训机构|购物服务;…"）取首段；
- source='amap_baidu_edu'，幂等（同 source 先删后插）；
- 替换旧 OSM 试跑批次（source='osm'，133 行，结题报告已标注口径不足）；
- 审计入 data.edu_import_audit，unknown 清单导出 data/preprocess/logs/edu_import/。

用法：python -I data/preprocess/import_edu_shp.py
"""
from __future__ import annotations

# 2026-12-15: input preparation logs stay with data, before importing project config.
import os as _preprocess_os
from pathlib import Path as _PreprocessPath
_preprocess_root = _PreprocessPath(__file__).resolve().parents[2]
_preprocess_os.environ.setdefault("SYNPLAN_OUTPUT_DIR", str(_preprocess_root / "data/preprocess/logs"))

import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd

PROJ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJ))

from synplan.db.postgis_client import PostGISClient  # noqa: E402
from synplan.dataio.edu_import import (  # noqa: E402
    import_rows, export_review_list, EDU_TABLE,
)
from synplan import config  # noqa: E402

SHP = PROJ / "data" / "poi" / "education" / "wuhan_education.shp"
SOURCE = "amap_baidu_edu"
BATCH = "wuhan_education_shp_20251110"


def main() -> None:
    g = gpd.read_file(SHP)
    print(f"[shp] {len(g)} 点，crs={g.crs}")

    client = PostGISClient()

    rows, dup_ids = [], 0
    seen: set[str] = set()
    for i, rec in g.iterrows():
        poiid = str(rec.get("facilities") or "").strip() or f"edushp_{i:06d}"
        if poiid in seen:
            dup_ids += 1
            continue
        seen.add(poiid)
        # 注意：该 shp 的 wgs84_lon/wgs84_lag 列互换（lon 列存纬度），以 geometry 坐标为准
        lon, lat = rec.geometry.x, rec.geometry.y
        cat = str(rec.get("type_lev_2") or "").strip()
        rows.append({
            "facility_id": poiid,
            "name": str(rec.get("name") or "").strip(),
            "lon": lon,
            "lat": lat,
            "category": cat.split("|")[0] if cat else None,
            "address": str(rec.get("address") or "") or None,
            "raw": {k: (None if pd.isna(v) else str(v))
                    for k, v in rec.items() if k != "geometry"},
        })
    print(f"[shp] 有效 {len(rows)} 行（poiid 去重 {dup_ids}）")

    stats = import_rows(client, rows, source=SOURCE, batch_id=BATCH)
    print(f"[import] 输入 {stats.total_in} → 界外丢弃 {stats.dropped_outside_boundary}，"
          f"去重 {stats.dedup_removed}，入库 {stats.inserted}，batch={stats.batch_id}")
    print("[import] type_level3 分布（按数量降序）：")
    for k, v in sorted(stats.level3_distribution.items(), key=lambda x: -x[1]):
        print(f"    {k:8s} {v:6d}")
    print("[import] type_level2 分布：")
    for k, v in sorted(stats.level2_distribution.items(), key=lambda x: -x[1]):
        print(f"    {k:8s} {v:6d}")

    basic = client.query(
        f"SELECT type_level3, count(*) n FROM data.{EDU_TABLE} "
        "WHERE source = %s GROUP BY 1 ORDER BY n DESC", [SOURCE])
    n_k12 = sum(r["n"] for r in basic if r["type_level3"] in
                ("小学", "初中", "高中", "中学", "九年一贯制", "完全中学"))
    print(f"[k12] 中小学口径合计 {n_k12} 所（小学/初中/高中/中学/九年一贯制/完全中学）")

    path = export_review_list(client)
    print(f"[review] unknown 人工清单 → {path}")
    client.close()


if __name__ == "__main__":
    main()
