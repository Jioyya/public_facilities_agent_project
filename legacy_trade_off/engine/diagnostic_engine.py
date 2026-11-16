"""
diagnostic_engine.py — 街道级诊断引擎

功能：
1. 对指定街道进行设施供需诊断（覆盖率、Gini、密度、缺口识别）
2. 结合 RuleStandardResolver 获取规划标准，判定问题严重程度
3. 优化后验证：对比优化前后的指标变化（网络距离精确计算）
4. 所有结果持久化到 PostGIS（street_diagnostics / optimization_validation）

设计原则：
- 诊断阶段使用 straight_line（快），验证阶段使用 network（准）
- 纯 Python 计算，不依赖复杂 SQL，便于审计和复现
- 返回结构化 dataclass，供上层直接序列化为 CSV/JSON
"""

import json
import time
from typing import Dict, List, Optional, Tuple

from trade_off.data.postgis_client import BoundaryData, FacilityData, PopulationData, PostGISClient
from trade_off.legacy_four_agent.engine.rule_standard_resolver import DiagnosticStandard, RuleStandardResolver
# P3：三层分类唯一事实源（旧 _determine_scenario_type 两处副本删除）
from trade_off.legacy_four_agent.engine.scenario_rules import classify_morphology
from trade_off.legacy_four_agent.backend.spatial_metrics import (
    CoverageCalculator,
    FacilityDensityCalculator,
    StreetDiagnosticMetrics,
)
from trade_off.knowledge.legacy.metric_standards import MetricStandardResolver as MetricResolver


class DiagnosticEngine:
    """
    街道级诊断引擎。

    职责边界：
    - 读取指定街道的村庄人口、现有设施、边界面积
    - 计算覆盖率、Gini、设施密度、缺口
    - 调用 RuleStandardResolver 匹配规划标准
    - 单街道调用可给出临时判定；批量样本可按评价方法表二次分类
    - 诊断结果写入 street_diagnostics 表
    - 优化后验证结果写入 optimization_validation 表

    与 SpatialEngine 的区别：
    - DiagnosticEngine 关注"诊断"（发现问题、定标准、算缺口）
    - SpatialEngine 关注"优化"（选址、算法、Pareto搜索）
    """

    def __init__(self, client: PostGISClient):
        self.client = client
        self.resolver = RuleStandardResolver(client)
        self.metric_resolver = MetricResolver(client)

    def _street_isf(self, street_name: str) -> Optional[float]:
        """读取街道 ISF（不透水面占比）。行缺失或值 NULL → None（上层 fail-fast）。"""
        rows = self.client.query(
            "SELECT isf FROM street_isf WHERE district_name = %s", [street_name]
        )
        if rows and rows[0]["isf"] is not None:
            return float(rows[0]["isf"])
        return None

    # -----------------------------------------------------------------------
    # 公共接口：单街道诊断
    # -----------------------------------------------------------------------

    def diagnose_street(
        self,
        street_name: str,
        type_level2: str,
        catchment_meters: int = 1250,
        mode: str = "straight_line",
        network_engine=None,
        boundary=None,
        travel_mode: str = "walk",
        max_time: int = 15,
        defer_classification: bool = False,
    ) -> StreetDiagnosticMetrics:
        """
        对单个街道进行完整诊断。

        计算流程：
        1. 获取街道下辖村庄人口、现有设施、边界面积
        2. 计算覆盖率（CoverageCalculator），含老年覆盖率
        3. 读取人口加权机会可达性 Gini（主指标）与出行时间 Gini（辅助指标）
        4. 计算设施密度（FacilityDensityCalculator）
        5. 调用 RuleStandardResolver 获取该 type_level2 的标准
        6. 调用 MetricStandardResolver 获取 elderly_coverage 标准
        7. 计算机会缺口：coverage_gap、equity_gap、elderly_coverage_gap
        8. 使用 DynamicCDIWeighter 根据区域特征计算动态权重，纳入 CDI
        9. 单街道模式给出临时判定；正式批处理延迟到完整样本的相对分类
        10. 判定 scenario_type
        11. 结果持久化到 street_diagnostics 表
        """
        t0 = time.perf_counter()

        # 1. 加载数据
        villages = self._get_street_villages(street_name)
        # Demand remains inside the street, while supply may cross the
        # administrative boundary.  The straight-line prefilter is only a
        # safe upper bound; the final inclusion is still decided by the
        # 15-minute network path in CoverageCalculator.
        local_facilities = self._get_street_facilities(
            street_name, type_level2, supply_buffer_m=0
        )
        supply_facilities = self._get_street_facilities(
            street_name, type_level2, supply_buffer_m=catchment_meters
        )
        area_km2 = self._get_street_area(street_name)
        district = self._get_street_district(street_name)

        total_pop = sum(v.population for v in villages)
        elderly_pop = sum(v.elderly_pop for v in villages)
        child_pop = sum(v.child_pop for v in villages)
        elderly_ratio = elderly_pop / total_pop if total_pop > 0 else 0.0
        child_ratio = child_pop / total_pop if total_pop > 0 else 0.0
        pop_density = total_pop / area_km2 if area_km2 > 0 else 0.0

        # 2. 计算覆盖率（network 模式使用 OSMnx 真实路网）
        if mode == "network":
            if network_engine is None or boundary is None:
                raise ValueError("network 模式必须提供 network_engine 和 boundary")
            coverage_result = CoverageCalculator.compute(
                facilities=supply_facilities,
                population=villages,
                mode="network",
                network_engine=network_engine,
                boundary=boundary,
                travel_mode=travel_mode,
                max_time=max_time,
            )
        else:
            coverage_result = CoverageCalculator.compute(
                facilities=supply_facilities,
                population=villages,
                mode=mode,
                catchment_meters=catchment_meters,
            )

        # 3. 公平指标：机会公平是诊断、优化和验证共用的主指标；出行公平仅辅助解释。
        available = coverage_result.accessibility_available
        accessibility_gini = coverage_result.accessibility_gini if available else None
        travel_time_gini = coverage_result.travel_time_gini if available else None
        # 决策用公平值：不可达（available=False）时按 0 处理，equity 不参与缺口/严重度，
        # coverage 主导；Gini 在库中写 NULL，避免“公平地不可达”被误读为公平。
        gini = accessibility_gini if available else 0.0

        # 4. 计算设施密度
        density_result = FacilityDensityCalculator.compute_with_population(
            local_facilities, area_km2, total_pop
        )

        # 5. 获取规划标准；四个评价指标统一优先读取已审核 rules_norm。
        standard = self.resolver.resolve_standard(type_level2, district)
        metric_standards = self.metric_resolver.resolve_many(
            type_level2,
            ["coverage", "gini", "elderly_coverage", "avg_travel_time", "facility_density_per_1k"],
            district,
        )
        if metric_standards["coverage"].standard_value is not None:
            standard.coverage_standard = float(metric_standards["coverage"].standard_value)
        if metric_standards["gini"].standard_value is not None:
            standard.gini_threshold = float(metric_standards["gini"].standard_value)
        if metric_standards["elderly_coverage"].standard_value is not None:
            standard.elderly_coverage_standard = float(
                metric_standards["elderly_coverage"].standard_value
            )
        if metric_standards["avg_travel_time"].standard_value is not None:
            standard.max_travel_time_min = int(
                metric_standards["avg_travel_time"].standard_value
            )
        density_standard = metric_standards["facility_density_per_1k"].standard_value
        if density_standard is not None:
            standard.facility_density_per_1k = float(density_standard)
        standard.rule_ids = sorted(
            set(standard.rule_ids)
            | {
                rule_id
                for metric_standard in metric_standards.values()
                for rule_id in metric_standard.rule_ids
            }
        )

        # 7. 计算缺口
        coverage_gap = max(0.0, standard.coverage_standard - coverage_result.coverage_rate)
        actual_per_1k = density_result.facility_density_per_1k
        equity_gap = max(0.0, gini - standard.gini_threshold)
        elderly_coverage_rate = (
            coverage_result.elderly_covered / coverage_result.elderly_total
            if coverage_result.elderly_total > 0 else 0.0
        )
        elderly_coverage_gap = max(
            0.0,
            standard.elderly_coverage_standard - elderly_coverage_rate,
        )

        # 8. 动态 CDI 权重
        weighter = DynamicCDIWeighter()
        district_profile = {
            "elderly_ratio": elderly_ratio,
            "pop_density": pop_density,
            "gini": gini,
        }
        cdi_weights = weighter.compute_weights(district_profile)

        # 9. 正式批处理采用两遍诊断：第一遍只生成原始指标，待同类完整样本
        # 就绪后再按评价方法统一计算相对主问题和严重度。
        if defer_classification:
            primary_issue, severity = "pending_relative", "pending"
        else:
            primary_issue, severity = self._identify_issue_and_severity(
                coverage_result.coverage_rate,
                gini,
                elderly_coverage_gap,
                standard,
                standard.elderly_coverage_standard,
            )

        # 10. 判定建成形态（P3：三层分类唯一实现 engine.scenario_rules；
        # 修复旧 bug——此处原未传 isf，默认 0.0 导致全街道误判为低建成度）
        scenario_type = classify_morphology(isf=self._street_isf(street_name))

        # 11. 组装结果
        metrics = StreetDiagnosticMetrics(
            street_name=street_name,
            district_name=district,
            total_pop=total_pop,
            elderly_pop=elderly_pop,
            child_pop=child_pop,
            elderly_ratio=elderly_ratio,
            child_ratio=child_ratio,
            population_density=pop_density,
            area_km2=area_km2,
            facility_count=len(local_facilities),
            facility_density_per_1k=actual_per_1k,
            avg_facility_spacing_km=density_result.avg_spacing_km,
            coverage_rate=coverage_result.coverage_rate,
            avg_travel_time_min=coverage_result.avg_travel_time_min,
            accessibility_available=available,
            accessibility_gini=accessibility_gini,
            travel_time_gini=travel_time_gini,
            coverage_gap=coverage_gap,
            equity_gap=(equity_gap if available else None),
            elderly_coverage_gap=elderly_coverage_gap,
            primary_issue=primary_issue,
            severity=severity,
            scenario_type=scenario_type,
            cdi_weights=cdi_weights,
        )

        # 12. 持久化
        self._persist_diagnostics(metrics, type_level2, standard, time.perf_counter() - t0)
        return metrics

    # -----------------------------------------------------------------------
    # 公共接口：批量诊断
    # -----------------------------------------------------------------------

    def diagnose_all_streets(
        self,
        type_level2: str,
        catchment_meters: int = 1250,
        mode: str = "straight_line",
    ) -> List[StreetDiagnosticMetrics]:
        """
        对数据库中所有街道进行批量诊断。

        返回：
            List[StreetDiagnosticMetrics]
        """
        street_names = self._get_all_street_names()
        results = []
        for name in street_names:
            try:
                m = self.diagnose_street(name, type_level2, catchment_meters, mode)
                results.append(m)
            except Exception as exc:
                print(f"[DiagnosticEngine] 诊断街道 '{name}' 失败: {exc}")
        return results

    # -----------------------------------------------------------------------
    # 公共接口：优化后验证
    # -----------------------------------------------------------------------

    def validate_after_opt(
        self,
        street_name: str,
        proposed_facilities: List[Dict],
        type_level2: str,
        network_engine,
        boundary: BoundaryData,
        algorithm: str = "",
        objective: str = "balanced",
        max_time: int = 30,
        travel_mode: str = "walk",
    ) -> Dict:
        """
        优化后验证：对比优化前后的指标变化（网络距离精确验证）。

        这是 "Diagnosis -> Prescription -> Optimization -> Validation" 闭环的最后一步。
        与 diagnose_street() 的区别：
        - 使用 network 模式（OSMnx 网络距离）而非 straight_line
        - 对比 before（现有设施）和 after（现有 + 新增设施）
        - 计算 DeltaCoverage、DeltaGini、Improvement Ratio
        - 判定是否达到标准（meets_standard）

        参数：
            street_name: 街道名称
            proposed_facilities: 新增设施列表（dict，含 lon/lat；机会权重固定为1）
            type_level2: 设施二级分类
            network_engine: NetworkAccessibilityEngine 实例
            boundary: BoundaryData
            algorithm: 优化算法名（用于记录和统计）
            objective: 优化目标（balanced/coverage/equity）
            max_time: 最大出行时间（分钟）
            travel_mode: 出行方式

        返回：
            Dict 包含 before/after 所有指标、变化量、是否达标，并持久化到 optimization_validation 表
        """
        # 获取街道数据
        villages = self._get_street_villages(street_name)
        speed_kmh = {"walk": 5.0, "bike": 15.0, "drive": 30.0}.get(travel_mode, 5.0)
        supply_buffer_m = max(1250, int(speed_kmh * max_time / 60.0 * 1000.0))
        existing_facilities = self._get_street_facilities(
            street_name, type_level2, supply_buffer_m=supply_buffer_m
        )
        district = self._get_street_district(street_name)
        standard = self.resolver.resolve_standard(type_level2, district)
        metric_standards = self.metric_resolver.resolve_many(
            type_level2,
            ["coverage", "gini", "elderly_coverage", "avg_travel_time", "facility_density_per_1k"],
            district,
        )
        if metric_standards["coverage"].standard_value is not None:
            standard.coverage_standard = float(metric_standards["coverage"].standard_value)
        if metric_standards["gini"].standard_value is not None:
            standard.gini_threshold = float(metric_standards["gini"].standard_value)
        if metric_standards["elderly_coverage"].standard_value is not None:
            standard.elderly_coverage_standard = float(
                metric_standards["elderly_coverage"].standard_value
            )
        if metric_standards["avg_travel_time"].standard_value is not None:
            standard.max_travel_time_min = int(
                metric_standards["avg_travel_time"].standard_value
            )

        if not villages:
            raise ValueError(f"街道 '{street_name}' 没有人口数据")

        # Before：现有设施
        before_coverage = CoverageCalculator.compute(
            facilities=existing_facilities,
            population=villages,
            mode="network",
            network_engine=network_engine,
            boundary=boundary,
            travel_mode=travel_mode,
            max_time=max_time,
        )
        before_gini = before_coverage.accessibility_gini
        before_travel_time_gini = before_coverage.travel_time_gini

        # After：现有 + 新增
        new_facilities = [
            FacilityData(
                facility_id=f"proposed_{i}",
                name=pf.get("name", f"proposed_{i}"),
                lon=float(pf["lon"]),
                lat=float(pf["lat"]),
                facility_type=type_level2,
                capacity=1.0,
            )
            for i, pf in enumerate(proposed_facilities)
        ]
        all_facilities = existing_facilities + new_facilities

        after_coverage = CoverageCalculator.compute(
            facilities=all_facilities,
            population=villages,
            mode="network",
            network_engine=network_engine,
            boundary=boundary,
            travel_mode=travel_mode,
            max_time=max_time,
        )
        after_gini = after_coverage.accessibility_gini
        after_travel_time_gini = after_coverage.travel_time_gini

        # 计算变化量
        delta_coverage = after_coverage.coverage_rate - before_coverage.coverage_rate
        delta_gini = after_gini - before_gini
        delta_travel_time_gini = after_travel_time_gini - before_travel_time_gini
        delta_elderly = after_coverage.elderly_coverage - before_coverage.elderly_coverage

        # CDI 计算
        before_cdi = self._compute_cdi(before_coverage.coverage_rate, before_gini, existing_facilities, villages, standard)
        after_cdi = self._compute_cdi(after_coverage.coverage_rate, after_gini, all_facilities, villages, standard)
        improvement_ratio = (before_cdi - after_cdi) / before_cdi if before_cdi > 0 else 0.0

        meets_standard = (
            after_coverage.coverage_rate >= standard.coverage_standard
            and after_gini <= standard.gini_threshold
            and after_coverage.elderly_coverage >= standard.elderly_coverage_standard
            and after_coverage.avg_travel_time_min <= standard.max_travel_time_min
        )

        result = {
            "street_name": street_name,
            "type_level2": type_level2,
            "algorithm": algorithm,
            "objective": objective,
            "before": {
                "coverage": before_coverage.coverage_rate,
                "gini": before_gini,
                "accessibility_gini": before_gini,
                "travel_time_gini": before_travel_time_gini,
                "elderly_coverage": before_coverage.elderly_coverage,
                "avg_travel_time_min": before_coverage.avg_travel_time_min,
                "facility_count": len(existing_facilities),
                "cdi": before_cdi,
            },
            "after": {
                "coverage": after_coverage.coverage_rate,
                "gini": after_gini,
                "accessibility_gini": after_gini,
                "travel_time_gini": after_travel_time_gini,
                "elderly_coverage": after_coverage.elderly_coverage,
                "avg_travel_time_min": after_coverage.avg_travel_time_min,
                "facility_count": len(all_facilities),
                "cdi": after_cdi,
            },
            "delta_coverage": delta_coverage,
            "delta_gini": delta_gini,
            "delta_accessibility_gini": delta_gini,
            "delta_travel_time_gini": delta_travel_time_gini,
            "delta_elderly_coverage": delta_elderly,
            "improvement_ratio": improvement_ratio,
            "meets_standard": meets_standard,
            "standard": standard.to_dict(),
        }

        self._persist_validation(result)
        return result

    # -----------------------------------------------------------------------
    # 内部辅助方法
    # -----------------------------------------------------------------------

    def _get_street_villages(self, street_name: str) -> List[PopulationData]:
        """Use the canonical 100 m population source shared with optimization.

        The former direct query used the coarse vector fallback while
        SpatialEngine preferred ``data_pop_raster_tiled``.  That made a
        benchmark's recomputed 15-minute baseline differ from cached diagnosis. Routing
        both stages through PostGISClient keeps cells, totals and age groups
        identical while still clipping demand to the target street.
        """
        return self.client.get_population_raster(street_name, resolution=100)

    def _get_street_facilities(
        self,
        street_name: str,
        type_level2: str,
        supply_buffer_m: int = 1250,
    ) -> List[FacilityData]:
        """Return nearby supply while keeping demand assigned to the street.

        Facilities inside the street and immediately across its boundary are
        preselected by straight-line distance. Network accessibility later
        decides whether each facility is actually reachable within max_time.
        """
        sql = """
            SELECT f.facility_id, f.name,
                   ST_X(f.geom) AS lon, ST_Y(f.geom) AS lat,
                   f.bed_count, f.staff_count
            FROM data_facilities_health f
            JOIN data_boundaries b
              ON ST_DWithin(f.geom::geography, b.geom::geography, %s)
            WHERE b.district_name = %s
              AND (f.type_level2 = %s OR f.type_level2_zh = %s OR f.type_level3_zh = %s
                   OR f.type_level3 = %s OR f.type = %s)
        """
        rows = self.client.query(
            sql,
            [
                supply_buffer_m,
                street_name,
                type_level2,
                type_level2,
                type_level2,
                type_level2,
                type_level2,
            ],
        )
        return [
            FacilityData(
                facility_id=r["facility_id"],
                name=r["name"],
                lon=float(r["lon"]),
                lat=float(r["lat"]),
                facility_type=type_level2,
                # 机会可达性等权：床位和人员仅保留为描述元数据，不作为供给权重。
                capacity=1.0,
                beds=int(r.get("bed_count") or 0),
                staff_count=int(r.get("staff_count") or 0),
                established_year=2020,
            )
            for r in rows
        ]

    def _get_street_area(self, street_name: str) -> float:
        """获取街道面积（平方公里）。"""
        rows = self.client.query(
            "SELECT COALESCE(ST_Area(geom::geography) / 1000000, 0) AS area_km2 FROM data_boundaries WHERE district_name = %s",
            [street_name],
        )
        return float(rows[0]["area_km2"]) if rows else 0.0

    def _get_street_district(self, street_name: str) -> str:
        """获取街道所属行政区。"""
        rows = self.client.query(
            "SELECT county_name FROM data_boundaries WHERE district_name = %s LIMIT 1",
            [street_name],
        )
        return rows[0]["county_name"] if rows else ""

    def _get_all_street_names(self) -> List[str]:
        """获取所有街道名称。"""
        rows = self.client.query("SELECT district_name FROM data_boundaries ORDER BY district_name")
        return [r["district_name"] for r in rows]

    def _compute_cdi(
        self,
        coverage: float,
        gini: float,
        facilities: List[FacilityData],
        villages: List[PopulationData],
        standard: DiagnosticStandard,
        elderly_coverage_gap: float = 0.0,
        cdi_weights: Optional[Dict[str, float]] = None,
    ) -> float:
        """
        计算综合缺口指数 Composite Deficit Index (CDI)。

        支持动态权重：根据区域人口特征（老龄化率、密度、基尼系数）
        自动调整 coverage / equity / elderly 的权重分配；不包含床位或承载能力。
        """
        coverage_gap = max(0.0, standard.coverage_standard - coverage)
        equity_gap = max(0.0, gini - standard.gini_threshold)
        weights = cdi_weights or {"coverage": 0.50, "equity": 0.30, "elderly": 0.20}
        active = {
            name: max(float(weights.get(name, 0.0)), 0.0)
            for name in ("coverage", "equity", "elderly")
        }
        total_weight = sum(active.values()) or 1.0
        return (
            active["coverage"] / total_weight * coverage_gap
            + active["equity"] / total_weight * equity_gap
            + active["elderly"] / total_weight * elderly_coverage_gap
        )

    def _identify_issue_and_severity(
        self,
        coverage: float,
        gini: float,
        elderly_coverage_gap: float,
        standard: DiagnosticStandard,
        elderly_coverage_standard: float,
    ) -> Tuple[str, str]:
        """
        单街道/兼容模式的临时绝对判定。

        单任务不调用本函数作为批量最终标签；完整样本计算结束后由
        relative_diagnostic_classifier 按评价方法表统一回写。

        返回：
            (primary_issue, severity)
            primary_issue: 'coverage' / 'equity' / 'elderly_coverage' / 'none'
            severity: 'critical' / 'high' / 'medium' / 'low'
        """
        coverage_gap = max(0.0, standard.coverage_standard - coverage)
        equity_gap = max(0.0, gini - standard.gini_threshold)

        gaps = {
            "coverage": coverage_gap,
            "equity": equity_gap,
            "elderly_coverage": elderly_coverage_gap,
        }
        primary_issue = max(gaps, key=gaps.get)
        max_gap = gaps[primary_issue]

        if max_gap <= 0.01:
            return "none", "low"
        if max_gap >= 0.30 or (primary_issue == "coverage" and coverage < 0.5):
            severity = "critical"
        elif max_gap >= 0.15:
            severity = "high"
        elif max_gap >= 0.05:
            severity = "medium"
        else:
            severity = "low"

        if severity == "low" and primary_issue != "none":
            primary_issue = "none"
        return primary_issue, severity

    # -----------------------------------------------------------------------
    # 动态 CDI 权重器
    # -----------------------------------------------------------------------
    # -----------------------------------------------------------------------
    # 持久化
    # -----------------------------------------------------------------------

    def _persist_diagnostics(
        self,
        metrics: StreetDiagnosticMetrics,
        type_level2: str,
        standard: DiagnosticStandard,
        elapsed_sec: float,
    ) -> None:
        """将诊断结果写入 street_diagnostics 表。"""
        try:
            self.client.execute(
                """
                INSERT INTO street_diagnostics (
                    street_name, district_name, type_level2,
                    total_pop, elderly_pop, child_pop, elderly_ratio,
                    area_km2, population_density,
                    facility_count, facility_density_per_1k, avg_facility_spacing_km,
                    coverage_rate, accessibility_gini, travel_time_gini,
                    accessibility_available, avg_travel_time_min,
                    coverage_gap, equity_gap, elderly_coverage_gap,
                    primary_issue, severity, scenario_type,
                    coverage_standard, gini_threshold,
                    rule_ids, standard_source,
                    diagnostic_time_sec, cdi_weights
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                          %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                          %s)
                ON CONFLICT (street_name, type_level2) DO UPDATE SET
                    district_name = EXCLUDED.district_name,
                    total_pop = EXCLUDED.total_pop,
                    elderly_pop = EXCLUDED.elderly_pop,
                    child_pop = EXCLUDED.child_pop,
                    elderly_ratio = EXCLUDED.elderly_ratio,
                    area_km2 = EXCLUDED.area_km2,
                    population_density = EXCLUDED.population_density,
                    facility_count = EXCLUDED.facility_count,
                    facility_density_per_1k = EXCLUDED.facility_density_per_1k,
                    avg_facility_spacing_km = EXCLUDED.avg_facility_spacing_km,
                    coverage_rate = EXCLUDED.coverage_rate,
                    accessibility_gini = EXCLUDED.accessibility_gini,
                    travel_time_gini = EXCLUDED.travel_time_gini,
                    accessibility_available = EXCLUDED.accessibility_available,
                    avg_travel_time_min = EXCLUDED.avg_travel_time_min,
                    coverage_gap = EXCLUDED.coverage_gap,
                    equity_gap = EXCLUDED.equity_gap,
                    elderly_coverage_gap = EXCLUDED.elderly_coverage_gap,
                    primary_issue = EXCLUDED.primary_issue,
                    severity = EXCLUDED.severity,
                    scenario_type = EXCLUDED.scenario_type,
                    coverage_standard = EXCLUDED.coverage_standard,
                    gini_threshold = EXCLUDED.gini_threshold,
                    rule_ids = EXCLUDED.rule_ids,
                    standard_source = EXCLUDED.standard_source,
                    diagnostic_time_sec = EXCLUDED.diagnostic_time_sec,
                    cdi_weights = EXCLUDED.cdi_weights,
                    updated_at = NOW()
                """,
                [
                    metrics.street_name,
                    metrics.district_name,
                    type_level2,
                    metrics.total_pop,
                    metrics.elderly_pop,
                    metrics.child_pop,
                    metrics.elderly_ratio,
                    metrics.area_km2,
                    metrics.population_density,
                    metrics.facility_count,
                    metrics.facility_density_per_1k,
                    metrics.avg_facility_spacing_km,
                    metrics.coverage_rate,
                    metrics.accessibility_gini,
                    metrics.travel_time_gini,
                    metrics.accessibility_available,
                    metrics.avg_travel_time_min,
                    metrics.coverage_gap,
                    metrics.equity_gap,
                    metrics.elderly_coverage_gap,
                    metrics.primary_issue,
                    metrics.severity,
                    metrics.scenario_type,
                    standard.coverage_standard,
                    standard.gini_threshold,
                    json.dumps(sorted(set(standard.rule_ids)), ensure_ascii=False)
                    if standard.rule_ids else None,
                    (standard.source or "rule"),
                    round(elapsed_sec, 3),
                    json.dumps(metrics.cdi_weights) if metrics.cdi_weights else None,
                ],
            )
        except Exception as exc:
            print(f"[DiagnosticEngine] 持久化诊断结果失败: {exc}")

    def _persist_validation(self, result: Dict) -> None:
        """将优化验证结果写入 optimization_validation 表。"""
        try:
            if not getattr(self, "_validation_gini_schema_ready", False):
                for column in (
                    "before_accessibility_gini DECIMAL(5,4)",
                    "after_accessibility_gini DECIMAL(5,4)",
                    "before_travel_time_gini DECIMAL(5,4)",
                    "after_travel_time_gini DECIMAL(5,4)",
                    "delta_accessibility_gini DECIMAL(5,4)",
                    "delta_travel_time_gini DECIMAL(5,4)",
                ):
                    self.client.execute(
                        f"ALTER TABLE optimization_validation ADD COLUMN IF NOT EXISTS {column}"
                    )
                self._validation_gini_schema_ready = True
            self.client.execute(
                """
                INSERT INTO optimization_validation (
                    case_id, run_id, type_level2, algorithm, objective,
                    before_coverage, after_coverage,
                    before_gini, after_gini,
                    before_accessibility_gini, after_accessibility_gini,
                    before_travel_time_gini, after_travel_time_gini,
                    before_elderly_coverage, after_elderly_coverage,
                    delta_coverage, delta_gini, delta_accessibility_gini,
                    delta_travel_time_gini, delta_elderly_coverage,
                    meets_standard, metrics_detail
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                          %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    result["street_name"],
                    f"{result['algorithm'] or 'validation'}_{time.time_ns()}",
                    result["type_level2"],
                    result["algorithm"],
                    result["objective"],
                    result["before"]["coverage"],
                    result["after"]["coverage"],
                    result["before"]["gini"],
                    result["after"]["gini"],
                    result["before"]["accessibility_gini"],
                    result["after"]["accessibility_gini"],
                    result["before"]["travel_time_gini"],
                    result["after"]["travel_time_gini"],
                    result["before"]["elderly_coverage"],
                    result["after"]["elderly_coverage"],
                    result["delta_coverage"],
                    result["delta_gini"],
                    result["delta_accessibility_gini"],
                    result["delta_travel_time_gini"],
                    result["delta_elderly_coverage"],
                    result["meets_standard"],
                    json.dumps(result, ensure_ascii=False),
                ],
            )
        except Exception as exc:
            print(f"[DiagnosticEngine] 持久化验证结果失败: {exc}")

class DynamicCDIWeighter:
    """
    根据区域人口特征动态调整 CDI 权重。

    基准权重：coverage=0.50, equity=0.30, elderly=0.20（机会公平口径）
    动态调整逻辑：
    - 深度老龄化（elderly_ratio > 18%）: elderly ↑ +10%, coverage/equity ↓ -5%
    - 高密度城区（pop_density > 15000）: equity ↑ +10%, coverage/elderly ↓ -5%
    - 新区/郊区（pop_density < 3000）: coverage ↑ +10%, equity/elderly ↓ -5%
    - 基尼系数高（gini > 0.35）: equity ↑ +10%, coverage ↓ -5%
    """

    BASE_WEIGHTS = {"coverage": 0.50, "equity": 0.30, "elderly": 0.20}

    def compute_weights(self, district_profile: Dict[str, float]) -> Dict[str, float]:
        """
        根据区域人口特征动态调整 CDI 权重。

        参数:
            district_profile: 字典，包含 elderly_ratio、pop_density、gini 等字段

        返回:
            归一化后的权重字典 {coverage, equity, elderly}
        """
        weights = dict(self.BASE_WEIGHTS)
        elderly_ratio = district_profile.get("elderly_ratio", 0.12)
        density = district_profile.get("pop_density", 5000)
        gini = district_profile.get("gini", 0.25)

        # 深度老龄化
        if elderly_ratio > 0.18:
            weights["elderly"] += 0.10
            weights["coverage"] -= 0.05
            weights["equity"] -= 0.05
        # 高密度城区
        elif density > 15000:
            weights["equity"] += 0.10
            weights["coverage"] -= 0.05
            weights["elderly"] -= 0.05
        # 新区/郊区
        elif density < 3000:
            weights["coverage"] += 0.10
            weights["equity"] -= 0.05
            weights["elderly"] -= 0.05

        # 基尼系数高（独立判断，可与上述条件叠加）
        if gini > 0.35:
            weights["equity"] += 0.10
            weights["coverage"] -= 0.10

        # 确保无负权重
        for k in weights:
            weights[k] = max(0.0, weights[k])

        # 归一化到 1.0
        total = sum(weights.values())
        if total > 0:
            weights = {k: v / total for k, v in weights.items()}
        else:
            weights = dict(self.BASE_WEIGHTS)
        return weights

    def get_base_weights(self) -> Dict[str, float]:
        """返回基准权重（用于对比或重置）。"""
        return dict(self.BASE_WEIGHTS)

    # P3：原 _determine_scenario_type 副本已删除——场景分类唯一实现在
    # engine/scenario_rules.py（classify_morphology / classify_problem_tags）。
