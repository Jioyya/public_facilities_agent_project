"""Radius channel panel run (gen-2 arm 3): 36 combos, channel on, no persist."""

# Migrated 2026-12-15: keep supplemental outputs outside retired project/outputs.
import os as _supp_os
import sys as _supp_sys
import argparse as _supp_argparse
from pathlib import Path as _SuppPath
_supp_root = _SuppPath(__file__).resolve().parents[2]
_supp_output = _supp_root / 'experiments/outputs/ego/supplementary/run_radius_panel'
_supp_os.environ["SYNPLAN_OUTPUT_DIR"] = str(_supp_output)
if "--help" not in _supp_sys.argv and "-h" not in _supp_sys.argv:
    _supp_output.mkdir(parents=True, exist_ok=True)
import argparse
import csv
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    ap = argparse.ArgumentParser()
    ap.add_argument("--combos", required=True)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    from synplan import config
    from synplan.db.postgis_client import PostGISClient
    from synplan.network.accessibility import NetworkAccessibilityEngine
    from synplan.optimization.optimizer import optimize_street

    config.NEGOTIATION_ROUNDS = 3
    config.DIAGNOSTIC_AGENTS = True
    config.RADIUS_CHANNEL = True

    combos = []
    with open(args.combos, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            combos.append((r["street_name"], r["facility_type"]))
    if args.limit:
        combos = combos[: args.limit]

    client = PostGISClient()
    engine = NetworkAccessibilityEngine()
    rows_out = []
    n_db_before = None
    try:
        _r0 = client.query("SELECT count(*) AS n FROM optimization.street_optimization_v2")
        n_db_before = _r0[0]["n"] if isinstance(_r0[0], dict) else _r0[0][0]
        print("panel radius run: %d combos" % len(combos), flush=True)
        t0 = time.time()
        i = 0
        for street, ftype in combos:
            i += 1
            ts = time.time()
            try:
                rows = optimize_street(client, street, ftype,
                                       methods=("rules_nsga2",), net_engine=engine)
            except Exception as exc:
                print("[FAIL] %s/%s: %s" % (street, ftype, exc), flush=True)
                continue
            for r in rows:
                if r.get("method") != "rules_nsga2":
                    continue
                audit = json.loads(r["audit_json"])
                cons = json.loads(r["constraints_json"])
                ra = audit.get("radius_anchor") or {}
                rows_out.append({
                    "street_name": street, "facility_type": ftype,
                    "n_new": r["n_new"], "after_coverage": r["after_coverage"],
                    "after_gini": r["after_gini"], "after_vulnerable": r["after_vulnerable"],
                    "R_m": ra.get("R_m"), "unmet_now": ra.get("unmet_now"),
                    "radius_rule": ra.get("rule_id"),
                    "max_unmet_radius": cons.get("max_unmet_radius"),
                })
                print("[%d/%d] %s/%s: n=%s cov=%.4f R=%s unmet0=%s bound=%s (%.0fs)" % (
                    i, len(combos), street, ftype, r["n_new"], r["after_coverage"],
                    ra.get("R_m"), ra.get("unmet_now"), cons.get("max_unmet_radius"),
                    time.time() - ts), flush=True)
        _r1 = client.query("SELECT count(*) AS n FROM optimization.street_optimization_v2")
        n_db_after = _r1[0]["n"] if isinstance(_r1[0], dict) else _r1[0][0]
        print("db rows: before=%s after=%s (expect equal)" % (n_db_before, n_db_after), flush=True)
    finally:
        client.close()

    out = Path('experiments/outputs/ego/supplementary/run_radius_panel/radius_panel.csv')
    with open(out, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows_out[0].keys()))
        w.writeheader()
        w.writerows(rows_out)
    print("written %s (%d rows) in %.1f min" % (out, len(rows_out), (time.time() - t0) / 60.0), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
