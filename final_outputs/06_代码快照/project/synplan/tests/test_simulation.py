"""W4 仿真层单测：居民分配数学 / 设施状态机 / 闭环指标（纯计算，无 DB）。"""
from __future__ import annotations

import unittest

import numpy as np

from synplan.optimization.evaluator import EvalContext
from synplan.optimization.rule_constraints import RuleConstraints
from synplan.simulation.facility_agent import (
    classify_status,
    facility_statuses,
    overflow_cells,
    resolve_capacity_per_facility,
)
from synplan.simulation.planner_agent import assess_plan, rank_plans
from synplan.simulation.resident_agent import ResidentSimulator


def _ctx_1d():
    """1 维街道：3 个需求单元 x=0,1,2km；设施 A@0km，候选 B@2km；catchment 1.5km。"""
    cell_lon = np.array([114.0, 114.009, 114.018])
    cell_lat = np.array([30.0, 30.0, 30.0])
    fac_lon = np.array([114.0, 114.018])
    fac_lat = np.array([30.0, 30.0])
    pop = np.array([100.0, 100.0, 100.0])
    return EvalContext(
        cell_lon=cell_lon, cell_lat=cell_lat, fac_lon=fac_lon, fac_lat=fac_lat,
        pop=pop, vulnerable=pop * 0.2, catchment_m=1500.0, n_exist=1,
    )


class TestResidentAgent(unittest.TestCase):
    def test_assignment_no_capacity_constraint(self):
        """容量充足时：有效覆盖=直线覆盖（仅现有设施 A 口径），溢出 0。"""
        ctx = _ctx_1d()
        res = ctx.evaluate([])             # 直线口径：仅现有 A
        sim = ResidentSimulator(ctx.dist[:, :1], ctx.pop, 1500.0,
                                np.array([10_000.0]))
        s = sim.simulate()
        self.assertAlmostEqual(s.effective_coverage, res.coverage, places=6)
        self.assertAlmostEqual(s.overflow_ratio, 0.0, places=9)
        self.assertGreater(s.effective_coverage, 0.0)

    def test_overflow_when_capacity_tight(self):
        """单设施独占全部可达需求：负荷 200（单元0/1 满配给），容量 150
        → 溢出率 (200-150)/300=1/6；份额 150/200=0.75 → 有效覆盖 150/300=0.5。"""
        ctx = _ctx_1d()
        sim = ResidentSimulator(ctx.dist[:, :1], ctx.pop, 1500.0,
                                np.array([150.0]))
        s = sim.simulate()
        self.assertAlmostEqual(s.overflow_ratio, 50.0 / 300.0, places=6)
        self.assertAlmostEqual(s.effective_coverage, 0.5, places=6)

    def test_multi_choice_splits_demand(self):
        """两个设施都可达时负荷分摊（多项选择）。"""
        ctx = _ctx_1d()
        sim = ResidentSimulator(ctx.dist, ctx.pop, 1500.0,
                                np.array([500.0, 500.0]))
        s = sim.simulate()
        self.assertAlmostEqual(s.overflow_ratio, 0.0, places=9)
        # 两设施均有正负荷
        self.assertGreater(s.loads[0], 0.0)
        self.assertGreater(s.loads[1], 0.0)
        self.assertAlmostEqual(s.loads.sum(), 300.0, places=6)
        self.assertAlmostEqual(s.effective_coverage, 1.0, places=6)

    def test_unserved_cells_counted(self):
        """远端单元无可达设施 → unserved。"""
        ctx = _ctx_1d()
        sim = ResidentSimulator(ctx.dist[:, :1], ctx.pop, 500.0,  # catchment 500m
                                np.array([10_000.0]))
        s = sim.simulate()
        self.assertEqual(s.n_unserved_cells, 2)


class TestFacilityAgent(unittest.TestCase):
    def test_status_thresholds(self):
        self.assertEqual(classify_status(70, 100), "open")
        self.assertEqual(classify_status(85, 100), "crowded")
        self.assertEqual(classify_status(100, 100), "crowded")
        self.assertEqual(classify_status(120, 100), "saturated")

    def test_capacity_resolution(self):
        self.assertEqual(resolve_capacity_per_facility("小学"), 1080.0)
        self.assertEqual(resolve_capacity_per_facility("基层医疗卫生机构"), 100_000.0)
        with self.assertRaises(ValueError):
            resolve_capacity_per_facility("未知类型")

    def test_facility_statuses_table(self):
        rows = facility_statuses([50.0, 90.0, 150.0], [100.0, 100.0, 100.0])
        self.assertEqual([r["status"] for r in rows], ["open", "crowded", "saturated"])

    def test_overflow_cells(self):
        """p_j>0.1 的单元：单元2 距 fac1 500m 分走 82%，但 fac0 仍占 18% → 计入。"""
        dist = np.array([[100.0, 5000.0], [300.0, 5000.0], [1400.0, 500.0]])
        idx = overflow_cells(dist, 1500.0, 0)
        self.assertEqual(sorted(idx.tolist()), [0, 1, 2])
        idx1 = overflow_cells(dist, 1500.0, 1)     # 仅单元2 在 fac1 集水圈内
        self.assertEqual(sorted(idx1.tolist()), [2])


class TestClosedLoopMetrics(unittest.TestCase):
    def test_resilience_pair_and_loss(self):
        ctx = _ctx_1d()
        # 选中候选 B（cols=[A,B]）：仅单元1 双可达 → pair=100/300=1/3
        pair, loss = _resilience(ctx, [0])
        self.assertAlmostEqual(pair, 1.0 / 3.0, places=6)
        # 移除 A：单元0 失覆盖；移除 B：单元2 失覆盖 → 最大损失 = 100/300 = 1/3
        self.assertAlmostEqual(loss, 1.0 / 3.0, places=6)

    def test_single_existing_only_resilience(self):
        """selected=[]：仅现有设施 A。双可达 0；移除 A 损失全部已覆盖 2/3。"""
        ctx = _ctx_1d()
        pair, loss = _resilience(ctx, [])
        self.assertEqual(pair, 0.0)
        self.assertAlmostEqual(loss, 2.0 / 3.0, places=6)


def _resilience(ctx: EvalContext, selected):
    from synplan.loop.closed_loop import resilience_metrics

    return resilience_metrics(ctx, selected)


class TestPlannerAgent(unittest.TestCase):
    def _rnd(self, **kw):
        base = dict(round_id="R1", method="sim_nsga2", selected=[], n_new=8,
                    coverage=0.7, effective_coverage=0.6, overflow_ratio=0.1,
                    accessibility_gini=0.5, vulnerable_coverage=0.6,
                    travel_min=10.0, fitness=-0.2, resilience_pair_share=0.5,
                    single_point_max_loss=0.1, n_candidates=30, n_saturated=0,
                    note="")
        base.update(kw)
        from synplan.loop.closed_loop import LoopRound

        return LoopRound(**base)

    def test_assess_and_rank(self):
        cons = RuleConstraints(max_avg_travel_time=15.0, travel_time_hard=True,
                               min_coverage=0.4,
                               max_gini=0.8, min_vulnerable=0.5)
        good = self._rnd(effective_coverage=0.8, overflow_ratio=0.0)
        bad = self._rnd(round_id="R0", method="rules_nsga2",
                        effective_coverage=0.3, overflow_ratio=0.5,
                        travel_min=16.0)   # 破底线
        ranked = rank_plans(
            {"rounds": [bad, good]}, cons, demand_total=1000.0)
        self.assertEqual(ranked[0].plan_id, "R1")
        self.assertEqual(ranked[0].rank, 1)
        self.assertFalse(ranked[-1].dim_bottomline["pass"])
        self.assertTrue(ranked[0].dim_bottomline["pass"])
        r = assess_plan("R1", "sim_nsga2", good, cons, 1000.0)
        self.assertGreater(r.composite, 0.0)
        self.assertTrue(any("有效覆盖" in x for x in r.reasons))


if __name__ == "__main__":
    unittest.main()
