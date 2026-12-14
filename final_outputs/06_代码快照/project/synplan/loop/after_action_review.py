"""复盘式反思（AAR）+ 跨运行记忆（agent_memory）。

闭环 R0→R1→R2 结束后自动对比"预测指标 vs 仿真实测"，偏差超阈值时以确定性规则
归因（容量错估/分配损耗/形态口径），写入 diagnostic.agent_memory；
后续同形态街道运行时 recall_memory 取回既往教训：
- closed_loop：教训以 advisory 形式附入 loop_result["memory"]（规划者报告引用）；
- deliverables 04 分册：优化建议附"既往复盘"小节；
- 不改变任何约束与搜索路径——记忆只影响解释与提示，不影响数值结果（可复现性契约）。

归因规则（deviation = 预测覆盖 − 末轮有效覆盖）：
  overflow_ratio > 0.05                     → capacity_binding（容量错估：落点无法消解学位/床位缺口）
  deviation > 0.10 且形态 rural/low_built    → network_spatial（稀疏路网/低建成形态口径损耗）
  deviation > 0.10                          → allocation_decay（高斯衰减多选择分配损耗）
  else                                      → consistent（预测与实测一致）
"""
from __future__ import annotations

from .. import config

_DDL = """
CREATE TABLE IF NOT EXISTS diagnostic.agent_memory (
    street_name    text NOT NULL,
    facility_type  text NOT NULL,
    scenario_type  text,
    predicted      double precision,
    simulated      double precision,
    deviation      double precision,
    cause_tag      text,
    lesson         text,
    context        jsonb,
    created_at     timestamptz DEFAULT now(),
    PRIMARY KEY (street_name, facility_type)
);
"""

_UPSERT = """
INSERT INTO diagnostic.agent_memory
    (street_name, facility_type, scenario_type, predicted, simulated, deviation,
     cause_tag, lesson, context)
VALUES (%(street_name)s, %(facility_type)s, %(scenario_type)s, %(predicted)s,
        %(simulated)s, %(deviation)s, %(cause_tag)s, %(lesson)s, %(context)s)
ON CONFLICT (street_name, facility_type) DO UPDATE SET
    scenario_type = EXCLUDED.scenario_type,
    predicted = EXCLUDED.predicted, simulated = EXCLUDED.simulated,
    deviation = EXCLUDED.deviation, cause_tag = EXCLUDED.cause_tag,
    lesson = EXCLUDED.lesson, context = EXCLUDED.context,
    created_at = now();
"""

_CAUSE_LESSON = {
    "capacity_binding": "容量约束型缺口：仅落点无法消解，须与学位/床位扩容同步评估",
    "network_spatial": "稀疏路网/低建成形态：直线口径预测系统性偏高，实施前须路网复核",
    "allocation_decay": "居民多选择高斯分配带来的覆盖损耗：名义覆盖高估实际受益",
    "consistent": "预测与仿真实测一致，既往经验可直接复用",
}


def review_round(loop_result: dict) -> dict:
    """对单街道闭环结果做复盘归因（纯计算，不触碰 DB）。"""
    rounds = loop_result.get("rounds") or []
    if not rounds:
        return {}
    last = rounds[-1]
    predicted = float(last.coverage)
    simulated = float(last.effective_coverage)
    deviation = round(predicted - simulated, 4)
    overflow = float(last.overflow_ratio)
    scenario = str(loop_result.get("scenario_type") or "")

    if overflow > 0.05:
        tag = "capacity_binding"
    elif abs(deviation) > 0.10 and scenario in ("rural", "low_built", "far_built"):
        tag = "network_spatial"
    elif deviation > 0.10:
        tag = "allocation_decay"
    else:
        tag = "consistent"

    return {
        "street_name": loop_result.get("street_name", ""),
        "facility_type": loop_result.get("facility_type", ""),
        "scenario_type": scenario or None,
        "predicted": round(predicted, 4),
        "simulated": round(simulated, 4),
        "deviation": deviation,
        "cause_tag": tag,
        "lesson": _CAUSE_LESSON[tag],
        "context": {
            "round_id": last.round_id, "overflow_ratio": overflow,
            "n_new": last.n_new, "resilience_pair_share": last.resilience_pair_share,
        },
    }


def write_memory(client, review: dict) -> bool:
    """UPSERT 复盘记录（表不存在时自动建；失败不阻断闭环，返回 False）。"""
    if not review:
        return False
    try:
        client.execute(_DDL)
        client.execute(_UPSERT, {
            **review,
            "context": __import__("json").dumps(review.get("context"), ensure_ascii=False),
        })
        return True
    except Exception:  # noqa: BLE001
        try:
            client.conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        return False


def recall_memory(client, street: str, facility_type: str, scenario: str = "",
                  limit: int = 3) -> list[dict]:
    """取回相关既往教训：同类型优先，同形态次之；表缺失静默返回 []。"""
    try:
        rows = client.query(
            """
            SELECT street_name, facility_type, scenario_type, deviation, cause_tag, lesson
            FROM diagnostic.agent_memory
            WHERE street_name <> %s
              AND (facility_type = %s OR (%s <> '' AND scenario_type = %s))
            ORDER BY (facility_type = %s) DESC, ABS(deviation) DESC
            LIMIT %s
            """,
            [street, facility_type, scenario, scenario, facility_type, limit],
        )
        return rows or []
    except Exception:  # noqa: BLE001
        try:
            client.conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        return []


def memory_note(lessons: list[dict]) -> str:
    """教训 → 规划者报告/优化建议用的确定性提示行。"""
    if not lessons:
        return ""
    parts = [f"[复盘记忆] 同类街道既往归因：{r['cause_tag']}（{r['lesson']}）"
             for r in lessons[:2]]
    return "；".join(parts)


def memories_for_negotiation(client, street: str, facility_type: str,
                             scenario: str = "", limit: int = 5) -> list[dict]:
    """升级⑥（诊断感知型智能体）：协商用复盘记忆取回。

    SYNPLAN_DIAGNOSTIC_AGENTS=1 时由 negotiate/optimize/closed_loop 调用并把
    结果传入 run_negotiation（capacity_binding 存在 → 软维让步附加减速）；
    默认关返回 []，任何 DB 异常静默返回 []——不影响确定性路径。
    """
    if not config.DIAGNOSTIC_AGENTS:
        return []
    return recall_memory(client, street, facility_type, scenario=scenario, limit=limit)
