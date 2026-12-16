"""数据来源登记表 data.source_record：登记 data schema 全部数据集的基本信息与来源。

- 幂等：每次运行 TRUNCATE 后全量重登记（登记表本身就是唯一权威清单）；
- status: active（在库）| removed（已删除/改名，留档）；
- 后续新数据集入库时在此补一行（或纳入对应 import 脚本）。

用法：python -I data/preprocess/create_source_record.py
"""
from __future__ import annotations

# 2026-12-15: input preparation logs stay with data, before importing project config.
import os as _preprocess_os
from pathlib import Path as _PreprocessPath
_preprocess_root = _PreprocessPath(__file__).resolve().parents[2]
_preprocess_os.environ.setdefault("SYNPLAN_OUTPUT_DIR", str(_preprocess_root / "data/preprocess/logs"))

import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJ))

from synplan.db.postgis_client import PostGISClient  # noqa: E402

DDL = """
CREATE TABLE IF NOT EXISTS data.source_record (
    record_id serial PRIMARY KEY,
    table_name text NOT NULL,
    dataset_name text NOT NULL,
    category text NOT NULL,
    source_type text NOT NULL,
    source_ref text,
    version text,
    resolution text,
    crs text,
    feature_count bigint,
    import_script text,
    status text NOT NULL DEFAULT 'active',
    notes text,
    recorded_at timestamptz DEFAULT now()
)
"""

# (table_name, dataset_name, category, source_type, source_ref, version, resolution, crs, count, script, status, notes)
ROWS = [
    ("data_boundaries", "武汉街道级行政边界", "boundary", "shp",
     "乡镇边界 shapefile（用户提供，source=town_boundary_shp）", "v1", "街道级",
     "EPSG:4326", 172, None, "active",
     "需求像素中心归属街道、供给跨界缓冲预筛、设施空间关联的锚点"),
    ("data_facilities_health", "医疗设施台账（高德全类）", "facility", "api_poi",
     "高德医疗保健服务 POI（冻结包导入；2026-11-10 误删后自 交付包_20261105/数据库复原/hx_data_schema.sql 完整恢复；原表名 data_facilities）",
     "v1", "点位", "EPSG:4326", 17050, None, "active",
     "2026-11-10 由 data_facilities 改名；bed_count/staff_count 为供给容量口径"),
    ("data_facilities_edu", "教育设施台账（高德+百度）", "facility", "shp",
     "data/poi/education/wuhan_education.shp（高德/百度 POI，含 edu_code/edu_manage 办学属性）",
     "v2", "点位", "EPSG:4326", 22877, "data/preprocess/import_edu_shp.py", "active",
     "输入 24227 点，界外丢弃 6、poiid 去重 1344、入库 22877；分类：type_lev_2 显式类别>名称推断>unknown 人工清单；"
     "注意该 shp 的 wgs84_lon/wgs84_lag 列互换（lon 列存纬度），以 geometry 坐标为准；旧版 POI_wuhan_education.shp 及 osm 试跑批次已弃用"),
    ("data_poi", "OSM POI 因子表", "poi", "osm",
     "OSM（Overpass/OSMnx 同源），2026-08-29 抓取", "v1", "点位",
     "EPSG:4326", 1860, None, "active",
     "非设施台账；选址空间因子（到 transit/market/education/catering 最近距离）与教育 poi_anchor 候选锚点"),
    ("pop_age", "人口分年龄段栅格", "population", "tif",
     "data/pop/chn_t_00..90_2025_CN_100m_R2025A_v1.tif（20 个年龄段）",
     "R2025A 2025", "3\"≈100m", "EPSG:4326", None, "data/preprocess/import_pop_age.py", "active",
     "20 波段（00=0岁,01=1-4,05=5-9,…,85=85-89,90=90+），波段目录 data.pop_age_bands；不预设年龄分组，诊断时按设施类型选段（幼儿园→01、小学→05 等）；武汉界内（像素中心归属），界外 nodata；全龄合计 12,605,252 与性别总量精确一致"),
    ("pop_all", "人口总栅格", "population", "tif",
     "data/pop/chn_T_F + chn_T_M 逐像素求和",
     "R2025A 2025", "3\"≈100m", "EPSG:4326", None, "data/preprocess/import_pop_age.py", "active",
     "单波段总人口 12,605,252（与 pop_age 全龄合计精确一致）；与 pop_age 同网格"),
    ("pop_age_bands", "pop_age 波段目录", "catalog", "derived",
     "data/preprocess/import_pop_age.py 生成", "v3", "20 行", None, 20,
     "data/preprocess/import_pop_age.py", "active",
     "band_no/band_code/age_lo/age_hi（[lo,hi) 半开区间）/note"),
    ("data_landuse_raster_tiled", "地表覆盖栅格 9 类", "environment", "tif",
     "外部地表覆盖产品（ESA WorldCover 风格 9 类）重采样 100m（冻结包管线 2026-09-23）",
     "v1", "100m", "SRID 990001 (Albers China)", None, None, "active",
     "ISF（不透水面占比）计算源，code=8"),
    ("data_landuse_code_map", "地表覆盖分类码表", "catalog", "derived",
     "冻结包管线", "v1", "9 行", None, 9, None, "active",
     "1农田 2森林 3灌木 4草原 5水体 6冰雪 7裸地 8不透水面 9湿地"),
    ("dem_slope_tiled", "坡度栅格 30m", "environment", "tif",
     "data/dem/dem_wuhan_30m.tif（全国 30m 高程裁剪，湖北省_全国高程数据30.tif）",
     "v2_30m", "30m", "SRID 990001 (Albers China)", None, "data/preprocess/import_dem_30m.py", "active",
     "band1=坡度(°,Horn) band2/3=480m 区块 p95/max band4=有效像素数；替换旧 Copernicus GLO-30 480m 版；street_isf 坡度列同步刷新"),
    ("road_intersection_density_tiled", "路网交叉口密度栅格 100m", "environment", "derived",
     "cache/osm/hubei-latest.osm.pbf 拓扑（unary_union 节点化，交叉口=≥3 路段交汇）",
     "v2_100m", "100m", "SRID 990001 (Albers China)", None, "data/preprocess/import_road_density_100m.py", "active",
     "单位个/km²；替换旧 500m 版；street_isf 道路密度列同步刷新"),
    ("street_isf", "街道形态指标（派生）", "derived", "derived",
     "由 landuse（ISF）+ dem_slope + road_intersection_density 按街道聚合",
     "v2", "172 行", None, 172, None, "active",
     "isf/坡度三统计/路网密度；诊断 street_meta 与优化形态约束消费"),
    ("factor_catalog", "因子溯源目录", "catalog", "derived",
     "因子管线登记", "v1", "3 因子", None, 3, None, "active",
     "poi_livability / road_intersection_density / dem_slope；含质检与坐标变换链 JSON"),
    ("edu_import_audit", "教育 POI 导入审计", "audit", "pipeline",
     "edu_import 管线自动写入", "v1", "按批次", None, None,
     "synplan/dataio/edu_import.py", "active",
     "osm_trial_20261109（已删数据）与 wuhan_education_shp_20251110 批次留痕"),
    ("data_parcels", "地块表", "parcel", "shp", None, None, None, None, 0, None,
     "removed", "2026-11-10 删除：空表，候选点位 W3 决策已改三源合成（盲区栅格+人口重心+POI 锚点），不影响决策链"),
    ("data_population_raster", "人口栅格（旧）", "population", "tif",
     "旧冻结包口径", "v1", "100m", "EPSG:4326", 3284, None, "removed",
     "2026-11-10 DROP，由 pop_age/pop_all 替代"),
    ("data_pop_raster_tiled", "人口三波段栅格（旧）", "population", "tif",
     "旧冻结包口径（pop/elderly/child）", "v1", "100m", "EPSG:4326", None, None,
     "removed", "2026-11-10 DROP；诊断需求面后续改由 pop_age 按设施类型选段实现"),
    ("data_facilities", "医疗设施表（旧名）", "facility", "api_poi",
     "同 data_facilities_health", "v1", "点位", "EPSG:4326", 17050, None, "removed",
     "2026-11-10 改名为 data_facilities_health，历史留档"),
    ("source_record", "数据来源登记表（本表）", "catalog", "registry",
     "data/preprocess/create_source_record.py 全量重登记（TRUNCATE 幂等）", "v1",
     "17 行", None, 17, "data/preprocess/create_source_record.py", "active",
     "data schema 全部数据集的来源/版本/分辨率/状态权威清单；新数据集入库时补一行"),
]


def main() -> None:
    client = PostGISClient()
    client.execute(DDL)
    client.execute("TRUNCATE data.source_record RESTART IDENTITY")
    for r in ROWS:
        client.execute(
            "INSERT INTO data.source_record "
            "(table_name, dataset_name, category, source_type, source_ref, version, "
            " resolution, crs, feature_count, import_script, status, notes) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", list(r))
    n = client.count("data", "source_record")
    n_act = client.count("data", "source_record", "status='active'")
    n_rem = client.count("data", "source_record", "status='removed'")
    print(f"[source_record] 登记 {n} 条（active {n_act} / removed {n_rem}）")
    client.close()


if __name__ == "__main__":
    main()
