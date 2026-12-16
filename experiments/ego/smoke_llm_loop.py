"""LLM 在环冒烟（L1+L3 验证）：
A 臂：开关关 → 与 radius_panel_20261118.csv 同组合逐比特一致（默认关=基线不变）；
B 臂：开关开 → LLM 提案（GLM）→ 校验器接纳/拒绝 → 条款依据 → 审核报告落盘。
只读 DB + 进程内 optimize_street（不落库），带 DB 计数守卫。
"""

# Migrated 2026-12-15: keep supplemental outputs outside retired project/outputs.
import os as _supp_os
import sys as _supp_sys
import argparse as _supp_argparse
from pathlib import Path as _SuppPath
_supp_root = _SuppPath(__file__).resolve().parents[2]
_supp_output = _supp_root / 'experiments/outputs/ego/supplementary/smoke_llm_loop'
_supp_os.environ["SYNPLAN_OUTPUT_DIR"] = str(_supp_output)
if "--help" not in _supp_sys.argv and "-h" not in _supp_sys.argv:
    _supp_output.mkdir(parents=True, exist_ok=True)
import csv
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

COMBOS = [("蔡店街道", "中学"), ("龙泉街道", "基层医疗卫生机构")]
PANEL = "experiments/radius_panel_20261118.csv"


def main() -> int:
    global PANEL
    parser = _supp_argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--panel", required=True)
    options = parser.parse_args()
    PANEL = options.panel
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    from synplan import config
    from synplan.db.postgis_client import PostGISClient
    from synplan.knowledge.clause_retrieval import review_markdown
    from synplan.network.accessibility import NetworkAccessibilityEngine
    from synplan.optimization.optimizer import optimize_street

    config.NEGOTIATION_ROUNDS = 3
    config.DIAGNOSTIC_AGENTS = True
    config.RADIUS_CHANNEL = True
    # LLM_IN_LOOP 不设 → 默认关

    client = PostGISClient()
    engine = NetworkAccessibilityEngine()
    rows_db_before = client.query(
        "SELECT count(*) AS n FROM optimization.street_optimization_v2")
    n0 = rows_db_before[0]["n"]
    print("== A arm: LLM_IN_LOOP off (bit-identity vs radius panel) ==", flush=True)
    arm_a = {}
    try:
        for street, ftype in COMBOS:
            rows = optimize_street(client, street, ftype,
                                   methods=("rules_nsga2",), net_engine=engine)
            r = [x for x in rows if x["method"] == "rules_nsga2"][0]
            arm_a[(street, ftype)] = r
            print("  %s/%s: n=%s cov=%s gini=%s" % (
                street, ftype, r["n_new"], r["after_coverage"], r["after_gini"]), flush=True)

        panel = {}
        with open(PANEL, encoding="utf-8-sig") as f:
            for rr in csv.DictReader(f):
                panel[(rr["street_name"], rr["facility_type"])] = rr
        ok = True
        for k, r in arm_a.items():
            p = panel.get(k)
            same = (p is not None
                    and int(p["n_new"]) == int(r["n_new"])
                    and abs(float(p["after_coverage"]) - float(r["after_coverage"])) < 1e-9
                    and abs(float(p["after_gini"]) - float(r["after_gini"])) < 1e-9)
            ok &= same
            print("  bit-identical vs panel: %s/%s -> %s" % (k[0], k[1], same), flush=True)
        if not ok:
            print("FAIL: default-off is NOT bit-identical", flush=True)
            return 1

        print("== B arm: LLM_IN_LOOP on (GLM propose -> validator -> clause basis) ==",
              flush=True)
        config.LLM_IN_LOOP = True
        print("  provider=%s model=%s key=%s" % (
            config.LLM_PROPOSER, config.LLM_MODEL,
            "已设置" if config.LLM_API_KEY else "未设置"), flush=True)
        md = ["# LLM 在环冒烟审核汇总（%s）" % time.strftime("%Y-%m-%d %H:%M"), ""]
        for street, ftype in COMBOS:
            t0 = time.time()
            rows = optimize_street(client, street, ftype,
                                   methods=("rules_nsga2",), net_engine=engine)
            r = [x for x in rows if x["method"] == "rules_nsga2"][0]
            audit = json.loads(r["audit_json"])
            lp = audit.get("llm_proposals")
            print("  %s/%s (%.0fs): n=%s cov=%s llm=%s" % (
                street, ftype, time.time() - t0, r["n_new"], r["after_coverage"],
                "有提案" if lp else "无提案(回退确定性)"), flush=True)
            if not lp:
                md.append("## %s × %s\n\nLLM 无有效提案（回退纯确定性路径）。\n" % (street, ftype))
                continue
            print("    raw=%s accepted=%d rejected=%d" % (
                lp["n_raw"], len(lp["accepted"]), len(lp["rejected"])), flush=True)
            for p in lp["accepted"]:
                b = p.get("clause_basis") or {}
                print("    [接纳] %s=%s rule=%s 文档=%s 条款=%s" % (
                    p["metric"], p["value"], p.get("rule_id"),
                    (b.get("source_title") or "?")[:30],
                    (b.get("clause_text") or "?")[:50]), flush=True)
            for p in lp["rejected"]:
                print("    [拒绝] %s=%s rule=%s 原因=%s" % (
                    p.get("metric"), p.get("value"), p.get("rule_id"),
                    p.get("reason")), flush=True)
            cons = json.loads(r["constraints_json"])
            md.append(review_markdown(
                {"street": street, "ftype": ftype, "provider": lp["provider"],
                 "model": lp["model"], "n_raw": lp["n_raw"]},
                lp["accepted"], lp["rejected"],
                {"min_coverage": cons.get("min_coverage"),
                 "max_unmet_radius": cons.get("max_unmet_radius")},
                {"note": "见 constraints_json"}))
        out = Path("experiments/outputs/ego/supplementary/smoke_llm_loop/llm_loop_review.md")
        out.parent.mkdir(exist_ok=True)
        out.write_text("\n".join(md), encoding="utf-8")
        print("review -> %s" % out, flush=True)
        _n1 = client.query("SELECT count(*) AS n FROM optimization.street_optimization_v2")
        n1 = _n1[0]["n"]
        print("db rows: before=%s after=%s (expect equal)" % (n0, n1), flush=True)
        return 0 if n0 == n1 else 1
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
