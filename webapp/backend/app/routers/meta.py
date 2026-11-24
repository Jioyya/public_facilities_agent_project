"""元数据：设施类型口径 / 街道清单 / 前端配置（天地图 key 下发）/ 健康检查。"""
from __future__ import annotations

import json
import re

from fastapi import APIRouter

from synplan.config import FACILITY_TYPES

from .. import settings
from ..db import get_client

router = APIRouter(prefix="/api", tags=["meta"])

DATA_VERSION = "run_20261115_baseline"


def data_updated(version: str = DATA_VERSION) -> str:
    """从 run 版本号解析数据最后更新日期（run_20261115_* → 2026-11-15）。"""
    m = re.search(r"(\d{8})", version)
    if m:
        d = m.group(1)
        return f"{d[:4]}-{d[4:6]}-{d[6:]}"
    return version


@router.get("/health")
def health():
    """无 DB 依赖的存活探针（部署监控用）。"""
    return {"status": "ok", "demo_mode": settings.DEMO_MODE}


@router.get("/config")
def frontend_config():
    """前端启动配置（天地图 key 等敏感项经此下发，不进前端构建产物）。"""
    return {
        "tianditu_key": settings.TIANDITU_KEY,
        "demo_mode": settings.DEMO_MODE,
        "assistant_enabled": settings.ASSISTANT_ENABLED,
    }


@router.get("/meta")
def meta():
    """设施类型口径 + 街道清单（静态 JSON 优先，DB 兜底）。"""
    static_meta = settings.STATIC_DATA_DIR / "meta.json"
    streets: list[dict] = []
    source = "static"
    if static_meta.exists():
        data = json.loads(static_meta.read_text(encoding="utf-8"))
        streets = data.get("streets", [])
        source = data.get("source", "static")
    else:
        try:
            rows = get_client().query(
                "SELECT district_name, county_name FROM data.data_boundaries "
                "ORDER BY county_name, district_name"
            )
            streets = [{"street": r["district_name"], "county": r["county_name"]} for r in rows]
            source = "db"
        except Exception:
            source = "unavailable"

    facility_types = [
        {
            "type": name,
            "display": spec["display"],
            "domain": spec["domain"],
        }
        for name, spec in FACILITY_TYPES.items()
    ]
    return {
        "data_version": DATA_VERSION,
        "data_updated": data_updated(),
        "source": source,
        "facility_types": facility_types,
        "note": "中学口径含初中/高中（诊断上卷），POI 层可按 type_level3 细分显示",
        "streets": streets,
    }
