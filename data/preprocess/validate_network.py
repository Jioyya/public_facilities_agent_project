"""矩阵层回归器：network_distance_matrix 复核 street_optimization_v2 存量指标。

2026-11-11 重构后本脚本职责变化：
- 旧版：用 NetworkAccessibilityEngine.calculate_metrics 独立复核（E2SFCA 口径，
  与优化器评估内核不同源，delta 反映口径差）；
- 新版：与优化器**同源同缓存**——network_distance_matrix（矩阵磁盘缓存）+
  compute_coverage_from_matrix / EvalContext.evaluate，重算 before/after 四指标，
  与库中 street_optimization_v2 存量值逐字段对拍，delta 应 ≈0（仅舍入差）：
  delta > 容差 ⇒ 矩阵缓存/内核/列布局任一环节漂移，回归报警。

口径（适龄化后）：
- demand_col / vulnerable_col 经 config 映射（幼 1-5 岁/小 5-10 岁/医=总人口；
  脆弱 = 医 <10+65+ / 教 1-14 整组）；
- vulnerable 统一走 vulnerable_coverage（矩阵内核 elderly_* 通道承载脆弱群体，
  旧版教育行错读 elderly_coverage 的 quirk 随通道统一自然消失）；
- basis ∈ {network, straightline_fallback} 留痕进 CSV，回退行不计入 PASS。

用法：python data/preprocess/validate_network.py [--methods greedy,nsga2,rules_nsga2]
"""
from __future__ import annotations

# 2026-12-15: input preparation logs stay with data, before importing project config.
import os as _preprocess_os
from pathlib import Path as _PreprocessPath
_preprocess_root = _PreprocessPath(__file__).resolve().parents[2]
_preprocess_os.environ.setdefault("SYNPLAN_OUTPUT_DIR", str(_preprocess_root / "data/preprocess/logs"))

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np

from synplan import config
from synplan.dataio import loaders
from synplan.db.postgis_client import PostGISClient
from synplan.diagnosis.standards import load_standards
from synplan.network.accessibility import NetworkAccessibilityEngine
from synplan.network.matrix import compute_coverage_from_matrix, network_distance_matrix
from synplan.optimization.evaluator import EvalContext
from synplan.optimization.optimizer import street_boundary_geom

FIELDS = [
    "street_name", "facility_type", "method", "n_new", "basis", "pass",
    "before_coverage", "after_coverage", "delta_coverage",
    "before_vulnerable", "after_vulnerable", "delta_vulnerable",
    "before_gini", "after_gini", "delta_gini",
    "before_travel_min", "after_travel_min", "delta_travel_min",
]
TOL = {"coverage": 1e-3, "vulnerable": 1e-3, "gini": 1e-3, "travel_min": 2e-2}


def _as_json(v):
    return v if isinstance(v, (list, dict)) else json.loads(v)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--methods", default="greedy,nsga2,rules_nsga2")
    args = ap.parse_args()
    methods = [m.strip() for m in args.methods.split(",") if m.strip()]

    engine = NetworkAccessibilityEngine()
    client = PostGISClient()
    rows_out: list[dict] = []
    n_fail = 0
    try:
        combos = client.query(
            "SELECT street_name, facility_type FROM optimization.street_optimization_v2 "
            "GROUP BY street_name, facility_type ORDER BY facility_type, street_name"
        )
        for combo in combos:
            street, ftype = combo["street_name"], combo["facility_type"]
            stored = {
                r["method"]: r
                for r in client.query(
                    "SELECT method, selected_json, before_coverage, after_coverage, "
                    "before_vulnerable, after_vulnerable, before_gini, after_gini, "
                    "before_travel, after_travel "
                    "FROM optimization.street_optimization_v2 "
                    "WHERE street_name=%s AND facility_type=%s", [street, ftype])
                if r["method"] in methods
            }
            if not stored:
                continue
            std = load_standards(client, ftype)
            max_time = int(std.access_time.value) if std.access_time else config.DEFAULT_MAX_TIME_MIN
            catchment_m = max_time / 60.0 * (config.WALK_SPEED_KMH * 1000.0)
            cells = loaders.load_street_cells(client, street, use_cache=True)
            if cells["pop"].size == 0:
                continue
            demand_col = config.demand_col_for(ftype)
            vulnerable_col = config.vulnerable_col_for(ftype)
            demand = np.asarray(cells[demand_col], dtype=float)
            vul = np.asarray(cells[vulnerable_col], dtype=float)
            boundary = street_boundary_geom(client, street)
            supply = loaders.load_supply(client, street, ftype, buffer_m=catchment_m)
            ex_lon = np.array([f["lon"] for f in supply], dtype=float)
            ex_lat = np.array([f["lat"] for f in supply], dtype=float)
            cell_lon = np.asarray(cells["lon"], dtype=float)
            cell_lat = np.asarray(cells["lat"], dtype=float)

            # before：cells × 现有供给（与诊断同内核）
            dist_b, basis = network_distance_matrix(
                engine, boundary, street, cell_lon, cell_lat, ex_lon, ex_lat,
                max_time=max_time)
            cov_b = compute_coverage_from_matrix(dist_b, demand, vul, catchment_m)
            if basis != "network":
                print(f"[validate] {street} × {ftype} 路网不可用（basis={basis}）——行保留但计 FAIL")

            for method in methods:
                srow = stored.get(method)
                if srow is None:
                    continue
                points = _as_json(srow["selected_json"])
                s_after_cov = float(srow["after_coverage"] or 0)
                s_after_vul = float(srow["after_vulnerable"] or 0)
                s_after_gini = float(srow["after_gini"] or 0)
                s_after_travel = float(srow["after_travel"] or 0)
                all_lon = np.concatenate([ex_lon, np.array([p["lon"] for p in points])])
                all_lat = np.concatenate([ex_lat, np.array([p["lat"] for p in points])])
                dist_a, _b = network_distance_matrix(
                    engine, boundary, street, cell_lon, cell_lat, all_lon, all_lat,
                    max_time=max_time)
                ctx = EvalContext(
                    cell_lon=cell_lon, cell_lat=cell_lat, fac_lon=all_lon, fac_lat=all_lat,
                    pop=demand, vulnerable=vul, catchment_m=catchment_m, n_exist=len(supply),
                    dist=dist_a, basis=basis,
                )
                after = ctx.evaluate(list(range(len(points))))
                before_cov = cov_b.coverage_rate
                before_vul = (cov_b.elderly_covered / cov_b.elderly_total
                              if cov_b.elderly_total > 0 else 0.0)
                before_gini = cov_b.accessibility_gini if cov_b.accessibility_available else 0.0
                before_travel = cov_b.avg_travel_time_min

                row = {
                    "street_name": street, "facility_type": ftype, "method": method,
                    "n_new": len(points), "basis": basis,
                    "before_coverage": round(before_cov, 4),
                    "after_coverage": round(after.coverage, 4),
                    "delta_coverage": round(after.coverage - s_after_cov, 4),
                    "before_vulnerable": round(before_vul, 4),
                    "after_vulnerable": round(after.vulnerable_coverage, 4),
                    "delta_vulnerable": round(after.vulnerable_coverage - s_after_vul, 4),
                    "before_gini": round(before_gini, 4),
                    "after_gini": round(after.accessibility_gini, 4),
                    "delta_gini": round(after.accessibility_gini - s_after_gini, 4),
                    "before_travel_min": round(before_travel, 2),
                    "after_travel_min": round(min(after.avg_travel_time_min, 999), 2),
                    "delta_travel_min": round(
                        min(after.avg_travel_time_min, 999) - s_after_travel, 2),
                }
                ok = basis == "network" and all([
                    abs(row["delta_coverage"]) <= TOL["coverage"],
                    abs(row["delta_vulnerable"]) <= TOL["vulnerable"],
                    abs(row["delta_gini"]) <= TOL["gini"],
                    abs(row["delta_travel_min"]) <= TOL["travel_min"],
                ])
                row["pass"] = "PASS" if ok else "FAIL"
                n_fail += 0 if ok else 1
                rows_out.append(row)
                print(f"  [{row['pass']}] {street}/{ftype}/{method}: cov "
                      f"{row['before_coverage']:.3f}→{row['after_coverage']:.3f} "
                      f"(Δ{row['delta_coverage']:+.4f}) vul "
                      f"{row['before_vulnerable']:.3f}→{row['after_vulnerable']:.3f} "
                      f"(Δ{row['delta_vulnerable']:+.4f}) gini Δ{row['delta_gini']:+.4f} "
                      f"travel Δ{row['delta_travel_min']:+.2f}min [{basis}]")
    finally:
        client.close()

    out_dir = config.OUTPUT_DIR / "optimization"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "network_validation_v2.csv"
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows_out)
    print(f"矩阵层回归完成：{len(rows_out)} 行（FAIL {n_fail}）→ {out}")
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
