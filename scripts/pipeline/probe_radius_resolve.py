"""Probe service_radius resolution via RuntimeRuleProvider (read-only)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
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
    with open("outputs/gen2_radius_probe.txt", "w", encoding="utf-8") as fh:
        fh.write("\n".join(out))
    print("written outputs/gen2_radius_probe.txt", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
