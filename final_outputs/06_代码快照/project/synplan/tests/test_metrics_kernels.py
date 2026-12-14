"""指标内核单测：排序基尼 vs O(n²) Mussard 定义对拍 + 覆盖内核 sanity。"""
import numpy as np

from synplan.metrics.kernels import (
    compute_coverage_straight_line,
    distance_decay,
    weighted_gini,
)


def _mussard_naive(values, weights):
    v = np.asarray(values, float)
    w = np.asarray(weights, float)
    W = w.sum()
    mu = (v * w).sum() / W
    cov = 0.0
    for i in range(len(v)):
        for j in range(len(v)):
            cov += abs(v[i] - v[j]) * w[i] * w[j]
    return cov / (2 * W * W * mu)


def test_gini_matches_mussard_definition():
    rng = np.random.default_rng(42)
    for trial in range(5):
        n = rng.integers(6, 24)
        v = rng.random(int(n)) * 10
        w = rng.integers(1, 50, int(n)).astype(float)
        a, b = weighted_gini(v, w), _mussard_naive(v, w)
        assert abs(a - b) < 1e-10, f"trial {trial}: {a} vs {b}"


def test_gini_bounds_and_degenerates():
    assert weighted_gini(np.array([1.0, 1.0, 1.0]), np.array([1.0, 2.0, 3.0])) < 1e-12
    assert weighted_gini(np.array([0.0, 10.0]), np.array([1.0, 1.0])) > 0.4
    assert weighted_gini(np.array([5.0]), np.array([1.0])) == 0.0
    assert weighted_gini(np.array([1.0, 2.0]), np.array([0.0, 0.0])) == 0.0


def test_decay_gaussian():
    d = np.array([0.0, 625.0, 1250.0, 1500.0])
    out = distance_decay(d, 1250.0)
    assert abs(out[0] - 1.0) < 1e-12
    assert abs(out[1] - np.exp(-2 * 0.25)) < 1e-12
    assert abs(out[2] - np.exp(-2.0)) < 1e-12
    assert out[3] == 0.0


def test_coverage_two_cells_one_facility():
    # 两格：一格在设施处（0m），一格 ~1.44km 外（圈外）→ 覆盖 0.5（catchment 1250）
    res = compute_coverage_straight_line(
        cell_lon=np.array([114.0, 114.015]),
        cell_lat=np.array([30.5, 30.5]),
        cell_pop=np.array([100, 100]),
        cell_elderly=np.array([10, 10]),
        cell_child=np.array([5, 5]),
        fac_lon=np.array([114.0]),
        fac_lat=np.array([30.5]),
        catchment_meters=1250,
    )
    assert abs(res.coverage_rate - 0.5) < 0.01
    assert res.accessibility_available is True
    assert res.covered_pop == 100
    assert res.total_pop == 200
    assert res.accessibility_gini > 0.2  # 两单元可达性悬殊
