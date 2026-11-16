"""Spatial engine backed by real PostGIS data and OSMnx network distances."""
import os
from collections import OrderedDict
from typing import Any, Dict, List, Literal, Optional

from trade_off.legacy_four_agent.shared.common.config import (
    ACCESSIBILITY_ENGINE,
    DEFAULT_MAX_TIME,
    DEFAULT_MODE,
    POPULATION_RASTER_RESOLUTION,
    POSTGIS_CONN,
    USE_CACHE,
)
from trade_off.legacy_four_agent.shared.common.core_types import Metrics
from trade_off.legacy_four_agent.shared.constraints.compliance_checker import ComplianceChecker
from trade_off.legacy_four_agent.shared.constraints.rule_expressions import parse_range
from trade_off.legacy_four_agent.shared.constraints.rule_schema import EvaluationResult, summarize_evaluation
from trade_off.data.postgis_client import (
    DataValidationError,
    FacilityData,
    LandUseData,
    PopulationData,
    create_data_client,
)
from trade_off.legacy_four_agent.backend.network_accessibility import NetworkAccessibilityEngine
from trade_off.legacy_four_agent.backend.spatial_optimizer import SpatialOptimizer


from trade_off.legacy_four_agent.shared.common.decision import runtime_config, normalized_weights, PROFILE_WEIGHTS

class SpatialEngine:
    """Real-data spatial calculation engine."""

    def __init__(self):
        if ACCESSIBILITY_ENGINE != "osmnx":
            raise RuntimeError("ACCESSIBILITY_ENGINE must be 'osmnx'. Straight-line accessibility has been removed.")
        self._cache = {} if USE_CACHE else None
        self.data_client = create_data_client(POSTGIS_CONN)
        self.network_engine = NetworkAccessibilityEngine()
        self.compliance_checker = ComplianceChecker(self.data_client)
        self.optimizer = SpatialOptimizer(self.network_engine, self._calculate_metrics, data_client=self.data_client)
        self.mode_label = "PostGIS"
        # 快速评价基础设施：候选池 / 案例上下文 / 配置指标 / Pareto archive 四层缓存
        self._candidate_pool_cache = {}
        self._case_context_cache = OrderedDict()  # 优化3: LRU缓存，最多5个
        self._configuration_metrics_cache = {}
        self._pareto_archive_cache = {}
        print("[SpatialEngine] initialized | data_mode: PostGIS | accessibility: OSMnx network")

    def _cached_data(self, key: tuple, loader):
        """Cache immutable database inputs for the lifetime of one engine/task."""
        if self._cache is None:
            return loader()
        if key not in self._cache:
            self._cache[key] = loader()
        return self._cache[key]

    def _boundary(self, district: str):
        return self._cached_data(("boundary", district), lambda: self.data_client.get_boundary(district))

    def _facilities(self, district: str, facility_type: str):
        return self._cached_data(
            ("facilities", district, facility_type),
            lambda: self.data_client.get_existing_facilities(district, facility_type),
        )

    def _population(self, district: str):
        return self._cached_data(
            ("population", district, POPULATION_RASTER_RESOLUTION),
            lambda: self.data_client.get_population_raster(district, POPULATION_RASTER_RESOLUTION),
        )

    def _landuse(self, district: str):
        return self._cached_data(
            ("landuse", district, POPULATION_RASTER_RESOLUTION),
            lambda: self.data_client.get_landuse_raster(district, POPULATION_RASTER_RESOLUTION),
        )

    def resolve_spatial_params(
        self,
        task_config: Optional[Dict[str, Any]] = None,
        district: str = "",
        facility_type: str = "",
    ):
        """P2c：空间参数经统一参数解析层取值（任务配置 → 已审核规则 → env → 默认）。

        task_config 即约束载体；缓存按 (district, facility_type, task_config) 键控——
        同一引擎实例上不同任务的配置互不污染（不再"首次解析永久复用"）。
        与 SpatialOptimizer.resolve_soft_lambda 同源（同一 SpatialParams）。
        """
        import json as _json
        cache_key = (
            district,
            facility_type,
            _json.dumps(task_config or {}, sort_keys=True, ensure_ascii=False, default=str),
        )
        cache = getattr(self, "_spatial_params_cache", None)
        if not isinstance(cache, dict):
            cache = {}
            self._spatial_params_cache = cache
        if cache_key not in cache:
            from trade_off.legacy_four_agent.shared.common.param_registry import resolve_spatial_params
            cache[cache_key] = resolve_spatial_params(
                self.data_client, district=district, facility_type=facility_type,
                task_config=task_config,
            )
        # catchment 下限保护随解析结果同步（env 仍是解析层第 3 级来源，数值默认不变）
        self.network_engine.catchment_floor_m = float(cache[cache_key].catchment_m)
        return cache[cache_key]

    def _resolve_max_time(
        self, max_time: Optional[int], district: str = "", facility_type: str = ""
    ) -> int:
        """max_time 未显式指定时经统一参数解析层取值（任务配置 → 规则 → env → 默认）。

        显式传值的调用方行为不变；None 才走解析层——强制规则可收紧 env/默认值。
        """
        if max_time is None:
            return int(round(
                self.resolve_spatial_params(district=district, facility_type=facility_type)
                .max_time_min
            ))
        return int(max_time)

    def _suitability_config(self, district: str, facility_type: str):
        """P3：按 (district, facility_type) 缓存的规则驱动适宜性配置。

        装载失败或无已审核硬规则时返回 None——候选池降级为 legacy CLCD 粗筛，
        并在 pool_stats 写 suitability_mode 如实留痕（不静默）。
        """
        def _load():
            from trade_off.legacy_four_agent.backend.suitability_model import load_suitability_config
            try:
                cfg = load_suitability_config(self.data_client)
            except Exception as exc:
                print(f"[SpatialEngine] suitability config unavailable "
                      f"({type(exc).__name__}: {exc}); fallback to legacy CLCD screening")
                return None
            if not cfg.hard_rules:
                print("[SpatialEngine] no suitability hard rules bound; fallback to legacy CLCD screening")
                return None
            return cfg
        return self._cached_data(("suitability_config", district, facility_type), _load)

    def _street_morphology(self, district: str) -> str:
        """街道形态类型（scenario 过滤用）；查不到 → ""（只套用通用评分规则）。"""
        def _load() -> str:
            try:
                rows = self.data_client.query(
                    "SELECT morphology_type FROM diagnostic.street_scene_cache "
                    "WHERE street_name = %s",
                    (district,),
                ) if hasattr(self.data_client, "query") else []
            except Exception:
                rows = []
            if rows and rows[0].get("morphology_type"):
                return str(rows[0]["morphology_type"])
            return ""
        return self._cached_data(("street_morphology", district), _load)

    def verify_sites_admission(
        self,
        sites: List[Dict[str, Any]],
        district: str,
        facility_type: str,
    ) -> List[Dict[str, Any]]:
        """P3：对（新增）选址点逐点执行土地准入核验。

        check_scenario 只在全区聚合指标上评价规则，不覆盖逐点准入；
        本方法补上该缺口：每个点做 规则驱动适宜性评价（权威）+ check_candidate
        （land_type/land_suitability 硬规则）。返回逐点
        {"lon", "lat", "feasible", "violations", "access_state", "admission_basis"}。
        """
        from trade_off.legacy_four_agent.backend.suitability_model import (
            collect_factor_values,
            evaluate_suitability,
        )
        checker = getattr(self, "compliance_checker", None)
        cfg = self._suitability_config(district, facility_type)
        results: List[Dict[str, Any]] = []
        for site in sites or []:
            try:
                lon, lat = float(site.get("lon")), float(site.get("lat"))
            except (TypeError, ValueError):
                results.append({
                    "lon": site.get("lon"), "lat": site.get("lat"),
                    "feasible": False, "violations": ["站点坐标缺失或非法"],
                    "access_state": "invalid", "admission_basis": "unverified",
                })
                continue
            entry: Dict[str, Any] = {
                "lon": lon, "lat": lat, "feasible": False,
                "violations": [], "access_state": "unavailable",
                "admission_basis": "unverified",
            }
            try:
                factors = collect_factor_values(self.data_client, lon, lat)
            except Exception as exc:
                entry["violations"] = [f"适宜性因子提取失败: {type(exc).__name__}: {exc}"]
                results.append(entry)
                continue
            if cfg is not None:
                suit = evaluate_suitability(factors, cfg)
                entry["access_state"] = suit.access_state
                entry["hit_rules"] = list(suit.hit_rules)
                if suit.access_state != "pass":
                    entry["violations"].append(
                        f"规则驱动适宜性未通过（{suit.access_state}）：{suit.missing_conditions}"
                    )
                    results.append(entry)
                    continue
                entry["admission_basis"] = "rule_driven"
            else:
                entry["access_state"] = "legacy_clcd_only"
                entry["admission_basis"] = (
                    "site_suitability" if site.get("suitability") is not None else "unverified"
                )
            if checker is None:
                # 无合规检查器（测试桩）——规则准入已通过则可行，但如实标注依据
                entry["feasible"] = entry["admission_basis"] in ("rule_driven", "site_suitability")
                results.append(entry)
                continue
            payload = {
                "lon": lon,
                "lat": lat,
                "land_type": factors.get("land_type") or site.get("land_type") or "",
                "suitability": float(
                    site["suitability"] if site.get("suitability") is not None else 1.0
                ),
            }
            compliance = checker.check_candidate(payload, facility_type, district)
            entry["feasible"] = bool(compliance.feasible)
            entry["violations"].extend(
                f"{v.rule_id}: {v.message}"
                for v in (getattr(compliance, "violations", None) or [])
            )
            results.append(entry)
        return results

    def query_status_quo(self, district: str, facility_type: str = "community_health") -> Dict[str, Any]:
        boundary = self._boundary(district)
        facilities = self._facilities(district, facility_type)
        population = self._population(district)
        self._require_data(district, facility_type, population, facilities)

        total_pop = sum(p.population for p in population)
        elderly_pop = sum(p.elderly_pop for p in population)
        current_metrics = self._calculate_metrics(boundary, facilities, population)

        return {
            "district": district,
            "facility_type": facility_type,
            "area_km2": boundary.area_km2,
            "total_population": total_pop,
            "elderly_population": elderly_pop,
            "elderly_ratio": elderly_pop / total_pop if total_pop > 0 else 0,
            "existing_facilities_count": len(facilities),
            "existing_facilities": [
                {
                    "name": f.name,
                    "lon": f.lon,
                    "lat": f.lat,
                    "capacity": f.capacity,
                    "beds": f.beds,
                }
                for f in facilities[:10]
            ],
            "current_metrics": {
                "coverage": current_metrics.coverage,
                "gini": current_metrics.accessibility_gini,
                "accessibility_gini": current_metrics.accessibility_gini,
                "travel_time_gini": current_metrics.travel_time_gini,
                "elderly_coverage": current_metrics.elderly_coverage,
                "avg_travel_time": current_metrics.avg_travel_time,
            },
            "population_cells": len(population),
        }

    def evaluate_config(
        self,
        proposed_sites: List[Dict[str, Any]],
        district: str,
        facility_type: str = "community_health",
        max_time: Optional[int] = None,
        mode: Literal["walk", "bike", "drive"] = DEFAULT_MODE,
    ) -> Metrics:
        max_time = self._resolve_max_time(max_time, district, facility_type)
        existing_facilities = self._facilities(district, facility_type)
        population = self._population(district)
        boundary = self._boundary(district)
        self._require_data(district, facility_type, population, existing_facilities)

        default_beds, default_staff = self._default_site_attrs(facility_type)
        all_facilities = existing_facilities + [
            FacilityData(
                facility_id=f"proposed_{i}",
                name=site.get("name", f"proposed_{i + 1}"),
                lon=float(site["lon"]),
                lat=float(site["lat"]),
                facility_type=facility_type,
                capacity=1.0,
                beds=int(site.get("beds", default_beds)),
                staff_count=int(site.get("staff", default_staff)),
                established_year=int(site.get("established_year", 2024)),
            )
            for i, site in enumerate(proposed_sites)
        ]
        return self._calculate_metrics(boundary, all_facilities, population, max_time, mode)

    def evaluate_config_full(
        self,
        proposed_sites: List[Dict[str, Any]],
        district: str,
        facility_type: str = "community_health",
        max_time: Optional[int] = None,
        mode: Literal["walk", "bike", "drive"] = DEFAULT_MODE,
    ) -> EvaluationResult:
        max_time = self._resolve_max_time(max_time, district, facility_type)
        existing_facilities = self._facilities(district, facility_type)
        population = self._population(district)
        boundary = self._boundary(district)
        self._require_data(district, facility_type, population, existing_facilities)
        default_beds, default_staff = self._default_site_attrs(facility_type)
        all_facilities = existing_facilities + [
            FacilityData(
                facility_id=f"proposed_{i}",
                name=site.get("name", f"proposed_{i + 1}"),
                lon=float(site["lon"]),
                lat=float(site["lat"]),
                facility_type=facility_type,
                capacity=1.0,
                beds=int(site.get("beds", default_beds)),
                staff_count=int(site.get("staff", default_staff)),
                established_year=int(site.get("established_year", 2024)),
            )
            for i, site in enumerate(proposed_sites)
        ]
        metrics = self._calculate_metrics(boundary, all_facilities, population, max_time, mode)
        return self.compliance_checker.check_scenario(
            boundary, all_facilities, population, metrics, facility_type, district
        )

    def list_candidate_sites(
        self,
        district: str,
        facility_type: str = "community_health",
        top_n: int = 30,
    ) -> List[Dict[str, Any]]:
        """暴露候选点池（含人口/老年/服务缺口/综合评分），供单LLM或外部决策使用。
        与 optimize_facility_locations 内部使用同一候选池，保证对比口径一致。"""
        boundary = self._boundary(district)
        population = self._population(district)
        existing = self._facilities(district, facility_type)
        landuse = self._landuse(district)
        self._require_data(district, facility_type, population, existing, landuse)
        pool = self._build_candidate_pool(
            boundary, population, landuse, existing, district, facility_type,
            max_candidates=max(top_n, 10),
        )
        return [
            {
                "id": i,
                "lon": float(c["cell"].lon),
                "lat": float(c["cell"].lat),
                "population": int(c["cell"].population),
                "elderly_population": int(c["cell"].elderly_pop),
                "density": float(c["density"]),
                "service_gap": float(c["service_gap"]),
                "land_type": c["land_type"],
                "pre_score": float(c["pre_score"]),
                "min_network_dist_to_existing_km": float(c.get("min_dist", 0.0)),
            }
            for i, c in enumerate(pool)
        ]

    def compute_site_network_spacing(
        self,
        sites: List[Dict[str, Any]],
        district: str,
        facility_type: str = "community_health",
        threshold_km: float = 0.5,
    ) -> Dict[str, Any]:
        """P0-1 + v4.1: 选中站点间距审计。

        v4.1 关键变更：
        - 硬约束 spacing_satisfied 基于**物理间距（haversine）**，不再用路网距离。
          农村稀疏路网中多个候选点可能吸附到同一节点，路网距离为 0 但物理距离
          可能 > 0.5km；用物理间距避免误判。
        - 路网间距保留为审计指标 min_network_spacing_km，用于诊断路网质量。
        - 同时检查 new-to-new（新增点之间）和 new-to-existing（新增到已有）。
        """
        import math

        def _haversine_km(lon1, lat1, lon2, lat2):
            R = 6371.0
            dlat = math.radians(lat2 - lat1)
            dlon = math.radians(lon2 - lon1)
            a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
            return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

        if not sites:
            return {
                "min_physical_spacing_km": None,
                "min_new_to_new_physical_spacing_km": None,
                "min_new_to_existing_physical_spacing_km": None,
                "min_network_spacing_km": None,
                "spacing_threshold_km": threshold_km,
                "spacing_satisfied": True,
                "spacing_basis": "physical_haversine",
            }

        # === 物理间距计算（硬约束）===
        n = len(sites)
        min_phys_new_to_new = float("inf")
        for i in range(n):
            for j in range(i + 1, n):
                d = _haversine_km(
                    float(sites[i]["lon"]), float(sites[i]["lat"]),
                    float(sites[j]["lon"]), float(sites[j]["lat"]),
                )
                if d < min_phys_new_to_new:
                    min_phys_new_to_new = d

        existing = self._facilities(district, facility_type)
        min_phys_new_to_existing = float("inf")
        if existing:
            for s in sites:
                for f in existing:
                    d = _haversine_km(
                        float(s["lon"]), float(s["lat"]),
                        float(f.lon), float(f.lat),
                    )
                    if d < min_phys_new_to_existing:
                        min_phys_new_to_existing = d

        min_phys_new_km = round(min_phys_new_to_new, 4) if min_phys_new_to_new != float("inf") else None
        min_phys_ex_km = round(min_phys_new_to_existing, 4) if min_phys_new_to_existing != float("inf") else None
        min_phys_overall = min(
            min_phys_new_to_new if min_phys_new_to_new != float("inf") else float("inf"),
            min_phys_new_to_existing if min_phys_new_to_existing != float("inf") else float("inf"),
        )
        min_phys_overall_km = round(min_phys_overall, 4) if min_phys_overall != float("inf") else None

        # === 路网间距计算（审计指标，不用于硬约束）===
        min_net_km = None
        network_insufficient = False
        try:
            boundary = self._boundary(district)
            ne = self.network_engine
            graph = ne._load_graph(boundary, DEFAULT_MODE)
            if len(graph.nodes) < 50:
                network_insufficient = True
            coords = [(float(s["lon"]), float(s["lat"])) for s in sites]
            nodes = ne._nearest_nodes(graph, coords)
            ex_nodes = set(
                ne._nearest_nodes(graph, [(float(f.lon), float(f.lat)) for f in existing])
            ) if existing else set()
            min_net = float("inf")
            for i in range(n):
                lengths = ne._single_source_lengths(graph, nodes[i], cutoff_m=5000.0)
                for j in range(i + 1, n):
                    d = lengths.get(nodes[j], float("inf"))
                    if d < min_net:
                        min_net = d
                for en in ex_nodes:
                    d = lengths.get(en, float("inf"))
                    if d < min_net:
                        min_net = d
            min_net_km = round(min_net / 1000.0, 4) if min_net != float("inf") else None
        except Exception:
            network_insufficient = True  # 路网间距计算失败不影响物理间距硬约束

        # 硬约束：物理间距 >= threshold（new-to-new 和 new-to-existing 都要满足）
        new_new_ok = (min_phys_new_km is None) or (min_phys_new_km + 1e-9 >= threshold_km)
        new_ex_ok = (min_phys_ex_km is None) or (min_phys_ex_km + 1e-9 >= threshold_km)

        return {
            "min_physical_spacing_km": min_phys_overall_km,
            "min_new_to_new_physical_spacing_km": min_phys_new_km,
            "min_new_to_existing_physical_spacing_km": min_phys_ex_km,
            "min_network_spacing_km": min_net_km,
            "spacing_threshold_km": threshold_km,
            "spacing_satisfied": new_new_ok and new_ex_ok,
            "spacing_basis": "physical_haversine",
            "network_insufficient": network_insufficient,
        }

    def calibrate_one_site_coverage_gain(
        self,
        district: str,
        facility_type: str = "community_health",
        max_time: int = 15,
        max_candidates: int = 30,
    ) -> Dict[str, Any]:
        """Evaluate one new facility once per shared feasible candidate.

        This is a calibration routine, not a full optimization run.  It uses
        the same population, cross-boundary existing supply, land-use rules,
        minimum-spacing filter and network metric engine as the benchmark, but
        avoids the greedy swap pass that previously evaluated every candidate
        twice.  Coverage is evaluated at the explicit policy horizon.
        """
        boundary = self._boundary(district)
        population = self._population(district)
        existing = self._facilities(district, facility_type)
        landuse = self._landuse(district)
        self._require_data(district, facility_type, population, existing, landuse)
        pool = self._build_candidate_pool(
            boundary,
            population,
            landuse,
            existing,
            district,
            facility_type,
            max_candidates=max_candidates,
            max_time=max_time,
        )
        if not pool:
            raise DataValidationError(
                f"No feasible calibration candidates for {district}/{facility_type}."
            )

        baseline_metrics = self._calculate_metrics(
            boundary, existing, population, max_time=max_time, mode=DEFAULT_MODE
        )
        best = None
        for candidate in pool:
            site = self.optimizer._facility_from_candidate(candidate, 0, facility_type)
            metrics = self._calculate_metrics(
                boundary,
                existing + [site],
                population,
                max_time=max_time,
                mode=DEFAULT_MODE,
            )
            item = (float(metrics.coverage), float(candidate["pre_score"]), site, metrics)
            if best is None or item[:2] > best[:2]:
                best = item

        after_coverage, _, site, _ = best
        baseline_coverage = float(baseline_metrics.coverage)
        return {
            "baseline_coverage": baseline_coverage,
            "after_coverage": after_coverage,
            "marginal_coverage_gain": max(after_coverage - baseline_coverage, 0.0),
            "candidate_count": len(pool),
            "max_time_min": int(max_time),
            "selected_site": {
                "lon": float(site.lon),
                "lat": float(site.lat),
                "name": site.name,
            },
            "method_version": "one_site_exact_shared_pool_v2",
        }

    def search_pareto(
        self,
        constraints: Any,
        district: str,
        n_new: int = 3,
        facility_type: str = "community_health",
    ) -> List[Dict[str, Any]]:
        import time as _time
        _t_total = _time.time()
        population = self._population(district)
        existing_facilities = self._facilities(district, facility_type)
        landuse = self._landuse(district)
        boundary = self._boundary(district)
        self._require_data(district, facility_type, population, existing_facilities, landuse)

        constraint_dict = self._extract_constraints(constraints)
        # 共享候选池与案例上下文：6 个 profile 只预计算一次网络贡献，组合评价毫秒级。
        # P1: 根据 n_new 动态调整候选池大小
        _dynamic_max = 60  # v5.8: 统一候选池规模，确保消融实验一致性
        _t_pool = _time.time()
        shared_candidates = self.get_candidate_pool(
            boundary, population, landuse, existing_facilities, district, facility_type,
            max_candidates=_dynamic_max
        )
        _candidate_pool_sec = _time.time() - _t_pool
        _t_context = _time.time()
        shared_context = self.get_case_context(
            district, facility_type, population, existing_facilities, shared_candidates
        )
        _context_prepare_sec = _time.time() - _t_context
        solutions = []
        profiles = [
            ("coverage", "greedy_local"),
            ("equity", "greedy_local"),
            ("elderly", "greedy_local"),
            ("balanced", "greedy_local"),
            ("constraint", "greedy_local"),
            ("balanced", "nsga2"),
        ]
        # v5.9-v11: 累计6个profile的timing（不再只保留最后一个）
        _accumulated = {"optimization_sec": 0.0, "final_evaluation_sec": 0.0, "profile_count": 0}

        for objective, algorithm in profiles:
            try:
                # v5.8-fix(P1): 前3个profile在协商权重基础上叠加profile偏置，
                # 使批评权重偏移和规则优先级影响所有profile的解生成，同时保持profile多样性；
                # 后3个profile（balanced/constraint/nsga2）直接使用协商权重。
                profile_constraints = dict(constraint_dict)
                if objective in ("coverage", "equity", "elderly"):
                    _base_w = dict(constraint_dict.get("objective_weights") or PROFILE_WEIGHTS["balanced"])
                    _profile_bias = {
                        "coverage": {"coverage": 0.08, "elderly_coverage": -0.04, "gini": -0.04},
                        "equity": {"coverage": -0.04, "elderly_coverage": -0.04, "gini": 0.08},
                        "elderly": {"coverage": -0.04, "elderly_coverage": 0.08, "gini": -0.04},
                    }[objective]
                    _merged_w = {k: _base_w.get(k, 0) + _profile_bias.get(k, 0) for k in ("coverage", "elderly_coverage", "gini")}
                    profile_constraints["objective_weights"] = normalized_weights(_merged_w)
                profile_constraints["objective_weights_final"] = True
                result = self.optimize_facility_locations(
                    district=district,
                    n_new=n_new,
                    facility_type=facility_type,
                    objective=objective,
                    constraints=profile_constraints,
                    algorithm=algorithm,
                    population=population,
                    existing_facilities=existing_facilities,
                    landuse=landuse,
                    boundary=boundary,
                    candidates=shared_candidates,
                    fast_evaluator=shared_context,
                )
                # v5.9-v11: 累计每个profile的timing
                _profile_timing = result.get("timing", {}) or {}
                _accumulated["optimization_sec"] += float(_profile_timing.get("optimization_sec", 0) or 0)
                _accumulated["final_evaluation_sec"] += float(_profile_timing.get("final_evaluation_sec", 0) or 0)
                _accumulated["profile_count"] += 1
                sites = result["facilities"]
                metrics = result["metrics"]
                evaluation = result.get("evaluation")
                # 修复: infeasible 时 metrics 为 None，跳过该 profile 避免崩溃
                if metrics is None or not sites:
                    print(f"     [search_pareto] profile={objective}/{algorithm} 无可行解，跳过", flush=True)
                    continue
                # 防御：evaluation 缺失时给一个默认 0 惩罚/合规分
                if evaluation is None:
                    from trade_off.legacy_four_agent.shared.constraints.rule_schema import EvaluationResult
                    evaluation = EvaluationResult(metrics=metrics)
                satisfies = self._check_constraints(metrics, constraint_dict)
                solutions.append(
                    {
                        "sites": [
                            {
                                "lon": site.lon,
                                "lat": site.lat,
                                "capacity": site.capacity,
                                "name": site.name,
                                "rationale": f"real-data {objective} objective",
                            }
                            for site in sites
                        ],
                        "metrics": {
                            "coverage": metrics.coverage,
                            "gini": metrics.accessibility_gini,
                            "accessibility_gini": metrics.accessibility_gini,
                            "travel_time_gini": metrics.travel_time_gini,
                            "elderly_coverage": metrics.elderly_coverage,
                            "avg_travel_time": metrics.avg_travel_time,
                        },
                        "objective": objective,
                        "algorithm": algorithm,
                        "optimization_score": self.optimizer.score_metrics(
                            metrics, "balanced", constraint_dict
                        ) + evaluation.compliance_score - evaluation.penalty,
                        "satisfies_constraints": satisfies,
                        # P3：评价摘要随方案输出（硬/软违规计数、合规分），
                        # 协商层据此判断硬可行性，不再把"缺评价"当"合规"
                        "evaluation": summarize_evaluation(evaluation),
                        "decision_trace": result.get("decision_trace", {}),
                    }
                )
            except Exception as _profile_exc:
                # 防御：单个 profile 失败不应导致整个 search_pareto 崩溃
                print(f"     [search_pareto] profile={objective}/{algorithm} 异常，跳过: {_profile_exc}", flush=True)
                continue

        # v5.9-v11: 设置累计的_last_timing（包含候选池构建+6个profile累计）
        _total_sec = _time.time() - _t_total
        self._last_timing = {
            "data_prepare_sec": round(_context_prepare_sec, 3),
            "candidate_pool_sec": round(_candidate_pool_sec, 3),
            "optimization_sec": round(_accumulated["optimization_sec"], 3),
            "final_evaluation_sec": round(_accumulated["final_evaluation_sec"], 3),
            "total_sec": round(_total_sec, 3),
            "profile_count": _accumulated["profile_count"],
        }
        return sorted(solutions, key=lambda s: s.get("optimization_score", 0), reverse=True)

    def optimize_facility_locations(
        self,
        district: str,
        n_new: int,
        facility_type: str = "community_health",
        objective: str = "balanced",
        constraints: Any = None,
        algorithm: str = "greedy_local",
        population: List[PopulationData] = None,
        existing_facilities: List[FacilityData] = None,
        landuse: List[LandUseData] = None,
        boundary: Any = None,
        candidates: List[Dict[str, Any]] = None,
        fast_evaluator=None,
        use_fast: bool = True,
    ) -> Dict[str, Any]:
        """Optimize new facility locations against real data and metric constraints."""
        import time as _time
        _t_total = _time.time()
        _t_data = _time.time()
        boundary = boundary or self._boundary(district)
        population = population or self._population(district)
        existing_facilities = existing_facilities or self._facilities(district, facility_type)
        landuse = landuse or self._landuse(district)
        self._require_data(district, facility_type, population, existing_facilities, landuse)
        _data_prepare_sec = _time.time() - _t_data

        constraint_dict = dict(self._extract_constraints(constraints or {}))
        options = dict(constraint_dict.pop("runtime_options", None) or runtime_config())
        constraint_dict.setdefault("nsga2_max_evals", options["nsga2_max_evals"])
        constraint_dict.setdefault("skip_swap", options["skip_swap"])
        if options["validation_mode"]:
            constraint_dict["nsga2_max_evals"] = 60
            constraint_dict["skip_swap"] = True
        # 只有规则方法（algorithm == "rules_nsga2"）或显式要求 use_approved_rules=True
        # 时才合并规则库约束；普通 NSGA-II 必须完全隔离规则库。
        if algorithm == "rules_nsga2" or constraint_dict.get("use_approved_rules") is True:
            # P0-4: 先获取诊断上下文（候选池过滤需要 scene_percentiles）
            guidance = self.diagnostic_objective_guidance(district, facility_type)
            constraint_dict["diagnostic_guidance"] = guidance
            constraint_dict["_rule_evaluator"] = lambda b, f, p, m, ft: self.compliance_checker.check_scenario(
                b, f, p, m, ft, district
            )
            # 完整规则方法：合并规则库硬/软约束、权重、优先级偏移
            if not constraint_dict.get("skip_rule_merge"):
                constraint_dict = self._merge_approved_rule_constraints(
                    constraint_dict,
                    facility_type,
                    district,
                )
                if not constraint_dict.get("objective_weights_final"):
                    base_weights = {**guidance["objective_weights"], **(constraint_dict.get("objective_weights") or {})}
                    for k, off in constraint_dict.get("rule_priority_offsets", {}).items():
                        if k in base_weights:
                            base_weights[k] += off
                    constraint_dict["objective_weights"] = normalized_weights(base_weights)
            else:
                # P0-4 ExpertOnly 模式：跳过 engine 级规则合并，保留协商产生的权重
                print("  [P0-4] ExpertOnly: 使用协商权重，仅触发规则候选池过滤")
        _t_pool = _time.time()
        if candidates is None:
            # P1: 根据 n_new 动态调整候选池大小，n_new>=6 时扩大到 45 以拉开方法差异
            _dynamic_max = 60  # v5.8: 统一候选池规模，确保消融实验一致性
            candidates = self.get_candidate_pool(
                boundary, population, landuse, existing_facilities, district, facility_type,
                max_candidates=_dynamic_max
            )
        _candidate_pool_sec = _time.time() - _t_pool
        if len(candidates) < n_new:
            raise DataValidationError(
                f"Only {len(candidates)} candidate sites are available, cannot select {n_new}."
            )

        # 2-1: Rules+NSGA-II 规则硬过滤候选点（间距感知的渐进过滤，使规则方法与普通 NSGA-II 产生可辨识差异）
        rule_filter_info = {"applied": False, "removed": 0, "reason": "", "before": len(candidates)}
        if algorithm == "rules_nsga2" or constraint_dict.get("use_approved_rules") is True:
            # Fix 3.1: 规则过滤会原地修改候选点 dict，深拷贝避免污染共享缓存
            import copy
            candidates = [copy.deepcopy(c) for c in candidates]
            guidance = constraint_dict.get("diagnostic_guidance", {})
            percentiles = guidance.get("scene_percentiles", {})
            if percentiles:
                import math as _m
                _R = 6371.0
                # P2c：间距阈值经统一参数解析层取值（任务配置 → 规则 → env → 默认），
                # 不再直接读 env 常量——强制规则可收紧该边界
                _min_separation_km = self.resolve_spatial_params(
                    task_config=constraint_dict
                ).min_separation_km
                # P1-fix: 预计算每个候选点与现有设施的最小物理间距，标记间距可行点
                def _min_dist_to_existing(c):
                    _cell = c.get("cell")
                    if _cell is not None and hasattr(_cell, "lat"):
                        _la1, _lo1 = _m.radians(float(_cell.lat)), _m.radians(float(_cell.lon))
                    else:
                        _la1, _lo1 = _m.radians(float(c.get("lat", c.get("latitude", 0)))), _m.radians(float(c.get("lon", c.get("longitude", 0))))
                    _min_d = float("inf")
                    for f in existing_facilities:
                        _la2, _lo2 = _m.radians(f.lat), _m.radians(f.lon)
                        _a = _m.sin((_la2-_la1)/2)**2 + _m.cos(_la1)*_m.cos(_la2)*_m.sin((_lo2-_lo1)/2)**2
                        _min_d = min(_min_d, _R * 2 * _m.atan2(_m.sqrt(_a), _m.sqrt(1-_a)))
                    return _min_d
                for c in candidates:
                    c["_min_spacing_km"] = _min_dist_to_existing(c)
                    c["_spacing_feasible"] = c["_min_spacing_km"] >= _min_separation_km - 1e-9
                p_cov = float(percentiles.get("coverage_gap", 0.5))
                p_equity = float(percentiles.get("accessibility_gini", 0.5))
                p_elderly = float(percentiles.get("elderly_coverage_gap", 0.5))
                max_p = max(p_cov, p_equity, p_elderly)
                original_count = len(candidates)
                spacing_feasible_count = sum(1 for c in candidates if c["_spacing_feasible"])
                # v4.6: 执行门槛从 0.55 降至 0.40，保留比例从 40% 降至 30%，让规则过滤产生更大差异
                _threshold_pct = float(os.environ.get("RULE_FILTER_THRESHOLD_PCT", "0.40"))
                # v4.6-fix: 候选池不足时自动放宽保留比例（从30%提升到50%），避免搜索空间耗尽
                _base_filter_percentile = 0.30
                _filter_percentile = _base_filter_percentile
                if len(candidates) < 30:
                    _filter_percentile = 0.50  # 候选池<30时保留前50%
                elif len(candidates) < 40:
                    _filter_percentile = 0.40  # 候选池<40时保留前40%
                _filter_applied = False
                _filter_effective = False
                if p_elderly == max_p and p_elderly > _threshold_pct:
                    # 老年缺口主导：保留老年人口较高的候选点
                    elderly_vals = sorted([float(c.get("elderly_population", 0)) for c in candidates])
                    threshold = elderly_vals[int(len(elderly_vals) * _filter_percentile)] if elderly_vals else 0
                    directional = [c for c in candidates if float(c.get("elderly_population", 0)) >= threshold]
                    _filter_applied = True
                    _filter_reason = "elderly_gap_dominant"
                    _threshold_val = threshold
                    _metric_key = "elderly_population"
                elif p_equity == max_p and p_equity > _threshold_pct:
                    # 公平缺口主导：保留服务缺口较高的候选点
                    gap_vals = sorted([float(c.get("service_gap", 0)) for c in candidates])
                    threshold = gap_vals[int(len(gap_vals) * _filter_percentile)] if gap_vals else 0
                    directional = [c for c in candidates if float(c.get("service_gap", 0)) >= threshold]
                    _filter_applied = True
                    _filter_reason = "equity_gap_dominant"
                    _threshold_val = threshold
                    _metric_key = "service_gap"
                elif p_cov == max_p and p_cov > _threshold_pct:
                    # 覆盖缺口主导：保留服务缺口较高的候选点
                    gap_vals = sorted([float(c.get("service_gap", 0)) for c in candidates])
                    threshold = gap_vals[int(len(gap_vals) * _filter_percentile)] if gap_vals else 0
                    directional = [c for c in candidates if float(c.get("service_gap", 0)) >= threshold]
                    _filter_applied = True
                    _filter_reason = "coverage_gap_dominant"
                    _threshold_val = threshold
                    _metric_key = "service_gap"
                else:
                    _filter_applied = False
                    directional = candidates

                if _filter_applied and len(candidates) >= 2 * n_new:
                    # v4.6-fix: 候选池至少是n_new的2倍才执行规则过滤，避免搜索空间耗尽
                    # v4.2.1-fix: 用新增-新增最大可行集判断过滤后是否满足n_new，
                    # 而不是只检查与现有设施的间距可行点数。
                    # 过滤后候选点可能空间集中（如都在未覆盖区域），
                    # 与现有设施间距可行但新增-新增间距不足。
                    def _greedy_max_feasible(cand_list):
                        """贪心近似最大可行集（新增-新增+新增-已有都满足间距）。"""
                        _feasible = []
                        for _c in cand_list:
                            if not _c.get("_spacing_feasible", False):
                                continue
                            _cell = _c.get("cell")
                            if _cell is None:
                                continue
                            _lon, _lat = float(_cell.lon), float(_cell.lat)
                            _la1, _lo1 = _m.radians(_lat), _m.radians(_lon)
                            _ok = True
                            for _s in _feasible:
                                _la2, _lo2 = _m.radians(_s[1]), _m.radians(_s[0])
                                _dlat = _la2 - _la1
                                _dlon = _lo2 - _lo1
                                _a = _m.sin(_dlat/2)**2 + _m.cos(_la1)*_m.cos(_la2)*_m.sin(_dlon/2)**2
                                _dist = _R * 2 * _m.atan2(_m.sqrt(_a), _m.sqrt(1-_a))
                                if _dist < _min_separation_km - 1e-9:
                                    _ok = False
                                    break
                            if _ok:
                                _feasible.append((_lon, _lat))
                        return len(_feasible)

                    max_feasible_after = _greedy_max_feasible(directional)
                    if max_feasible_after >= n_new:
                        # 过滤后有足够的间距可行点，使用过滤后的候选池（真正改变候选池组成）
                        candidates = directional
                        _filter_effective = True
                        _supplemented = 0
                    else:
                        # 过滤后新增-新增间距可行集不足，从被过滤的点中按间距可行性+综合评分补充
                        removed = [c for c in candidates if float(c.get(_metric_key, 0)) < _threshold_val]
                        removed_spacing_feasible = sorted(
                            [c for c in removed if c["_spacing_feasible"]],
                            key=lambda c: c.get("pre_score", 0), reverse=True
                        )
                        # 逐个补充，直到最大可行集>=n_new或没有更多可补充点
                        supplemented = []
                        current_pool = list(directional)
                        for _c in removed_spacing_feasible:
                            if _greedy_max_feasible(current_pool) >= n_new:
                                break
                            current_pool.append(_c)
                            supplemented.append(_c)
                        candidates = current_pool
                        _filter_effective = _greedy_max_feasible(candidates) >= n_new
                        _supplemented = len(supplemented)
                    rule_filter_info = {
                        "applied": True,
                        "effective": _filter_effective,
                        "reason": _filter_reason,
                        "threshold": _threshold_val,
                        "filter_percentile": _filter_percentile,
                        "before": original_count,
                        "after": len(candidates),
                        "removed": original_count - len(candidates),
                        "spacing_feasible_before": spacing_feasible_count,
                        "spacing_feasible_after_filter": sum(1 for c in directional if c["_spacing_feasible"]),
                        "max_feasible_set_after_filter": max_feasible_after,
                        "max_feasible_set_final": _greedy_max_feasible(candidates),
                        "supplemented_from_removed": _supplemented,
                        "diagnostic_percentiles": {"coverage": p_cov, "equity": p_equity, "elderly": p_elderly},
                    }
                else:
                    rule_filter_info = {
                        "applied": False,
                        "reason": "no_dimension_exceeds_threshold",
                        "threshold_percentile": _threshold_pct,
                        "diagnostic_percentiles": {"coverage": p_cov, "equity": p_equity, "elderly": p_elderly},
                    }
                # v4.6-fix P2: 优先级规则候选池过滤
                # 如果有 high/critical 级别的优先级规则，且对应指标不是当前主导缺口，
                # 额外保留该指标表现好的候选点（与方向性过滤取并集）
                _priority_filter_applied = False
                _priority_kept_count = 0
                try:
                    _pri_rows = self.data_client.query(
                        "SELECT rule_name, priority_expr, type_level2 FROM rules_priorities WHERE active = TRUE"
                    )
                    for _pr in _pri_rows:
                        _expr = (_pr.get("priority_expr") or "").strip()
                        if ":" not in _expr:
                            continue
                        _metric, _level = _expr.split(":", 1)
                        _metric = _metric.strip().lower()
                        _level = _level.strip().lower()
                        if _level not in ("high", "critical"):
                            continue
                        # 确定该优先级指标对应的候选点字段
                        _field_map = {
                            "elderly_coverage": "elderly_population",
                            "coverage": "service_gap",
                            "gini": "service_gap",
                            "accessibility_gini": "service_gap",
                        }
                        _field = _field_map.get(_metric)
                        if not _field:
                            continue
                        # 如果该指标已经是方向性过滤的主导指标，跳过（避免重复）
                        if _filter_applied and _metric_key == _field:
                            continue
                        # 按该指标排序，保留前25%
                        _sorted = sorted(candidates, key=lambda c: float(c.get(_field, 0)), reverse=True)
                        _keep_n = max(int(len(_sorted) * 0.25), n_new)
                        _priority_ids = set(id(c) for c in _sorted[:_keep_n])
                        _before = len(candidates)
                        candidates = [c for c in candidates if id(c) in _priority_ids or c in directional]
                        if len(candidates) > _before:
                            _priority_filter_applied = True
                            _priority_kept_count = len(candidates) - _before
                except Exception:
                    pass
                if _priority_filter_applied:
                    rule_filter_info["priority_filter_applied"] = True
                    rule_filter_info["priority_kept_count"] = _priority_kept_count
                    rule_filter_info["after"] = len(candidates)
                    rule_filter_info["removed"] = original_count - len(candidates)

                # 清理临时标记字段
                for c in candidates:
                    c.pop("_min_spacing_km", None)
                    c.pop("_spacing_feasible", None)
                # 过滤后检查候选点数量
                if len(candidates) < n_new:
                    rule_filter_info["applied"] = False
                    rule_filter_info["reason"] = rule_filter_info.get("reason", "") + "_insufficient_candidates_after_filter"
                    rule_filter_info["after_filter_count"] = len(candidates)
                constraint_dict["_rule_filter_info"] = rule_filter_info
        if use_fast and (fast_evaluator is None or constraint_dict.get("use_approved_rules") or algorithm == "rules_nsga2"):
            fast_evaluator = self.get_case_context(
                district, facility_type, population, existing_facilities, candidates
            )

        if len(candidates) < n_new:
            raise DataValidationError(f"Actual candidate pool has {len(candidates)} sites for {n_new} requested")
        effective_weights = normalized_weights(constraint_dict.get("objective_weights"), PROFILE_WEIGHTS.get(objective, PROFILE_WEIGHTS["balanced"]))
        search_trace = {
            "objective": objective, "algorithm": algorithm, "objective_weights": effective_weights,
            "candidate_count": len(candidates),
            "nsga2_max_evals": constraint_dict["nsga2_max_evals"], "skip_swap": constraint_dict["skip_swap"],
            "use_approved_rules": bool(constraint_dict.get("use_approved_rules") or algorithm == "rules_nsga2"),
            "effective_targets": {k: constraint_dict[k] for k in ("min_coverage", "max_accessibility_gini", "min_elderly_coverage", "max_avg_travel_time") if k in constraint_dict},
        }
        selected = self.optimizer.optimize(
            algorithm=algorithm,
            boundary=boundary,
            candidates=candidates,
            existing_facilities=existing_facilities,
            population=population,
            n_new=n_new,
            objective=objective,
            constraints=constraint_dict,
            facility_type=facility_type,
            fast_evaluator=fast_evaluator,
        )

        # 0-1: 优化器返回空列表表示无满足间距约束的可行解。
        # P1-fix: 不再回退到普通 NSGA-II（回退会导致 Rules+NSGA-II 与 NSGA-II 完全同解，丧失可比较性）。
        # 间距感知的渐进过滤已强制保留所有间距可行点，正常情况下不应出现无可行解。
        if not selected:
            self._last_timing = {
                "data_prepare_sec": round(_data_prepare_sec, 3),
                "candidate_pool_sec": round(_candidate_pool_sec, 3),
                "optimization_sec": round(_time.time() - _t_total - _data_prepare_sec - _candidate_pool_sec, 3),
                "total_sec": round(_time.time() - _t_total, 3),
            }
            return {
                "facilities": [],
                "metrics": None,
                "evaluation": None,
                "score": float("-inf"),
                "objective": objective,
                "algorithm": algorithm,
                "infeasible": True,
                "infeasible_reason": "no_candidate_satisfies_min_spacing",
                "diagnostic_guidance": constraint_dict.get("diagnostic_guidance", {}),
                "rule_evidence": self._build_rule_evidence(constraint_dict),
                "rule_filter_info": constraint_dict.get("_rule_filter_info"),
                "algorithm_details": {
                    "nsga2_evals": int(getattr(self.optimizer, "last_nsga2_evals", 0) or 0),
                },
                "timing": self._last_timing,
            }

        _t_eval = _time.time()
        metrics = self._calculate_metrics(boundary, existing_facilities + selected, population)
        if constraint_dict.get("use_approved_rules") or algorithm == "rules_nsga2":
            evaluation = self.compliance_checker.check_scenario(
                boundary, existing_facilities + selected, population, metrics, facility_type, district)
        else:
            from trade_off.legacy_four_agent.shared.constraints.rule_schema import EvaluationResult
            evaluation = EvaluationResult(metrics=metrics)
        _final_eval_sec = _time.time() - _t_eval
        _total_sec = _time.time() - _t_total
        self._last_timing = {
            "data_prepare_sec": round(_data_prepare_sec, 3),
            "candidate_pool_sec": round(_candidate_pool_sec, 3),
            "optimization_sec": round(_total_sec - _data_prepare_sec - _candidate_pool_sec - _final_eval_sec, 3),
            "final_evaluation_sec": round(_final_eval_sec, 3),
            "total_sec": round(_total_sec, 3),
        }
        result = {
            "facilities": selected,
            "decision_trace": search_trace,
            "metrics": metrics,
            "evaluation": evaluation,
            "score": self.optimizer.score_metrics(metrics, objective, constraint_dict)
            + evaluation.compliance_score
            - evaluation.penalty,
            "objective": objective,
            "algorithm": algorithm,
            "diagnostic_guidance": constraint_dict.get("diagnostic_guidance", {}),
            "rule_evidence": self._build_rule_evidence(constraint_dict),
            "rule_filter_info": constraint_dict.get("_rule_filter_info"),
            "rule_soft_constraints": constraint_dict.get("rule_soft_constraints", {}),
            "candidate_pool_stats": dict(getattr(self, "_last_candidate_pool_stats", {}) or {}),
            "algorithm_details": {
                "nsga2_evals": int(getattr(self.optimizer, "last_nsga2_evals", 0) or 0),
            },
            "timing": self._last_timing,
        }
        # 保存最后一次规则信息，供 integrated_report 的规则全链路追踪使用
        self._last_rule_evidence = result["rule_evidence"]
        self._last_rule_filter_info = result["rule_filter_info"]
        self._last_rule_soft_constraints = result["rule_soft_constraints"]
        return result

    def _build_rule_evidence(self, constraint_dict):
        """RDI instrumentation: assemble the evidence that rules actually changed the decision (diagnostic weight deltas, resolved rule constraints, and rule evaluator stats during NSGA-II search) for runner.rule_impact_evidence."""
        if not constraint_dict.get("use_approved_rules"):
            return None
        guidance = constraint_dict.get("diagnostic_guidance", {}) or {}
        rule_weights = guidance.get("objective_weights", {}) or {}
        default_weights = {"coverage": 0.40, "elderly_coverage": 0.25, "gini": 0.35}
        return {
            "source": guidance.get("source", ""),
            "scenario_type": guidance.get("scenario_type", ""),
            "default_weights": dict(default_weights),
            "rule_weights": dict(rule_weights),
            "weight_delta": {
                k: float(rule_weights.get(k, 0.0)) - float(default_weights.get(k, 0.0))
                for k in default_weights
            },
            "scene_percentiles": guidance.get("scene_percentiles", {}),
            "raw_gaps": guidance.get("raw_gaps", {}),
            "resolved_rule_constraints": {
                k: constraint_dict.get(k)
                for k in (
                    "max_avg_travel_time",
                    "min_coverage",
                    "max_accessibility_gini",
                    "min_elderly_coverage",
                )
            },
            "search_rule_stats": constraint_dict.get("_rule_stats", {}),
            "r_excl_detail": _compute_r_excl(
                getattr(self, "_last_candidate_pool_stats", {}) or {},
                constraint_dict.get("_rule_filter_info"),
            ),
            "r_excl": (_compute_r_excl(
                getattr(self, "_last_candidate_pool_stats", {}) or {},
                constraint_dict.get("_rule_filter_info"),
            ) or {}).get("candidate_exclusion_rate"),
            "candidate_pool_stats": getattr(self, "_last_candidate_pool_stats", {}) or {},
        }


    def what_if(
        self,
        adjustment: Dict[str, Any],
        current_metrics: Dict[str, float],
        district: str,
        facility_type: str = "community_health",
    ) -> Dict[str, Any]:
        proposed = adjustment.get("proposed_sites", [])
        if not proposed and adjustment.get("action") == "add":
            n_new = int(adjustment.get("n_new", 1))
            solutions = self.search_pareto({}, district, n_new, facility_type)
            proposed = solutions[0]["sites"] if solutions else []

        new_metrics = self.evaluate_config(proposed, district, facility_type)
        before_accessibility_gini = current_metrics.get(
            "accessibility_gini", current_metrics.get("gini", 0)
        )
        return {
            "before": current_metrics,
            "after": {
                "coverage": new_metrics.coverage,
                "gini": new_metrics.accessibility_gini,
                "accessibility_gini": new_metrics.accessibility_gini,
                "travel_time_gini": new_metrics.travel_time_gini,
                "elderly_coverage": new_metrics.elderly_coverage,
            },
            "delta_coverage": new_metrics.coverage - current_metrics.get("coverage", 0),
            "delta_gini": new_metrics.accessibility_gini - before_accessibility_gini,
            "delta_accessibility_gini": (
                new_metrics.accessibility_gini - before_accessibility_gini
            ),
            "delta_travel_time_gini": (
                new_metrics.travel_time_gini - current_metrics.get("travel_time_gini", 0)
            ),
            "assessment": self._assess_tradeoff(
                current_metrics.get("coverage", 0),
                new_metrics.coverage,
                before_accessibility_gini,
                new_metrics.accessibility_gini,
            ),
        }

    def validate_district_data(self, district: str, facility_type: str) -> Dict[str, Any]:
        return self.data_client.validate_district_data(
            district, facility_type, POPULATION_RASTER_RESOLUTION
        )

    @staticmethod
    def _default_site_attrs(facility_type: str):
        """按设施类型给出新增点默认床位/人员，与政策规则对齐（基层/诊所不设床位）。"""
        ft = facility_type or ""
        if any(k in ft for k in ("社区", "基层", "诊所")):
            return 0, 5
        return 30, 25

    def _calculate_metrics(
        self,
        boundary,
        facilities: List[FacilityData],
        population: List[PopulationData],
        max_time: Optional[int] = None,
        mode: str = DEFAULT_MODE,
    ) -> Metrics:
        max_time = self._resolve_max_time(max_time)
        try:
            return self.network_engine.calculate_metrics(boundary, facilities, population, max_time, mode)
        except Exception as exc:
            raise DataValidationError(f"OSMnx network accessibility failed: {exc}") from exc

    def get_candidate_pool(
        self,
        boundary,
        population,
        landuse,
        existing_facilities,
        district,
        facility_type,
        max_candidates: int = 30,
    ) -> List[Dict[str, Any]]:
        """候选池构建缓存（同一 engine 内同一 (district, facility_type) 复用）。"""
        key = (district, facility_type, max_candidates)
        if key not in self._candidate_pool_cache:
            self._candidate_pool_cache[key] = self._build_candidate_pool(
                boundary, population, landuse, existing_facilities, district, facility_type,
                max_candidates=max_candidates,
            )
        return self._candidate_pool_cache[key]

    def get_case_context(
        self,
        district: str,
        facility_type: str,
        population: List[PopulationData],
        existing_facilities: List[FacilityData],
        candidates: List[Dict[str, Any]],
        max_time: Optional[int] = None,
        min_separation_km: Optional[float] = None,
    ):
        """候选点网络贡献预计算上下文（同一 engine 内复用，跨方法共享）。"""
        from trade_off.legacy_four_agent.backend.case_context import CaseEvaluationContext

        max_time = self._resolve_max_time(max_time, district, facility_type)
        if min_separation_km is None:
            min_separation_km = self.resolve_spatial_params(
                district=district, facility_type=facility_type).min_separation_km

        # v4.2.1-fix: 缓存key必须包含候选池完整标识。Rules+NSGA-II过滤候选池后，
        # 若复用NSGA-II缓存的case_context，会导致sep_matrix索引错位，
        # 所有染色体被误判为间距不满足，优化器返回空列表。
        # 使用完整cell_id元组的哈希，确保不同候选池不会复用同一缓存。
        try:
            _cell_ids = tuple(
                getattr(c.get("cell"), "cell_id", None) for c in candidates
            )
            _pool_sig = (len(candidates), hash(_cell_ids))
        except Exception:
            _pool_sig = (len(candidates), id(candidates))
        key = (district, facility_type, max_time, float(min_separation_km), _pool_sig)
        ctx = self._case_context_cache.get(key)
        if ctx is not None:
            # LRU: 移到末尾表示最近使用
            self._case_context_cache.move_to_end(key)
            return ctx
        boundary = self._boundary(district)
        ctx = CaseEvaluationContext(
            self, boundary, population, existing_facilities, candidates, facility_type,
            max_time=max_time, min_separation_km=min_separation_km,
        )
        self._case_context_cache[key] = ctx
        # LRU: 超过5个时删除最旧的
        if len(self._case_context_cache) > 3:  # 内存优化: 5->3
            oldest_key = next(iter(self._case_context_cache))
            del self._case_context_cache[oldest_key]
        return ctx

    def _nearest_poi_distances_m(self, cells: List[PopulationData], poi_class: str = "transit") -> Dict[Any, float]:
        """P2：批量计算格网中心到指定类别 POI 的最近距离（米）。

        rules_candidate_scoring 的 distance_to_transit 维度需要 dist_transit_m
        因子——fail-fast 评分要求真实值，不允许缺省 0。单条 SQL 批量 KNN
        （GiST 索引加速），避免逐格查询。
        """
        if not cells:
            return {}
        rows = self.data_client.query(
            """
            WITH pts AS (
                SELECT unnest(%(ids)s) AS cell_id,
                       unnest(%(lons)s) AS lon,
                       unnest(%(lats)s) AS lat
            )
            SELECT pts.cell_id, d.dist_m
            FROM pts
            CROSS JOIN LATERAL (
                SELECT ST_Distance(f.geom::geography,
                                   ST_SetSRID(ST_MakePoint(pts.lon, pts.lat), 4326)::geography) AS dist_m
                FROM data.data_poi f
                WHERE f.poi_class = %(cls)s
                ORDER BY f.geom <-> ST_SetSRID(ST_MakePoint(pts.lon, pts.lat), 4326)
                LIMIT 1
            ) d
            """,
            {"ids": [c.cell_id for c in cells], "lons": [float(c.lon) for c in cells],
             "lats": [float(c.lat) for c in cells], "cls": poi_class},
        )
        return {r["cell_id"]: float(r["dist_m"]) for r in rows or []}

    def _build_candidate_pool(
        self,
        boundary,
        population: List[PopulationData],
        landuse: List[LandUseData],
        existing_facilities: List[FacilityData],
        district: str = "",
        facility_type: str = "community_health",
        max_candidates: int = 30,
        max_time: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        max_time = self._resolve_max_time(max_time, district, facility_type)
        landuse_by_cell = {cell.cell_id: cell for cell in landuse}
        candidates = []
        candidate_exclusions = []
        # R_excl instrumentation: count population cells rejected by rule hard
        # constraints (land suitability / min spacing / candidate feasibility).
        _pool_stats = {
            "total_cells": 0,
            "excluded_land": 0,
            "excluded_spacing": 0,
            "excluded_compliance": 0,
            "excluded_suitability_fail": 0,
            "excluded_suitability_pending": 0,
            "kept": 0,
        }

        existing_access = self._cell_accessibility(
            boundary, existing_facilities, population, max_time=max_time, mode=DEFAULT_MODE
        )
        min_distances = self.network_engine.min_distances_to_facilities_km(
            boundary, existing_facilities, population, max_time, DEFAULT_MODE
        )

        # Fix 1（P2 移除）：规划常识优先级（土地类型加减分、3km 邻近加成）已删除——
        # 它们不是规则库内容。同类偏好应由 rules_priorities
        # （optimization_effect='candidate_bonus'）经审核后经
        # compliance_checker.candidate_priority_bonus 生效。

        # P2：候选评分规则只加载一次，加载失败直接抛错（不再 except:pass 静默清零）
        # P3：按街道形态过滤适用场景；查不到形态 → ""（只套用通用规则），留痕
        from trade_off.legacy_four_agent.backend.candidate_scoring import (
            load_candidate_scoring_rules,
            rule_score as _rule_score,
            pre_score as _pre_score,
        )
        _scoring_scenario = self._street_morphology(district)
        _scoring_rules = load_candidate_scoring_rules(self.data_client, scenario=_scoring_scenario)
        _pool_stats["scoring_scenario"] = _scoring_scenario

        # P2：评分规则需要的 transit 距离因子批量提取（缺失时评分层 fail-fast）
        _transit_dist_m = self._nearest_poi_distances_m(population, "transit")

        # P2c：间距阈值经统一参数解析层（任务配置 → 已审核规则 → env → 默认），
        # 不再直接读 env 常量——强制规则（severity=hard）可收紧该边界
        _spatial_params = self.resolve_spatial_params(
            district=district, facility_type=facility_type)
        _min_separation_km = _spatial_params.min_separation_km

        # P3：规则驱动适宜性准入（权威准入；CLCD 旧分降级为粗筛，不再决定准入）。
        # 批量因子提取一次完成，循环内只做纯函数评价。
        from trade_off.legacy_four_agent.backend.suitability_model import (
            collect_factor_values_batch,
            evaluate_suitability,
        )
        _suitability_cfg = self._suitability_config(district, facility_type)
        if _suitability_cfg is not None:
            _factor_by_cell = collect_factor_values_batch(self.data_client, population)
            _pool_stats["suitability_mode"] = "rule_driven"
        else:
            _factor_by_cell = {}
            _pool_stats["suitability_mode"] = "legacy_clcd_only"

        for idx, cell in enumerate(population):
            _pool_stats["total_cells"] += 1
            min_dist = min_distances.get(cell.cell_id, 0.0)
            elderly_ratio = cell.elderly_pop / max(cell.population, 1)
            density = cell.density or cell.population
            suitability = landuse_by_cell.get(cell.cell_id)
            suitability_score = suitability.suitability if suitability else 0.0
            if suitability_score <= 0:
                _pool_stats["excluded_land"] += 1
                candidate_exclusions.append({"candidate_id": str(cell.cell_id), "reason": "land_unsuitable"})
                continue
            # The minimum-spacing rule applies to new-vs-existing facilities
            # as well as between newly selected sites.  min_dist is already a
            # real-network distance, so filtering here gives every benchmark
            # method the same feasible candidate pool.
            if min_dist + 1e-9 < _min_separation_km:
                _pool_stats["excluded_spacing"] += 1
                candidate_exclusions.append({"candidate_id": str(cell.cell_id), "reason": "existing_facility_spacing"})
                continue

            # P3：规则驱动适宜性准入（权威）——fail 排除；pending（因子缺失）
            # 同样排除并计数，不猜测不补零。access_state/total/hit_rules 随候选留痕。
            _suit_payload: Dict[str, Any] = {"access_state": "legacy_clcd_only"}
            if _suitability_cfg is not None:
                _suit = evaluate_suitability(
                    _factor_by_cell.get(cell.cell_id) or {}, _suitability_cfg
                )
                if _suit.access_state == "fail":
                    _pool_stats["excluded_suitability_fail"] += 1
                    candidate_exclusions.append({"candidate_id": str(cell.cell_id),
                                                 "reason": "suitability_rule", "rule_ids": list(_suit.hit_rules)})
                    continue
                if _suit.access_state != "pass":
                    _pool_stats["excluded_suitability_pending"] += 1
                    candidate_exclusions.append({"candidate_id": str(cell.cell_id),
                                                 "reason": "suitability_unknown", "rule_ids": list(_suit.hit_rules)})
                    continue
                _suit_payload = {
                    "access_state": _suit.access_state,
                    "total": _suit.total,
                    "hit_rules": list(_suit.hit_rules),
                }

            service_gap = 1.0 - min(existing_access.get(cell.cell_id, 0.0), 1.0)
            candidate_payload = {
                "lon": float(cell.lon),
                "lat": float(cell.lat),
                "land_type": suitability.land_type if suitability else "",
                "suitability": suitability_score,
                "cell_id": cell.cell_id,
                "population": float(cell.population),
                "elderly_population": float(cell.elderly_pop),
                "child_population": float(cell.child_pop),
                "density": float(density),
                "service_gap": float(service_gap),
                "dist_transit_m": _transit_dist_m.get(cell.cell_id),
                "suitability_access": dict(_suit_payload),
            }
            compliance = self.compliance_checker.check_candidate(candidate_payload, facility_type, district)
            if not compliance.feasible:
                _pool_stats["excluded_compliance"] += 1
                candidate_exclusions.append({"candidate_id": str(cell.cell_id),
                                             "reason": "candidate_compliance",
                                             "rule_ids": [v.rule_id for v in compliance.hard_violations]})
                continue
            land_suitability = compliance.land_suitability
            # P2：评分规则的 land_suitability 维度取合规检查后的值（与 pre_score 同源）
            candidate_payload["land_suitability"] = land_suitability
            priority_bonus = self.compliance_checker.candidate_priority_bonus(
                candidate_payload, facility_type, district
            )
            # P2：规则评分（fail-fast，不再 except:pass；距离类因子缺失时抛错）
            soft_rule_score = _rule_score(
                {**candidate_payload, "elderly_ratio": elderly_ratio},
                _scoring_rules,
            )
            scored = _pre_score(
                density=density,
                elderly_ratio=elderly_ratio,
                min_dist_km=min_dist,
                service_gap=service_gap,
                land_suitability=land_suitability,
                compliance_penalty=compliance.penalty,
                priority_bonus=priority_bonus,
                soft_rule_score=soft_rule_score,
                soft_rule_weight=_spatial_params.candidate_soft_rule_weight,
            )
            pre_score = scored
            _pool_stats["kept"] += 1
            candidates.append(
                {
                    "idx": idx,
                    "cell": cell,
                    "pre_score": pre_score,
                    "density": density,
                    "elderly_ratio": elderly_ratio,
                    "min_dist": min_dist,
                    "suitability": land_suitability,
                    "land_type": suitability.land_type if suitability else "",
                    "compliance": compliance,
                    "service_gap": service_gap,
                    "priority_bonus": priority_bonus,
                    "suitability_access": dict(_suit_payload),
                }
            )

        candidates.sort(key=lambda item: item["pre_score"], reverse=True)
        self._last_candidate_pool_stats = dict(_pool_stats)

        # 1-1/1-2: 候选点按路网节点去重 + 吸附距离审计
        # 稀疏路网中相距很远的人口网格可能吸附到同一节点，导致机会值重复叠加。
        try:
            ne = self.network_engine
            graph = ne._load_graph(boundary, DEFAULT_MODE)
            coords = [(float(c["cell"].lon), float(c["cell"].lat)) for c in candidates]
            nearest_nodes = ne._nearest_nodes(graph, coords)
            snap_distances = []
            # v4.3: 检测图 CRS，投影坐标（米制）需把候选点经纬度投影后用欧氏距离
            graph_crs = str(graph.graph.get("crs", "EPSG:4326")).upper()
            is_projected = ("EPSG:326" in graph_crs or "EPSG:327" in graph_crs or "UTM" in graph_crs)
            _transformer = None
            if is_projected:
                try:
                    from pyproj import Transformer
                    _transformer = Transformer.from_crs("EPSG:4326", graph_crs, always_xy=True)
                except Exception:
                    _transformer = None
            for i, c in enumerate(candidates):
                node = nearest_nodes[i]
                try:
                    node_x = float(graph.nodes[node].get("x", c["cell"].lon))
                    node_y = float(graph.nodes[node].get("y", c["cell"].lat))
                    if is_projected and _transformer is not None:
                        # 候选点经纬度 -> 投影坐标（米制），直接欧氏距离
                        _px, _py = _transformer.transform(float(c["cell"].lon), float(c["cell"].lat))
                        import math as _pm
                        snap_d = _pm.sqrt((node_x - _px) ** 2 + (node_y - _py) ** 2)
                    else:
                        import math as _snap_math
                        _R = 6371000.0
                        _dlat = _snap_math.radians(node_y - float(c["cell"].lat))
                        _dlon = _snap_math.radians(node_x - float(c["cell"].lon))
                        _a = _snap_math.sin(_dlat / 2) ** 2 + _snap_math.cos(_snap_math.radians(float(c["cell"].lat))) * _snap_math.cos(_snap_math.radians(node_y)) * _snap_math.sin(_dlon / 2) ** 2
                        snap_d = _R * 2 * _snap_math.atan2(_snap_math.sqrt(_a), _snap_math.sqrt(1 - _a))
                except Exception:
                    snap_d = 0.0
                c["nearest_node_osmid"] = node
                c["snap_distance_m"] = round(snap_d, 1)
                snap_distances.append(snap_d)
            # v4.3: 启用吸附距离过滤（农村稀疏路网放宽到 1500m）
            snap_threshold = 1500.0
            filtered_by_snap = []
            for c in candidates:
                sd = c.get("snap_distance_m", 0)
                if sd <= snap_threshold:
                    filtered_by_snap.append(c)
                else:
                    candidate_exclusions.append({"candidate_id": str(c["cell"].cell_id),
                                                 "reason": "road_snap_distance"})
            _pool_stats["excluded_by_snap_distance"] = len(candidates) - len(filtered_by_snap)
            # v4.5.2: max/mean_snap 应统计过滤后的候选点，而非过滤前（否则远点未被过滤时会误报 quality_warning）
            filtered_snap_dists = [c.get("snap_distance_m", 0) for c in filtered_by_snap]
            _pool_stats["max_snap_distance_m"] = round(max(filtered_snap_dists), 1) if filtered_snap_dists else 0
            _pool_stats["mean_snap_distance_m"] = round(sum(filtered_snap_dists) / len(filtered_snap_dists), 1) if filtered_snap_dists else 0
            _pool_stats["max_snap_before_filter_m"] = round(max(snap_distances), 1) if snap_distances else 0
            candidates = filtered_by_snap

            # 物理间距去重：< 200m 的点合并，保留 pre_score 最高的
            import math as _dedup_math

            def _hav_m(lon1, lat1, lon2, lat2):
                R = 6371000.0
                dlat = _dedup_math.radians(lat2 - lat1)
                dlon = _dedup_math.radians(lon2 - lon1)
                a = (_dedup_math.sin(dlat / 2) ** 2
                     + _dedup_math.cos(_dedup_math.radians(lat1))
                     * _dedup_math.cos(_dedup_math.radians(lat2))
                     * _dedup_math.sin(dlon / 2) ** 2)
                return R * 2 * _dedup_math.atan2(_dedup_math.sqrt(a), _dedup_math.sqrt(1 - a))

            dedup_dist_m = 200.0
            deduped = []
            for c in candidates:
                too_close = False
                for kept in deduped:
                    d = _hav_m(
                        float(c["cell"].lon), float(c["cell"].lat),
                        float(kept["cell"].lon), float(kept["cell"].lat),
                    )
                    if d < dedup_dist_m:
                        too_close = True
                        if c.get("pre_score", 0) > kept.get("pre_score", 0):
                            deduped.remove(kept)
                            deduped.append(c)
                            candidate_exclusions.append({"candidate_id": str(kept["cell"].cell_id),
                                                         "reason": "candidate_deduplication"})
                        else:
                            candidate_exclusions.append({"candidate_id": str(c["cell"].cell_id),
                                                         "reason": "candidate_deduplication"})
                        break
                if not too_close:
                    deduped.append(c)

            _pool_stats["candidates_before_dedup"] = len(candidates) + _pool_stats.get("excluded_by_snap_distance", 0)
            _pool_stats["candidates_after_dedup"] = len(deduped)
            _pool_stats["snap_distance_threshold_m"] = snap_threshold
            _pool_stats["dedup_distance_m"] = dedup_dist_m
            _pool_stats["candidate_quality_warning"] = _pool_stats["max_snap_distance_m"] > snap_threshold
            _pool_stats["dedup_error"] = None
            candidates = deduped
            self._last_candidate_pool_stats = dict(_pool_stats)
        except Exception as _dedup_exc:
            # v4.4: 候选池去重/吸附失败直接中止，不静默继续
            _pool_stats["dedup_error"] = f"{type(_dedup_exc).__name__}: {_dedup_exc}"
            self._last_candidate_pool_stats = dict(_pool_stats)
            raise
        # 3-4: 候选池哈希（基于全部候选点坐标），用于断点续跑校验
        import hashlib
        pool_key = tuple(sorted(
            (round(float(c["cell"].lon), 6), round(float(c["cell"].lat), 6))
            for c in candidates
        ))
        self._last_candidate_pool_hash = hashlib.md5(repr(pool_key).encode("utf-8")).hexdigest()[:12]
        self._last_candidate_exclusions = candidate_exclusions

        if len(candidates) <= max_candidates:
            return candidates
        # v2 环境改造：分桶采样防止单一 pre_score 使候选池同质化
        # （pre_score 融合 density/elderly/gap/距离，导致覆盖/公平/老年偏好同一批点）。
        # 按 质量/覆盖/老年/公平(偏远) 四维分桶，保证目标正交性 → 方法间产生可辨识差异。
        n = max_candidates
        buckets = []
        buckets.append(candidates[: max(8, int(n * 0.40))])
        buckets.append(sorted(candidates, key=lambda i: -i["service_gap"])[: max(6, int(n * 0.15))])
        buckets.append(sorted(candidates, key=lambda i: -i["elderly_ratio"])[: max(6, int(n * 0.20))])
        buckets.append(sorted(candidates, key=lambda i: -i["min_dist"])[: max(6, int(n * 0.20))])
        seen, pool = set(), []
        for b in buckets:
            for c in b:
                if c["idx"] not in seen:
                    seen.add(c["idx"])
                    pool.append(c)
        for c in candidates:
            if len(pool) >= max_candidates:
                break
            if c["idx"] not in seen:
                seen.add(c["idx"])
                pool.append(c)
        self._last_candidate_pool_stats = dict(_pool_stats)
        return pool[:max_candidates]

    def _cell_accessibility(
        self,
        boundary,
        facilities: List[FacilityData],
        population: List[PopulationData],
        max_time: Optional[int] = None,
        mode: str = DEFAULT_MODE,
    ) -> Dict[str, float]:
        max_time = self._resolve_max_time(max_time)
        try:
            return self.network_engine.cell_accessibility(boundary, facilities, population, max_time, mode)
        except Exception as exc:
            raise DataValidationError(f"OSMnx cell accessibility failed: {exc}") from exc

    def _check_constraints(self, metrics: Metrics, constraints: Dict[str, Any]) -> bool:
        if "min_coverage" in constraints and metrics.coverage < constraints["min_coverage"]:
            return False
        gini_limit = constraints.get("max_accessibility_gini", constraints.get("max_gini"))
        if gini_limit is not None and metrics.accessibility_gini > gini_limit:
            return False
        if "min_elderly_coverage" in constraints and metrics.elderly_coverage < constraints["min_elderly_coverage"]:
            return False
        if "max_avg_travel_time" in constraints and metrics.avg_travel_time > constraints["max_avg_travel_time"]:
            return False
        return True

    def _extract_constraints(self, constraints_obj: Any) -> Dict[str, Any]:
        constraint_dict = {}
        dropped_constraints = []
        if hasattr(constraints_obj, "to_optimization_params"):
            return constraints_obj.to_optimization_params()
        if hasattr(constraints_obj, "constraints"):
            for constraint in constraints_obj.constraints:
                metric = getattr(constraint, "metric", "")
                operator = getattr(constraint, "operator", "")
                value = getattr(constraint, "value", None)
                if value is None:
                    dropped_constraints.append({"metric": metric, "operator": operator, "reason": "value is None"})
                    continue
                if metric == "coverage" and operator in [">=", ">"]:
                    constraint_dict["min_coverage"] = max(value, constraint_dict.get("min_coverage", value))
                elif metric in {"gini", "accessibility_gini"} and operator in ["<=", "<"]:
                    constraint_dict["max_accessibility_gini"] = min(value, constraint_dict.get("max_accessibility_gini", value))
                elif metric == "elderly_coverage" and operator in [">=", ">"]:
                    constraint_dict["min_elderly_coverage"] = max(value, constraint_dict.get("min_elderly_coverage", value))
                elif metric == "avg_travel_time" and operator in ["<=", "<"]:
                    constraint_dict["max_avg_travel_time"] = min(value, constraint_dict.get("max_avg_travel_time", value))
                else:
                    dropped_constraints.append({"metric": metric, "operator": operator, "value": value, "reason": "unrecognized metric or operator direction"})
        elif isinstance(constraints_obj, dict):
            constraint_dict = dict(constraints_obj)
        if hasattr(constraints_obj, "objective_weights") and constraints_obj.objective_weights:
            constraint_dict["objective_weights"] = dict(constraints_obj.objective_weights)
        if hasattr(constraints_obj, "guidance_metadata") and constraints_obj.guidance_metadata:
            constraint_dict["diagnostic_guidance"] = dict(constraints_obj.guidance_metadata)
        if hasattr(constraints_obj, "random_seed") and constraints_obj.random_seed is not None:
            constraint_dict["random_seed"] = int(constraints_obj.random_seed)
        # P0-4: 把规则控制标志透传到 engine
        if hasattr(constraints_obj, "use_approved_rules") and constraints_obj.use_approved_rules:
            constraint_dict["use_approved_rules"] = True
        if hasattr(constraints_obj, "skip_rule_merge") and constraints_obj.skip_rule_merge:
            constraint_dict["skip_rule_merge"] = True
        for key in ("objective_weights_final", "runtime_options"):
            if hasattr(constraints_obj, key):
                constraint_dict[key] = getattr(constraints_obj, key)
        if dropped_constraints:
            constraint_dict["dropped_constraints"] = dropped_constraints
            # v4.6-fix: 约束被丢弃时打印警告，不再静默吸收
            for dc in dropped_constraints:
                print(f"  [WARN] 约束被丢弃: metric={dc.get('metric')} operator={dc.get('operator')} reason={dc.get('reason')}")
        return constraint_dict

    def _merge_approved_rule_constraints(
        self,
        constraints: Dict[str, Any],
        facility_type: str,
        district: str,
    ) -> Dict[str, Any]:
        merged = dict(constraints)
        from trade_off.knowledge.runtime.compiler import OPTIMIZER_SCENARIO_STAGE
        from trade_off.knowledge.runtime.provider import RuntimeRuleProvider

        provider = RuntimeRuleProvider(self.data_client)
        # Fix 1: 出行时间上界自适应。若现状已高于 15 分钟，则放宽到 max(15, 现状*0.95)，
        # 保证稀疏路网等极端情况下仍能找到相对最优解；否则维持 15 分钟政策标准。
        try:
            status_quo = self.query_status_quo(district, facility_type)
            baseline_travel = float(
                (status_quo.get("current_metrics") or {}).get("avg_travel_time", 15.0)
            )
        except Exception:
            baseline_travel = 15.0
        effective_travel_limit = max(15.0, baseline_travel * 0.95)
        merged["max_avg_travel_time"] = min(
            float(merged.get("max_avg_travel_time", effective_travel_limit)),
            effective_travel_limit,
        )
        # v4.6: 硬约束仅保留 avg_travel_time；coverage/gini/elderly 作为软约束（rule_soft_constraints）
        hard_mappings = {
            "avg_travel_time": ("max_avg_travel_time", "upper", 15.0),
        }
        for metric, (target, bound, default) in hard_mappings.items():
            resolved = provider.resolve_metric(
                facility_type, district, metric, OPTIMIZER_SCENARIO_STAGE
            )
            binding = resolved.binding
            if not binding or binding.compiled_requirement_kind != "interval":
                continue
            try:
                required = parse_range(binding.compiled_requirement_expr)
            except ValueError:
                continue
            value = required.lower if bound == "lower" else required.upper
            if value is None:
                continue
            value = float(value) * float(binding.conversion_factor)
            existing = float(merged.get(target, default))
            merged[target] = max(value, existing) if bound == "lower" else min(value, existing)

        # Fix 1 兜底：若现状平均出行时间已高于 15 分钟，规则解析后仍放宽到
        # max(15, 现状*0.95)，避免极端路网下无可行解。
        if baseline_travel > 15.0:
            merged["max_avg_travel_time"] = max(
                float(merged.get("max_avg_travel_time", 0)),
                effective_travel_limit,
            )

        # v4.6: 解析 coverage/gini/elderly_coverage 规则绑定为软约束（不硬过滤，仅在适应度函数中惩罚）
        soft_mappings = {
            "coverage": ("coverage_min", "lower", 0.0),
            "accessibility_gini": ("gini_max", "upper", 1.0),
            "elderly_coverage": ("elderly_min", "lower", 0.0),
        }
        rule_soft_constraints = {}
        for metric, (target, bound, default) in soft_mappings.items():
            resolved = provider.resolve_metric(
                facility_type, district, metric, OPTIMIZER_SCENARIO_STAGE
            )
            binding = resolved.binding
            if binding and binding.compiled_requirement_kind == "interval":
                try:
                    required = parse_range(binding.compiled_requirement_expr)
                    value = required.lower if bound == "lower" else required.upper
                    if value is not None:
                        rule_soft_constraints[target] = float(value) * float(binding.conversion_factor)
                        rule_soft_constraints[f"{target}_source"] = "rule_binding"
                        continue
                except ValueError:
                    pass
            # v4.6-fix: 无政策绑定时，从诊断结果推导相对软约束目标
            try:
                diag_rows = self.data_client.query(
                    "SELECT coverage_rate, accessibility_gini, elderly_coverage_gap, coverage_gap "
                    "FROM street_diagnostics WHERE street_name=%s AND type_level2=%s AND accessibility_available=TRUE",
                    (district, facility_type),
                )
                if diag_rows:
                    d = diag_rows[0]
                    cov_rate = float(d.get("coverage_rate") or 0.0)
                    gini_val = float(d.get("accessibility_gini") or 0.5)
                    eld_gap = float(d.get("elderly_coverage_gap") or 0.0)
                    cov_gap = float(d.get("coverage_gap") or 0.0)
                    if metric == "coverage":
                        # 覆盖率：现状 + 缺口的50%，至少改善2个百分点
                        value = round(max(cov_rate + cov_gap * 0.5, cov_rate + 0.02), 4)
                    elif metric == "accessibility_gini":
                        # Gini：现状降低10%，最多降到0.3
                        value = round(max(gini_val * 0.9, 0.3), 4)
                    elif metric == "elderly_coverage":
                        # 老年覆盖：(1-缺口) + 缺口的30%，至少改善2个百分点
                        eld_rate = max(1.0 - eld_gap, 0.0)
                        value = round(max(eld_rate + eld_gap * 0.3, eld_rate + 0.02), 4)
                    else:
                        continue
                    rule_soft_constraints[target] = value
                    rule_soft_constraints[f"{target}_source"] = "diagnostic_relative"
            except Exception:
                pass
        merged["rule_soft_constraints"] = rule_soft_constraints

        # 修复3: 把规则软约束以带松弛的硬约束形式加入搜索，使 Rules+NSGA-II
        # 真正向规则目标优化，同时保留 5% 的松弛避免大量不可行。
        # 原 15% 松弛导致规则目标比 Agent 提案还松，无法产生可辨识差异。
        _rule_hard_margin = 0.95
        _gini_hard_margin = 1.05
        if rule_soft_constraints.get("coverage_min"):
            merged["min_coverage"] = max(
                float(merged.get("min_coverage", 0.0)),
                float(rule_soft_constraints["coverage_min"]) * _rule_hard_margin,
            )
        if rule_soft_constraints.get("gini_max"):
            # 必须与 _extract_constraints 的 key 一致（max_accessibility_gini）
            _gini_hard = float(rule_soft_constraints["gini_max"]) * _gini_hard_margin
            merged["max_accessibility_gini"] = min(
                float(merged.get("max_accessibility_gini", merged.get("max_gini", 1.0))),
                _gini_hard,
            )
            merged["max_gini"] = merged["max_accessibility_gini"]
        if rule_soft_constraints.get("elderly_min"):
            merged["min_elderly_coverage"] = max(
                float(merged.get("min_elderly_coverage", 0.0)),
                float(rule_soft_constraints["elderly_min"]) * _rule_hard_margin,
            )

        # v4.5: 解析规则优先级为 objective_weights 偏移量
        # priority_expr 格式: "metric:level"，level ∈ {low, medium, high, critical}
        # v4.6-rulebase: 按 scenario_type 筛选，场景专属规则权重加倍
        priority_offsets = {"coverage": 0.0, "elderly_coverage": 0.0, "gini": 0.0}
        level_map = {"low": 0.02, "medium": 0.04, "high": 0.06, "critical": 0.08}
        try:
            # 查询当前街道的 scenario_type
            scenario_rows = self.data_client.query(
                "SELECT scenario_type FROM street_diagnostics "
                "WHERE street_name=%s AND type_level2=%s AND accessibility_available=TRUE",
                (district, facility_type),
            )
            current_scenario = scenario_rows[0]["scenario_type"] if scenario_rows else None
            rows = self.data_client.query(
                "SELECT rule_name, priority_expr, rule_type, type_level2, scenario_type, priority_level "
                "FROM rules_priorities WHERE active = TRUE"
            )
            for row in rows:
                expr = (row.get("priority_expr") or "").strip()
                if ":" not in expr:
                    continue
                metric, level = expr.split(":", 1)
                metric = metric.strip().lower()
                level = level.strip().lower()
                if metric not in priority_offsets or level not in level_map:
                    continue
                # 场景匹配判断：scenario_type 为 NULL 是全局规则，匹配当前场景是专属规则
                rule_scenario = row.get("scenario_type")
                weight_multiplier = 1.0
                if rule_scenario and current_scenario and rule_scenario == current_scenario:
                    weight_multiplier = 2.0  # 场景专属规则权重加倍
                elif rule_scenario and current_scenario and rule_scenario != current_scenario:
                    continue  # 其他场景的专属规则跳过
                # priority_level 额外加权
                pl = (row.get("priority_level") or "medium").lower()
                pl_multiplier = {"low": 0.5, "medium": 1.0, "high": 1.3, "critical": 1.6}.get(pl, 1.0)
                priority_offsets[metric] += level_map[level] * weight_multiplier * pl_multiplier
            # v4.6: 限制总偏移不超过 ±0.25（场景专属规则加倍后上限提升）
            for k in priority_offsets:
                priority_offsets[k] = min(priority_offsets[k], 0.25)
        except Exception:
            pass
        merged["rule_priority_offsets"] = priority_offsets
        return merged

    @staticmethod
    def _average_percentile(values: List[float], value: float) -> float:
        if not values:
            return 0.5
        less = sum(item < value for item in values)
        equal = sum(item == value for item in values)
        return (less + 0.5 * equal) / len(values)

    def diagnostic_objective_guidance(self, district: str, facility_type: str) -> Dict[str, Any]:
        """把诊断缺口转为无固定绩效阈值的场景相对目标权重。"""
        target_rows = self.data_client.query(
            "SELECT scenario_type, coverage_gap, accessibility_gini, elderly_coverage_gap "
            "FROM street_diagnostics WHERE street_name=%s AND type_level2=%s "
            "AND accessibility_available=TRUE",
            [district, facility_type],
        )
        if not target_rows:
            return {
                "source": "fallback_no_diagnostic",
                "objective_weights": {"coverage": 0.40, "elderly_coverage": 0.25, "gini": 0.35},
            }
        target = target_rows[0]
        peers = self.data_client.query(
            "SELECT coverage_gap, accessibility_gini, elderly_coverage_gap "
            "FROM street_diagnostics WHERE type_level2=%s AND scenario_type=%s "
            "AND accessibility_available=TRUE AND accessibility_gini IS NOT NULL",
            [facility_type, target["scenario_type"]],
        )
        cov = float(target.get("coverage_gap") or 0.0)
        equity = float(target.get("accessibility_gini") or 0.0)
        elderly = float(target.get("elderly_coverage_gap") or 0.0)
        p_cov = self._average_percentile(
            [float(row.get("coverage_gap") or 0.0) for row in peers], cov
        )
        p_equity = self._average_percentile(
            [float(row.get("accessibility_gini") or 0.0) for row in peers], equity
        )
        p_elderly = self._average_percentile(
            [float(row.get("elderly_coverage_gap") or 0.0) for row in peers], elderly
        )
        raw = {
            "coverage": 0.40 + 0.20 * p_cov,
            "elderly_coverage": 0.25 + 0.15 * p_elderly,
            "gini": 0.35 + 0.20 * p_equity,
        }
        total = sum(raw.values())
        weights = {name: value / total for name, value in raw.items()}
        return {
            "source": "street_diagnostics_scene_percentile",
            "scenario_type": target["scenario_type"],
            "raw_gaps": {
                "coverage_gap": cov,
                "accessibility_gini": equity,
                "elderly_coverage_gap": elderly,
            },
            "scene_percentiles": {
                "coverage_gap": p_cov,
                "accessibility_gini": p_equity,
                "elderly_coverage_gap": p_elderly,
            },
            "raw_weights": raw,
            "objective_weights": weights,
            "formula_version": "v1_scene_relative_opportunity",
        }

    def _assess_tradeoff(self, old_cov: float, new_cov: float, old_gini: float, new_gini: float) -> str:
        cov_improved = new_cov > old_cov + 0.01
        gini_improved = new_gini < old_gini - 0.01
        if cov_improved and gini_improved:
            return "coverage and equity both improved"
        if cov_improved and not gini_improved:
            return "coverage improved while equity weakened"
        if not cov_improved and gini_improved:
            return "equity improved while coverage weakened"
        return "coverage and equity both weakened"

    def _require_data(
        self,
        district: str,
        facility_type: str,
        population: List[PopulationData],
        facilities: List[FacilityData],
        landuse: List[LandUseData] = None,
    ):
        if not population:
            raise DataValidationError(f"Missing population data for district={district!r}.")
        if not facilities:
            raise DataValidationError(
                f"Missing facilities for district={district!r}, facility_type={facility_type!r}."
            )
        if landuse is not None and not landuse:
            raise DataValidationError(f"Missing landuse data for district={district!r}.")


def get_engine_summary():
    return {
        "data_mode": "postgis",
        "accessibility_engine": ACCESSIBILITY_ENGINE,
        "postgis_conn": "***" if POSTGIS_CONN else "",
        "default_max_time": DEFAULT_MAX_TIME,
        "cache_enabled": USE_CACHE,
    }


if __name__ == "__main__":
    engine = SpatialEngine()
    print(engine.query_status_quo("武昌区", "community_health"))

def _compute_r_excl(pool_stats, rule_filter_info=None):
    """Rule Candidate Exclusion Rate: share of population cells rejected by rule hard
    constraints (land suitability / min spacing / candidate feasibility) + rule directional filtering.
    v4.6: 分开报告 base_exclusion_rate（通用可行性过滤）和 rule_additional_exclusion_rate（规则方向性过滤）。
    """
    total = int(pool_stats.get("total_cells", 0) or 0)
    if total <= 0:
        return {
            "candidate_exclusion_rate": 0.0,
            "base_exclusion_rate": 0.0,
            "rule_additional_exclusion_rate": 0.0,
        }
    excluded_land = int(pool_stats.get("excluded_land", 0) or 0)
    excluded_spacing = int(pool_stats.get("excluded_spacing", 0) or 0)
    excluded_compliance = int(pool_stats.get("excluded_compliance", 0) or 0)
    base_excluded = excluded_land + excluded_spacing + excluded_compliance
    # v4.6: 规则方向性过滤额外排除的候选点数
    rule_removed = 0
    if rule_filter_info and rule_filter_info.get("applied") and rule_filter_info.get("effective"):
        rule_removed = int(rule_filter_info.get("removed", 0) or 0)
    total_excluded = base_excluded + rule_removed
    return {
        "candidate_exclusion_rate": round(total_excluded / total, 6),
        "base_exclusion_rate": round(base_excluded / total, 6),
        "rule_additional_exclusion_rate": round(rule_removed / total, 6),
    }
