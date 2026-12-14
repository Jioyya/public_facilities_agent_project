"""条款检索（第3级 grounding）：为 LLM 提案提供真实条款原文与规则→条款→文档链路。

两路检索（均确定性 SQL，无网络调用、无向量依赖——可复现性契约要求确定性兜底）：
- clause_pack_for_type：该设施类型的活跃规则（approved+executable+active）→
  其绑定条款原文（rules_norm.source_clause_id / source_text / source_title），
  这是提案应引用的**主依据**；
- search_clauses：standards_clause_scopes 检索语料（前期 hybrid RAG 语料，
  bm25 分数现成落库）→ 条款原文 + 所属文档标题，补充绑定外的相关条款。

配套：
- enrich_proposals：逐条提案回查其 rule_id 的条款依据（校验器拒绝"编造编号"时
  依据列为空——审核过程可展示的关键）；
- review_markdown：把 接纳/拒绝 + 条款依据 + 理由 渲染为人类可读审核报告。

LLM 上下文注入 clause_pack 与 related_clauses 后，模型只能引用见过的真实
规则编号；引用不存在的编号会被 validate_proposals 的存在性检查拒绝。
"""
from __future__ import annotations

import json

CLAUSE_TEXT_CAP = 300   # 条款原文截断（控制 LLM 上下文与报告长度）
PACK_LIMIT = 12         # 绑定规则条款包上限
SEARCH_LIMIT = 8        # 检索语料补充条款上限


def clause_pack_for_type(client, facility_type: str,
                         limit: int = PACK_LIMIT, text_cap: int = CLAUSE_TEXT_CAP) -> list[dict]:
    """主依据：该类型的活跃规则及其绑定条款原文（确定性）。"""
    rows = client.query(
        """
        SELECT rule_id, rule_name, metric_name, requirement_expr, severity,
               authority_level, source_clause_id, source_title,
               left(source_text, %(cap)s) AS clause_text
        FROM knowledge.rules_norm
        WHERE review_status='approved' AND active=TRUE AND executable=TRUE
          AND (%(ft)s = ANY(type_level3) OR %(ft)s = ANY(type_level2)
               OR (type_level3='{}' AND type_level2='{}'))
        ORDER BY (metric_name IN ('access_time','service_radius',
                                  'capacity_population_ratio','coverage')) DESC,
                 confidence DESC NULLS LAST, rule_id
        LIMIT %(lim)s
        """,
        {"ft": facility_type, "cap": text_cap, "lim": limit},
    )
    return rows


def search_clauses(client, facility_type: str,
                   limit: int = SEARCH_LIMIT, text_cap: int = CLAUSE_TEXT_CAP) -> list[dict]:
    """检索语料：scope 表 bm25 分数最高的相关条款（含文档标题，规则→条款→文档）。"""
    return client.query(
        """
        SELECT s.clause_id, s.topic, s.bm25_score, s.match_method,
               left(c.raw_text, %(cap)s) AS clause_text, c.clause_no,
               d.title AS doc_title
        FROM knowledge.standards_clause_scopes s
        JOIN knowledge.standards_clauses c ON c.clause_id = s.clause_id
        LEFT JOIN knowledge.standards_documents d ON d.document_id = c.document_id
        WHERE s.facility_type = %(ft)s AND s.bm25_score IS NOT NULL
        ORDER BY s.bm25_score DESC
        LIMIT %(lim)s
        """,
        {"ft": facility_type, "cap": text_cap, "lim": limit},
    )


def build_proposal_context(client, facility_type: str, base_context: dict) -> dict:
    """向既有提案上下文注入条款依据包（additive，不改键）。"""
    ctx = dict(base_context)
    try:
        ctx["clause_pack"] = clause_pack_for_type(client, facility_type)
        ctx["related_clauses"] = search_clauses(client, facility_type)
    except Exception:  # noqa: BLE001  检索失败 → 上下文退化为无条款包（校验器仍兜底）
        ctx.setdefault("clause_pack", [])
        ctx.setdefault("related_clauses", [])
    return ctx


_RULE_BY_ID_SQL = """
SELECT rule_id, rule_name, metric_name, requirement_expr, source_clause_id,
       source_title, left(source_text, %(cap)s) AS clause_text
FROM knowledge.rules_norm
WHERE rule_id = %(rid)s
"""


def enrich_proposals(client, proposals: list[dict], text_cap: int = CLAUSE_TEXT_CAP) -> list[dict]:
    """逐条提案回查 rule_id 的条款依据（不修改原判定，只附依据）。

    返回字段：原提案字段 + rule_found + clause_basis{name/title/clause_text/expr}。
    编造编号 → rule_found=False、clause_basis=None（审核报告可见）。
    """
    out: list[dict] = []
    for p in proposals:
        rid = p.get("rule_id")
        row = None
        if rid:
            try:
                row = client.query_one(_RULE_BY_ID_SQL, {"rid": rid, "cap": text_cap})
            except Exception:  # noqa: BLE001
                row = None
        basis = None
        if row:
            basis = {"rule_name": row.get("rule_name"), "source_title": row.get("source_title"),
                     "source_clause_id": row.get("source_clause_id"),
                     "clause_text": row.get("clause_text"),
                     "requirement_expr": row.get("requirement_expr")}
        out.append({**p, "rule_found": row is not None, "clause_basis": basis})
    return out


def review_markdown(meta: dict, accepted: list[dict], rejected: list[dict],
                    bounds_before: dict | None = None,
                    bounds_after: dict | None = None) -> str:
    """LLM 提案审核报告（人类可读，展示接纳/拒绝全过程与条款依据）。"""
    lines = ["# LLM 提案审核报告", ""]
    lines.append("- 对象：%(street)s × %(ftype)s" % {
        "street": meta.get("street", "?"), "ftype": meta.get("ftype", "?")})
    if meta.get("provider"):
        lines.append("- 提案方：%(provider)s / %(model)s（校验器：确定性，规则白名单+存在性+区间）" % meta)
    if meta.get("n_raw") is not None:
        lines.append("- 原始提案 %d 条 → 接纳 %d / 拒绝 %d" % (
            meta.get("n_raw", 0), len(accepted), len(rejected)))
    lines.append("")
    lines.append("## 接纳（进入协商初始界）" if accepted else "## 接纳：无")
    if accepted:
        lines.append("")
        lines.append("| # | 指标 | 提案值 | rule_id | 文档 | 条款原文（节选） | 校验 |")
        lines.append("|---|---|---|---|---|---|---|")
        for i, p in enumerate(accepted, 1):
            b = p.get("clause_basis") or {}
            lines.append("| %d | %s | %s | `%s` | %s | %s | ✅ |" % (
                i, p.get("metric", "?"), p.get("value", "?"), p.get("rule_id", ""),
                (b.get("source_title") or "—")[:40],
                ((b.get("clause_text") or "—")[:80])))
    lines.append("")
    lines.append("## 拒绝（附原因）" if rejected else "## 拒绝：无")
    if rejected:
        lines.append("")
        lines.append("| # | 指标 | 提案值 | rule_id | 拒绝原因 | 条款原文（节选） |")
        lines.append("|---|---|---|---|---|---|")
        for i, p in enumerate(rejected, 1):
            b = p.get("clause_basis") or {}
            lines.append("| %d | %s | %s | `%s` | %s | %s |" % (
                i, p.get("metric", "?"), p.get("value", "?"), p.get("rule_id", ""),
                p.get("reason", ""), (b.get("clause_text") or "—")[:60]))
    if bounds_before and bounds_after:
        lines.append("")
        lines.append("## 对协商界的影响")
        for k in sorted(set(bounds_before) | set(bounds_after)):
            lines.append("- %s：%s → %s" % (k, bounds_before.get(k), bounds_after.get(k)))
    lines.append("")
    return "\n".join(lines)
