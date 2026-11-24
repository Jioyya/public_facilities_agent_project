"""候选点生态/文化空间筛查。硬排除仅消费已核验且有规则绑定的空间记录。"""
from __future__ import annotations

import json

from .. import config


def project_bottomline_id(category: str, geom_type: str, attrs: dict | None) -> str | None:
    """项目级底线规则：自然保护地核心保护区面相交即排除。

    这是项目约束，不冒充法规条款；2020 功能分区数据仍需在成果中披露年份。
    点要素、一般控制区及生态功能区不由此规则硬排除。
    """
    if (category == "protected_area_function_zone"
            and geom_type in {"Polygon", "MultiPolygon"}
            and str((attrs or {}).get("ZRGNFQ", "")).strip() == "核心保护区"):
        return "PROJECT-BL-PA-CORE-INTERSECTION"
    return None


def screen_candidates(client, candidates: list, *, facility_type: str,
                      point_review_buffer_m: float = 100.0) -> tuple[list, list[dict]]:
    """返回(保留候选, 逐候选审计)。点位缓冲仅作方法学风险提示，不作法律禁建判断。"""
    if not candidates or not client.table_exists("data", "eco_sensitive_features"):
        return candidates, []
    payload = json.dumps([{"idx": i, "lon": float(c.lon), "lat": float(c.lat)}
                          for i, c in enumerate(candidates)])
    type_keys = config.TYPE_RULE_KEYS.get(facility_type, [facility_type])
    rows = client.query("""
        WITH c AS (
            SELECT * FROM jsonb_to_recordset(%s::jsonb)
                AS x(idx integer, lon double precision, lat double precision)
        ), points AS (
            SELECT idx, ST_SetSRID(ST_MakePoint(lon,lat),4326) AS geom FROM c
        )
        SELECT p.idx, f.feature_id, f.source_file, f.feature_name, f.category,
               f.attrs->>'ZRGNFQ' AS protected_zone,
               f.screen_action, f.review_status, f.crs_status, f.matched_rule_id,
               r.rule_id AS executable_hard_rule_id,
               f.geom_type,
               CASE WHEN f.geom_type IN ('Point','MultiPoint')
                    THEN ST_Distance(p.geom::geography,f.geom::geography)
                    ELSE NULL END AS distance_m,
               ST_Intersects(p.geom,f.geom) AS intersects
        FROM points p JOIN data.eco_sensitive_features f
          ON f.geom && ST_Expand(p.geom,
             CASE WHEN f.geom_type IN ('Point','MultiPoint')
                  THEN %s / 111000.0 ELSE 0.000001 END)
         AND (ST_Intersects(p.geom,f.geom)
              OR (f.geom_type IN ('Point','MultiPoint')
                  AND ST_DWithin(p.geom::geography,f.geom::geography,%s)))
        LEFT JOIN knowledge.rules_norm r
          ON r.rule_id=f.matched_rule_id AND r.active=TRUE
         AND r.executable=TRUE AND r.review_status='approved'
         AND r.legal_effect='mandatory' AND r.severity='hard'
         AND ((COALESCE(cardinality(r.type_level3),0)=0
               AND COALESCE(cardinality(r.type_level2),0)=0)
              OR r.type_level3 && %s::text[] OR r.type_level2 && %s::text[])
        WHERE f.review_status <> 'rejected'
          AND (f.crs_status='verified' OR f.screen_action <> 'exclude'
               OR f.geom_type IN ('Point','MultiPoint'))
          AND (f.category NOT IN ('ecological_function_zone') OR ST_Intersects(p.geom,f.geom))
        ORDER BY p.idx, f.feature_id
    """, [payload, float(point_review_buffer_m), float(point_review_buffer_m),
          type_keys, type_keys])
    by_idx: dict[int, list[dict]] = {}
    for row in rows:
        by_idx.setdefault(int(row["idx"]), []).append(dict(row))
    kept, audit = [], []
    for i, candidate in enumerate(candidates):
        hits = by_idx.get(i, [])
        hard = [h for h in hits if h["screen_action"] == "exclude"
                and h["review_status"] == "verified"
                and h["crs_status"] == "verified"
                and h.get("executable_hard_rule_id")]
        project_hard = []
        for h in hits:
            policy_id = project_bottomline_id(
                h.get("category") or "", h.get("geom_type") or "",
                {"ZRGNFQ": h.get("protected_zone")})
            if policy_id and h.get("crs_status") == "verified" and h.get("intersects"):
                h["project_constraint_id"] = policy_id
                h["constraint_basis"] = "project_methodology; not a statutory rule binding"
                project_hard.append(h)
        event = {"candidate_id": candidate.cand_id,
                 "facility_type": facility_type,
                 "decision": "excluded" if hard or project_hard else ("review" if hits else "clear"),
                 "exclusion_basis": ("approved_statutory_rule" if hard else
                                     "project_methodology" if project_hard else None),
                 "project_constraint_ids": sorted({
                     h["project_constraint_id"] for h in project_hard}),
                 "hits": hits,
                 "point_buffer_m_method_default": float(point_review_buffer_m)}
        audit.append(event)
        if not hard and not project_hard:
            kept.append(candidate)
    return kept, audit
