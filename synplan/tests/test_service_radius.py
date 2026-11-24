"""服务半径默认解析与路网截止范围的离线回归检查。"""
import math
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from synplan import config
from synplan.knowledge.service_radius import resolve_service_radius, radius_matrix_time
from synplan.optimization.rule_constraints import RuleConstraints


class ServiceRadiusTests(unittest.TestCase):
    def test_each_facility_type_uses_its_own_rule(self):
        mapping = {"幼儿园": 500, "小学": 800, "中学": 1000,
                   "基层医疗卫生机构": 1500}

        class Provider:
            def __init__(self, client, strict=False):
                pass

            def resolve_radius(self, facility_type):
                return SimpleNamespace(
                    standard_value=mapping[facility_type],
                    source_rule_id="R-" + facility_type,
                    source_clause_id="C-1", source_title="测试规则",
                    source="rule_norm_direct", disambiguation="unique")

        with patch.object(config, "RADIUS_CHANNEL", True), \
             patch("synplan.knowledge.service_radius.RuntimeRuleProvider", Provider):
            for facility_type, expected in mapping.items():
                context = resolve_service_radius(None, facility_type)
                self.assertEqual(context["R_m"], expected)
                self.assertEqual(context["rule_id"], "R-" + facility_type)
                self.assertGreaterEqual(
                    radius_matrix_time(10, context),
                    math.ceil(expected / (config.WALK_SPEED_KMH * 1000 / 60)))

    def test_missing_rule_is_visible_failure(self):
        class Provider:
            def __init__(self, client, strict=False):
                pass

            def resolve_radius(self, facility_type):
                return SimpleNamespace(standard_value=None)

        with patch.object(config, "RADIUS_CHANNEL", True), \
             patch("synplan.knowledge.service_radius.RuntimeRuleProvider", Provider):
            with self.assertRaisesRegex(ValueError, "未解析到有效服务半径规则"):
                resolve_service_radius(None, "中学")

    def test_radius_violation_is_used_even_without_other_soft_rules(self):
        rules = RuleConstraints(max_unmet_radius=0.1)
        self.assertTrue(rules.has_rules)
        self.assertAlmostEqual(rules.violation(1, 0, 1, 0.25), 0.15)

    def test_travel_time_is_hard_only_when_rule_marks_it_hard(self):
        method_default = RuleConstraints(max_avg_travel_time=15.0)
        self.assertEqual(method_default.violation(1, 0, 1, avg_travel_time=40), 0.0)
        statutory = RuleConstraints(max_avg_travel_time=15.0, travel_time_hard=True)
        self.assertEqual(statutory.violation(1, 0, 1, avg_travel_time=18), 3.0)


if __name__ == "__main__":
    unittest.main()
