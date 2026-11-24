"""政策规则工具：规则库浏览 + 政策文本分句草稿 + 人工标注骨架。

本期不做 NLP 自动抽取（预留未来接入 synplan.knowledge.clause_retrieval 的
语义抽取/绑定校验入口）；草稿只写 app.rules_ingest_drafts，不触碰 knowledge.rules_norm。
"""
from __future__ import annotations

import json
import re

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .. import settings
from ..auth import require_user
from ..db import get_client

router = APIRouter(prefix="/api/rules", tags=["rules"])

# 浏览列白名单
_RULE_COLS = (
    "rule_id, rule_name, rule_type, metric_name, requirement_kind, requirement_expr, unit, "
    "evaluation_scope, authority_level, legal_effect, severity, review_status, active, "
    "executable, confidence, source_title, source_document_code, source_section_title, "
    "source_text, updated_at"
)


@router.get("/themes")
def rule_themes():
    """规则查询主题（按指标语义聚类 + 数量），供前端下拉选择。"""
    client = get_client()
    rows = client.query(
        "SELECT metric_name, COUNT(*) AS n FROM knowledge.rules_norm "
        "WHERE active GROUP BY metric_name ORDER BY n DESC"
    )
    return {"themes": [{"theme": r["metric_name"], "n_rules": r["n"]} for r in rows]}


@router.get("")
def list_rules(
    type_level3: str | None = Query(default=None, description="学段过滤，如 幼儿园/小学/初中/高中"),
    review_status: str | None = None,
    metric: str | None = Query(default=None, description="指标名模糊匹配"),
    active: bool | None = None,
    limit: int = Query(default=100, le=1000),
    offset: int = 0,
):
    client = get_client()
    where: list[str] = []
    params: list = []
    if type_level3:
        # type_level3 是 text[]，用 @@ / ANY 匹配
        where.append("type_level3::text LIKE %s")
        params.append(f"%{type_level3}%")
    if review_status:
        where.append("review_status = %s")
        params.append(review_status)
    if metric:
        where.append(
            "(metric_name LIKE %s OR policy_metric_name LIKE %s "
            "OR metric_semantic LIKE %s OR evaluation_scope LIKE %s)"
        )
        params.extend([f"%{metric}%"] * 4)
    if active is not None:
        where.append("active = %s")
        params.append(active)
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    total = client.query_one(
        f"SELECT COUNT(*) AS n FROM knowledge.rules_norm{where_sql}", params
    )["n"]
    rows = client.query(
        f"SELECT {_RULE_COLS} FROM knowledge.rules_norm{where_sql} "
        "ORDER BY updated_at DESC LIMIT %s OFFSET %s",
        [*params, limit, offset],
    )
    return {"total": total, "rows": rows}


class IngestIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=10, max_length=20000)


_CLAUSE_SPLIT = re.compile(r"[。；;！!？?\n]+")
_CLAUSE_MIN_LEN = 8  # 过短碎片（如条款号）丢弃


def split_clauses(text: str) -> list[str]:
    """确定性分句：按中文句读切分，去空白与过短碎片。"""
    clauses = []
    for piece in _CLAUSE_SPLIT.split(text):
        piece = piece.strip()
        if len(piece) >= _CLAUSE_MIN_LEN:
            clauses.append(piece)
    return clauses


@router.post("/ingest")
def ingest_policy_text(body: IngestIn, user: dict = Depends(require_user)):
    """政策文本 → 分句 → 草稿入库（app schema，人工标注前的暂存）。"""
    if settings.DEMO_MODE:
        raise HTTPException(403, "演示模式：规则入库已禁用")
    clauses = split_clauses(body.text)
    if not clauses:
        raise HTTPException(400, "未能从文本中切分出有效条款（请检查文本内容）")
    payload = [
        {"idx": i, "text": t, "status": "pending", "rule_fields": None}
        for i, t in enumerate(clauses)
    ]
    client = get_client()
    row = client.query_one(
        "INSERT INTO app.rules_ingest_drafts (source_title, raw_text, clauses, status, created_by) "
        "VALUES (%s, %s, %s, 'draft', %s) RETURNING id",
        [body.title, body.text, json.dumps(payload, ensure_ascii=False), user["user_id"]],
    )
    return {"draft_id": row["id"], "n_clauses": len(clauses), "clauses": payload}


@router.get("/drafts")
def list_drafts(user: dict = Depends(require_user)):
    client = get_client()
    rows = client.query(
        "SELECT id, source_title, status, "
        "(SELECT COUNT(*) FROM jsonb_array_elements(clauses) AS c) AS n_clauses, "
        "created_at FROM app.rules_ingest_drafts ORDER BY created_at DESC LIMIT 50"
    )
    return {"drafts": rows}


@router.get("/drafts/{draft_id}")
def get_draft(draft_id: int, user: dict = Depends(require_user)):
    client = get_client()
    row = client.query_one(
        "SELECT id, source_title, raw_text, clauses, status, created_at "
        "FROM app.rules_ingest_drafts WHERE id = %s",
        [draft_id],
    )
    if row is None:
        raise HTTPException(404, "草稿不存在")
    if isinstance(row.get("clauses"), str):
        row["clauses"] = json.loads(row["clauses"])
    return row


class AnnotateIn(BaseModel):
    clauses: list[dict] = Field(min_length=1, description="完整 clauses 数组（含每条 status/rule_fields）")


@router.post("/drafts/{draft_id}/annotate")
def annotate_draft(draft_id: int, body: AnnotateIn, user: dict = Depends(require_user)):
    """人工标注保存（骨架）：更新每条条款的 status（pending/approved/rejected）。

    未来接入 NLP 抽取后，approved 条款将进入 knowledge.clause_retrieval 语义解析
    → 绑定校验 → rules_norm 正式入库流水线（本期不实现）。
    """
    if settings.DEMO_MODE:
        raise HTTPException(403, "演示模式：规则入库已禁用")
    valid = {"pending", "approved", "rejected"}
    cleaned = []
    for c in body.clauses:
        if "idx" not in c or "text" not in c:
            raise HTTPException(400, "clauses 项须含 idx/text")
        status = c.get("status", "pending")
        if status not in valid:
            raise HTTPException(400, f"非法 status: {status}")
        cleaned.append({
            "idx": c["idx"], "text": c["text"], "status": status,
            "rule_fields": c.get("rule_fields"),
        })
    client = get_client()
    row = client.query_one("SELECT id FROM app.rules_ingest_drafts WHERE id = %s", [draft_id])
    if row is None:
        raise HTTPException(404, "草稿不存在")
    n_approved = sum(1 for c in cleaned if c["status"] == "approved")
    client.execute(
        "UPDATE app.rules_ingest_drafts SET clauses = %s, status = %s WHERE id = %s",
        [json.dumps(cleaned, ensure_ascii=False),
         "annotated" if n_approved else "draft", draft_id],
    )
    return {"ok": True, "n_clauses": len(cleaned), "n_approved": n_approved,
            "note": "标注已保存为草稿；自动提取入库流水线建设中"}
