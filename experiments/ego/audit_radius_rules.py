"""Read-only semantic audit of service_radius rules (gen-2 phase 1)."""

# Migrated 2026-12-15: keep supplemental outputs outside retired project/outputs.
import os as _supp_os
import sys as _supp_sys
import argparse as _supp_argparse
from pathlib import Path as _SuppPath
_supp_root = _SuppPath(__file__).resolve().parents[2]
_supp_output = _supp_root / 'experiments/outputs/ego/supplementary/audit_radius_rules'
_supp_os.environ["SYNPLAN_OUTPUT_DIR"] = str(_supp_output)
if "--help" not in _supp_sys.argv and "-h" not in _supp_sys.argv:
    _supp_output.mkdir(parents=True, exist_ok=True)
import codecs
import json
import re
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

    out = []
    client = PostGISClient()
    try:
        rows = client.query(
            "SELECT rule_id, rule_name, metric_name, requirement_expr, unit, "
            "type_level2, type_level3, authority_level, legal_effect, severity, "
            "review_status, source_title, left(source_text, 200) AS src "
            "FROM knowledge.rules_norm "
            "WHERE metric_name = 'service_radius' "
            "AND review_status = 'approved' AND active = true "
            "ORDER BY rule_id")
        out.append("total approved active service_radius rules: %d" % len(rows))

        # runtime bindings for service_radius
        b = client.query(
            "SELECT consumer_stage, count(*) AS n FROM knowledge.rules_runtime_bindings "
            "WHERE runtime_metric_name = 'service_radius' "
            "AND binding_status = 'runtime_bound' "
            "GROUP BY consumer_stage ORDER BY n DESC")
        out.append("runtime_bound bindings by stage: %s" % json.dumps(
            [{r['consumer_stage'] if isinstance(r, dict) else r[0]:
              int(r['n'] if isinstance(r, dict) else r[1])} for r in b],
            ensure_ascii=False))

        out.append("")
        for r in rows:
            if isinstance(r, dict):
                rid, name, expr, unit = r["rule_id"], r["rule_name"], r["requirement_expr"], r["unit"]
                t2 = r["type_level2"] or []
                t3 = r["type_level3"] or []
                auth, leg, sev = r["authority_level"], r["legal_effect"], r["severity"]
                title, src = r["source_title"], r["src"]
            else:
                rid, name, expr, unit = r[0], r[1], r[3], r[4]
                t2, t3 = r[5] or [], r[6] or []
                auth, leg, sev = r[7], r[8], r[9]
                title, src = r[11], r[12]
            nums = re.findall(r"\d+(?:\.\d+)?", expr or "")
            out.append("- %s | %s | expr=%s | unit=%s | nums=%s" % (rid, name, expr, unit, nums))
            out.append("  types2=%s types3=%s | %s/%s/%s" % (t2, t3, auth, leg, sev))
            out.append("  doc: %s" % title)
            out.append("  text: %s" % (src or "").replace("\n", " "))
    finally:
        client.close()

    Path('experiments/outputs/ego/supplementary/audit_radius_rules').mkdir(parents=True, exist_ok=True)
    with open("experiments/outputs/ego/supplementary/audit_radius_rules/gen2_radius_audit.txt", "w", encoding="utf-8") as fh:
        fh.write("\n".join(out))
    print("written experiments/outputs/ego/supplementary/audit_radius_rules/gen2_radius_audit.txt, %d lines" % len(out), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
