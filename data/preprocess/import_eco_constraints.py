"""将 data/eco 本地 SHP 导入 PostGIS 空间底线台账。

初始动作仅为 review/warning；没有自动将任何图层设成法定硬排除。
缺少 CRS 的图层在坐标落入湖北经纬度范围时按 EPSG:4326 暂定导入，
crs_status=inferred_unverified，不能作为硬排除依据。若 CRS 已由数据提供者确认但 .prj 丢失，
应先补齐正确的 .prj 文件，再运行本脚本。
"""
from __future__ import annotations

# 2026-12-15: input preparation logs stay with data, before importing project config.
import os as _preprocess_os
from pathlib import Path as _PreprocessPath
_preprocess_root = _PreprocessPath(__file__).resolve().parents[2]
_preprocess_os.environ.setdefault("SYNPLAN_OUTPUT_DIR", str(_preprocess_root / "data/preprocess/logs"))

import json
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely import force_2d, make_valid

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))

from synplan.db.postgis_client import PostGISClient  # noqa: E402

ECO_DIR = PROJECT / "data" / "eco"

DDL = """
CREATE TABLE IF NOT EXISTS data.eco_sensitive_features (
    feature_id bigserial PRIMARY KEY,
    source_file text NOT NULL,
    source_fid text NOT NULL,
    feature_name text,
    category text NOT NULL,
    geom_type text NOT NULL,
    source_crs text,
    crs_status text NOT NULL,
    source_date text,
    screen_action text NOT NULL DEFAULT 'review'
        CHECK (screen_action IN ('exclude','review','warning')),
    review_status text NOT NULL DEFAULT 'pending'
        CHECK (review_status IN ('pending','verified','rejected')),
    matched_rule_id text,
    attrs jsonb NOT NULL DEFAULT '{}'::jsonb,
    geom geometry(Geometry,4326) NOT NULL,
    UNIQUE (source_file, source_fid)
);
CREATE INDEX IF NOT EXISTS eco_sensitive_features_geom_gix
    ON data.eco_sensitive_features USING GIST (geom);
CREATE INDEX IF NOT EXISTS eco_sensitive_features_action_idx
    ON data.eco_sensitive_features (screen_action, review_status);
CREATE TABLE IF NOT EXISTS knowledge.eco_layer_policy (
    source_file text PRIMARY KEY,
    category text NOT NULL,
    default_action text NOT NULL CHECK (default_action IN ('exclude','review','warning')),
    matched_rule_id text,
    legal_status text NOT NULL DEFAULT 'pending_review',
    data_version text,
    notes text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
"""

POLICY = {
    "国家重点文物保护单位": ("cultural_heritage_point", "review",
        "点位无正式保护范围面；仅作邻近核验提示，不能代表法定边界。"),
    "历史文化保护地": ("historic_cultural_point", "review",
        "点数据仅用于人工核验提示，需补充保护范围及建设控制地带面。"),
    "生态功能保护区": ("ecological_function_zone", "warning",
        "生态功能/自然地域数据用于敏感性提示，不等同现行生态保护红线。"),
    "天然林": ("natural_forest", "review",
        "资源分布数据需核实现势性与法定管控属性后再作硬约束。"),
    "全国自然保护地功能区": ("protected_area_function_zone", "review",
        "2020 数据用于分区冲突初筛；须核验当前边界和分区管控规则。"),
    "全国自然保护地": ("protected_area", "review",
        "2020 数据用于保护地冲突初筛；须核验当前边界和法定效力。"),
}


def classify(name: str, geom_type: str) -> tuple[str, str, str]:
    for key, value in POLICY.items():
        if key in name:
            return value
    if geom_type in {"Point", "MultiPoint"}:
        return "protected_site_point", "review", "保护对象点位；不能替代法定保护范围面。"
    return "protected_or_ecological_area", "review", "保护面效力及现势性待核验。"


def json_value(value):
    if value is None or pd.isna(value):
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def prepare(path: Path) -> tuple[gpd.GeoDataFrame, str, str]:
    gdf = gpd.read_file(path)
    if gdf.empty:
        return gdf, "unknown", "empty"
    status = "verified"
    source_crs = str(gdf.crs) if gdf.crs else "unknown"
    if gdf.crs is None:
        minx, miny, maxx, maxy = map(float, gdf.total_bounds)
        if 70 <= minx <= maxx <= 140 and 15 <= miny <= maxy <= 55:
            gdf = gdf.set_crs("EPSG:4326", allow_override=True)
            source_crs = "unknown_assumed_EPSG:4326"
            status = "inferred_unverified"
        else:
            raise ValueError(f"{path.name}: 缺少坐标系且坐标不符合经纬度范围，停止导入")
    gdf = gdf.to_crs("EPSG:4326")
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty].copy()
    gdf.geometry = gdf.geometry.map(lambda geom: make_valid(force_2d(geom)))
    if not gdf.geometry.is_valid.all():
        raise ValueError(f"{path.name}: 存在无法修复的无效几何")
    return gdf, source_crs, status


def main() -> None:
    shp_files = sorted(ECO_DIR.glob("*.shp"))
    if not shp_files:
        raise SystemExit(f"未发现 SHP: {ECO_DIR}")
    with PostGISClient() as db:
        db.execute(DDL)
        active_sources = [path.name for path in shp_files]
        # 移除本次数据目录中已不存在的旧源文件记录，避免源文件改名后新旧要素重复参与筛查。
        db.execute(
            "DELETE FROM data.eco_sensitive_features WHERE NOT (source_file = ANY(%s))",
            [active_sources],
        )
        db.execute(
            "DELETE FROM knowledge.eco_layer_policy WHERE NOT (source_file = ANY(%s))",
            [active_sources],
        )
        inserted = 0
        verified = 0
        for path in shp_files:
            # 将此前脚本生成的运行锁等非 .shp 侧文件排除；每个 shp 以源文件名幂等替换。
            gdf, source_crs, crs_status = prepare(path)
            db.execute("DELETE FROM data.eco_sensitive_features WHERE source_file=%s", [path.name])
            category, action, note = classify(path.stem, str(gdf.geom_type.iloc[0]))
            rows = []
            for fid, row in gdf.iterrows():
                attrs = {str(k): json_value(v) for k, v in row.items() if k != gdf.geometry.name}
                feature_name = next((str(attrs[k]) for k in
                                     ("Nname_Norm", "NAME", "name", "FIRSTNAME")
                                     if attrs.get(k) not in (None, "", "None")), None)
                rows.append((path.name, str(fid), feature_name, category,
                             row.geometry.geom_type, source_crs, crs_status,
                             path.stem.split("_")[-1] if "2020" in path.stem else None,
                             action, "pending", None, json.dumps(attrs, ensure_ascii=False),
                             row.geometry.wkt))
            with db.conn.cursor() as cur:
                from psycopg2.extras import execute_batch
                execute_batch(cur, """
                    INSERT INTO data.eco_sensitive_features
                    (source_file,source_fid,feature_name,category,geom_type,source_crs,
                     crs_status,source_date,screen_action,review_status,matched_rule_id,attrs,geom)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,ST_SetSRID(ST_GeomFromText(%s),4326))
                    ON CONFLICT (source_file,source_fid) DO UPDATE SET
                    feature_name=EXCLUDED.feature_name, category=EXCLUDED.category,
                    geom_type=EXCLUDED.geom_type, source_crs=EXCLUDED.source_crs,
                    crs_status=EXCLUDED.crs_status, source_date=EXCLUDED.source_date,
                    screen_action=EXCLUDED.screen_action, review_status=EXCLUDED.review_status,
                    matched_rule_id=EXCLUDED.matched_rule_id, attrs=EXCLUDED.attrs,
                    geom=EXCLUDED.geom
                """, rows, page_size=100)
            db.execute("""
                INSERT INTO knowledge.eco_layer_policy
                    (source_file,category,default_action,legal_status,data_version,notes)
                VALUES (%s,%s,%s,'pending_review',%s,%s)
                ON CONFLICT (source_file) DO UPDATE SET category=EXCLUDED.category,
                    default_action=EXCLUDED.default_action,data_version=EXCLUDED.data_version,
                    notes=EXCLUDED.notes,updated_at=now()
            """, [path.name, category, action,
                  path.stem.split("_")[-1] if "2020" in path.stem else None,
                  note + (" CRS 由坐标范围推定，待核实。" if crs_status != "verified" else "")])
            inserted += len(rows)
            verified += len(rows) if crs_status == "verified" else 0
            print(f"{path.name}: {len(rows)} features; {category}; CRS={crs_status}; action={action}")
        crs_label = ("EPSG:4326" if verified == inserted else
                     f"EPSG:4326 ({verified} features verified; "
                     f"{inserted - verified} inferred/unverified)")
        record_params = [str(ECO_DIR), crs_label, inserted,
                         "项目内筛查台账；来源许可限制禁止商用和未经授权二次传播；硬排除需规则绑定与人工核验"]
        updated = db.execute("""
            UPDATE data.source_record SET
                dataset_name='生态与文化保护空间筛查图层',
                category='environment_cultural', source_type='shp', source_ref=%s,
                version='local_eco_2026-11', resolution='mixed geometry',
                crs=%s,
                feature_count=%s, import_script='data/preprocess/import_eco_constraints.py',
                status='active', notes=%s
            WHERE table_name='eco_sensitive_features' AND status='active'
        """, record_params)
        if not updated:
            db.execute("""
            INSERT INTO data.source_record
                (table_name,dataset_name,category,source_type,source_ref,version,
                 resolution,crs,feature_count,import_script,status,notes)
            VALUES ('eco_sensitive_features','生态与文化保护空间筛查图层',
                    'environment_cultural','shp',%s,'local_eco_2026-11',
                    'mixed geometry',%s,%s,'data/preprocess/import_eco_constraints.py',
                    'active',%s)
            """, record_params)
        print(f"Imported {inserted} ecological/cultural features into data.eco_sensitive_features")


if __name__ == "__main__":
    main()
