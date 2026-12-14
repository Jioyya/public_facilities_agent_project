"""重出诊断类图件（fig01×4 / fig05 / fig09 / fig10 / fig11）——正式跑批数据。

用法：python scripts/oneoff_maintenance/regen_diag_figures.py [--diag-dir <run>/diagnosis] [--out <dir>]
产物默认写入 config.OUTPUT_DIR/figures，随后复制到成果包 03 分册。
只读 DB 边界 + 只读 CSV，不写任何库表。
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TYPES = ["幼儿园", "小学", "中学", "基层医疗卫生机构"]


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    ap = argparse.ArgumentParser()
    ap.add_argument("--diag-dir", default="experiments/run_20261115_baseline/diagnosis")
    ap.add_argument("--out", default="deliverables/结题_202612/03_专题图件")
    ap.add_argument("--no-copy", action="store_true")
    args = ap.parse_args()

    from synplan import config
    from synplan.db.postgis_client import PostGISClient
    from synplan.reporting import thematic_maps as tm

    diag_dir = Path(args.diag_dir)
    if not diag_dir.exists():
        print("diag dir missing:", diag_dir)
        return 1

    tm.setup_style()
    client = PostGISClient()
    made = []
    try:
        gdf = client.gdf("SELECT district_name, geom FROM data.data_boundaries")
        made += tm.coverage_maps(gdf, diag_dir, TYPES)
        made.append(tm.cdi_map(gdf, diag_dir))
        made.append(tm.scale_compliance_map(gdf, diag_dir))
    finally:
        client.close()

    made.append(tm.severity_histogram(diag_dir, TYPES))
    made.append(tm.lorenz_curves(diag_dir, TYPES))

    print("generated %d figures -> %s" % (len(made), config.OUTPUT_DIR / "figures"))
    if not args.no_copy:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        for p in made:
            shutil.copy2(p, out / p.name)
            print("  copied", p.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
