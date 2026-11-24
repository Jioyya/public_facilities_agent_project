"""提交配额：访客试用 / 登录用户限额（按自然日，SQLite 持久化）。

- 访客（未登录）：每日 3 次在线优化提交（直接提交与 AI 助手触发共享同一池）
- 登录用户：每日 20 次
- 身份：user:<id> / guest:<ip>（Cloudflare Tunnel 场景取 X-Forwarded-For 首段）
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .. import settings

DB_PATH = Path(__file__).resolve().parents[2] / "tasks.db"

GUEST_DAILY_LIMIT = 3
USER_DAILY_LIMIT = 20

_SCHEMA = """
CREATE TABLE IF NOT EXISTS quota_usage (
    identity TEXT NOT NULL,
    kind TEXT NOT NULL,
    day TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (identity, kind, day)
);
"""


class QuotaExceeded(Exception):
    def __init__(self, used: int, limit: int, logged_in: bool):
        self.used = used
        self.limit = limit
        self.logged_in = logged_in
        msg = (
            f"今日提交额度已用完（{used}/{limit}）。"
            + ("" if logged_in else "注册登录后每日额度提升至 %d 次。" % USER_DAILY_LIMIT)
        )
        super().__init__(msg)


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def _today() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")


def get_limit(logged_in: bool) -> int:
    return USER_DAILY_LIMIT if logged_in else GUEST_DAILY_LIMIT


def used_today(identity: str, kind: str = "optimize") -> int:
    with _conn() as c:
        c.execute(_SCHEMA)
        row = c.execute(
            "SELECT count FROM quota_usage WHERE identity=? AND kind=? AND day=?",
            (identity, kind, _today()),
        ).fetchone()
        return row[0] if row else 0


def check_and_consume(identity: str, logged_in: bool, kind: str = "optimize") -> dict:
    """检查并消耗一次配额；超限抛 QuotaExceeded。返回 {used, limit}。"""
    limit = get_limit(logged_in)
    with _conn() as c:
        c.execute(_SCHEMA)
        c.execute(
            "INSERT INTO quota_usage (identity, kind, day, count) VALUES (?, ?, ?, 1) "
            "ON CONFLICT (identity, kind, day) DO UPDATE SET count = count + 1",
            (identity, kind, _today()),
        )
        used = c.execute(
            "SELECT count FROM quota_usage WHERE identity=? AND kind=? AND day=?",
            (identity, kind, _today()),
        ).fetchone()[0]
    if used > limit:
        # 回退本次计数，保持不超限的语义
        with _conn() as c:
            c.execute(
                "UPDATE quota_usage SET count = ? WHERE identity=? AND kind=? AND day=?",
                (limit, identity, kind, _today()),
            )
        raise QuotaExceeded(used=limit, limit=limit, logged_in=logged_in)
    return {"used": used, "limit": limit}


def quota_view(user_id: int | None, ip: str) -> dict:
    if user_id is not None:
        identity, logged_in = f"user:{user_id}", True
    else:
        identity, logged_in = f"guest:{ip}", False
    used = used_today(identity)
    limit = get_limit(logged_in)
    return {
        "kind": "user" if logged_in else "guest",
        "used": used,
        "limit": limit,
        "remaining": max(0, limit - used),
    }
