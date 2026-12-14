"""市级限额择优 runner：读 phase B 各臂 results.jsonl → 市级 20 点终选清单。

用法：
  python scripts/pipeline/select_citywide.py outputs/experiments/<run_id> \
      [--quota 20] [--min-sep-m 500] [--arms A0 A1 A2]
输出：run_dir/citywide-selection-<arm>.json + citywide-selection-summary.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from synplan import config
from synplan.optimization.citywide_selector import select_citywide
from synplan.optimization.policy_caps import citywide_scale_quota


def main() -> int:
    ap = argparse.ArgumentParser(description="市级限额择优（贪心边际收益）")
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--phase-dir", default="PassB", help="默认 PassB")
    ap.add_argument("--quota", type=int, default=None,
                    help="覆盖总量（默认=各街道千人指标核算汇总 Σ K_s；"
                         "显式给定则作敏感性情景，报告须标注非规则库锚点）")
    ap.add_argument("--min-sep-m", type=float, default=None)
    ap.add_argument("--arms", default="A0,A1,A2", help="逗号分隔臂名")
    args = ap.parse_args()
    min_sep = args.min_sep_m or config.METHOD_DEFAULTS["min_separation_km"] * 1000.0
    arms = [a.strip() for a in args.arms.split(",") if a.strip()]

    results_path = args.run_dir / args.phase_dir / "results.jsonl"
    rows = [json.loads(x) for x in results_path.read_text(encoding="utf-8").splitlines()]
    manifest = json.loads((args.run_dir / args.phase_dir / "manifest.json")
                          .read_text(encoding="utf-8"))
    types = manifest.get("types") or []

    # 全市层数量约束：各街道自身千人指标核算汇总（Σ K_s）；
    # 小学按规模池汇总；医疗无规则数量锚点 → 不设总量上限（盲区+间距自然收敛）。
    gates: dict[tuple, dict] = {}
    for r in rows:
        if r.get("status") != "ok":
            continue
        try:
            audit = json.loads(r.get("audit_json") or "{}")
        except (ValueError, TypeError):
            continue
        gate = audit.get("policy_gate") or (
            audit if audit.get("gate") == "edu_scale_pool" else None)
        if gate and gate.get("street_name"):
            gates[(gate["street_name"], gate.get("gate"))] = gate
    quota_auto = citywide_scale_quota(list(gates.values()))["quota"]

    csv_rows = []
    for arm in arms:
        per_type: dict[str, list[dict]] = {}
        for r in rows:
            if r.get("status") != "ok":
                continue
            if arm == "A3":
                # phase A：终选行（arm=A3_<轮次> 且 final_selection）
                if not (str(r.get("arm", "")).startswith("A3_") and r.get("final_selection")):
                    continue
            elif r.get("arm") != arm:
                continue
            audit = json.loads(r["audit_json"]) if r.get("audit_json") else {}
            inc = audit.get("selection_increment")
            if not inc:
                continue
            selected = (r.get("selected") if isinstance(r.get("selected"), list)
                        else json.loads(r.get("selected_json") or "[]"))
            per_type.setdefault(r["facility_type"], []).append({
                "street_name": r["street_name"],
                "facility_type": r["facility_type"],
                "selected": selected,
                "increment": inc,
            })
        for ftype, arm_rows in per_type.items():
            if args.quota is not None:
                quota = args.quota
                quota_basis = f"override_{args.quota}(敏感性，非规则锚点)"
            elif ftype in config.EDU_TYPES:
                quota = max(quota_auto, 1)
                quota_basis = f"scale_sum_{quota_auto}(Σ街道千人指标核算K_s)"
            else:
                quota = max((sum(len(r.get("increment") or []) for r in arm_rows), 1))
                quota_basis = "no_rule_anchor(医疗盲区+间距自然收敛)"
            res = select_citywide(arm_rows, quota, min_sep)
            res["arm"] = arm
            res["facility_type"] = ftype
            res["quota_basis"] = quota_basis
            res["run_dir"] = str(args.run_dir)
            out = args.run_dir / f"citywide-selection-{arm}-{ftype}.json"
            out.write_text(json.dumps(res, ensure_ascii=False, indent=2),
                           encoding="utf-8")
            print(f"{arm} × {ftype}: 入选 {len(res['selected'])}/{quota} "
                  f"(候选 {res['n_candidates_input']}, 街道 {res['streets_used']}, "
                  f"边际人口 {res['total_marginal_pop']:.0f}, 口径={quota_basis}) → {out.name}")
            for p in res["selected"]:
                csv_rows.append({"arm": arm, "facility_type": ftype,
                                 "street_name": p["street_name"], "cand_id": p["cand_id"],
                                 "lon": p["lon"], "lat": p["lat"], "source": p["source"],
                                 "marginal_pop": p["marginal_pop"], "status": "selected"})
            for rj in res["rejected"]:
                csv_rows.append({"arm": arm, "facility_type": ftype,
                                 "street_name": rj["street_name"], "cand_id": rj["cand_id"],
                                 "lon": rj["lon"], "lat": rj["lat"], "source": "",
                                 "marginal_pop": "", "status": rj["reason"]})

    if csv_rows:
        out_csv = args.run_dir / "citywide-selection-summary.csv"
        with out_csv.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(csv_rows[0].keys()))
            w.writeheader()
            w.writerows(csv_rows)
        print(f"→ {out_csv}（{len(csv_rows)} 行）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
