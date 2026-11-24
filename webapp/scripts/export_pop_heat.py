"""导出人口热力面（webapp/static_data/pop_heat.json）。

复用 synplan 街道像素缓存（cache/diag_cells，v3 口径 172 街道全量），
本地按 ~500m 桶聚合总人口与适龄人口，19.3GB 原始栅格绝不下发。
产出行数约 1-3 万，前端 heatmap/fill 层直读。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))

from synplan.dataio import loaders  # noqa: E402
from synplan.db.postgis_client import PostGISClient  # noqa: E402

OUT_DIR = PROJECT / "webapp" / "frontend" / "public" / "data"
# 聚合桶：6×6 像素 ≈ 0.005°（经向 ~450m，纬向 ~555m）
BUCKET = 0.005


def main() -> None:
    client = PostGISClient()
    streets = client.query(
        "SELECT district_name, county_name FROM data.data_boundaries "
        "ORDER BY county_name, district_name"
    )
    buckets: dict[tuple[int, int], dict] = {}
    for i, s in enumerate(streets):
        name = s["district_name"]
        cells = loaders.load_street_cells(client, name, use_cache=True)
        lon, lat = cells["lon"], cells["lat"]
        pop = cells["pop"]
        # 适龄 = 幼+小+初（age_b2+b3+b4；与诊断需求口径一致，逐列累加）
        ageable = None
        for key in ("age_b2", "age_b3", "age_b4"):
            col = cells.get(key)
            if col is None:
                continue
            ageable = col if ageable is None else ageable + col
        if ageable is None:
            ageable = np.zeros_like(pop)
        for xi, yi, pi, ai in zip(lon, lat, pop, ageable):
            if pi <= 0:
                continue
            k = (int(xi / BUCKET), int(yi / BUCKET))
            b = buckets.setdefault(k, {"lon": 0.0, "lat": 0.0, "pop": 0.0, "age": 0.0, "n": 0})
            b["lon"] += xi
            b["lat"] += yi
            b["pop"] += pi
            b["age"] += ai
            b["n"] += 1
        if (i + 1) % 20 == 0:
            print(f"  ... {i + 1}/172 街道，累计 {len(buckets)} 桶")

    rows = []
    for b in buckets.values():
        if b["pop"] < 10:  # 过滤噪声空桶
            continue
        rows.append({
            "lon": round(b["lon"] / b["n"], 5),
            "lat": round(b["lat"] / b["n"], 5),
            "pop": round(b["pop"]),
            "age": round(b["age"]),
        })

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"bucket_deg": BUCKET, "n": len(rows), "rows": rows}
    (OUT_DIR / "pop_heat.json").write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    size_mb = (OUT_DIR / "pop_heat.json").stat().st_size / 1048576
    print(f"pop_heat.json: {len(rows)} 桶, {size_mb:.2f} MB")


if __name__ == "__main__":
    main()
