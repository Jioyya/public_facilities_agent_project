"""千人指标合格街道池与街道新增上限（2026-11-26 市域限额实验）。

规模语义与诊断规模维同源（engine 规模维基数修复后一致）：
- 小学：K_s = min(上限, max(0, ceil((常住×座/千人 − 校数×席位)/席位)))
  座/千人取规则库 capacity_population_ratio（NRM-CPR-*，denominator=service_population），
  席位取 EDU_SEATS_PER_FACILITY（小学 24班×45人=1080，方法学假设需披露）。
  K_s≥1 → 合格池（市级择优只允许从池内街道选点）；K_s=0 → "规模达标·本期不建"。
- 医疗：规模上限口径（10万人/处）全市现状已超额，补点池不按规模门控，
  改按**站/村室盲区语义**门控：街道存在覆盖盲区（诊断覆盖率<100%）即入池；
  中心缺位街道另列"中心空白清单"（转型/延伸/新建另行论证，不进补点池）。

仅 SYNPLAN_N_NEW_CAP_MODE=policy 时被消费；fixed8 模式下本模块不被调用。
"""
from __future__ import annotations

import math


def street_policy_cap(std, diag: dict, facility_type: str,
                      total_pop: float | None = None) -> dict:
    """返回 {cap, in_pool, audit}。std=load_standards 结果；diag=诊断行 dict。

    audit 逐字段留痕（人口、供给数、需求席、缺口席、K_s、门控依据），
    供 runner 状态行与案例叙事直接引用。
    """
    from .. import config

    domain = config.FACILITY_TYPES[facility_type]["domain"]
    pop = float(total_pop if total_pop is not None
                else (diag.get("total_pop") or 0.0))
    if domain == "edu":
        ratio_per_1000 = (std.capacity_per_1000.value
                          if std.capacity_per_1000 else 0.0)
        seats = float(config.EDU_SEATS_PER_FACILITY.get(facility_type, 1000))
        n_local = int(diag.get("facility_count") or 0)
        required_seats = pop * ratio_per_1000 / 1000.0
        actual_seats = n_local * seats
        deficit = max(0.0, required_seats - actual_seats)
        ks = min(config.POLICY_CAP_MAX,
                 max(0, math.ceil(deficit / seats))) if seats > 0 else 0
        audit = {
            "gate": "edu_scale_pool",
            "street_name": diag.get("street_name"),
            "service_population": pop,
            "ratio_per_1000": ratio_per_1000,
            "ratio_source": (std.capacity_per_1000.provenance()
                             if std.capacity_per_1000 else "无锚点"),
            "n_local_facilities": n_local,
            "seats_per_facility_assumed": seats,
            "required_seats": round(required_seats, 1),
            "actual_seats_assumed": actual_seats,
            "deficit_seats": round(deficit, 1),
            "ks": ks,
            "capacity_assumption": "method_default（库内实测学位列全空，需披露）",
            "in_pool": ks > 0,
        }
        return {"cap": ks, "in_pool": ks > 0, "audit": audit}
    # 医疗：站/村室盲区门控
    coverage = float(diag.get("coverage_rate") or 0.0)
    in_pool = coverage < 1.0 - 1e-9
    audit = {
        "gate": "medical_blindzone_pool",
        "street_name": diag.get("street_name"),
        "service_population": pop,
        "coverage_rate": coverage,
        "scale_note": "规模上限口径（10万人/处）全市现状已超额，补点池按站/村室盲区语义门控",
        "center_absence_check": "待医疗供给分型落地后单列中心空白清单",
        "in_pool": in_pool,
    }
    return {"cap": (config.POLICY_CAP_MAX if in_pool else 0),
            "in_pool": in_pool, "audit": audit}


def citywide_scale_quota(gates: list[dict]) -> dict:
    """全市层数量约束：各街道自身千人指标核算的汇总（Σ K_s），逐处可溯源。

    gates = street_policy_cap(...).audit 列表（edu 语义）。
    返回 {quota, per_street: {街道: ks}, deficits: {街道: 缺口席}}。
    医疗（盲区门控行）不计入规模总量（其补点数量由盲区+间距自然决定，无规则数量锚点）。
    """
    total = 0
    per_street: dict[str, int] = {}
    deficits: dict[str, float] = {}
    for g in gates:
        if g.get("gate") != "edu_scale_pool":
            continue
        ks = int(g.get("ks") or 0)
        if ks > 0:
            per_street[g.get("street_name", "")] = ks
            deficits[g.get("street_name", "")] = float(g.get("deficit_seats") or 0.0)
            total += ks
    return {"quota": total, "per_street": per_street, "deficits": deficits}
