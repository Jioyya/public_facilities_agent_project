"""Probe service_radius resolution via RuntimeRuleProvider (read-only)."""

# Migrated 2026-12-15: keep supplemental outputs outside retired project/outputs.
import os as _supp_os
import sys as _supp_sys
import argparse as _supp_argparse
from pathlib import Path as _SuppPath
_supp_root = _SuppPath(__file__).resolve().parents[2]
_supp_output = _supp_root / 'experiments/outputs/ego/supplementary/probe_radius_resolve'
_supp_os.environ["SYNPLAN_OUTPUT_DIR"] = str(_supp_output)
if "--help" not in _supp_sys.argv and "-h" not in _supp_sys.argv:
    _supp_output.mkdir(parents=True, exist_ok=True)
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def main() -> int:
    _supp_argparse.ArgumentParser(description=__doc__).parse_args()
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    from synplan.db.postgis_client import PostGISClient
    from synplan.knowledge.runtime_provider import RuntimeRuleProvider

    client = PostGISClient()
    out = []
    try:
        p = RuntimeRuleProvider(client, strict=False)
        for ft in ("幼儿园", "小学", "中学", "基层医疗卫生机构"):
            r = p.resolve_radius(ft)
            out.append("%s / resolve_radius: value=%s rule=%s strat=%s conf=%.2f note=%s" % (
                ft, r.standard_value, r.source_rule_id, r.disambiguation, r.confidence, r.note))
            out.append("    title=%s expr=%s" % (r.source_title, r.requirement_expr))
    finally:
        client.close()
    with open("experiments/outputs/ego/supplementary/probe_radius_resolve/gen2_radius_probe.txt", "w", encoding="utf-8") as fh:
        fh.write("\n".join(out))
    print("written experiments/outputs/ego/supplementary/probe_radius_resolve/gen2_radius_probe.txt", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
