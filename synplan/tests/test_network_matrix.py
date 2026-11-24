"""口径层单测（无 DB）：适龄波段映射 / 路网矩阵内核 / 缓存 key / 回退留痕 / dist 注入。

2026-11-11 口径重构的回归防线——不连数据库、不依赖 osmnx：
- config 映射完整性：4 类型 demand_col/vulnerable_col/vulnerable_metric、波段常量；
- loaders._AGE_BAND_TARGETS：波段→列索引映射与口径决策逐项对拍；
- matrix 缓存 key：点位集合 hash 稳定性（顺序无关、增删点位变 key）；
- compute_coverage_from_matrix：已知小矩阵对拍（覆盖/脆弱/出行/基尼/inf 语义）；
- network_distance_matrix 回退：engine 抛错 → haversine + basis 留痕（monkeypatch）；
- EvalContext dist 注入：注入路网矩阵后 evaluate 与直线缺省解耦、basis 透传；
- candidates 盲区：路网切片判定 vs 缺省 haversine。
"""
from __future__ import annotations

import unittest

import numpy as np

from synplan import config
from synplan.dataio import loaders
from synplan.metrics.kernels import haversine_matrix
from synplan.network.matrix import (
    _points_hash,
    compute_coverage_from_matrix,
    network_distance_matrix,
)
from synplan.optimization.candidates import blind_zone_candidates
from synplan.optimization.evaluator import EvalContext


# ---------------------------------------------------------------------------
# config 口径映射
# ---------------------------------------------------------------------------

def test_config_caliber_mappings():
    # 需求列：教育分学段适龄、医疗总人口
    assert config.demand_col_for("幼儿园") == "age_b2"
    assert config.demand_col_for("小学") == "age_b3"
    assert config.demand_col_for("初中") == "age_b4"
    assert config.demand_col_for("高中") == "age_b5"
    assert config.demand_col_for("中学") == "age_b4"  # 兼容旧调用
    assert config.demand_col_for("基层医疗卫生机构") == "pop"
    assert config.EXPERIMENT_TYPES == ["幼儿园", "小学", "初中", "高中", "基层医疗卫生机构"]
    # 脆弱列：教育 1-14 整组、医疗 <10+65+
    assert config.vulnerable_col_for("幼儿园") == "child"
    assert config.vulnerable_col_for("初中") == "child"
    assert config.vulnerable_col_for("高中") == "child"
    assert config.vulnerable_col_for("基层医疗卫生机构") == "vul_medical"
    # 规则锚点键名不改
    assert config.vulnerable_metric_for("基层医疗卫生机构") == "elderly_coverage"
    for ft in config.EDU_TYPES:
        assert config.vulnerable_metric_for(ft) == "child_coverage"
    # 波段常量与用户口径逐项对拍（幼儿园1-5/小学5-10/中学10-15 → band2/3/4）
    assert config.EDU_DEMAND_BANDS == {"幼儿园": (2,), "小学": (3,), "初中": (4,), "高中": (5,)}
    assert config.EDUCATION_VULNERABLE_BANDS == (2, 3, 4)
    assert config.MEDICAL_VULNERABLE_BANDS == (1, 2, 3, 15, 16, 17, 18, 19, 20)
    assert config.ACCESSIBILITY_MODE in {"network", "straightline"}


def test_age_band_targets_mapping():
    # 波段→列索引：列序 (lon, lat, pop, age_b2, age_b3, age_b4, age_b5, child, elderly, vul_medical)
    t = loaders._AGE_BAND_TARGETS
    assert loaders._CELL_KEYS == (
        "lon", "lat", "pop", "age_b2", "age_b3", "age_b4", "age_b5",
        "child", "elderly", "vul_medical")
    assert t[1] == [9]               # <1 岁 → 仅 vul_medical
    assert t[2] == [3, 7, 9]         # 1-4 岁 → age_b2 + child + vul_medical
    assert t[3] == [4, 7, 9]         # 5-9 岁 → age_b3 + child + vul_medical
    assert t[4] == [5, 7]            # 10-14 岁 → age_b4 + child（不入医疗脆弱）
    assert t[5] == [6]               # 15-19 岁 → age_b5
    assert t[15] == [8, 9]           # 65-69 岁 → elderly + vul_medical
    # 教育需求波段与脆弱波段不重叠遗漏：band2/3/4 全部覆盖 child（列 7）
    for b in (2, 3, 4):
        assert 7 in t[b]
    # 零分摊：每波段只写固定列集合，无 0.4 之类分摊系数入口
    assert all(isinstance(v, list) and v for v in t.values())


def test_education_vulnerability_is_frozen_baseline_underservice():
    demand = np.array([10.0, 20.0, 30.0])
    dist = np.array([[100.0], [1500.0], [np.inf]])
    weights = loaders.baseline_vulnerable_weights(
        "高中", demand, dist, 1250.0, np.array([2.0, 4.0, 6.0]))
    assert weights.tolist() == [0.0, 20.0, 30.0]
    # Medical vulnerability remains its demographic population definition.
    medical = loaders.baseline_vulnerable_weights(
        "基层医疗卫生机构", demand, dist, 1250.0, np.array([2.0, 4.0, 6.0]))
    assert medical.tolist() == [2.0, 4.0, 6.0]


def test_education_supply_routes_composite_schools_by_stage():
    from synplan.dataio.loaders import load_supply_edu

    rows = [
        {"facility_id": "p", "type_level2": "小学", "type_level3": "小学"},
        {"facility_id": "9a", "type_level2": "中学", "type_level3": "九年一贯制"},
        {"facility_id": "9b", "type_level2": "小学", "type_level3": "九年一贯制"},
        {"facility_id": "c", "type_level2": "中学", "type_level3": "完全中学"},
        {"facility_id": "j", "type_level2": "中学", "type_level3": "初中"},
        {"facility_id": "s", "type_level2": "中学", "type_level3": "高中"},
    ]

    class FakeClient:
        def query(self, sql, params):
            return rows

    client = FakeClient()
    assert {r["facility_id"] for r in load_supply_edu(client, "s", "小学")} == {"p", "9a", "9b"}
    assert {r["facility_id"] for r in load_supply_edu(client, "s", "初中")} == {"9a", "9b", "c", "j"}
    assert {r["facility_id"] for r in load_supply_edu(client, "s", "高中")} == {"c", "s"}


def test_project_ecological_bottomline_is_limited_to_core_zone_polygons():
    from synplan.optimization.spatial_constraints import project_bottomline_id

    assert project_bottomline_id(
        "protected_area_function_zone", "MultiPolygon", {"ZRGNFQ": "核心保护区"}
    ) == "PROJECT-BL-PA-CORE-INTERSECTION"
    assert project_bottomline_id(
        "protected_area_function_zone", "Polygon", {"ZRGNFQ": "一般控制区"}
    ) is None
    assert project_bottomline_id(
        "historic_cultural_point", "Point", {"ZRGNFQ": "核心保护区"}
    ) is None


def test_existing_education_capacity_uses_data_then_audited_default():
    from synplan.simulation.facility_agent import resolve_existing_capacity

    assert resolve_existing_capacity("初中", {"capacity_seats": 840}) == (
        840.0, "data_facilities_edu.capacity_seats")
    value, source = resolve_existing_capacity("高中", {"capacity_seats": None})
    assert value == config.EDU_SEATS_PER_FACILITY["高中"]
    assert source == "method_default:EDU_SEATS_PER_FACILITY"
    value, source = resolve_existing_capacity(
        "高中", {"capacity_seats": 2400, "type_level3": "完全中学"})
    assert value == config.EDU_SEATS_PER_FACILITY["高中"]
    assert source == "method_default:composite_stage_capacity_unavailable"


# ---------------------------------------------------------------------------
# matrix 缓存 key
# ---------------------------------------------------------------------------

def test_points_hash_stable_and_sensitive():
    lon = np.array([114.123456, 114.200000, 114.300000])
    lat = np.array([30.500000, 30.600000, 30.700000])
    h1 = _points_hash(lon, lat)
    # 顺序改变矩阵行列，缓存键必须变化
    h2 = _points_hash(lon[::-1].copy(), lat[::-1].copy())
    assert h1 != h2
    # 六位小数内抖动不敏感
    h3 = _points_hash(lon + 1e-9, lat - 1e-9)
    assert h3 == h1
    # 增删点位变 key（候选池变化自动落新 key）
    h4 = _points_hash(np.append(lon, 114.4), np.append(lat, 30.8))
    assert h4 != h1


# ---------------------------------------------------------------------------
# compute_coverage_from_matrix 已知小矩阵对拍
# ---------------------------------------------------------------------------

def test_coverage_kernel_known_matrix():
    # 3 需求单元 × 2 设施；catchment=1000m；步行 5km/h → 83.33 m/min
    dist = np.array([
        [500.0, 2000.0],
        [1000.0, np.inf],
        [np.inf, np.inf],
    ], dtype=float)
    pop = np.array([100.0, 100.0, 100.0])
    vul = np.array([20.0, 50.0, 10.0])
    res = compute_coverage_from_matrix(dist, pop, vul, catchment_m=1000.0)
    # 覆盖：cell0（500≤1000）、cell1（1000≤1000，inf 列不影响）→ 2/3
    assert abs(res.coverage_rate - 2.0 / 3.0) < 1e-12
    assert res.covered_pop == 200 and res.total_pop == 300
    # 脆弱（elderly_* 通道承载）：(20+50)/80
    assert abs(res.elderly_covered / res.elderly_total - 70.0 / 80.0) < 1e-12
    # inf 判未覆盖：cell2 覆盖率贡献 0
    # avg_travel：覆盖按 min_dist/speed，未覆盖按 catchment/speed
    speed = 5000.0 / 60.0
    expect = (500.0 / speed * 100 + 1000.0 / speed * 100 + 1000.0 / speed * 100) / 300.0
    assert abs(res.avg_travel_time_min - expect) < 1e-9
    assert res.accessibility_available


def test_coverage_kernel_empty_and_zero_pop():
    dist = np.full((2, 0), np.inf)
    res = compute_coverage_from_matrix(dist, np.array([1.0, 1.0]), np.array([0.0, 0.0]), 1000.0)
    assert res.coverage_rate == 0.0 and not res.accessibility_available
    assert res.total_pop == 2 and res.elderly_total == 0


# ---------------------------------------------------------------------------
# network_distance_matrix 回退留痕（monkeypatch 引擎）
# ---------------------------------------------------------------------------

class _BoomEngine:
    """distance_matrix_m 抛 PBF 缺失型错误 → 应回退 haversine + basis 留痕。"""

    def distance_matrix_m(self, *a, **k):
        raise FileNotFoundError("本地 PBF 不存在")


def test_network_matrix_fallback_marks_basis():
    lon = np.array([114.0, 114.01])
    lat = np.array([30.0, 30.01])
    flon = np.array([114.005])
    flat = np.array([30.005])
    dist, basis = network_distance_matrix(
        _BoomEngine(), None, "测试街道", lon, lat, flon, flat,
        max_time=15, use_cache=False)
    assert basis == "straightline_fallback"
    expect = haversine_matrix(lon, lat, flon, flat)
    assert np.allclose(dist, expect)


def test_network_matrix_empty_facilities():
    # 空供给（n_fac=0）：engine 未触达即返回全 inf 矩阵（诊断无设施街道路径）
    lon = np.array([114.0])
    lat = np.array([30.0])
    empty = np.array([], dtype=float)
    dist, basis = network_distance_matrix(
        _BoomEngine(), None, "测试街道", lon, lat, empty, empty,
        max_time=15, use_cache=False)
    assert basis == "straightline_fallback"
    assert dist.shape == (1, 0) or dist.size == 0


# ---------------------------------------------------------------------------
# EvalContext dist 注入
# ---------------------------------------------------------------------------

class _MatrixStub(unittest.TestCase):
    """注入路网矩阵后：evaluate 用注入矩阵、basis 透传、n_candidates 由 dist 推导。"""

    def test_dist_injection_layout(self):
        # 2 需求 × (1 现有 + 2 候选)；列布局 [:n_exist]=现有、[n_exist:]=候选
        dist = np.array([
            [100.0, 2000.0, 200.0],
            [1500.0, 300.0, 2500.0],
        ], dtype=float)
        ctx = EvalContext(
            cell_lon=np.zeros(2), cell_lat=np.zeros(2),
            fac_lon=np.zeros(3), fac_lat=np.zeros(3),
            pop=np.array([10.0, 10.0]), vulnerable=np.array([1.0, 3.0]),
            catchment_m=1000.0, n_exist=1, dist=dist, basis="network",
        )
        self.assertEqual(ctx.n_candidates, 2)
        self.assertEqual(ctx.basis, "network")
        base = ctx.evaluate([])          # 仅现有：cell0 覆盖、cell1 未覆盖
        self.assertAlmostEqual(base.coverage, 0.5)
        self.assertAlmostEqual(base.vulnerable_coverage, 0.25)   # 1/4
        after = ctx.evaluate([0])        # 现有+候选0（列 n_exist+0；cell1 距 300 → 全覆盖）
        self.assertAlmostEqual(after.coverage, 1.0)
        self.assertAlmostEqual(after.vulnerable_coverage, 1.0)

    def test_default_straightline_unchanged(self):
        # 缺省（不传 dist）：haversine 直线口径，basis=straightline（旧测试兼容）
        ctx = EvalContext(
            cell_lon=np.array([114.0]), cell_lat=np.array([30.0]),
            fac_lon=np.array([114.0]), fac_lat=np.array([30.0]),
            pop=np.array([10.0]), vulnerable=np.array([2.0]),
            catchment_m=1000.0, n_exist=1,
        )
        self.assertEqual(ctx.basis, "straightline")
        self.assertAlmostEqual(ctx.evaluate([]).coverage, 1.0)


# ---------------------------------------------------------------------------
# candidates 盲区路网切片
# ---------------------------------------------------------------------------

def test_blind_zone_uses_network_slice():
    # 直线上 5 单元；现有设施在 0；catchment=1000
    cell_lon = np.array([114.0, 114.0, 114.0, 114.0, 114.0])
    cell_lat = np.array([30.00, 30.004, 30.008, 30.012, 30.016])   # ~0/445/890/1334/1779m
    pop = np.ones(5)
    ex_lon = np.array([114.0])
    ex_lat = np.array([30.0])
    # 路网切片：单元 0/1/2 可达（50/445/890≤1000），单元 3/4 不可达（inf）
    dist_net = np.full((5, 1), np.inf)
    dist_net[0, 0] = 50.0
    dist_net[1, 0] = 445.0
    dist_net[2, 0] = 890.0
    dist_line = haversine_matrix(cell_lon, cell_lat, ex_lon, ex_lat)
    assert dist_line[3, 0] > 1000.0 and dist_line[2, 0] <= 1000.0
    # 路网切片下单元 2 也标 inf（模拟绕行河流）→ 盲区含单元 2（直线口径不含）
    dist_net[2, 0] = np.inf
    cands_net = blind_zone_candidates(cell_lon, cell_lat, pop, ex_lon, ex_lat,
                                      1000.0, dist_to_existing=dist_net)
    assert cands_net, "路网盲区应产出候选"
    # 覆盖单元的质心应落在盲区单元（纬度 ≥ 30.008）附近而非可达区
    assert all(c.lat >= 30.008 - 1e-6 for c in cands_net)
    # 缺省（不传切片）= haversine：单元 2 不在盲区
    cands_line = blind_zone_candidates(cell_lon, cell_lat, pop, ex_lon, ex_lat, 1000.0)
    assert all(c.lat >= 30.012 - 1e-6 for c in cands_line)


MODULE = __name__


class ConfigMapping(unittest.TestCase):
    def test_facility_types_shape(self):
        for ft, meta in config.FACILITY_TYPES.items():
            self.assertIn(meta["domain"], {"edu", "medical"})
            self.assertIn("demand_col", meta)
            self.assertIn("vulnerable_col", meta)
