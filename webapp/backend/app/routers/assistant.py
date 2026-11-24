"""AI 助手端点：LLM function calling 编排，失败降级 qa_router；登录用户按会话持久化历史。"""
from __future__ import annotations

import json
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import settings
from ..auth import optional_user, require_user
from ..db import get_client

log = logging.getLogger("webapp.assistant")

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


class ChatIn(BaseModel):
    question: str
    map_context: dict | None = None
    session_id: str | None = None


def _new_session_id() -> str:
    return uuid.uuid4().hex[:12]


def _save_history(user: dict, session_id: str, question: str, answer: str,
                  widgets: list) -> None:
    try:
        client = get_client()
        client.execute(
            "INSERT INTO app.web_chat_messages (user_id, role, text, session_id) "
            "VALUES (%s, 'user', %s, %s)",
            [user["user_id"], question, session_id],
        )
        client.execute(
            "INSERT INTO app.web_chat_messages (user_id, role, text, widgets, session_id) "
            "VALUES (%s, 'assistant', %s, %s, %s)",
            [user["user_id"], answer,
             json.dumps(widgets, ensure_ascii=False, default=str), session_id],
        )
    except Exception as exc:
        log.warning("对话历史保存失败: %s", exc)


@router.post("/chat")
def chat(body: ChatIn, request: Request, user: dict | None = Depends(optional_user)):
    question = body.question.strip()
    if not question:
        return {"answer": "请输入问题。", "actions": [], "widgets": [],
                "degraded": False, "session_id": body.session_id}
    if len(question) > 500:
        question = question[:500]

    xff = request.headers.get("x-forwarded-for", "")
    ip = xff.split(",")[0].strip() if xff else (request.client.host if request.client else "")

    # 登录用户：每次打开为新会话——无 session_id 时服务端新建
    session_id = body.session_id or (_new_session_id() if user else None)

    if settings.ASSISTANT_ENABLED:
        try:
            from ..services.assistant_tools import run_tool_loop

            answer, actions, widgets = run_tool_loop(question, user, ip=ip,
                                                     map_context=body.map_context)
            if user and session_id:
                _save_history(user, session_id, question, answer, widgets)
            return {"answer": answer, "actions": actions, "widgets": widgets,
                    "degraded": False, "session_id": session_id}
        except Exception as exc:
            log.warning("LLM 助手失败，降级 qa_router: %s", exc)

    from synplan.nl.qa_router import route

    answer = route(question, get_client())
    if user and session_id:
        _save_history(user, session_id, question, answer, [])
    return {"answer": answer, "actions": [], "widgets": [],
            "degraded": True, "session_id": session_id}


# -- 会话化历史（登录用户） -----------------------------------------------------

class HistoryAddIn(BaseModel):
    role: str
    text: str
    widgets: list | None = None
    session_id: str | None = None


@router.post("/history/add")
def history_add(body: HistoryAddIn, user: dict = Depends(require_user)):
    """补充历史（如 AI 触发的优化任务完成卡片）。"""
    if body.role not in ("user", "assistant"):
        raise HTTPException(400, "role 须为 user/assistant")
    sid = body.session_id or _new_session_id()
    get_client().execute(
        "INSERT INTO app.web_chat_messages (user_id, role, text, widgets, session_id) "
        "VALUES (%s, %s, %s, %s, %s)",
        [user["user_id"], body.role, body.text[:2000],
         json.dumps(body.widgets or [], ensure_ascii=False, default=str), sid],
    )
    return {"ok": True, "session_id": sid}


@router.get("/sessions")
def list_sessions(user: dict = Depends(require_user)):
    """会话列表（预览=首条用户提问，倒序）。"""
    client = get_client()
    rows = client.query(
        "SELECT session_id, COUNT(*) AS n_msgs, MAX(created_at) AS last_at "
        "FROM app.web_chat_messages WHERE user_id = %s AND session_id IS NOT NULL "
        "GROUP BY session_id ORDER BY last_at DESC LIMIT 50",
        [user["user_id"]],
    )
    sessions = []
    for r in rows:
        first = client.query_one(
            "SELECT text FROM app.web_chat_messages "
            "WHERE user_id = %s AND session_id = %s AND role = 'user' "
            "ORDER BY created_at ASC, id ASC LIMIT 1",
            [user["user_id"], r["session_id"]],
        )
        sessions.append({
            "session_id": r["session_id"],
            "n_msgs": r["n_msgs"],
            "last_at": str(r["last_at"]),
            "preview": (first["text"][:40] if first else "(空会话)"),
        })
    return {"sessions": sessions}


@router.get("/history")
def history(session_id: str, user: dict = Depends(require_user)):
    client = get_client()
    rows = client.query(
        "SELECT role, text, widgets, created_at FROM app.web_chat_messages "
        "WHERE user_id = %s AND session_id = %s ORDER BY created_at ASC, id ASC",
        [user["user_id"], session_id],
    )
    msgs = []
    for r in rows:
        w = r.get("widgets")
        if isinstance(w, str):
            try:
                w = json.loads(w)
            except ValueError:
                w = []
        msgs.append({"role": r["role"], "text": r["text"],
                     "widgets": w or [], "created_at": str(r["created_at"])})
    return {"messages": msgs}


@router.delete("/session/{session_id}")
def delete_session(session_id: str, user: dict = Depends(require_user)):
    n = get_client().execute(
        "DELETE FROM app.web_chat_messages WHERE user_id = %s AND session_id = %s",
        [user["user_id"], session_id],
    )
    return {"ok": True, "deleted": n}


@router.post("/history/clear")
def history_clear(user: dict = Depends(require_user)):
    n = get_client().execute(
        "DELETE FROM app.web_chat_messages WHERE user_id = %s", [user["user_id"]]
    )
    return {"ok": True, "deleted": n}
