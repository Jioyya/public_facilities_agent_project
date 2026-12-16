"""Smoke test for radius channel: bit-identity when off, behavior when on."""

# Migrated 2026-12-15: keep supplemental outputs outside retired project/outputs.
import os as _supp_os
import sys as _supp_sys
import argparse as _supp_argparse
from pathlib import Path as _SuppPath
_supp_root = _SuppPath(__file__).resolve().parents[2]
_supp_output = _supp_root / 'experiments/outputs/ego/supplementary/smoke_radius_channel'
_supp_os.environ["SYNPLAN_OUTPUT_DIR"] = str(_supp_output)
if "--help" not in _supp_sys.argv and "-h" not in _supp_sys.argv:
    _supp_output.mkdir(parents=True, exist_ok=True)
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def run_one(client, engine, street, ftype):
    from synplan.optimization.optimizer import optimize_street
    rows = optimize_street(client, street, ftype, methods=("rules_nsga2",), net_engine=engine)
    return rows[0]


def main() -> int:
    parser = _supp_argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--street", required=True)
    parser.add_argument("--facility", required=True)
    options = parser.parse_args()
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    from synplan import config
    from synplan.db.postgis_client import PostGISClient
    from synplan.network.accessibility import NetworkAccessibilityEngine

    street, ftype = options.street, options.facility
    client = PostGISClient()
    engine = NetworkAccessibilityEngine()
    try:
        r = run_one(client, engine, street, ftype)
        print("OFF: n=%s cov=%.4f gini=%.4f vul=%.4f" % (
            r["n_new"], r["after_coverage"], r["after_gini"], r["after_vulnerable"]))

        config.NEGOTIATION_ROUNDS = 3
        config.DIAGNOSTIC_AGENTS = True
        config.RADIUS_CHANNEL = True
        r = run_one(client, engine, street, ftype)
        print("ON : n=%s cov=%.4f gini=%.4f vul=%.4f" % (
            r["n_new"], r["after_coverage"], r["after_gini"], r["after_vulnerable"]))
        audit = json.loads(r["audit_json"])
        print("radius_anchor: %s" % json.dumps(audit.get("radius_anchor"), ensure_ascii=False))
        cons = json.loads(r["constraints_json"])
        print("max_unmet_radius: %s" % cons.get("max_unmet_radius"))
        rounds = audit.get("negotiation_rounds") or []
        if rounds:
            last = rounds[-1]
            print("neg final: bounds=%s action=%s" % (
                json.dumps(last.get("bounds"), ensure_ascii=False), last.get("action")))
    finally:
        client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
