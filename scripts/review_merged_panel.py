"""Reassess the merged facility network using a completed experimental arm."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from scipy.sparse import coo_matrix, diags

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from synplan import config
from synplan.dataio import loaders
from synplan.db.postgis_client import PostGISClient
from synplan.diagnosis.standards import load_standards
from synplan.knowledge.service_radius import radius_matrix_time, resolve_service_radius
from synplan.metrics.kernels import weighted_gini
from synplan.network.accessibility import NetworkAccessibilityEngine
from synplan.network.matrix import network_distance_matrix
from synplan.optimization.candidates import Candidate
from synplan.optimization.spatial_constraints import screen_candidates
from synplan.simulation.facility_agent import resolve_capacity_per_facility, resolve_existing_capacity


def read_rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def measure(distances, nearest, demand, vulnerable, capacity, radius, catchment, speed):
    covered = nearest <= catchment
    served = demand[covered].sum()
    weights = distances.copy()
    weights.data = np.exp(-2 * (weights.data / catchment) ** 2)
    supply_ratio = 1 / np.maximum(weights.T @ demand, 1.0)
    gini = weighted_gini(weights @ supply_ratio, demand)
    row_sum = np.asarray(weights.sum(axis=1)).ravel()
    inverse = np.divide(1.0, row_sum, out=np.zeros_like(row_sum), where=row_sum > 0)
    allocation = diags(inverse) @ weights
    load = allocation.T @ demand
    share = np.minimum(1.0, capacity / np.maximum(load, 1e-9))
    total = demand.sum()
    return {
        "demand": float(total),
        "coverage": float(served / total) if total else None,
        "gini": float(gini) if total else None,
        "vulnerable_coverage": float(vulnerable[covered].sum() / vulnerable.sum()) if vulnerable.sum() else None,
        "average_served_travel_min": float(nearest[covered] @ demand[covered] / served / speed) if served else None,
        "unserved_population": float(total - served),
        "radius_unmet": float(demand[nearest > radius].sum() / total) if total and radius is not None else None,
        "effective_coverage": float(demand @ (allocation @ share) / total) if total else None,
        "overflow_ratio": float(np.maximum(load - capacity, 0).sum() / total) if total else None,
    }


def review_type(client, engine, facility_type, streets, points):
    radius_context = resolve_service_radius(client, facility_type)
    radius = radius_context["R_m"] if radius_context else None
    standards = load_standards(client, facility_type)
    minutes = standards.access_time.value if standards.access_time else 15
    speed = config.WALK_SPEED_KMH * 1000 / 60
    catchment = minutes * speed
    buffer_m = max(catchment, radius or 0)
    existing = {}
    for street in streets:
        for row in loaders.load_supply(client, street, facility_type, buffer_m=buffer_m):
            existing[row["facility_id"]] = row
    existing_points = [(f["lon"], f["lat"]) for f in existing.values()]
    coordinates = {(round(x, 6), round(y, 6)) for x, y in existing_points}
    unique = {tuple(round(p[k], 6) for k in ("lon", "lat")) for p in points}
    new_points = sorted(unique - coordinates)
    candidates = [Candidate(str(i), x, y, "merged_panel", 1.0)
                  for i, (x, y) in enumerate(new_points)]
    approved, audit = screen_candidates(client, candidates, facility_type=facility_type)
    new_points = [(p.lon, p.lat) for p in approved]
    capacity_records = [resolve_existing_capacity(facility_type, f) for f in existing.values()]
    capacity = np.array([r[0] for r in capacity_records]
                        + [resolve_capacity_per_facility(facility_type)] * len(new_points))
    fac = np.array(existing_points + new_points, dtype=float).reshape(-1, 2)
    n_exist = len(existing)
    grid = set()
    edge_rows, edge_cols, edge_dist = [], [], []
    nearest, baseline_nearest, demand, vulnerable = [], [], [], []
    bases = set()
    offset = 0
    for street in streets:
        cells = loaders.load_street_cells(client, street)
        # Boundary grids may be shared. Each population cell enters the network once.
        keep = []
        for i, xy in enumerate(zip(cells["lon"], cells["lat"])):
            key = tuple(round(float(v), 8) for v in xy)
            if key not in grid:
                grid.add(key)
                keep.append(i)
        if not keep:
            continue
        x, y = cells["lon"][keep], cells["lat"][keep]
        dy = (buffer_m + 100) / 110_000
        dx = dy / max(np.cos(np.deg2rad(np.max(np.abs(y)) + dy)), 0.01)
        nearby = np.flatnonzero((fac[:, 0] >= x.min() - dx) & (fac[:, 0] <= x.max() + dx)
                                & (fac[:, 1] >= y.min() - dy) & (fac[:, 1] <= y.max() + dy))
        base = np.full(len(x), np.inf)
        after = base.copy()
        if nearby.size:
            distances, basis = network_distance_matrix(
                engine, loaders.street_boundary_geom(client, street), street,
                x, y, fac[nearby, 0], fac[nearby, 1],
                max_time=radius_matrix_time(minutes, radius_context), use_cache=False)
            if config.ACCESSIBILITY_MODE == "network" and basis != "network":
                raise RuntimeError(f"{street} 路网复评失败，无法生成统一路网结果")
            bases.add(basis)
            after = distances.min(axis=1)
            old = nearby < n_exist
            if old.any():
                base = distances[:, old].min(axis=1)
            i, j = np.where(distances <= catchment)
            edge_rows.append(i + offset)
            edge_cols.append(nearby[j])
            edge_dist.append(distances[i, j])
        nearest.append(after)
        baseline_nearest.append(base)
        pop = cells[config.demand_col_for(facility_type)][keep]
        demand.append(pop)
        offset += len(pop)
        vulnerable.append(pop * (base > catchment) if facility_type in config.EDU_TYPES
                          else cells[config.vulnerable_col_for(facility_type)][keep])
    if not demand:
        raise RuntimeError(f"{facility_type} 缺少可复评的需求网格")
    pop, v = np.concatenate(demand), np.concatenate(vulnerable)
    edges = np.concatenate(edge_dist) if edge_dist else []
    row = np.concatenate(edge_rows) if edge_rows else []
    col = np.concatenate(edge_cols) if edge_cols else []
    matrix = coo_matrix((edges, (row, col)), shape=(len(pop), len(fac))).tocsr()
    return {
        "facility_type": facility_type, "grid_count": len(pop),
        "existing_facilities": n_exist, "new_facilities": len(new_points),
        "new_points": [{"lon": x, "lat": y} for x, y in new_points],
        "input_recommendations": len(points), "unique_recommendations": len(unique),
        "existing_capacity_source_counts": {
            source: sum(r[1] == source for r in capacity_records)
            for source in sorted({r[1] for r in capacity_records})},
        "bases": sorted(bases), "spatial_screen": audit, "service_radius": radius_context,
        "before": measure(matrix[:, :n_exist], np.concatenate(baseline_nearest),
                          pop, v, capacity[:n_exist], radius, catchment, speed),
        "after": measure(matrix, np.concatenate(nearest), pop, v, capacity, radius, catchment, speed),
    }


def _run_selection_mode(args, folder: Path, manifest: dict, types: list[str]) -> None:
    """市级限额复评：points=择优终选清单，streets=全市（需求分母不变）。"""
    client = PostGISClient()
    try:
        city = set(loaders.all_street_names(client))
        engine = NetworkAccessibilityEngine()
        reviewed = []
        for facility_type in types:
            sel_path = args.run_dir / f"citywide-selection-{args.arm}-{facility_type}.json"
            if not sel_path.exists():
                print(f"skip {facility_type}（无 {sel_path.name}）")
                continue
            sel = json.loads(sel_path.read_text(encoding="utf-8"))
            points = [{"lon": p["lon"], "lat": p["lat"]} for p in sel["selected"]]
            sel_streets = sorted({p["street_name"] for p in sel["selected"]})
            missing = [s for s in sel_streets if s not in city]
            if missing:
                raise SystemExit(f"终选清单含库外街道：{'、'.join(missing)}")
            entry = review_type(client, engine, facility_type, sorted(city), points)
            entry["selection_mode"] = {
                "quota": sel.get("quota"),
                "selected_points": len(points),
                "streets_used": sel.get("streets_used"),
                "total_marginal_pop": sel.get("total_marginal_pop"),
                "denominator_streets": len(city),
            }
            reviewed.append(entry)
            print(f"复评完成 {facility_type}：拟建 {len(points)}（限额 {sel.get('quota')}）")
        suffix = f"-{args.facility_type}" if args.facility_type else ""
        target = args.output or args.run_dir / f"merged-review-{args.arm}{suffix}.json"
        temp = target.with_suffix(".json.tmp")
        temp.write_text(json.dumps(
            {"arm": args.arm, "selection_mode": True, "full_city": True,
             "street_count": len(city), "smoke_parameters": manifest.get("smoke_parameters", False),
             "facility_types": [r["facility_type"] for r in reviewed],
             "source_run": manifest["run_id"], "results": reviewed},
            ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        temp.replace(target)
        print(target)
    finally:
        client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--arm", choices=("A0", "A1", "A2", "A3"), required=True)
    parser.add_argument("--allow-subset", action="store_true", help="允许小面板复评并标记范围")
    parser.add_argument("--facility-type", help="仅复评指定设施类型")
    parser.add_argument("--output", type=Path, help="独立报告输出文件")
    parser.add_argument("--selection-mode", action="store_true",
                        help="市级限额口径：点位读 citywide-selection-<arm>-<type>.json 终选清单，"
                             "分母仍为全市街道（跳过逐街道状态检查）")
    args = parser.parse_args()
    folder = args.run_dir / ("PassA" if args.arm == "A3" else "PassB")
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    types = [args.facility_type] if args.facility_type else manifest["types"]
    if not set(types) <= set(manifest["types"]):
        parser.error("批次不包含指定设施类型")

    if args.selection_mode:
        _run_selection_mode(args, folder, manifest, types)
        return

    status = {(r["street_name"], r["facility_type"]): r for r in read_rows(folder / "status.jsonl")
              if r["facility_type"] in types}
    status = {(r["street_name"], r["facility_type"]): r for r in read_rows(folder / "status.jsonl")
              if r["facility_type"] in types}
    if ((not args.facility_type and len(status) != manifest["planned_combos"])
            or not status or not all(r["completed"] for r in status.values())):
        parser.error("批次仍有缺失或失败组合，请先完成续跑")
    selected = {}
    for row in read_rows(folder / "results.jsonl"):
        if row["facility_type"] not in types:
            continue
        if not (row.get("final_selection") if args.arm == "A3" else row["arm"] == args.arm):
            continue
        key = (row["street_name"], row["facility_type"])
        if key not in status or key in selected:
            parser.error(f"结果键无对应状态或重复：{key}")
        selected[key] = (row["selected"] if "selected" in row
                         else json.loads(row.get("selected_json") or "[]"))
    for key, row in status.items():
        stage = row["stage_status"]
        label = stage.get("loop") if args.arm == "A3" else stage.get("arms", {}).get(args.arm)
        if label != "empty" and key not in selected:
            parser.error(f"缺少已完成组合的终选结果：{key}")
    client = PostGISClient()
    try:
        city = set(loaders.all_street_names(client))
        expected_types = types if args.facility_type else config.EXPERIMENT_TYPES
        full = set(status) == {(s, t) for s in city for t in expected_types}
        if (not full or manifest["smoke_parameters"]) and not args.allow_subset:
            parser.error("当前批次范围或参数仅供预演，请使用 --allow-subset")
        engine = NetworkAccessibilityEngine()
        reviewed = []
        for facility_type in types:
            streets = sorted(s for s, t in status if t == facility_type)
            points = [p for s in streets for p in selected.get((s, facility_type), [])]
            reviewed.append(review_type(client, engine, facility_type, streets, points))
        suffix = f"-{args.facility_type}" if args.facility_type else ""
        target = args.output or args.run_dir / f"merged-review-{args.arm}{suffix}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(".json.tmp")
        temp.write_text(json.dumps({"arm": args.arm, "full_city": full,
                                    "street_count": len({s for s, _ in status}),
                                    "smoke_parameters": manifest["smoke_parameters"],
                                    "facility_types": types, "source_run": manifest["run_id"],
                                    "results": reviewed}, ensure_ascii=False, indent=2,
                                   allow_nan=False), encoding="utf-8")
        temp.replace(target)
        print(target)
    finally:
        client.close()


if __name__ == "__main__":
    main()
