"""Three-arm compare: baseline vs gen1-agents vs gen2-radius (CSV only, read-only)."""

# Migrated 2026-12-15: keep supplemental outputs outside retired project/outputs.
import os as _supp_os
import sys as _supp_sys
import argparse as _supp_argparse
from pathlib import Path as _SuppPath
_supp_root = _SuppPath(__file__).resolve().parents[2]
_supp_output = _supp_root / 'experiments/outputs/ego/supplementary/compare_radius_panel'
_supp_os.environ["SYNPLAN_OUTPUT_DIR"] = str(_supp_output)
if "--help" not in _supp_sys.argv and "-h" not in _supp_sys.argv:
    _supp_output.mkdir(parents=True, exist_ok=True)
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def load(path, method_filter=None):
    rows = {}
    with open(path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if method_filter and r.get("method") != method_filter:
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


def main() -> int:
    parser = _supp_argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--agents", required=True)
    parser.add_argument("--radius", required=True)
    options = parser.parse_args()
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    base = load(options.baseline, "rules_nsga2")
    g1 = load(options.agents)
    g2 = load(options.radius)

    lines = []
    n_bg = n_br = n_gr = 0
    bite_g1, bite_r_new, bite_r_flip = [], [], []
    for k in sorted(g2):
        b, a1, a2 = base.get(k), g1.get(k), g2[k]
        d_g1 = differs(b, a1)
        d_r_base = differs(b, a2)
        d_r_g1 = differs(a1, a2)
        n_bg += d_g1
        n_br += d_r_base
        n_gr += d_r_g1
        if d_g1:
            bite_g1.append(k)
        if d_r_g1 and not d_g1:
            bite_r_new.append(k)
        elif d_r_g1 and d_g1:
            bite_r_flip.append(k)
        if d_r_g1:
            lines.append(
                "%s/%s: base(n=%s,cov=%s) gen1(n=%s,cov=%s) gen2(n=%s,cov=%s,gini=%s) R=%s unmet0=%s bound=%s" % (
                    k[0], k[1], b["n_new"] if b else "?", b["after_coverage"] if b else "?",
                    a1["n_new"], a1["after_coverage"],
                    a2["n_new"], a2["after_coverage"], a2["after_gini"],
                    a2.get("R_m"), a2.get("unmet_now"), a2.get("max_unmet_radius")))

    lines.append("")
    lines.append("bite vs baseline:  gen1-agents %d/%d | gen2-radius %d/%d" % (n_bg, len(g2), n_br, len(g2)))
    lines.append("gen2 vs gen1 (radius incremental): %d/%d" % (n_gr, len(g2)))
    lines.append("  new bites (gen1 flat): %s" % ", ".join("%s/%s" % k for k in bite_r_new))
    lines.append("  kept/changed bites:    %s" % ", ".join("%s/%s" % k for k in bite_r_flip))
    lines.append("gen1 bites: %s" % ", ".join("%s/%s" % k for k in bite_g1))

    Path('experiments/outputs/ego/supplementary/compare_radius_panel').mkdir(parents=True, exist_ok=True)
    with open("experiments/outputs/ego/supplementary/compare_radius_panel/gen2_radius_compare.txt", "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print("\n".join(lines), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
