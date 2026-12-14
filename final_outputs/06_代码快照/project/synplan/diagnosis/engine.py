"""四维诊断引擎：街道 × 设施类型 → 底线管控/规模总量/支撑能力/空间品质 诊断行。

指标内核 = 冻结包 diagnostic_engine + spatial_metrics 逐公式照抄（coverage/E2SFCA 基尼/
密度/间距/缺口/严重度阈值）；标准 = diagnosis.standards 三级解析链（逐字段溯源）。

2026-11-11 口径重构：
- 可达性主口径 = 步行路网距离矩阵（network.matrix；basis 留痕进 access/quality detail，
  路网不可用回退直线且 basis="straightline_fallback" 绝不静默）；
- 需求人群按设施类型适龄化（config.demand_col_for）：幼儿园 1-5 岁/小学 5-10 岁/
  中学 10-15 岁/医疗 = 总人口；覆盖/基尼/出行全用该需求列；
- 脆弱群体列按 config.vulnerable_col_for（医疗 = <10+65+，教育 = 1-14 整组），
  规则锚点键仍用 elderly_coverage/child_coverage（config.vulnerable_metric_for）。

四维组织（用户确认的统一轴）：
- 底线管控：现状设施触发硬约束清单（医疗：单设施服务人口 > 10 万触发"增设"约束
  rules_constraints；选址准入类约束在优化阶段以一票否决生效）；
- 规模总量：医疗 = 单设施服务人口压力 vs [3万,10万] 带；教育 = 千人学位需求
  （适龄人口口径）vs 假设容量（EDU_SEATS_PER_FACILITY，用户提供班级数后自动替换）；
- 支撑能力：coverage_gap（主）+ 出行时间超标准分钟数（辅）；
- 空间品质：equity_gap（可达基尼 > 0.40）+ vulnerable_gap（脆弱群体覆盖下限）。
综合 CDI_4d = 0.5·coverage_gap + 0.3·equity_gap + 0.2·vulnerable_gap；
底线触发 → overall severity 至少 critical（一票否决语义）。
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

import numpy as np

from .. import config
from ..dataio import loaders
from ..db.postgis_client import PostGISClient
from ..metrics.kernels import (
    compute_coverage_straight_line,
    density_metrics,
)
from ..network.accessibility import NetworkAccessibilityEngine
from ..network.matrix import compute_coverage_from_matrix, network_distance_matrix
from .standards import DiagnosticStandards, load_all_standards

# 形态分类（冻结包 engine/scenario_rules.py 冻结阈值）
MORPHOLOGY_LOW_MAX = 0.2
MORPHOLOGY_MIXED_MAX = 0.5


def classify_morphology(isf: float | None) -> str:
    """isf 必填（None → unknown，批处理记录而非中断；历史口径为 fail-fast）。"""
    if isf is None:
        return "unknown"
    if isf < MORPHOLOGY_LOW_MAX:
        return "low_built"
    if isf < MORPHOLOGY_MIXED_MAX:
        return "mixed_built"
    return "high_built"


def _severity(gap: float, coverage: float = 1.0, is_coverage: bool = False) -> str:
    """冻结包 _identify_issue_and_severity 阈值口径（0.30/0.15/0.05/0.01 + coverage<0.5）。"""
    if gap <= 0.01:
        return "low"
    if gap >= 0.30 or (is_coverage and coverage < 0.5):
        return "critical"
    if gap >= 0.15:
        return "high"
    if gap >= 0.05:
        return "medium"
    return "low"


@dataclass
class DimensionDiagnosis:
    """单维度诊断输出（名称/主指标/缺口/严重度/规则溯源串）。"""

    dimension: str
    headline: str          # 主指标名
    actual: float | None
    standard: float | None
    gap: float
    severity: str
    provenance: str = ""
    detail: dict = field(default_factory=dict)


@dataclass
class StreetTypeDiagnosis:
    """单街道 × 单设施类型四维诊断结果。"""

    street_name: str
    county: str
    facility_type: str
    domain: str
    # 需求（child_pop = 1-14 岁整组，v3 适龄化口径；0-17 分摊近似已废弃）
    total_pop: float = 0.0
    elderly_pop: float = 0.0
    child_pop: float = 0.0
    elderly_ratio: float = 0.0
    child_ratio: float = 0.0
    area_km2: float = 0.0
    pop_density: float = 0.0
    isf: float | None = None
    scenario_type: str = ""
    # 供给
    facility_count: int = 0
    facility_density_per_1k: float = 0.0
    avg_spacing_km: float | None = None
    n_supply_buffer: int = 0          # 缓冲内供给（含跨界）
    # 支撑能力
    coverage_rate: float = 0.0
    avg_travel_time_min: float = 0.0
    accessibility_gini: float = 0.0
    travel_time_gini: float = 0.0
    accessibility_available: bool = False
    # 品质（脆弱群体覆盖）
    vulnerable_field: str = ""
    vulnerable_coverage: float = 0.0
    # 四维
    bottomline: DimensionDiagnosis | None = None
    scale: DimensionDiagnosis | None = None
    access: DimensionDiagnosis | None = None
    quality: DimensionDiagnosis | None = None
    cdi_4d: float = 0.0
    primary_dimension: str = ""
    severity_overall: str = "low"
    standards_provenance: list[dict] = field(default_factory=list)

    def to_row(self) -> dict:
        d = asdict(self)
        d["bottomline"] = asdict(self.bottomline) if self.bottomline else None
        d["scale"] = asdict(self.scale) if self.scale else None
        d["access"] = asdict(self.access) if self.access else None
        d["quality"] = asdict(self.quality) if self.quality else None
        d["standards_provenance"] = json.dumps(
            self.standards_provenance, ensure_ascii=False, default=str
        )
        return d

    def to_rule_context(self) -> dict:
        """本次运行内直接供协商与优化读取的诊断快照，避免依赖旧数据库行。"""
        return {
            "street_name": self.street_name,
            "facility_type": self.facility_type,
            "scenario_type": self.scenario_type,
            "total_pop": self.total_pop,
            "facility_count": self.facility_count,
            "coverage_rate": self.coverage_rate,
            "accessibility_gini": self.accessibility_gini,
            "vulnerable_coverage": self.vulnerable_coverage,
            "severity_overall": self.severity_overall,
            "access_gap": self.access.gap if self.access else None,
            "access_severity": self.access.severity if self.access else None,
            "quality_gap": self.quality.gap if self.quality else None,
            "quality_severity": self.quality.severity if self.quality else None,
            "scale_gap": self.scale.gap if self.scale else None,
            "scale_severity": self.scale.severity if self.scale else None,
            "bottomline_count": self.bottomline.actual if self.bottomline else 0,
            "access_detail": self.access.detail if self.access else {},
            "quality_detail": self.quality.detail if self.quality else {},
            "bottomline_detail": self.bottomline.detail if self.bottomline else {},
        }


def diagnose_street_type(
    client: PostGISClient,
    street: str,
    facility_type: str,
    std: DiagnosticStandards,
    catchment_meters: float | None = None,
    use_cell_cache: bool = True,
    net_engine: NetworkAccessibilityEngine | None = None,
) -> StreetTypeDiagnosis:
    """单街道 × 单设施类型四维诊断（路网主口径 + 适龄需求列）。

    需求列/脆弱列经 config 映射取用（适龄化口径见模块 docstring）；
    可达性走 network.matrix 路网距离矩阵（basis 写入 access/quality detail）；
    net_engine 可由 diagnose_all 传入共享（GraphML 内存 LRU 命中）。
    """
    meta = loaders.street_meta(client, street)
    cells = loaders.load_street_cells(client, street, use_cache=use_cell_cache)
    # 覆盖半径：access_time × 步速换算（与路网矩阵截止同式；教育幼 10min→833m、其余 1250m）
    if catchment_meters is None:
        catchment_meters = std.access_distance_m or 1250.0
    max_time_min = catchment_meters / (config.WALK_SPEED_KMH * 1000.0 / 60.0)

    demand_col = config.demand_col_for(facility_type)
    vulnerable_col = config.vulnerable_col_for(facility_type)
    vul_metric = config.vulnerable_metric_for(facility_type)
    vul_bands = (config.MEDICAL_VULNERABLE_BANDS if std.domain == "medical"
                 else config.EDUCATION_VULNERABLE_BANDS)

    total_pop = float(cells["pop"].sum())
    elderly_pop = float(cells["elderly"].sum())
    child_pop = float(cells["child"].sum())
    demand_pop = float(np.asarray(cells[demand_col], dtype=float).sum())
    pop_density = total_pop / meta["area_km2"] if meta["area_km2"] > 0 else 0.0

    # 供给预筛：直线 ST_DWithin 缓冲（路网距 ≥ 直线距，预筛不漏设施——见 matrix docstring）
    supply_buffer = loaders.load_supply(client, street, facility_type, buffer_m=catchment_meters)
    local = loaders.load_local_supply(client, street, facility_type)

    fac_lon = np.array([f["lon"] for f in supply_buffer], dtype=float)
    fac_lat = np.array([f["lat"] for f in supply_buffer], dtype=float)

    dist = None
    if config.ACCESSIBILITY_MODE == "network":
        engine = net_engine or NetworkAccessibilityEngine()
        boundary_geom = loaders.street_boundary_geom(client, street)
        dist, basis = network_distance_matrix(
            engine, boundary_geom, street,
            np.asarray(cells["lon"], dtype=float), np.asarray(cells["lat"], dtype=float),
            fac_lon, fac_lat, max_time=int(round(max_time_min)),
        )
        if basis != "network":
            print(f"[diagnose] {street} × {facility_type} 路网不可用，回退直线（basis={basis}）")
        baseline_vulnerable = loaders.baseline_vulnerable_weights(
            facility_type, np.asarray(cells[demand_col], dtype=float), dist,
            catchment_meters, np.asarray(cells[vulnerable_col], dtype=float),
        )
        res = compute_coverage_from_matrix(
            dist,
            np.asarray(cells[demand_col], dtype=float),
            baseline_vulnerable,
            catchment_m=catchment_meters,
        )
    else:  # 显式直线对拍口径
        basis = "straightline"
        baseline_vulnerable = loaders.baseline_vulnerable_weights(
            facility_type, np.asarray(cells[demand_col], dtype=float), None,
            catchment_meters, np.asarray(cells[vulnerable_col], dtype=float),
        )
        res = compute_coverage_straight_line(
            cell_lon=np.asarray(cells["lon"], dtype=float),
            cell_lat=np.asarray(cells["lat"], dtype=float),
            cell_pop=np.asarray(cells[demand_col], dtype=float),
            cell_elderly=baseline_vulnerable,
            cell_child=baseline_vulnerable,
            fac_lon=fac_lon,
            fac_lat=fac_lat,
            catchment_meters=catchment_meters,
        )

    per_1k, spacing = density_metrics(len(local), meta["area_km2"], total_pop)

    out = StreetTypeDiagnosis(
        street_name=street,
        county=meta["county"],
        facility_type=facility_type,
        domain=std.domain,
        total_pop=total_pop,
        elderly_pop=elderly_pop,
        child_pop=child_pop,
        elderly_ratio=elderly_pop / total_pop if total_pop > 0 else 0.0,
        child_ratio=child_pop / total_pop if total_pop > 0 else 0.0,
        area_km2=meta["area_km2"],
        pop_density=pop_density,
        isf=meta["isf"],
        scenario_type=classify_morphology(meta["isf"]),
        facility_count=len(local),
        facility_density_per_1k=per_1k,
        avg_spacing_km=spacing,
        n_supply_buffer=len(supply_buffer),
        coverage_rate=res.coverage_rate,
        avg_travel_time_min=res.avg_travel_time_min,
        accessibility_gini=res.accessibility_gini if res.accessibility_available else 0.0,
        travel_time_gini=res.travel_time_gini if res.accessibility_available else 0.0,
        accessibility_available=res.accessibility_available,
    )

    # -- 支撑能力 -------------------------------------------------------------
    # 脆弱群体覆盖：矩阵内核 elderly_* 通道承载脆弱群体（口径按 vulnerable_col）；
    # 规则锚点键名仍为 elderly_coverage/child_coverage（vulnerable_metric_for）。
    vulnerable_field = vul_metric
    vulnerable_coverage = (
        res.elderly_covered / res.elderly_total if res.elderly_total > 0 else 0.0
    )
    out.vulnerable_field = vulnerable_field
    out.vulnerable_coverage = vulnerable_coverage

    coverage_gap = max(0.0, (std.coverage.value if std.coverage else 1.0) - res.coverage_rate)
    travel_excess = max(0.0, res.avg_travel_time_min - (std.access_time.value if std.access_time else 15.0))
    out.access = DimensionDiagnosis(
        dimension="支撑能力",
        headline="coverage",
        actual=res.coverage_rate,
        standard=std.coverage.value if std.coverage else None,
        gap=coverage_gap,
        severity=_severity(coverage_gap, res.coverage_rate, is_coverage=True),
        provenance=std.coverage.provenance() if std.coverage else "无锚点",
        detail={
            "avg_travel_time_min": res.avg_travel_time_min,
            "access_time_standard_min": std.access_time.value if std.access_time else None,
            "travel_excess_min": travel_excess,
            "catchment_m": catchment_meters,
            "metric_basis": basis,
            "demand_col": demand_col,
            "demand_pop": demand_pop,
            "n_supply_buffer": len(supply_buffer),
        },
    )

    # -- 空间品质 -------------------------------------------------------------
    gini_threshold = std.gini_max.value if std.gini_max else 0.40
    vulnerable_standard = std.vulnerable_coverage.value if std.vulnerable_coverage else 0.60
    equity_gap = max(0.0, res.accessibility_gini - gini_threshold) if res.accessibility_available else 0.0
    vulnerable_gap = max(0.0, vulnerable_standard - vulnerable_coverage)
    out.quality = DimensionDiagnosis(
        dimension="空间品质",
        headline="accessibility_gini",
        actual=res.accessibility_gini if res.accessibility_available else None,
        standard=gini_threshold,
        gap=max(equity_gap, vulnerable_gap),
        severity=_severity(max(equity_gap, vulnerable_gap)),
        provenance="；".join([std.gini_max.provenance() if std.gini_max else "基尼阈值无锚点",
                              std.vulnerable_coverage.provenance() if std.vulnerable_coverage else "脆弱群体阈值无锚点"]),
        detail={
            "equity_gap": equity_gap,
            "vulnerable_field": vulnerable_field,
            "vulnerable_col": vulnerable_col,
            "vulnerable_population_basis": (
                "基线现状服务半径外的学段适龄人口" if std.domain == "edu" and basis == "network"
                else "人口学脆弱组回退" if std.domain == "edu"
                else "<10岁与65岁以上人口"
            ),
            "vulnerable_bands": list(vul_bands),
            "vulnerable_covered_pop": round(vulnerable_coverage * res.elderly_total, 1),
            "vulnerable_total": res.elderly_total,
            "vulnerable_coverage": vulnerable_coverage,
            "vulnerable_standard": vulnerable_standard,
            "vulnerable_gap": vulnerable_gap,
            "travel_time_gini": res.travel_time_gini,
            "metric_basis": basis,
        },
    )

    # -- 规模总量 -------------------------------------------------------------
    if std.domain == "medical":
        pop_per_fac = total_pop / len(local) if local else None
        serv_max = std.service_population_max.value if std.service_population_max else 100000.0
        scale_gap = max(0.0, (pop_per_fac - serv_max) / serv_max) if pop_per_fac else (1.0 if not local else 0.0)
        out.scale = DimensionDiagnosis(
            dimension="规模总量",
            headline="pop_per_facility",
            actual=pop_per_fac,
            standard=serv_max,
            gap=scale_gap,
            severity=_severity(scale_gap),
            provenance=std.service_population_max.provenance() if std.service_population_max else "无锚点",
            detail={
                "facility_count_local": len(local),
                "band_low": 30000.0,
                "note": "单设施服务人口带 [3万,10万]（社区卫生服务中心建设标准）" if local else "无设施：总量全额缺口",
            },
        )
    else:
        seats_per = config.EDU_SEATS_PER_FACILITY.get(facility_type, 1000)
        ratio_per_1000 = std.capacity_per_1000.value if std.capacity_per_1000 else 0.0
        # 适龄人口口径（2026-11-11）：幼 1-5 岁/小 5-10 岁/中 10-15 岁，不再用全儿童组
        demand_group = demand_pop
        # 2026-11-26 基数修复：规则 NRM-CPR-* 声明 denominator=service_population，
        # 65座/千人应乘以街道服务人口；旧公式误乘适龄人口（压低需求约一个数量级）。
        required_seats = total_pop * ratio_per_1000 / 1000.0
        actual_seats = len(local) * seats_per
        scale_gap = max(0.0, (required_seats - actual_seats) / required_seats) if required_seats > 0 else 0.0
        out.scale = DimensionDiagnosis(
            dimension="规模总量",
            headline="capacity_seats",
            actual=actual_seats,
            standard=required_seats,
            gap=scale_gap,
            severity=_severity(scale_gap),
            provenance=std.capacity_per_1000.provenance() if std.capacity_per_1000 else "无锚点",
            detail={
                "required_seats": required_seats,
                "required_seats_old_aged_base": demand_group * ratio_per_1000 / 1000.0,
                "actual_seats_assumed": actual_seats,
                "seats_per_facility_assumed": seats_per,
                "capacity_per_1000": ratio_per_1000,
                "denominator_base": "service_population（与规则声明一致）",
                "service_population": total_pop,
                "demand_col": demand_col,
                "demand_group_pop": demand_group,
                "note": "容量为方法学假设（班额×班数），用户实测班级数据到位后替换；"
                        "需求基数=街道服务人口（2026-11-26 修复，旧值另存 "
                        "required_seats_old_aged_base 供过渡对照）",
            },
        )

    # -- 底线管控 -------------------------------------------------------------
    violations: list[str] = []
    if std.domain == "medical" and pop_per_fac and pop_per_fac > 100000.0:
        violations.append(
            f"单设施服务人口 {pop_per_fac:.0f} > 10万：触发《社区卫生服务中心、站建设标准》增设约束"
        )
    out.bottomline = DimensionDiagnosis(
        dimension="底线管控",
        headline="violation_count",
        actual=float(len(violations)),
        standard=0.0,
        gap=float(len(violations)),
        severity="critical" if violations else "low",
        provenance="rules_constraints 硬约束（服务人口上限/间距/准入），选址阶段一票否决",
        detail={"violations": violations, "note": "现状违规清单；选址准入约束在优化阶段生效"},
    )

    # -- 综合 -----------------------------------------------------------------
    weights = config.CDI_BASE_WEIGHTS
    out.cdi_4d = (
        weights["access"] * coverage_gap
        + weights["quality_equity"] * equity_gap
        + weights["quality_vulnerable"] * vulnerable_gap
    )
    gaps = {
        "支撑能力": coverage_gap,
        "空间品质": max(equity_gap, vulnerable_gap),
        "规模总量": out.scale.gap if out.scale else 0.0,
    }
    out.primary_dimension = max(gaps, key=lambda k: gaps[k]) if max(gaps.values()) > 0.01 else "none"
    overall = _severity(max(gaps.values()), res.coverage_rate, is_coverage=True)
    if violations:
        overall = "critical"
    out.severity_overall = overall
    out.standards_provenance = std.to_rows()
    return out


def diagnose_all(
    client: PostGISClient,
    facility_types: list[str] | None = None,
    streets: list[str] | None = None,
    use_cell_cache: bool = True,
    progress_every: int = 20,
) -> list[StreetTypeDiagnosis]:
    """全域诊断：街道 × 设施类型 全组合（共享一个路网引擎，图缓存 LRU 命中）。"""
    all_stds = load_all_standards(client)
    types = facility_types or list(config.FACILITY_TYPES.keys())
    names = streets or loaders.all_street_names(client)
    net_engine = NetworkAccessibilityEngine() if config.ACCESSIBILITY_MODE == "network" else None
    results: list[StreetTypeDiagnosis] = []
    n_total = len(names) * len(types)
    i = 0
    for street in names:
        for ftype in types:
            try:
                results.append(
                    diagnose_street_type(client, street, ftype, all_stds[ftype],
                                         use_cell_cache=use_cell_cache, net_engine=net_engine)
                )
            except Exception as exc:  # noqa: BLE001
                print(f"[diagnose] {street} × {ftype} 失败: {exc}")
            i += 1
            if progress_every and i % progress_every == 0:
                print(f"  进度 {i}/{n_total}")
    return results


# ---------------------------------------------------------------------------
# 持久化：diagnostic.street_diagnostics_v2
# ---------------------------------------------------------------------------

DDL = """
CREATE SCHEMA IF NOT EXISTS diagnostic
"""
TABLE_DDL = """
CREATE TABLE IF NOT EXISTS diagnostic.street_diagnostics_v2 (
    street_name text NOT NULL,
    facility_type text NOT NULL,
    county text,
    domain text,
    total_pop double precision,
    elderly_pop double precision,
    child_pop double precision,
    elderly_ratio double precision,
    child_ratio double precision,
    area_km2 double precision,
    pop_density double precision,
    isf double precision,
    scenario_type text,
    facility_count integer,
    facility_density_per_1k double precision,
    avg_spacing_km double precision,
    n_supply_buffer integer,
    coverage_rate double precision,
    avg_travel_time_min double precision,
    accessibility_gini double precision,
    travel_time_gini double precision,
    accessibility_available boolean,
    vulnerable_field text,
    vulnerable_coverage double precision,
    access_gap double precision,
    access_severity text,
    quality_gap double precision,
    quality_severity text,
    scale_gap double precision,
    scale_severity text,
    bottomline_count double precision,
    bottomline_detail jsonb,
    cdi_4d double precision,
    primary_dimension text,
    severity_overall text,
    access_detail jsonb,
    quality_detail jsonb,
    scale_detail jsonb,
    standards_provenance jsonb,
    updated_at timestamptz DEFAULT now(),
    PRIMARY KEY (street_name, facility_type)
)
"""
UPSERT = """
INSERT INTO diagnostic.street_diagnostics_v2 (
    street_name, facility_type, county, domain, total_pop, elderly_pop, child_pop,
    elderly_ratio, child_ratio, area_km2, pop_density, isf, scenario_type,
    facility_count, facility_density_per_1k, avg_spacing_km, n_supply_buffer,
    coverage_rate, avg_travel_time_min, accessibility_gini, travel_time_gini,
    accessibility_available, vulnerable_field, vulnerable_coverage,
    access_gap, access_severity, quality_gap, quality_severity,
    scale_gap, scale_severity, bottomline_count, bottomline_detail,
    cdi_4d, primary_dimension, severity_overall,
    access_detail, quality_detail, scale_detail, standards_provenance
) VALUES (
    %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
    %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s
)
ON CONFLICT (street_name, facility_type) DO UPDATE SET
    county=EXCLUDED.county, domain=EXCLUDED.domain, total_pop=EXCLUDED.total_pop,
    elderly_pop=EXCLUDED.elderly_pop, child_pop=EXCLUDED.child_pop,
    elderly_ratio=EXCLUDED.elderly_ratio, child_ratio=EXCLUDED.child_ratio,
    area_km2=EXCLUDED.area_km2, pop_density=EXCLUDED.pop_density, isf=EXCLUDED.isf,
    scenario_type=EXCLUDED.scenario_type, facility_count=EXCLUDED.facility_count,
    facility_density_per_1k=EXCLUDED.facility_density_per_1k,
    avg_spacing_km=EXCLUDED.avg_spacing_km, n_supply_buffer=EXCLUDED.n_supply_buffer,
    coverage_rate=EXCLUDED.coverage_rate, avg_travel_time_min=EXCLUDED.avg_travel_time_min,
    accessibility_gini=EXCLUDED.accessibility_gini, travel_time_gini=EXCLUDED.travel_time_gini,
    accessibility_available=EXCLUDED.accessibility_available,
    vulnerable_field=EXCLUDED.vulnerable_field, vulnerable_coverage=EXCLUDED.vulnerable_coverage,
    access_gap=EXCLUDED.access_gap, access_severity=EXCLUDED.access_severity,
    quality_gap=EXCLUDED.quality_gap, quality_severity=EXCLUDED.quality_severity,
    scale_gap=EXCLUDED.scale_gap, scale_severity=EXCLUDED.scale_severity,
    bottomline_count=EXCLUDED.bottomline_count, bottomline_detail=EXCLUDED.bottomline_detail,
    cdi_4d=EXCLUDED.cdi_4d, primary_dimension=EXCLUDED.primary_dimension,
    severity_overall=EXCLUDED.severity_overall, access_detail=EXCLUDED.access_detail,
    quality_detail=EXCLUDED.quality_detail, scale_detail=EXCLUDED.scale_detail,
    standards_provenance=EXCLUDED.standards_provenance, updated_at=now()
"""


def _flatten(r: StreetTypeDiagnosis) -> list:
    return [
        r.street_name, r.facility_type, r.county, r.domain,
        r.total_pop, r.elderly_pop, r.child_pop, r.elderly_ratio, r.child_ratio,
        r.area_km2, r.pop_density, r.isf, r.scenario_type,
        r.facility_count, r.facility_density_per_1k, r.avg_spacing_km, r.n_supply_buffer,
        r.coverage_rate, r.avg_travel_time_min, r.accessibility_gini, r.travel_time_gini,
        r.accessibility_available, r.vulnerable_field, r.vulnerable_coverage,
        r.access.gap if r.access else None, r.access.severity if r.access else None,
        r.quality.gap if r.quality else None, r.quality.severity if r.quality else None,
        r.scale.gap if r.scale else None, r.scale.severity if r.scale else None,
        r.bottomline.gap if r.bottomline else None,
        json.dumps(r.bottomline.detail, ensure_ascii=False) if r.bottomline else None,
        r.cdi_4d, r.primary_dimension, r.severity_overall,
        json.dumps(r.access.detail, ensure_ascii=False, default=str) if r.access else None,
        json.dumps(r.quality.detail, ensure_ascii=False, default=str) if r.quality else None,
        json.dumps(r.scale.detail, ensure_ascii=False, default=str) if r.scale else None,
        json.dumps(r.standards_provenance, ensure_ascii=False, default=str),
    ]


def persist(results: list[StreetTypeDiagnosis], client: PostGISClient) -> int:
    """诊断行入 diagnostic.street_diagnostics_v2（幂等 upsert）。"""
    client.execute(DDL)
    client.execute(TABLE_DDL)
    for r in results:
        client.execute(UPSERT, _flatten(r))
    return len(results)


def export_csv(results: list[StreetTypeDiagnosis], out_dir=None) -> list:
    """按设施类型导出四份诊断 CSV（结题成果 02_问题清单 素材）。"""
    import csv
    from pathlib import Path

    out_dir = Path(out_dir) if out_dir else (config.OUTPUT_DIR / "diagnosis")
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    by_type: dict[str, list[StreetTypeDiagnosis]] = {}
    for r in results:
        by_type.setdefault(r.facility_type, []).append(r)
    for ftype, rows in by_type.items():
        flat = []
        for r in rows:
            base = {
                "street_name": r.street_name, "county": r.county, "facility_type": r.facility_type,
                "total_pop": round(r.total_pop, 1), "elderly_pop": round(r.elderly_pop, 1),
                "child_pop": round(r.child_pop, 1), "elderly_ratio": round(r.elderly_ratio, 4),
                "child_ratio": round(r.child_ratio, 4), "area_km2": round(r.area_km2, 4),
                "pop_density": round(r.pop_density, 2), "scenario_type": r.scenario_type,
                "facility_count": r.facility_count,
                "facility_density_per_1k": round(r.facility_density_per_1k, 4),
                "avg_spacing_km": round(r.avg_spacing_km, 3) if r.avg_spacing_km else None,
                "coverage_rate": round(r.coverage_rate, 4),
                "avg_travel_time_min": round(r.avg_travel_time_min, 2),
                "accessibility_gini": round(r.accessibility_gini, 4),
                "vulnerable_field": r.vulnerable_field,
                "vulnerable_coverage": round(r.vulnerable_coverage, 4),
                "access_gap": round(r.access.gap, 4) if r.access else None,
                "access_severity": r.access.severity if r.access else None,
                "quality_gap": round(r.quality.gap, 4) if r.quality else None,
                "quality_severity": r.quality.severity if r.quality else None,
                "scale_gap": round(r.scale.gap, 4) if r.scale else None,
                "scale_severity": r.scale.severity if r.scale else None,
                "bottomline_count": r.bottomline.gap if r.bottomline else None,
                "cdi_4d": round(r.cdi_4d, 4),
                "primary_dimension": r.primary_dimension,
                "severity_overall": r.severity_overall,
                "travel_excess_min": round(r.access.detail.get("travel_excess_min", 0), 2) if r.access else None,
                "metric_basis": r.access.detail.get("metric_basis", "") if r.access else "",
                "demand_pop": round(r.access.detail.get("demand_pop", 0), 1) if r.access else None,
                "n_supply_buffer": r.n_supply_buffer,
            }
            flat.append(base)
        path = out_dir / f"street_diagnostics_v2_{ftype}.csv"
        with path.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(flat[0].keys()))
            writer.writeheader()
            writer.writerows(flat)
        written.append(str(path))
    return written
