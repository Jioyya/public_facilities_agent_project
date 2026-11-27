# -*- coding: utf-8 -*-
"""批量生成第六章多场景案例街道的四联点位演变图(复用 export_chapter6 的成图函数)。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import export_chapter6 as ex
from synplan import config
from synplan.db.postgis_client import PostGISClient
from synplan.reporting.cartography import MAP_CRS, set_map_fonts

JOBS = [
    dict(facility="小学",
         pass_a=Path(r"E:\公共服务设施布局优化项目\project\outputs\experiments\wuhan-formal-a-pilot\PassA"),
         streets=["沌口街道", "武东街道", "关山街道", "百步亭花园", "新洲原种场", "安山街道"]),
    dict(facility="基层医疗卫生机构",
         pass_a=Path(r"E:\公共服务设施布局优化项目\project\outputs\experiments\wuhan-formal-a-med\PassA"),
         streets=["慈惠街道", "新洲原种场", "百步亭花园", "安山街道"]),
]
PASS_B = Path(r"E:\公共服务设施布局优化项目\project\outputs\experiments\wuhan-formal-v1\PassB")
OUTROOT = Path(r"E:\公共服务设施布局优化项目\project\outputs\chapter6_twofacility\case_maps")
ROOT_OUT = Path(r"E:\公共服务设施布局优化项目\project\outputs\chapter6_twofacility")

BOUND_SQL = ("SELECT district_name AS street_name, district_code AS street_code, "
             "county_name AS county, geom FROM data.data_boundaries")


def unpack(value):
    return ex.unpack(value)


def main():
    set_map_fonts()
    plt.rcParams.update({"font.family": ["SimSun"], "mathtext.fontset": "custom",
                         "mathtext.rm": "SimSun", "mathtext.it": "SimSun",
                         "mathtext.bf": "SimSun", "mathtext.cal": "SimSun"})
    with PostGISClient() as client:
        for job in JOBS:
            facility = job["facility"]
            manifests, statuses, rounds, final, methods, audits = ex.load_panel(
                job["pass_a"], PASS_B, facility)
            boundaries = client.gdf(BOUND_SQL)
            boundaries = boundaries[boundaries.street_name.isin(job["streets"])].to_crs(MAP_CRS)
            boundaries["street_code"] = boundaries.street_code.replace(
                r"^\s*$", None, regex=True)
            for street in job["streets"]:
                if street == "安山街道":
                    out = ROOT_OUT / ("primary" if facility == "小学" else "medical")
                else:
                    out = OUTROOT / facility / street
                out.mkdir(parents=True, exist_ok=True)
                a2 = methods[street, "A2"]
                common = unpack(a2.get("constraints_json"))
                values = {street: {}}
                for code in (*ex.ARMS, *ex.ROUNDS):
                    phase = "B" if code in ("A0", "A1", "A2") else "A"
                    row = (methods.get((street, code)) if phase == "B" else
                           final.get(street) if code == "A3" else
                           rounds.get((street, code)))
                    row = row or {}
                    metric = ex.metric_values(row, phase, common)
                    basis = ((ex.unpack(row.get("audit_json")) or {}).get("metric_basis")
                             if phase == "B"
                             else audits.get(street, {}).get("audit", {}).get("metric_basis"))
                    if basis == "network" and row.get("status") == "ok":
                        values[street][code] = metric
                case_rounds = {r: rounds[street, r] for r in ex.ROUNDS}
                basemap = ex.case_outputs(out, client, boundaries, facility, street,
                                          a2, case_rounds, final[street],
                                          audits[street]["audit"], values[street])
                print(f"[done] {facility} {street} 底图 {basemap}")


if __name__ == "__main__":
    main()
