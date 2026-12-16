"""Critical panel closed-loop runner (supplementary experiment 2)."""

# Migrated 2026-12-15: keep supplemental outputs outside retired project/outputs.
import os as _supp_os
import sys as _supp_sys
import argparse as _supp_argparse
from pathlib import Path as _SuppPath
_supp_root = _SuppPath(__file__).resolve().parents[2]
_supp_output = _supp_root / 'experiments/outputs/ego/supplementary/run_loop_panel'
_supp_os.environ["SYNPLAN_OUTPUT_DIR"] = str(_supp_output)
if "--help" not in _supp_sys.argv and "-h" not in _supp_sys.argv:
    _supp_output.mkdir(parents=True, exist_ok=True)
import argparse
import csv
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
    from synplan.loop.closed_loop import export_audit_json
    from synplan.loop.closed_loop import export_compare_csv
    from synplan.loop.closed_loop import persist as persist_loop
    from synplan.loop.closed_loop import run_loop
    from synplan.network.accessibility import NetworkAccessibilityEngine

    combos = []
    with open(args.combos, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            combos.append((r["street_name"], r["facility_type"]))
    if args.limit:
        combos = combos[: args.limit]

    client = PostGISClient()
    engine = NetworkAccessibilityEngine()
    results = []
    fails = []
    t0 = time.time()
    try:
        print("panel run: %d combos" % len(combos), flush=True)
        i = 0
        for street, ftype in combos:
            i += 1
            ts = time.time()
            try:
                res = run_loop(client, street, ftype, net_engine=engine)
                if res:
                    results.append(res)
                    persist_loop([res], client)
                    print("[%d/%d] %s/%s: ok (%.0fs)" % (i, len(combos), street, ftype, time.time() - ts), flush=True)
                else:
                    print("[%d/%d] %s/%s: empty" % (i, len(combos), street, ftype), flush=True)
            except Exception as exc:
                fails.append((street, ftype, str(exc)))
                print("[FAIL] %s/%s: %s" % (street, ftype, exc), flush=True)
    finally:
        client.close()

    if results:
        print("export: %s" % export_compare_csv(results), flush=True)
        print("export: %s" % export_audit_json(results), flush=True)
        mins = (time.time() - t0) / 60
        print("done %d/%d, %.1f min, fails %d" % (len(results), len(combos), mins, len(fails)), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
