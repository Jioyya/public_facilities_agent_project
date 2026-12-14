"""提取单街道 Rules+NSGA-II 的 Pareto 前沿（图 14 数据源）。

复用 optimizer 的完整上下文装配（标准→格网→供给→候选→规则约束），运行一次
nsga2_select 并把前沿解的目标值 + knee 标记 + 基线参照落 CSV：
outputs/optimization/pareto_front_{street}_{ftype}.csv
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from synplan import config
from synplan.dataio import loaders
from synplan.db.postgis_client import PostGISClient
from synplan.diagnosis.standards import load_standards
from synplan.optimization.candidates import synthesize_candidates
from synplan.optimization.evaluator import EvalContext
from synplan.optimization.nsga2 import nsga2_select
from synplan.optimization.optimizer import _load_diag, street_boundary_geom
from synplan.optimization.rule_constraints import merge_approved_rule_constraints


def main(street: str = "佛祖岭街道", ftype: str = "基层医疗卫生机构") -> Path:
    client = PostGISClient()
    try:
        std = load_standards(client, ftype)
        catchment = std.access_time.value if std.access_time else 15.0
        catchment_m = catchment / 60.0 * (config.WALK_SPEED_KMH * 1000.0)
        cells = loaders.load_street_cells(client, street)
        meta = loaders.street_meta(client, street)
        boundary_geom = street_boundary_geom(client, street)
        supply = loaders.load_supply(client, street, ftype, buffer_m=catchment_m)
        ex_lon = np.array([f["lon"] for f in supply], dtype=float)
        ex_lat = np.array([f["lat"] for f in supply], dtype=float)
        cand, _excluded = synthesize_candidates(
            cells["lon"], cells["lat"], cells["pop"], ex_lon, ex_lat, catchment_m,
            n_target=config.N_NEW_CAP, boundary_geom=boundary_geom,
        )
        all_lon = np.concatenate([ex_lon, np.array([c.lon for c in cand])])
        all_lat = np.concatenate([ex_lat, np.array([c.lat for c in cand])])
        vul_field = "elderly" if ftype == "基层医疗卫生机构" else "child"
        ctx = EvalContext(
            cell_lon=cells["lon"], cell_lat=cells["lat"], fac_lon=all_lon,
            fac_lat=all_lat, pop=cells["pop"], vulnerable=cells[vul_field],
            catchment_m=catchment_m, n_exist=len(supply),
        )
        diag = _load_diag(client, street, ftype)
        baseline = ctx.evaluate([])
        constraints = merge_approved_rule_constraints(
            client, ftype, street, diag,
            baseline_travel_min=min(baseline.avg_travel_time_min, 1e9),
            vulnerable_metric="elderly_coverage" if vul_field == "elderly" else "child_coverage",
        )
        sel, best, pareto = nsga2_select(ctx, config.N_NEW_CAP, constraints)
        print(f"{street}/{ftype}: 前沿 |F0|={len(pareto)}，knee 覆盖 {best.coverage:.4f}")

        out_dir = config.OUTPUT_DIR / "optimization"
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"pareto_front_{street}_{ftype}.csv"
        fields = ["street_name", "facility_type", "coverage", "accessibility_gini",
                  "vulnerable_coverage", "avg_travel_time_min", "n_new", "is_knee",
                  "before_coverage", "before_gini"]
        with out.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            for res in pareto:
                writer.writerow({
                    "street_name": street, "facility_type": ftype,
                    "coverage": round(res.coverage, 4),
                    "accessibility_gini": round(res.accessibility_gini, 4),
                    "vulnerable_coverage": round(res.vulnerable_coverage, 4),
                    "avg_travel_time_min": round(min(res.avg_travel_time_min, 999), 2),
                    "n_new": res.n_new,
                    "is_knee": (abs(res.coverage - best.coverage) < 1e-9
                                and abs(res.accessibility_gini - best.accessibility_gini) < 1e-9),
                    "before_coverage": round(baseline.coverage, 4),
                    "before_gini": round(baseline.accessibility_gini, 4),
                })
        print(f"→ {out}")
        return out
    finally:
        client.close()


if __name__ == "__main__":
    street = sys.argv[1] if len(sys.argv) > 1 else "佛祖岭街道"
    ftype = sys.argv[2] if len(sys.argv) > 2 else "基层医疗卫生机构"
    main(street, ftype)
