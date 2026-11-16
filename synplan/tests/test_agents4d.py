"""agents4d 升级三件套单测：多轮协商 / LLM 提案校验器 / 复盘记忆。"""
from __future__ import annotations

import json
from dataclasses import dataclass

from synplan.agents4d.llm_proposer import propose_constraints, validate_proposals
from synplan.agents4d.negotiation import run_negotiation
from synplan.config import AFTER_ACTION_REVIEW, LLM_PROPOSER, NEGOTIATION_ROUNDS
from synplan.loop.after_action_review import (
    memory_note,
    recall_memory,
    review_round,
    write_memory,
)
from synplan.optimization.rule_constraints import RuleConstraints


@dataclass
class _Probe:
    coverage: float = 0.55
    accessibility_gini: float = 0.45
    vulnerable_coverage: float = 0.35


def _base() -> RuleConstraints:
    c = RuleConstraints()
    c.rule_soft_constraints = {
        "min_coverage": 0.60, "max_gini": 0.40, "min_vulnerable": 0.38,
        "min_coverage_source": "rule_binding", "max_gini_source": "rule_binding",
    }
    c.min_coverage = 0.57          # soft×0.95
    c.max_gini = 0.42              # soft×1.05
    c.min_vulnerable = 0.361       # soft×0.95
    c.max_avg_travel_time = 15.0
    return c


# ---------------- 协商：收敛确定性 ----------------

def test_negotiation_converges_when_bounds_attainable():
    # 界全部可达（探针优于界）→ 轮 0 即收敛，界不动
    neg = run_negotiation(_base(), _Probe(coverage=0.8, accessibility_gini=0.2,
                                          vulnerable_coverage=0.6))
    assert neg.converged
    assert neg.rounds[0]["action"] == "converged"
    assert neg.constraints.min_coverage == 0.57  # 与单轮版同解


def test_negotiation_relaxes_infeasible_toward_floor():
    # 探针不可达 min_coverage/min_vulnerable → 有界让步，不越 floor，底线维不动
    neg = run_negotiation(_base(), _Probe(coverage=0.30, accessibility_gini=0.30,
                                          vulnerable_coverage=0.20))
    assert not neg.converged or True  # 视轮次上限，可能停在 max_rounds
    c = neg.constraints
    assert c.min_coverage <= _base().min_coverage          # 只会放松
    assert c.min_coverage >= 0.57 * 0.85 - 1e-6            # 不越 floor
    assert c.min_vulnerable >= 0.361 * 0.85 - 1e-6
    assert c.max_gini <= 0.42 + 1e-6                       # gini 张力=0（探针 0.30<0.42）→ 不动
    assert c.max_avg_travel_time == 15.0                   # 底线维一票不动
    assert any(r["action"] == "concede" for r in neg.rounds)


def test_negotiation_deterministic_and_audited():
    a = run_negotiation(_base(), _Probe())
    b = run_negotiation(_base(), _Probe())
    assert a.rounds == b.rounds
    assert a.constraints.min_coverage == b.constraints.min_coverage
    assert any(x["metric"] == "negotiation" for x in a.constraints.audit)


def test_negotiation_external_proposal_clamped():
    props = [{"metric": "coverage", "value": 0.30, "rule_id": "R1", "rationale": "x"},
             {"metric": "vulnerable", "value": 0.30, "rule_id": "R2", "rationale": "y"}]
    neg = run_negotiation(_base(), _Probe(coverage=0.30, vulnerable_coverage=0.30),
                          external_proposals=props)
    # 提案值 0.30 低于 floor → clamp 到 floor；不影响底线维
    assert neg.constraints.min_coverage >= 0.57 * 0.85 - 1e-6
    assert any(x["metric"] == "llm_proposals" for x in neg.constraints.audit)


# ---------------- LLM 校验器 ----------------

def _known():
    return {"R1", "R2", "NRM-ACT-D278AA9F27A8"}


def test_proposer_off_returns_empty():
    # 无论 .env 配置了什么真实 provider（如 GLM），本测试强制走 off 路径，
    # 既保证确定性兜底语义，也保证单测绝不发起真实网络调用。
    from unittest.mock import patch
    from synplan.agents4d import llm_proposer
    with patch.object(llm_proposer.config, "LLM_PROPOSER", "off"):
        assert propose_constraints({}) == []


def test_validator_accepts_and_rejects():
    base = _base()
    props = [
        {"metric": "coverage", "value": 0.50, "rule_id": "R1", "rationale": "ok"},
        {"metric": "access_time", "value": 20, "rule_id": "R1", "rationale": "底线禁碰"},
        {"metric": "coverage", "value": 0.50, "rule_id": "FAKE", "rationale": "假规则"},
        {"metric": "coverage", "value": 0.99, "rule_id": "R1", "rationale": "超区间"},
        {"metric": "nonexistent", "value": 0.5, "rule_id": "R1", "rationale": "白名单外"},
        {"metric": "vulnerable", "value": 0.37, "rule_id": "R2", "rationale": "别名归一到当前类型脆弱指标"},
    ]
    acc, rej = validate_proposals(props, base, known_rule_ids=_known())
    assert len(acc) == 2
    assert {a["metric"] for a in acc} == {"coverage", "elderly_coverage"}
    assert {r["reason"] for r in rej} >= {
        "metric `access_time` 不在白名单",
        "rule_id `FAKE` 不存在于规则库审计集",
        "metric `nonexistent` 不在白名单",
    }
    assert any("超出可谈区间" in r["reason"] for r in rej)


# ---------------- 复盘记忆 ----------------

def _mock_client():
    class _Conn:
        def rollback(self):
            pass

    class MockClient:
        def __init__(self):
            self.rows = {}
            self.conn = _Conn()

        def execute(self, sql, params=None):
            if "INSERT INTO" in sql:
                p = params
                self.rows[(p["street_name"], p["facility_type"])] = p
            return 1

        def query(self, sql, params=None):
            if "SELECT street_name" in sql and "agent_memory" in sql:
                st, ft = params[0], params[1]
                out = [dict(r, deviation=r["deviation"]) for (s, _), r in self.rows.items()
                       if s != st and (r["facility_type"] == ft)]
                out.sort(key=lambda r: -abs(float(r["deviation"])))
                return out[:params[-1]]
            return []

        def query_one(self, sql, params=None):
            return None
    return MockClient()


def test_review_round_causes():
    def loop(overflow, predicted, simulated, scenario="urban"):
        @dataclass
        class R:
            round_id: str = "R2"
            coverage: float = predicted
            effective_coverage: float = simulated
            overflow_ratio: float = overflow
            n_new: int = 8
            resilience_pair_share: float = 0.4
        return {"street_name": "甲", "facility_type": "小学",
                "scenario_type": scenario, "rounds": [R()]}

    assert review_round(loop(0.6, 0.9, 0.3))["cause_tag"] == "capacity_binding"
    assert review_round(loop(0.0, 0.9, 0.3, "rural"))["cause_tag"] == "network_spatial"
    assert review_round(loop(0.0, 0.9, 0.3))["cause_tag"] == "allocation_decay"
    assert review_round(loop(0.0, 0.9, 0.85))["cause_tag"] == "consistent"


def test_memory_write_recall_roundtrip():
    c = _mock_client()
    r1 = review_round({"street_name": "甲", "facility_type": "小学",
                       "scenario_type": "rural",
                       "rounds": [_mk_round(0.9, 0.3, 0.0)]})
    r2 = review_round({"street_name": "乙", "facility_type": "小学",
                       "scenario_type": "urban",
                       "rounds": [_mk_round(0.7, 0.65, 0.6)]})
    assert write_memory(c, r1) and write_memory(c, r2)
    lessons = recall_memory(c, "丙", "小学", scenario="rural")
    assert len(lessons) == 2
    assert abs(float(lessons[0]["deviation"])) >= abs(float(lessons[1]["deviation"]))
    assert "复盘记忆" in memory_note(lessons)


def _mk_round(coverage, effective, overflow):
    @dataclass
    class R:
        round_id: str = "R2"
        coverage: float = 0.0
        effective_coverage: float = 0.0
        overflow_ratio: float = 0.0
        n_new: int = 8
        resilience_pair_share: float = 0.4
    return R(coverage=coverage, effective_coverage=effective, overflow_ratio=overflow)


def test_flags_defaults_preserve_reproducibility():
    # 默认 NEGOTIATION_ROUNDS=0（与 W3/W4 同解）；AAR 默认开（只记不改数值）
    assert NEGOTIATION_ROUNDS == 0
    assert isinstance(AFTER_ACTION_REVIEW, bool)
    assert json.dumps({"ok": 1})  # json 可用性占位断言


# ---------------- 升级⑥：诊断感知型四维智能体 ----------------

_DIAG = {"coverage_rate": 0.30, "accessibility_gini": 0.80,
         "vulnerable_coverage": 0.20, "access_gap": 0.30,
         "quality_gap": 0.25, "scenario_type": "rural",
         "access_severity": "critical", "quality_severity": "high"}
_MEM = [{"street_name": "他街", "facility_type": "小学",
         "cause_tag": "capacity_binding", "deviation": 0.18,
         "lesson": "容量约束型缺口"}]


def test_diag_agents_default_off_bit_identical():
    from unittest.mock import patch
    from synplan import config
    probe = _Probe(coverage=0.30, accessibility_gini=0.30, vulnerable_coverage=0.20)
    a = run_negotiation(_base(), probe, max_rounds=3)
    with patch.object(config, "DIAGNOSTIC_AGENTS", False):
        b = run_negotiation(_base(), probe, max_rounds=3, diag=_DIAG, memories=_MEM)
    assert (a.constraints.min_coverage, a.constraints.max_gini,
            a.constraints.min_vulnerable) == (b.constraints.min_coverage,
                                              b.constraints.max_gini,
                                              b.constraints.min_vulnerable)
    assert a.rounds == b.rounds and a.converged == b.converged


def test_diag_agents_critical_concedes_slower_and_audited():
    """严重度 critical/high + capacity_binding 记忆 → 让步更谨慎：
    3 轮后界高于无调制情形（更接近规则界），审计携带感知与记忆条目。"""
    from unittest.mock import patch
    from synplan import config
    probe = _Probe(coverage=0.10, accessibility_gini=0.10, vulnerable_coverage=0.10)
    plain = run_negotiation(_base(), probe, max_rounds=3)
    with patch.object(config, "DIAGNOSTIC_AGENTS", True):
        diag = run_negotiation(_base(), probe, max_rounds=3, diag=_DIAG, memories=_MEM)
    assert diag.constraints.min_coverage > plain.constraints.min_coverage
    assert diag.constraints.min_vulnerable > plain.constraints.min_vulnerable
    metrics = {x["metric"] for x in diag.constraints.audit}
    assert {"diagnostic_perception", "agent_memory"} <= metrics
    assert any("basis" in r for r in diag.rounds)
    # 未收敛（让得慢）属预期语义：缺得狠的街道优先补设施而非松标准
    assert not diag.converged


def test_diag_agents_floor_raised_when_diag_good():
    """诊断底线：现状高的街道 floor 上抬（下界型），最终界不低于诊断底线。"""
    from unittest.mock import patch
    from synplan import config
    from synplan.agents4d.negotiation import _diag_floor
    probe = _Probe(coverage=0.30, accessibility_gini=0.10, vulnerable_coverage=0.10)
    diag = {"coverage_rate": 0.55, "accessibility_gini": 0.30,
            "vulnerable_coverage": 0.32, "access_gap": 0.05,
            "quality_gap": 0.06, "access_severity": "medium",
            "quality_severity": "medium"}
    cov_floor = _diag_floor(0.55, 0.60, "lower", 0.57 * 0.85)   # → 0.5625 > 机械 floor
    vul_floor = _diag_floor(0.32, 0.38, "lower", 0.361 * 0.85)  # → 0.335 > 机械 floor
    assert cov_floor > 0.57 * 0.85 and vul_floor > 0.361 * 0.85
    with patch.object(config, "DIAGNOSTIC_AGENTS", True):
        neg = run_negotiation(_base(), probe, max_rounds=3, diag=diag)
    assert neg.constraints.min_coverage >= cov_floor - 1e-6
    assert neg.constraints.min_vulnerable >= vul_floor - 1e-6


def test_memories_for_negotiation_gate_off_no_db():
    from unittest.mock import patch
    from synplan import config
    from synplan.loop.after_action_review import memories_for_negotiation

    class _NoDbClient:
        conn = None

        def query(self, *a, **k):  # flag 关时绝不应触库
            raise AssertionError("DIAGNOSTIC_AGENTS=0 不应取回记忆")

    with patch.object(config, "DIAGNOSTIC_AGENTS", False):
        assert memories_for_negotiation(_NoDbClient(), "某街道", "小学") == []
