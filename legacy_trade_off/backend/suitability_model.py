"""P2b 规则驱动适宜性评价（PLAN.md §P2）。

输出结构：准入状态 / 因子原值 / 标准化得分 / 总分 / 命中规则 / 缺失条件 / 数据版本。

关键纪律：
- **硬规则决定准入**（fail / pass），软评分只在准入通过者间比较；
- 评分公式有界：S(p) = Σ_k α_k·z_k(p)，α_k ≥ 0 且 Σα_k = 1（替代"100+加减分截断"）；
- 因子方向、归一化区间、评分曲线在任务启动时固定（SuitabilityConfig）；
- **空规则集 / 因子缺失 → 返回"未完成规则评价"（total=None），不产出伪分数**；
- 每个候选的排除/扣分归因 rule_id（hit_rules）；
- 不设悄悄绕过硬规则的逃生开关。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

SUITABILITY_VERSION = "v1-bounded"

# 软评分权重的版本化默认值（研究/偏好配置，非政策规则——不进 bindings 编译体系）。
# 仅收录有真实数据源的因子（见 FACTOR_CATALOG_IDS 与 collect_factor_values 的提取范围）；
# 任务可用 task_config["suitability_factors"] / task_config["suitability_weights"] 显式覆盖。
SUITABILITY_WEIGHTS_VERSION = "v1"
SUITABILITY_SCORING_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "factors": {
        "slope_mean_deg": {"direction": "lower_better", "min": 0.0, "max": 15.0},
        "road_int_density_per_km2": {"direction": "higher_better", "min": 0.0, "max": 50.0},
        "dist_transit_m": {"direction": "lower_better", "min": 0.0, "max": 2000.0},
    },
    "weights": {
        "slope_mean_deg": 0.4,
        "road_int_density_per_km2": 0.3,
        "dist_transit_m": 0.3,
    },
}

# 因子 id → (目录 factor_id, 数据版本字段)——版本随 factor_catalog 变化
FACTOR_CATALOG_IDS = {
    "land_type": "clcd_landuse",
    "slope_mean_deg": "dem_slope",
    "slope_p95_deg": "dem_slope",
    "slope_max_deg": "dem_slope",
    "road_int_density_per_km2": "road_intersection_density",
    "dist_transit_m": "poi_livability",
    "dist_market_m": "poi_livability",
    "dist_education_m": "poi_livability",
    "dist_catering_m": "poi_livability",
}


class SuitabilityConfigError(ValueError):
    """适宜性配置不完整或非法——fail-fast，不猜测。"""


@dataclass
class SuitabilityConfig:
    """任务启动时冻结的评分配置（方向/区间/权重）。"""
    # factors[factor_id] = {"direction": "lower_better"|"higher_better", "min": x, "max": y}
    factors: Dict[str, Dict[str, Any]]
    weights: Dict[str, float]
    # 硬规则（准入）：来自已审核的 SUITABILITY_STAGE 绑定，不是本模块拍脑袋
    hard_rules: List[Dict[str, Any]] = field(default_factory=list)

    def normalized_weights(self) -> Dict[str, float]:
        total = sum(self.weights.values())
        if total <= 0:
            raise SuitabilityConfigError("评分权重总和必须 > 0")
        return {k: w / total for k, w in self.weights.items()}


@dataclass
class SuitabilityResult:
    access_state: str                 # pass / fail / pending_verification
    factor_values: Dict[str, Any]     # 因子原值
    scores: Dict[str, float]          # 标准化得分 z_k ∈ [0,1]
    total: Optional[float]            # None = 未完成规则评价
    hit_rules: List[str] = field(default_factory=list)
    missing_conditions: List[str] = field(default_factory=list)
    factor_versions: Dict[str, str] = field(default_factory=dict)


def evaluate_suitability(
    factor_values: Dict[str, Any],
    config: SuitabilityConfig,
    factor_versions: Optional[Dict[str, str]] = None,
) -> SuitabilityResult:
    """纯函数评价：因子原值 + 冻结配置 → SuitabilityResult。

    candidate 只需提供因子原值（提取见 collect_factor_values）；
    硬规则缺因子或规则集为空时如实验收口径返回未完成状态。
    """
    factor_versions = factor_versions or {}
    missing: List[str] = []
    hit_rules: List[str] = []
    access_fail: List[str] = []
    pending: List[str] = []

    # ---- 硬规则准入 ----
    for rule in config.hard_rules:
        metric = rule["metric"]
        if metric not in factor_values or factor_values[metric] is None:
            missing.append(f"{rule['rule_id']}: 因子 {metric} 缺失")
            pending.append(rule["rule_id"])
            continue
        value = factor_values[metric]
        kind = rule.get("kind", "threshold")
        if kind == "exclusion":
            excluded = rule["excluded_types"]
            if str(value) in excluded:
                access_fail.append(rule["rule_id"])
                hit_rules.append(rule["rule_id"])
        else:  # threshold：要求 value ≤ 阈值（坡度等）；requirement_kind=at_least 则反向
            threshold = float(rule["threshold"])
            satisfied = value <= threshold if rule.get("direction", "at_most") == "at_most" \
                else value >= threshold
            hit_rules.append(rule["rule_id"])
            if not satisfied:
                access_fail.append(rule["rule_id"])

    if access_fail:
        return SuitabilityResult(
            access_state="fail",
            factor_values=dict(factor_values),
            scores={},
            total=None,
            hit_rules=hit_rules,
            missing_conditions=missing,
            factor_versions=factor_versions,
        )

    # ---- 无任何评分权重 → 未完成规则评价（不是伪 0 分）----
    if not config.weights:
        return SuitabilityResult(
            access_state="pending_verification",
            factor_values=dict(factor_values),
            scores={},
            total=None,
            hit_rules=hit_rules,
            missing_conditions=missing or ["评分规则集为空：未完成规则评价"],
            factor_versions=factor_versions,
        )

    # ---- 有界软评分 S(p) = Σ α_k z_k，Σα = 1 ----
    alpha = config.normalized_weights()
    scores: Dict[str, float] = {}
    missing_factors: List[str] = []
    for factor_id, spec in config.factors.items():
        if factor_id not in config.weights:
            continue
        if factor_id not in factor_values or factor_values[factor_id] is None:
            missing_factors.append(factor_id)
            continue
        lo, hi = float(spec["min"]), float(spec["max"])
        if hi <= lo:
            raise SuitabilityConfigError(f"因子 {factor_id} 归一化区间非法: [{lo}, {hi}]")
        z = (float(factor_values[factor_id]) - lo) / (hi - lo)
        z = min(1.0, max(0.0, z))
        # (v-lo)/(hi-lo) 天然是 higher_better 方向；lower_better 需翻转
        if spec.get("direction", "lower_better") == "lower_better":
            z = 1.0 - z
        scores[factor_id] = z
    if missing_factors:
        # 缺因子的因子不补零不猜值——整条评价视为未完成
        return SuitabilityResult(
            access_state="pending_verification",
            factor_values=dict(factor_values),
            scores={},
            total=None,
            hit_rules=hit_rules,
            missing_conditions=missing + [f"评分因子缺失: {f}" for f in missing_factors],
            factor_versions=factor_versions,
        )

    total = sum(alpha[f] * scores[f] for f in scores)
    if pending:
        # 硬规则因子缺失时准入未完成——软分再高也不能把准入"洗"成 pass
        #（保留 scores 供诊断，total=None 表示未完成规则评价）
        return SuitabilityResult(
            access_state="pending_verification",
            factor_values=dict(factor_values),
            scores=scores,
            total=None,
            hit_rules=hit_rules,
            missing_conditions=missing,
            factor_versions=factor_versions,
        )
    return SuitabilityResult(
        access_state="pass",
        factor_values=dict(factor_values),
        scores=scores,
        total=float(total),
        hit_rules=hit_rules,
        missing_conditions=missing,
        factor_versions=factor_versions,
    )


# ---------------------------------------------------------------------------
# 因子提取（DB → factor_values）与规则装载
# ---------------------------------------------------------------------------
def collect_factor_values(client, lon: float, lat: float) -> Dict[str, Any]:
    """从 P1 因子表提取候选点原值。因子缺值 → None（上层判未完成，不补零）。"""
    values: Dict[str, Any] = {}
    rows = client.query(
        """
        SELECT
            ST_Value(r.rast, 2, ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s)) AS p95,
            ST_Value(r.rast, 3, ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s)) AS mx,
            ST_Value(r.rast, 1, ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s)) AS mean_v,
            ST_Value(r.rast, 4, ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s)) AS cov
        FROM dem_slope_tiled r
        WHERE ST_Intersects(r.rast, ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s))
        LIMIT 1
        """,
        (lon, lat, 990001) * 4 + (lon, lat, 990001),
    )
    if rows and rows[0]["mean_v"] is not None:
        values["slope_mean_deg"] = float(rows[0]["mean_v"])
        values["slope_p95_deg"] = float(rows[0]["p95"]) if rows[0]["p95"] is not None else None
        values["slope_max_deg"] = float(rows[0]["mx"]) if rows[0]["mx"] is not None else None
    else:
        values["slope_mean_deg"] = values["slope_p95_deg"] = values["slope_max_deg"] = None

    rows = client.query(
        """
        SELECT ST_Value(r.rast, 1, ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s)) AS d
        FROM road_intersection_density_tiled r
        WHERE ST_Intersects(r.rast, ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s))
        LIMIT 1
        """,
        (lon, lat, 990001, lon, lat, 990001),
    )
    values["road_int_density_per_km2"] = (
        float(rows[0]["d"]) if rows and rows[0]["d"] is not None else None
    )

    for cls in ("transit", "market", "education", "catering"):
        rows = client.query(
            """
            SELECT ST_Distance(p.geom::geography, pt.pt::geography) AS dist_m
            FROM data_poi p,
                 (SELECT ST_SetSRID(ST_MakePoint(%s, %s), 4326) AS pt) pt
            WHERE p.poi_class = %s
            ORDER BY p.geom <-> pt.pt
            LIMIT 1
            """,
            (lon, lat, cls),
        )
        values[f"dist_{cls}_m"] = (
            round(float(rows[0]["dist_m"]), 1) if rows and rows[0]["dist_m"] is not None else None
        )

    rows = client.query(
        """
        SELECT (vc).value::int AS land_code
        FROM (
            SELECT ST_ValueCount(ST_Clip(ST_Union(rast),
                ST_Buffer(ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 4326), 990001), 50),
                true), 2) AS vc
            FROM data_landuse_raster_tiled
            WHERE ST_Intersects(rast, ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 4326), 990001))
        ) t
        ORDER BY (vc).count DESC
        LIMIT 1
        """,
        (lon, lat, lon, lat),
    )
    values["land_type"] = str(rows[0]["land_code"]) if rows and rows[0]["land_code"] is not None else None
    return values


_BATCH_SIZE = 500


def collect_factor_values_batch(client, cells: List[Any]) -> Dict[Any, Dict[str, Any]]:
    """批量因子提取：一次少量 SQL 取一批格点的坡度/路网密度/POI 距离/地类原值。

    cells：带 cell_id/lon/lat 属性（或同键 dict）的格网对象列表，内部按 _BATCH_SIZE 分批；
    返回 {cell_id: factor_values}，因子缺值 → None（上层判未完成，不补零）。
    SQL 沿用 spatial_engine._nearest_poi_distances_m 的 unnest + CROSS JOIN LATERAL
    批量 KNN 模式，避免逐格查询；逐点版 collect_factor_values 仅保留为单点核验路径。
    """
    def _cell_fields(c: Any) -> tuple:
        if isinstance(c, dict):
            return c["cell_id"], float(c["lon"]), float(c["lat"])
        return c.cell_id, float(c.lon), float(c.lat)

    result: Dict[Any, Dict[str, Any]] = {}
    items = [_cell_fields(c) for c in cells or []]
    for start in range(0, len(items), _BATCH_SIZE):
        batch = items[start:start + _BATCH_SIZE]
        ids = [b[0] for b in batch]
        lons = [b[1] for b in batch]
        lats = [b[2] for b in batch]
        values: Dict[Any, Dict[str, Any]] = {
            cid: {
                "slope_mean_deg": None, "slope_p95_deg": None, "slope_max_deg": None,
                "road_int_density_per_km2": None,
                "dist_transit_m": None, "dist_market_m": None,
                "dist_education_m": None, "dist_catering_m": None,
                "land_type": None,
            }
            for cid in ids
        }

        # 坡度（dem_slope_tiled 波段：1=mean, 2=p95, 3=max）
        rows = client.query(
            """
            WITH pts AS (
                SELECT unnest(%(ids)s) AS cell_id,
                       unnest(%(lons)s) AS lon,
                       unnest(%(lats)s) AS lat
            )
            SELECT pts.cell_id,
                   ST_Value(r.rast, 1, ST_Transform(ST_SetSRID(ST_MakePoint(pts.lon, pts.lat), 4326), 990001)) AS mean_v,
                   ST_Value(r.rast, 2, ST_Transform(ST_SetSRID(ST_MakePoint(pts.lon, pts.lat), 4326), 990001)) AS p95,
                   ST_Value(r.rast, 3, ST_Transform(ST_SetSRID(ST_MakePoint(pts.lon, pts.lat), 4326), 990001)) AS mx
            FROM pts
            JOIN dem_slope_tiled r
              ON ST_Intersects(r.rast, ST_Transform(ST_SetSRID(ST_MakePoint(pts.lon, pts.lat), 4326), 990001))
            """,
            {"ids": ids, "lons": lons, "lats": lats},
        )
        for r in rows or []:
            if r.get("mean_v") is not None:
                values[r["cell_id"]]["slope_mean_deg"] = float(r["mean_v"])
                values[r["cell_id"]]["slope_p95_deg"] = (
                    float(r["p95"]) if r.get("p95") is not None else None
                )
                values[r["cell_id"]]["slope_max_deg"] = (
                    float(r["mx"]) if r.get("mx") is not None else None
                )

        # 路网交叉口密度
        rows = client.query(
            """
            WITH pts AS (
                SELECT unnest(%(ids)s) AS cell_id,
                       unnest(%(lons)s) AS lon,
                       unnest(%(lats)s) AS lat
            )
            SELECT pts.cell_id,
                   ST_Value(r.rast, 1, ST_Transform(ST_SetSRID(ST_MakePoint(pts.lon, pts.lat), 4326), 990001)) AS d
            FROM pts
            JOIN road_intersection_density_tiled r
              ON ST_Intersects(r.rast, ST_Transform(ST_SetSRID(ST_MakePoint(pts.lon, pts.lat), 4326), 990001))
            """,
            {"ids": ids, "lons": lons, "lats": lats},
        )
        for r in rows or []:
            if r.get("d") is not None:
                values[r["cell_id"]]["road_int_density_per_km2"] = float(r["d"])

        # POI 最近距离（4 类，各一次批量 KNN）
        for cls in ("transit", "market", "education", "catering"):
            rows = client.query(
                """
                WITH pts AS (
                    SELECT unnest(%(ids)s) AS cell_id,
                           unnest(%(lons)s) AS lon,
                           unnest(%(lats)s) AS lat
                )
                SELECT pts.cell_id,
                       ST_Distance(p.geom::geography,
                                   ST_SetSRID(ST_MakePoint(pts.lon, pts.lat), 4326)::geography) AS dist_m
                FROM pts
                CROSS JOIN LATERAL (
                    SELECT p.geom
                    FROM data_poi p
                    WHERE p.poi_class = %(cls)s
                    ORDER BY p.geom <-> ST_SetSRID(ST_MakePoint(pts.lon, pts.lat), 4326)
                    LIMIT 1
                ) poi
                """,
                {"ids": ids, "lons": lons, "lats": lats, "cls": cls},
            )
            for r in rows or []:
                if r.get("dist_m") is not None:
                    values[r["cell_id"]][f"dist_{cls}_m"] = round(float(r["dist_m"]), 1)

        # 主导地类（50m 缓冲内 ST_ValueCount 众数，与逐点版口径一致）
        rows = client.query(
            """
            WITH pts AS (
                SELECT unnest(%(ids)s) AS cell_id,
                       unnest(%(lons)s) AS lon,
                       unnest(%(lats)s) AS lat
            )
            SELECT pts.cell_id, lc.land_code
            FROM pts
            CROSS JOIN LATERAL (
                SELECT (vc).value::int AS land_code
                FROM (
                    SELECT ST_ValueCount(ST_Clip(ST_Union(rast),
                        ST_Buffer(ST_Transform(ST_SetSRID(ST_MakePoint(pts.lon, pts.lat), 4326), 990001), 50),
                        true), 2) AS vc
                    FROM data_landuse_raster_tiled
                    WHERE ST_Intersects(rast, ST_Transform(ST_SetSRID(ST_MakePoint(pts.lon, pts.lat), 4326), 990001))
                ) t
                ORDER BY (vc).count DESC
                LIMIT 1
            ) lc
            """,
            {"ids": ids, "lons": lons, "lats": lats},
        )
        for r in rows or []:
            if r.get("land_code") is not None:
                values[r["cell_id"]]["land_type"] = str(r["land_code"])

        result.update(values)
    return result


def load_suitability_config(client, task_config: Optional[Dict[str, Any]] = None) -> SuitabilityConfig:
    """从已审核的 SUITABILITY_STAGE 绑定装载硬规则；软评分权重来自版本化默认（可被任务覆盖）。

    - 硬规则：查询 rules_runtime_bindings（列名与建表 sql/rule_schema.sql 对齐）；
    - factors/weights：SUITABILITY_SCORING_DEFAULTS（研究与偏好配置，不是政策规则，
      不从 bindings 推导），task_config 键 suitability_factors / suitability_weights 可覆盖；
    - 无适用硬规则或权重为空 → evaluate_suitability 将返回"未完成规则评价"。
    """
    # New reviewed rule store.  The old table remains a reproducibility
    # fallback; identical rule IDs are de-duplicated below.
    policy_rows = []
    try:
        ready = client.query(
            "SELECT to_regclass('policy_rules.runtime_bindings') IS NOT NULL AS ok")
        if ready and ready[0].get("ok"):
            policy_rows = client.query(
                """
                SELECT b.runtime_metric AS metric, b.compiled_arguments,
                       v.severity, b.binding_id AS rule_id
                FROM policy_rules.runtime_bindings b
                JOIN policy_rules.rule_versions v
                  ON v.rule_version_id = b.rule_version_id
                JOIN policy_rules.rules r ON r.rule_id = v.rule_id
                WHERE b.consumer_stage = 'suitability_access'
                  AND b.binding_status = 'runtime_bound' AND b.active AND r.active
                """
            )
    except Exception:
        policy_rows = []
    rows = client.query(
        """
        SELECT runtime_metric_name AS metric, compiled_requirement_expr AS requirement_expr,
               severity, source_rule_id AS rule_id
        FROM rules_runtime_bindings
        WHERE consumer_stage = %s AND binding_status = 'runtime_bound' AND active = TRUE
        """,
        ("suitability_access",),
    )
    hard_rules: List[Dict[str, Any]] = []
    for row in rows or []:
        metric = row.get("metric") or ""
        expr = row.get("requirement_expr") or ""
        if metric == "land_type":
            # 约定 requirement_expr 为禁建 land_code 列表，如 "2,5,9"（森林/水体/湿地）
            excluded = [t.strip() for t in expr.strip("()[] ").split(",") if t.strip()]
            if excluded:
                hard_rules.append({
                    "rule_id": row["rule_id"], "metric": "land_type",
                    "kind": "exclusion", "excluded_types": excluded,
                })
        else:
            from trade_off.legacy_four_agent.shared.common.param_registry import _parse_interval_upper
            threshold = _parse_interval_upper(expr)
            if threshold is not None:
                hard_rules.append({
                    "rule_id": row["rule_id"], "metric": metric,
                    "kind": "threshold", "threshold": threshold, "direction": "at_most",
                })

    for row in policy_rows or []:
        args = dict(row.get("compiled_arguments") or {})
        metric = str(row.get("metric") or "")
        value = args.get("value")
        if metric in {"land_type", "land_type_exclusion"}:
            excluded = value if isinstance(value, list) else [value]
            excluded = [str(item) for item in excluded if item not in (None, "")]
            if excluded:
                hard_rules.append({"rule_id": row["rule_id"], "metric": "land_type",
                                   "kind": "exclusion", "excluded_types": excluded})
        elif value is not None:
            direction = "at_least" if str(args.get("operator") or "") in {">", ">="} else "at_most"
            hard_rules.append({"rule_id": row["rule_id"], "metric": metric,
                               "kind": "threshold", "threshold": float(value),
                               "direction": direction})

    unique_rules = {}
    for rule in hard_rules:
        unique_rules[(rule.get("rule_id"), rule.get("metric"))] = rule
    hard_rules = list(unique_rules.values())

    # 软评分权重：版本化默认 + 任务显式覆盖（沿用参数解析层 task_config 覆盖风格）
    import copy
    defaults = copy.deepcopy(SUITABILITY_SCORING_DEFAULTS)
    factors = defaults["factors"]
    weights = defaults["weights"]
    if task_config:
        override_factors = task_config.get("suitability_factors")
        if isinstance(override_factors, dict) and override_factors:
            factors = override_factors
        override_weights = task_config.get("suitability_weights")
        if isinstance(override_weights, dict) and override_weights:
            weights = override_weights
    return SuitabilityConfig(factors=factors, weights=weights, hard_rules=hard_rules)
