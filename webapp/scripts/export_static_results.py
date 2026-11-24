"""导出正式基线结果为前端静态 JSON（webapp/static_data/）。

数据源：experiments/run_20261115_baseline/（诊断/优化/闭环 CSV）+ PostGIS 选址点。
产出：diagnosis.json / optimization.json / loop.json / kpis.json /
      top_problems.json / new_sites.json / meta.json

重跑正式批后需重新执行本脚本（/about 页标注数据版本）。
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))

from synplan.db.postgis_client import PostGISClient  # noqa: E402

RUN_DIR = PROJECT / "experiments" / "run_20261115_baseline"
OUT_DIR = PROJECT / "webapp" / "frontend" / "public" / "data"
DATA_VERSION = "run_20261115_baseline"


def _round_row(row: dict, digits: int = 4) -> dict:
    out = {}
    for k, v in row.items():
        if isinstance(v, float):
            out[k] = round(v, digits)
        elif isinstance(v, str) and v.replace(".", "", 1).replace("-", "", 1).isdigit():
            # CSV 全是字符串，数值列转数字
            try:
                out[k] = round(float(v), digits)
                if out[k] == int(out[k]) and "time" not in k and "density" not in k:
                    pass  # 保留小数形式，避免语义混淆
            except ValueError:
                out[k] = v
        else:
            out[k] = v
    return out


def _read_csv(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def export_diagnosis() -> dict[str, list]:
    result: dict[str, list] = {}
    for f in sorted(RUN_DIR.glob("diagnosis/street_diagnostics_v2_*.csv")):
        ftype = f.stem.replace("street_diagnostics_v2_", "")
        rows = [_round_row(r) for r in _read_csv(f)]
        result[ftype] = rows
        print(f"diagnosis {ftype}: {len(rows)} rows")
    return result


def export_optimization() -> list[dict]:
    rows = [_round_row(r) for r in _read_csv(RUN_DIR / "optimization/street_optimization_v2.csv")]
    print(f"optimization: {len(rows)} rows")
    return rows


def export_loop() -> list[dict]:
    rows = [_round_row(r) for r in _read_csv(RUN_DIR / "loop/closed_loop_compare.csv")]
    print(f"loop: {len(rows)} rows")
    return rows


def build_kpis(diagnosis: dict[str, list]) -> dict:
    kpis = {}
    for ftype, rows in diagnosis.items():
        n = len(rows)
        cov = [r["coverage_rate"] for r in rows]
        gini = [r["accessibility_gini"] for r in rows]
        cdi = [r["cdi_4d"] for r in rows]
        sev_levels = ["critical", "high", "medium", "low"]
        sev_count = {
            level: sum(1 for r in rows if r.get("severity_overall") == level)
            for level in sev_levels
        }
        kpis[ftype] = {
            "n_streets": n,
            "avg_coverage": round(sum(cov) / n, 4),
            "avg_gini": round(sum(gini) / n, 4),
            "avg_cdi_4d": round(sum(cdi) / n, 4),
            "severity_counts": sev_count,
        }
    return kpis


def build_top_problems(diagnosis: dict[str, list], n: int = 10) -> dict[str, list]:
    result = {}
    for ftype, rows in diagnosis.items():
        top = sorted(rows, key=lambda r: r["cdi_4d"], reverse=True)[:n]
        result[ftype] = [
            {
                "street": r["street_name"],
                "county": r["county"],
                "cdi_4d": r["cdi_4d"],
                "coverage_rate": r["coverage_rate"],
                "accessibility_gini": r["accessibility_gini"],
                "vulnerable_coverage": r["vulnerable_coverage"],
                "severity_overall": r["severity_overall"],
                "primary_dimension": r["primary_dimension"],
            }
            for r in top
        ]
    return result


def export_new_sites() -> list[dict]:
    """选址点（基线）从 PostGIS selected_json 导出（CSV 无坐标列）。"""
    client = PostGISClient()
    rows = client.query(
        "SELECT street_name, facility_type, method, scenario_type, n_new, selected_json "
        "FROM optimization.street_optimization_v2 WHERE selected_json IS NOT NULL"
    )
    out = []
    for r in rows:
        points = [
            {"lon": round(float(p["lon"]), 6), "lat": round(float(p["lat"]), 6),
             "source": p.get("source", "")}
            for p in (r["selected_json"] or [])
        ]
        out.append({
            "street": r["street_name"],
            "facility_type": r["facility_type"],
            "method": r["method"],
            "scenario_type": r["scenario_type"],
            "n_new": r["n_new"],
            "points": points,
        })
    print(f"new_sites: {len(out)} rows, "
          f"{sum(len(x['points']) for x in out)} points")
    return out


def export_meta() -> dict:
    client = PostGISClient()
    rows = client.query(
        "SELECT district_name, county_name FROM data.data_boundaries "
        "ORDER BY county_name, district_name"
    )
    return {
        "data_version": DATA_VERSION,
        "source": "db",
        "streets": [{"street": r["district_name"], "county": r["county_name"]} for r in rows],
    }


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    diagnosis = export_diagnosis()
    optimization = export_optimization()
    loop = export_loop()
    kpis = build_kpis(diagnosis)
    top = build_top_problems(diagnosis)
    sites = export_new_sites()
    meta = export_meta()

    payloads = {
        "diagnosis.json": {"data_version": DATA_VERSION, "types": diagnosis},
        "optimization.json": {"data_version": DATA_VERSION, "rows": optimization},
        "loop.json": {"data_version": DATA_VERSION, "rows": loop},
        "kpis.json": {"data_version": DATA_VERSION, "by_type": kpis},
        "top_problems.json": {"data_version": DATA_VERSION, "by_type": top},
        "new_sites.json": {"data_version": DATA_VERSION, "source": "baseline", "rows": sites},
        "meta.json": meta,
    }
    for name, data in payloads.items():
        (OUT_DIR / name).write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        size_kb = (OUT_DIR / name).stat().st_size / 1024
        print(f"写出 {name}: {size_kb:.0f} KB")


if __name__ == "__main__":
    main()
