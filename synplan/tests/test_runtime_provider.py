"""RuntimeRuleProvider 纯函数行为单测（离线，不连库）。

覆盖 W1 修正的四类口径：
  1. type_matches：L3 限定优先（"学校"+L3"小学"不上卷中学），L2 上卷，全域兜底
  2. _prefer_typed：类型限定候选存在时忽略全域候选
  3. _unit_ok / _semantic_ok：单位闸（空单位不过）与覆盖合理带
  4. _standard_value：方向侧缺失时取另一侧（重映射 [15,) → 15）
"""
from synplan.knowledge.runtime_provider import (
    RuntimeRuleProvider,
    _semantic_ok,
    _unit_ok,
    type_matches,
)
from synplan.knowledge.disambiguation import RuleCandidate

_prefer_typed = RuntimeRuleProvider._prefer_typed
_standard_value = RuntimeRuleProvider._standard_value


def c(expr="[0,1]", kind="interval", unit="", metric="coverage", name="测试规则"):
    return RuleCandidate(
        rule_id="T-1", rule_name=name, requirement_kind=kind, requirement_expr=expr,
        unit=unit, metric_name=metric, stage="diagnostic_threshold",
    )


# -- 1. 类型匹配 -------------------------------------------------------------

def test_l3_scope_beats_l2_alias():
    # L2"学校"+L3"小学"的规则不得上卷到中学（即便中学别名含"学校"）
    assert type_matches("小学", ["学校"], ["小学"]) is True
    assert type_matches("中学", ["学校"], ["小学"]) is False
    assert type_matches("幼儿园", ["学校"], ["小学"]) is False


def test_l2_general_rule_uplifts_to_children_types():
    # L2"学校"且 L3 为空 → 上卷全部学校类
    assert type_matches("中学", ["学校"], []) is True
    assert type_matches("幼儿园", ["学校"], None) is True


def test_medical_alias_matching():
    med = ["基层医疗机构", "乡镇卫生院及社区卫生服务中心", "社区卫生服务站", "村卫生室"]
    assert type_matches("基层医疗卫生机构", med, []) is True
    assert type_matches("基层医疗卫生机构", [], ["乡镇卫生院及社区卫生服务中心"]) is True
    assert type_matches("基层医疗卫生机构", [], ["综合医院"]) is False


def test_global_rule_matches_everything():
    assert type_matches("中学", [], []) is True
    assert type_matches("基层医疗卫生机构", None, None) is True


# -- 2. 类型限定优先 ----------------------------------------------------------

def test_prefer_typed_ignores_global():
    typed = (["学校"], ["小学"], c(name="小学规则"))
    glob = ([], [], c(name="5分钟可达要求"))
    out = _prefer_typed([glob, typed])
    assert len(out) == 1 and out[0].rule_name == "小学规则"


def test_prefer_typed_falls_back_to_global():
    glob = ([], [], c(name="全域规则"))
    out = _prefer_typed([glob])
    assert len(out) == 1


# -- 3. 单位闸与语义过滤 -------------------------------------------------------

def test_unit_gate_rejects_empty_unit():
    assert _unit_ok("access_time", "") is False
    assert _unit_ok("access_time", "none") is False
    assert _unit_ok("access_time", None) is False
    assert _unit_ok("access_time", "minute") is True
    assert _unit_ok("access_time", "分钟") is True


def test_unit_gate_rejects_wrong_semantics():
    # 千人比率指标不接受 人/所 与 %
    assert _unit_ok("capacity_population_ratio", "人/所") is False
    assert _unit_ok("capacity_population_ratio", "%") is False
    assert _unit_ok("capacity_population_ratio", "座/千人") is True


def test_semantic_exclude_policy_completion_rates():
    # 入园率/普惠率等政策达成率不作空间覆盖阈值
    assert _semantic_ok("coverage", "全国学前三年毛入园率目标", "ratio", 0.85) is False
    assert _semantic_ok("coverage", "普惠性幼儿园覆盖率", "ratio", 0.85) is False
    assert _semantic_ok("coverage", "公益普惠性幼儿园在园幼儿占比", "%", 0.85) is False


def test_semantic_coverage_sanity_band():
    # 100% 中医服务全覆盖 → 超合理带上限，拒绝
    assert _semantic_ok("coverage", "中医服务全覆盖", "%", 1.0) is False
    assert _semantic_ok("coverage", "步行15分钟覆盖率", "ratio", 0.9) is True


# -- 4. 标准值派生 --------------------------------------------------------------

def test_standard_value_direction_side():
    assert _standard_value(c(expr="(,15]"), "upper") == 15
    assert _standard_value(c(expr="[36,)"), "lower") == 36


def test_standard_value_falls_back_to_other_side():
    # 重映射规则 [15,) 分钟方向为 upper → 上界缺失回退下界 15
    cand = c(expr="[15,)", unit="分钟", metric="access_time", name="社区中学步行15分钟覆盖率")
    assert _standard_value(cand, "upper") == 15


def test_standard_value_percent_normalization():
    cand = c(expr="[80,)", unit="%", metric="coverage")
    assert abs(_standard_value(cand, "lower") - 0.8) < 1e-9
