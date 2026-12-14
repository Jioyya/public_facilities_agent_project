"""市级限额择优器（2026-11-26 市域限额实验 S5）。

输入：phase B 各臂 results.jsonl（audit_json.selection_increment——
      每街道拟选点相对现状供给的增量覆盖格网 [lon,lat,pop] 列表）。
算法：贪心边际收益择优——
      marginal(c) = Σ pop(cell ∈ c.增量格网 且 cell ∉ covered_mask)；
      每选一点把其增量格网并入选点已覆盖集合（格网只计一次），
      约束 = 街道≤1（上游保证）、市级限额 K、跨街道最小间距冲突对。
      逐选点留痕（边际人数、入选依据；落选原因：限额耗尽/间距冲突/零边际）。
输出：per-arm 终选清单 dict（select_citywide），由 scripts/select_citywide.py 落盘。

口径：marginal 为需求人口增量（格网键=全局经纬度，跨街道可比）；
      覆盖判定与增量导出同源（optimizer._selection_increment，catchment 口径）。
"""
from __future__ import annotations

import math


def _haversine_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def select_citywide(arm_rows: list[dict], quota: int,
                    min_sep_m: float = 500.0) -> dict:
    """单臂市级择优。arm_rows 行结构：

    {street_name, facility_type, selected:[{cand_id,lon,lat,source}],
     increment:[{cand_id, lon, lat, source, increment_pop, cells:[[lon,lat,pop],...]}]}
    increment 与 selected 按序对应（optimizer._selection_increment 顺序 = sel 顺序）。
    """
    candidates: list[dict] = []
    for row in arm_rows:
        inc = row.get("increment") or []
        sel = row.get("selected") or []
        for k, point in enumerate(inc):
            meta = sel[k] if k < len(sel) else point
            candidates.append({
                "street_name": row["street_name"],
                "facility_type": row.get("facility_type"),
                "cand_id": point.get("cand_id") or meta.get("cand_id"),
                "lon": float(point["lon"]), "lat": float(point["lat"]),
                "source": point.get("source") or meta.get("source"),
                "cells": [(round(float(c[0]), 6), round(float(c[1]), 6), float(c[2]))
                          for c in (point.get("cells") or [])],
            })

    covered: set[tuple[float, float]] = set()
    used_streets: set[str] = set()
    picked: list[dict] = []
    rejected: list[dict] = []

    def marginal(c: dict) -> float:
        return sum(p for lon, lat, p in c["cells"] if (lon, lat) not in covered)

    pool = list(candidates)
    while len(picked) < quota and pool:
        scored = [(marginal(c), i, c) for i, c in enumerate(pool)]
        scored.sort(key=lambda x: -x[0])
        best_m, _, best = scored[0]
        if best_m <= 0:
            for _, _, c in scored:
                rejected.append({**{k: c[k] for k in
                                    ("street_name", "cand_id", "lon", "lat")},
                                 "reason": "zero_marginal"})
            pool = []          # 已全部记为零边际，防止循环后再记一次 quota_exhausted
            break
        conflict = None
        for p in picked:
            if (_haversine_m(best["lon"], best["lat"], p["lon"], p["lat"]) < min_sep_m
                    and best["street_name"] != p["street_name"]):
                conflict = p["street_name"]
                break
        if conflict is not None:
            rejected.append({**{k: best[k] for k in
                                ("street_name", "cand_id", "lon", "lat")},
                             "reason": f"min_separation_conflict_with_{conflict}"})
            pool.pop(next(i for _, i, c in scored if c is best))
            continue
        for lon, lat, _p in best["cells"]:
            covered.add((lon, lat))
        used_streets.add(best["street_name"])
        picked.append({**{k: best[k] for k in
                          ("street_name", "facility_type", "cand_id", "lon", "lat", "source")},
                       "marginal_pop": round(best_m, 1), "basis": "greedy_marginal_rank"})
        pool.pop(next(i for _, i, c in scored if c is best))
    for c in pool:
        rejected.append({**{k: c[k] for k in ("street_name", "cand_id", "lon", "lat")},
                         "reason": "quota_exhausted" if picked else "no_selection"})

    return {
        "quota": quota,
        "selected": picked,
        "rejected": rejected,
        "n_candidates_input": len(candidates),
        "total_marginal_pop": round(sum(p["marginal_pop"] for p in picked), 1),
        "streets_used": len(used_streets),
        "note": ("街道≤1 由上游街道上限保证；格网去重经 covered_mask；"
                 "落选原因逐条登记"),
    }
