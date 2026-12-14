"""消歧决策表与四维注册表单元测试（纯逻辑，无需数据库）。

用例取自规则库实证场景（见项目计划 §2/§6）：
- 小学 access_time：nat-hard [10,15] 与 nat-soft (,15] 并存 → legal_effect 收敛到 15
- 小学 service_radius：同层 7 条 300~1000m → 最严格 (,300] + 冲突标注
- 幼儿园 access_time：(,10] 唯一 national → unique
- 千人学位 [36,) lower 型 → 最严 = 最大下界
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from synplan.knowledge.disambiguation import (  # noqa: E402
    DisambiguationStrategy,
    RuleCandidate,
    resolve_candidates,
)
from synplan.knowledge.dimensions import DIMENSION, metric_direction, metric_dimension  # noqa: E402
from synplan.knowledge.expressions import parse_range  # noqa: E402


def cand(rule_id, expr, kind="interval", authority="national", legal="recommended",
         severity="soft", edate=None, title=""):
    return RuleCandidate(
        rule_id=rule_id,
        rule_name=rule_id,
        requirement_kind=kind,
        requirement_expr=expr,
        unit="",
        authority_level=authority,
        legal_effect=legal,
        severity=severity,
        effective_date=edate,
        source_title=title,
        metric_name="",
        stage="diagnostic_threshold",
    )


# ---------------------------------------------------------------- expressions

def test_parse_range_basics():
    assert parse_range("(,15]").upper == 15 and parse_range("(,15]").include_upper
    assert parse_range("[300,500]").lower == 300 and parse_range("[300,500]").upper == 500
    assert parse_range("[0.8,)").lower == 0.8 and parse_range("[0.8,)").upper is None
    assert parse_range("[50,50]").contains(50) and not parse_range("[50,50]").contains(49.9)
    assert not parse_range("(,15]").contains(15.1)


# ---------------------------------------------------------------- dimensions

def test_metric_dimension_mapping():
    assert metric_dimension("coverage")[0] == DIMENSION.ACCESS
    assert metric_dimension("access_time")[0] == DIMENSION.ACCESS
    assert metric_dimension("capacity_population_ratio")[0] == DIMENSION.SCALE
    assert metric_dimension("student_seats_per_1000")[0] == DIMENSION.SCALE
    assert metric_dimension("accessibility_gini")[0] == DIMENSION.QUALITY
    assert metric_dimension("elderly_coverage")[0] == DIMENSION.QUALITY
    assert metric_dimension("facility_spacing")[0] == DIMENSION.BOTTOMLINE
    assert metric_dimension("some_unknown_metric")[0] == DIMENSION.UNMAPPED
    # 词干包含（注意顺序：coverage 词干优先于 child 词干，纯 child 指标才落品质维）
    assert metric_dimension("min_child_coverage_ratio")[0] == DIMENSION.ACCESS
    assert metric_dimension("child_only_population_ratio")[0] == DIMENSION.QUALITY
    assert metric_direction("service_radius") == "upper"
    assert metric_direction("coverage") == "lower"


# ---------------------------------------------------------------- disambiguation

def test_unique_single():
    r = resolve_candidates([cand("A", "(,10]")], metric_name="access_time")
    assert r.chosen.requirement_expr == "(,10]"
    assert r.strategy == DisambiguationStrategy.UNIQUE
    assert not r.conflict


def test_identical_exprs_dedup():
    r = resolve_candidates([cand("A", "(,15]"), cand("B", "(,15]")], metric_name="access_time")
    assert r.strategy == DisambiguationStrategy.UNIQUE


def test_authority_precedence():
    """national hard 区间 与 local soft 不同区间 → 位阶层收敛（两层不同区间）。"""
    r = resolve_candidates(
        [cand("A", "(,2000]", authority="national", severity="hard"),
         cand("B", "(,3000]", authority="local", severity="soft")],
        metric_name="service_radius",
    )
    # 同为 upper 型但不同 authority → authority 步收敛到 national，剩 1 条 → authority_precedence
    assert r.strategy == DisambiguationStrategy.AUTHORITY
    assert r.chosen.rule_id == "A"


def test_legal_effect_then_strictest():
    """小学 access_time 实证：nat-hard [10,15] 与 nat-soft (,15] → mandatory 收敛。"""
    r = resolve_candidates(
        [cand("A", "[10,15]", legal="mandatory", severity="hard"),
         cand("B", "(,15]", legal="recommended", severity="soft")],
        metric_name="access_time",
    )
    assert r.strategy == DisambiguationStrategy.LEGAL
    assert r.chosen.requirement_expr == "[10,15]"
    assert r.chosen.standard_value if hasattr(r.chosen, "standard_value") else True


def test_strictest_upper_bound_school_radius():
    """小学 service_radius 同层同效多区间（全部 soft 同层）：upper 型 → 最小有限上界
    (,300] 胜出；区间跨越 300~1000 存在不重叠对 → 冲突标注 ambiguous_manual。"""
    cands = [
        cand("R1", "(,500]"),
        cand("R2", "[500,500]"),
        cand("R3", "[800,1000]"),
        cand("R4", "(,800]"),
        cand("R5", "(,300]"),
        cand("R6", "(,1000]"),
        cand("R7", "[300,500]"),
    ]
    r = resolve_candidates(cands, metric_name="service_radius")
    assert r.chosen.requirement_expr == "(,300]"
    assert r.conflict, "同层区间 300~1000 不重叠应标注冲突"
    assert r.strategy == DisambiguationStrategy.MANUAL


def test_hard_rule_converges_before_strictest():
    """实证情形：nat-hard (,300]（出入口限制）与其他 soft 并存 → severity 层即收敛，
    不再进入最严格比较（决策表第 7 步先于第 9 步）。"""
    cands = [
        cand("R1", "(,500]"),
        cand("R5", "(,300]", severity="hard"),
        cand("R7", "[300,500]"),
    ]
    r = resolve_candidates(cands, metric_name="service_radius")
    assert r.strategy == DisambiguationStrategy.SEVERITY
    assert r.chosen.requirement_expr == "(,300]"
    assert not r.conflict


def test_strictest_lower_bound_kindergarten_coverage():
    """幼儿园覆盖率 [0.8,)/[0.84,)/[0.85,) 同层 → lower 型最大下界 0.85。"""
    cands = [cand("C1", "[0.8,)"), cand("C2", "[0.84,)"), cand("C3", "[0.85,)")]
    r = resolve_candidates(cands, metric_name="coverage")
    assert r.chosen.requirement_expr == "[0.85,)"
    assert r.strategy == DisambiguationStrategy.STRICTEST


def test_severity_tier():
    """同 authority 同 legal，hard 与 soft 不同区间 → severity 收敛。"""
    r = resolve_candidates(
        [cand("A", "(,1000]", severity="hard"), cand("B", "(,500]", severity="soft")],
        metric_name="service_radius",
    )
    assert r.strategy == DisambiguationStrategy.SEVERITY
    assert r.chosen.rule_id == "A"


def test_effective_date_wins():
    r = resolve_candidates(
        [cand("A", "(,500]", edate=date(2018, 1, 1)),
         cand("B", "(,800]", edate=date(2023, 6, 1))],
        metric_name="service_radius",
    )
    assert r.strategy == DisambiguationStrategy.DATE
    assert r.chosen.rule_id == "B"


def test_no_candidates():
    r = resolve_candidates([], metric_name="coverage")
    assert r.chosen is None
    assert r.strategy == DisambiguationStrategy.MANUAL


def test_standard_value_derivation():
    from synplan.knowledge.runtime_provider import RuntimeRuleProvider

    assert RuntimeRuleProvider._standard_value(cand("A", "(,15]"), "upper") == 15
    assert RuntimeRuleProvider._standard_value(cand("A", "[10,15]"), "upper") == 15
    assert RuntimeRuleProvider._standard_value(cand("A", "[0.8,)"), "lower") == 0.8
    assert RuntimeRuleProvider._standard_value(cand("A", "[65,)"), "lower") == 65
    assert RuntimeRuleProvider._standard_value(cand("A", "(,36]"), "upper") == 36
    assert RuntimeRuleProvider._standard_value(
        cand("A", "1", kind="boolean"), "upper") == 1.0


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        try:
            fn()
            print(f"[PASS] {name}")
        except AssertionError as exc:
            failed += 1
            print(f"[FAIL] {name}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"[ERROR] {name}: {type(exc).__name__}: {exc}")
    print(f"\n{'ALL PASS' if failed == 0 else f'{failed} FAILED'}")
    sys.exit(1 if failed else 0)
