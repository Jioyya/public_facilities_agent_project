"""参数响应面扫描（第二代实验，2026-11-18）。

面板 36 组合上扫描协商协议参数（agents 机制全程开启），产出"干预率-参数"响应曲线。
每点仅跑 rules_nsga2 优化（协商只进 rules_nsga2 通道），解不落库——persist 是
run_citywide 的显式步骤，AAR 记忆写入只在闭环发生，故各点共享同一记忆状态。

对照参考：gen-1 baseline 配置 36 组合的 rules_nsga2 解。咬合 = 解与基线参考存在差异。

用法：
  python experiments/ego/run_param_sweep.py            # 8 个扫描点
  python experiments/ego/run_param_sweep.py --limit 2  # 冒烟
"""

# Migrated 2026-12-15: keep supplemental outputs outside retired project/outputs.
import os as _supp_os
import sys as _supp_sys
import argparse as _supp_argparse
from pathlib import Path as _SuppPath
_supp_root = _SuppPath(__file__).resolve().parents[2]
_supp_output = _supp_root / 'experiments/outputs/ego/supplementary/run_param_sweep'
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
    ap.add_argument("--ref", required=True)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    from synplan import config
    from synplan.db.postgis_client import PostGISClient
    from synplan.network.accessibility import NetworkAccessibilityEngine
    from synplan.optimization.optimizer import optimize_street

    combos = []
    with open(args.combos, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            combos.append((r["street_name"], r["facility_type"]))
    if args.limit:
        combos = combos[: args.limit]

    ref = {}
    with open(args.ref, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["method"] == "rules_nsga2":
                ref[(r["street_name"], r["facility_type"])] = (
                    int(r["n_new"]), float(r["after_coverage"]),
                    float(r["after_gini"]),
                    float(r["after_vulnerable"]))

    SWEEP = [
        ("S1_ref", {}),
        ("S2_slow", {"NEGOTIATION_STEP": 0.10}),
        ("S3_fast", {"NEGOTIATION_STEP": 0.40}),
        ("S4_floor50", {"DIAG_FLOOR_GAP_RESTORE": 0.50}),
        ("S5_floor75", {"DIAG_FLOOR_GAP_RESTORE": 0.75}),
        ("S6_nosev", {"DIAG_SEVERITY_STEP_FACTOR": {}}),
        ("S7_tight", {"NEGOTIATION_STEP": 0.10, "DIAG_FLOOR_GAP_RESTORE": 0.75}),
        ("S8_loose", {"NEGOTIATION_STEP": 0.40, "DIAG_FLOOR_GAP_RESTORE": 0.05}),
    ]

    out_dir = Path('experiments/outputs/ego/supplementary/run_param_sweep')
    out_dir.mkdir(parents=True, exist_ok=True)

    client = PostGISClient()
    engine = NetworkAccessibilityEngine()
    summary = []
    _r0 = client.query("SELECT count(*) AS n FROM optimization.street_optimization_v2")
    n_db_before = _r0[0]["n"] if isinstance(_r0[0], dict) else _r0[0][0]
    t0 = time.time()
    try:
        print("sweep: %d combos, %d points" % (len(combos), len(SWEEP)), flush=True)
        for name, patches in SWEEP:
            saved = {}
            for k, v in patches.items():
                saved[k] = getattr(config, k)
                setattr(config, k, v)
            config.NEGOTIATION_ROUNDS = 3
            config.DIAGNOSTIC_AGENTS = True
            bite = 0
            bit_names = []
            t_pt = time.time()
            rows_out = []
            for street, ftype in combos:
                try:
                    rows = optimize_street(client, street, ftype,
                                           methods=("rules_nsga2",), net_engine=engine)
                except Exception as exc:
                    print("[FAIL] %s/%s: %s" % (street, ftype, exc), flush=True)
                    continue
                for r in rows:
                    if r.get("method") != "rules_nsga2":
                        continue
                    rows_out.append(r)
                    key = (street, ftype)
                    if key not in ref:
                        continue
                    n_b = int(r["n_new"])
                    differs = (n_b != ref[key][0]
                               or abs(float(r["after_coverage"]) - ref[key][1]) > 1e-9
                               or abs(float(r["after_gini"]) - ref[key][2]) > 1e-9
                               or abs(float(r["after_vulnerable"]) - ref[key][3]) > 1e-9)
                    if differs:
                        bite += 1
                        bit_names.append("%s/%s" % (street, ftype))
            dt = time.time() - t_pt
            summary.append((name, patches, bite, len(combos), dt, bit_names))
            print("[%-9s] bite %d/%d (%.1f%%) in %.1f min" % (
                name, bite, len(combos), bite / max(len(combos), 1) * 100.0, dt / 60.0), flush=True)
            if bit_names:
                print("    bit: %s" % ", ".join(bit_names), flush=True)
            with open(out_dir / ("point_%s.csv" % name), "w", encoding="utf-8", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["street_name", "facility_type", "n_new", "after_coverage",
                            "after_gini", "after_vulnerable", "differs_vs_ref"])
                for r in rows_out:
                    key = (r["street_name"], r["facility_type"])
                    d = ""
                    if key in ref:
                        d = "1" if (int(r["n_new"]) != ref[key][0]
                                    or abs(float(r["after_coverage"]) - ref[key][1]) > 1e-9
                                    or abs(float(r["after_gini"]) - ref[key][2]) > 1e-9
                                    or abs(float(r["after_vulnerable"]) - ref[key][3]) > 1e-9) else "0"
                    w.writerow([key[0], key[1], r["n_new"], r["after_coverage"],
                                r["after_gini"], r["after_vulnerable"], d])
            for k, v in saved.items():
                setattr(config, k, v)
        _r1 = client.query("SELECT count(*) AS n FROM optimization.street_optimization_v2")
        n_db_after = _r1[0]["n"] if isinstance(_r1[0], dict) else _r1[0][0]
        print("db rows optimization.street_optimization_v2: before=%s after=%s (expect equal)" % (n_db_before, n_db_after), flush=True)
    finally:
        client.close()

    with open(out_dir / "summary.txt", "w", encoding="utf-8") as fh:
        for name, patches, bite, n, dt, bits in summary:
            fh.write("%s: bite %d/%d, %.1f min, patches=%s\n" % (name, bite, n, dt / 60.0, patches))
            for b in bits:
                fh.write("    bit: %s\n" % b)
    print("done in %.1f min" % ((time.time() - t0) / 60.0), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
