"""Citywide three-arm compare: baseline vs gen1-agents vs gen2-radius (CSV only, read-only).

表H'（全市版）：585 组合 rules_nsga2 逐对比对 + 咬合分类（零覆盖突破/实质提升/精简增效/微调）
+ 每类型咬合分布 + 行覆盖差异（老城 103 组合语义检查）。
"""

# Migrated 2026-12-15: keep supplemental outputs outside retired project/outputs.
import os as _supp_os
import sys as _supp_sys
import argparse as _supp_argparse
from pathlib import Path as _SuppPath
_supp_root = _SuppPath(__file__).resolve().parents[2]
_supp_output = _supp_root / 'experiments/outputs/ego/supplementary/compare_citywide_radius'
_supp_os.environ["SYNPLAN_OUTPUT_DIR"] = str(_supp_output)
if "--help" not in _supp_sys.argv and "-h" not in _supp_sys.argv:
    _supp_output.mkdir(parents=True, exist_ok=True)
import csv
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

BASE = "experiments/run_20261115_baseline/optimization/street_optimization_v2.csv"
G1 = "experiments/run_20261115_agents/optimization/street_optimization_v2.csv"
G2 = "experiments/run_20261119_radius/optimization/street_optimization_v2.csv"


def load(path):
    rows = {}
    with open(path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r.get("method") != "rules_nsga2":
                continue
            rows[(r["street_name"], r["facility_type"])] = r
    return rows


def differs(a, b):
    if a is None or b is None:
        return a is not b
    return (int(a["n_new"]) != int(b["n_new"])
            or abs(float(a["after_coverage"]) - float(b["after_coverage"])) > 1e-9
            or abs(float(a["after_gini"]) - float(b["after_gini"])) > 1e-9
            or abs(float(a["after_vulnerable"]) - float(b["after_vulnerable"])) > 1e-9)


def classify(b, a2):
    if b is None:
        return "新增行(老城语义变化)"
    n_b, n_2 = int(b["n_new"]), int(a2["n_new"])
    cov_b, cov_2 = float(b["after_coverage"]), float(a2["after_coverage"])
    dcov = cov_2 - cov_b
    if cov_b < 0.01 <= cov_2:
        return "零覆盖突破"
    if dcov >= 0.02:
        return "实质提升"
    if n_2 < n_b and abs(dcov) <= 0.01:
        return "精简增效"
    return "微调"


def main() -> int:
    global BASE, G1, G2
    parser = _supp_argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--agents", required=True)
    parser.add_argument("--radius", required=True)
    options = parser.parse_args()
    BASE, G1, G2 = options.baseline, options.agents, options.radius
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    base, g1, g2 = load(BASE), load(G1), load(G2)
    keys = sorted(set(base) | set(g1) | set(g2))

    lines = []
    n_b1 = n_b2 = n_12 = 0
    bite_g1, bite_g2 = [], []
    cls_counter = Counter()
    type_counter = Counter()
    lines.append("表H' 全市三臂对比（rules_nsga2，%d 组合）" % len(keys))
    lines.append("行数：baseline %d | gen1-agents %d | gen2-radius %d" % (len(base), len(g1), len(g2)))
    lines.append("")
    for k in keys:
        b, a1, a2 = base.get(k), g1.get(k), g2.get(k)
        d_b1 = differs(b, a1)
        d_b2 = differs(b, a2)
        d_12 = differs(a1, a2)
        n_b1 += d_b1
        n_b2 += d_b2
        n_12 += d_12
        if d_b1:
            bite_g1.append(k)
        if d_b2:
            bite_g2.append(k)
        if d_12:
            cls = classify(b, a2)
            cls_counter[cls] += 1
            type_counter[k[1]] += 1
            cov_b = float(b["after_coverage"]) if b else 0.0
            lines.append(
                "[%s] %s/%s: base(n=%s,cov=%.4f) gen1(n=%s,cov=%s) "
                "gen2(n=%s,cov=%.4f,gini=%.4f,vul=%.4f) Δcov=%+.4f R=%s unmet0=%s" % (
                    cls, k[0], k[1],
                    b["n_new"] if b else "-", cov_b,
                    a1["n_new"] if a1 else "-", a1["after_coverage"] if a1 else "-",
                    a2["n_new"] if a2 else "-", float(a2["after_coverage"]) if a2 else 0.0,
                    float(a2["after_gini"]) if a2 else 0.0,
                    float(a2["after_vulnerable"]) if a2 else 0.0,
                    (float(a2["after_coverage"]) - cov_b) if (a2 and b) else 0.0,
                    (a2.get("R_m") if a2 else "-"),
                    (a2.get("unmet_now") if a2 else "-")))

    # gen2 相对 gen1 的增量（干净分层检查）
    kept = [k for k in bite_g1 if k in bite_g2]
    lost = [k for k in bite_g1 if k not in bite_g2]

    import statistics
    dcovs = []
    for k in bite_g2:
        b, a2 = base.get(k), g2.get(k)
        if b and a2:
            dcovs.append(float(a2["after_coverage"]) - float(b["after_coverage"]))
    n_mean = (statistics.mean(int(g2[k]["n_new"]) for k in bite_g2 if k in g2)
              if bite_g2 else 0.0)

    lines.append("")
    lines.append("=== 汇总 ===")
    lines.append("bite vs baseline: gen1-agents %d/%d (%.1f%%) | gen2-radius %d/%d (%.1f%%)" % (
        n_b1, len(keys), 100.0 * n_b1 / max(len(keys), 1),
        n_b2, len(keys), 100.0 * n_b2 / max(len(keys), 1)))
    lines.append("gen2 vs gen1 增量: %d/%d | gen1 咬合在 gen2 保留 %d、丢失 %d" % (
        n_12, len(keys), len(kept), len(lost)))
    if lost:
        lines.append("  丢失清单: %s" % ", ".join("%s/%s" % k for k in lost))
    lines.append("gen2 咬合分类: %s" % ", ".join(
        "%s×%d" % (c, n) for c, n in cls_counter.most_common()))
    lines.append("gen2 咬合按类型: %s" % ", ".join(
        "%s×%d" % (t, n) for t, n in type_counter.most_common()))
    if dcovs:
        lines.append("gen2 咬合 Δcov: mean %+.4f median %+.4f min %+.4f max %+.4f" % (
            statistics.mean(dcovs), statistics.median(dcovs),
            min(dcovs), max(dcovs)))
    lines.append("gen2 咬合 n_new 均值: %.2f" % n_mean)

    Path('experiments/outputs/ego/supplementary/compare_citywide_radius').mkdir(parents=True, exist_ok=True)
    with open("experiments/outputs/ego/supplementary/compare_citywide_radius/gen2_radius_citywide_compare.txt", "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print("\n".join(lines), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
