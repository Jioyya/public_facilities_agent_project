"""P6 版本戳统一收集（PLAN.md §P6：分别记录，不混用口径）。

各阶段版本常量的唯一汇总出口——网页端与实验报告从这里取，
不在展示层各自硬编码。数据/因子版本从 factor_catalog 实时读取（需 DB），
其余为代码内冻结常量。
"""
from typing import Any, Dict, Optional


def collect_version_stamps(client=None, llm_stats: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """汇总当前运行的完整版本戳。

    - client: PostGISClient（可选；提供时读取数据/因子版本与规则集哈希）；
    - llm_stats: agents.core.LLM_STATS（可选；提供时带模型标识与调用统计）。
    缺 DB 时 data/factor/rules_hash 字段如实标记 unavailable，不编造。
    """
    stamps: Dict[str, Any] = {
        # 阶段冻结常量（代码内）
        "classification_version": "rule-guided-six-metric-v1",
        "selection_version": "rule-guided-task-v1",
        "compiler_version": "2.0",
        "negotiation_protocol_version": "v4.0-rule-guided-six-metric",
        "suitability_config": "bounded-linear-v1",            # P2 有界线性评分 S(p)=Σα·z
    }

    # 模型标识与求解预算（提供 LLM_STATS 时）
    if llm_stats is not None:
        stamps["llm_provider"] = llm_stats.get("provider")
        stamps["llm_model"] = llm_stats.get("model")
        stamps["llm_temperature"] = llm_stats.get("temperature")
        stamps["solve_budget"] = {
            "max_tool_calls_per_round": 4,
            "max_negotiation_rounds": 5,
            "nsga2_max_evals": None,   # 由具体任务 config 填充
        }

    # 数据/因子版本（需 DB；不可用时如实标记）
    data_stamps: Dict[str, Any] = {}
    if client is not None:
        try:
            rows = client.query(
                "SELECT factor_id, version, enabled FROM data.factor_catalog ORDER BY factor_id")
            data_stamps["factors"] = [
                {"factor_id": r["factor_id"], "version": r["version"], "enabled": r["enabled"]}
                for r in rows or []
            ]
        except Exception as exc:
            data_stamps["factors_error"] = str(exc)
        try:
            rows = client.query(
                "SELECT baseline_id FROM benchmark.baseline_fingerprints "
                "ORDER BY created_at DESC LIMIT 1")
            data_stamps["baseline_id"] = (rows or [{}])[0].get("baseline_id")
        except Exception as exc:
            data_stamps["baseline_error"] = str(exc)
        try:
            # 已审核规则数：三张规则表的 approved 行数（规则集规模口径，非内容哈希）
            rows = client.query("""
                SELECT
                  (SELECT count(*) FROM knowledge.rules_norm WHERE review_status = 'approved')
                  + (SELECT count(*) FROM knowledge.rules_constraints WHERE review_status = 'approved')
                  + (SELECT count(*) FROM knowledge.rules_priorities WHERE review_status = 'approved')
                  AS n
            """)
            data_stamps["approved_rule_count"] = (rows or [{}])[0].get("n")
        except Exception as exc:
            data_stamps["rules_hash_error"] = str(exc)
    else:
        data_stamps["factors"] = "unavailable_no_db"
    stamps["data"] = data_stamps
    return stamps
