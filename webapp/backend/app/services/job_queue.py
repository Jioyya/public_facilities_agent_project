"""任务队列：SQLite 任务表 + 单工作线程（Windows 单机最简可行方案）。

- 计算硬依赖本机资源（PostGIS / 2.2GB 矩阵缓存 / GraphML），只能本机串行执行
- worker 线程独享 PostGISClient（PostGISClient 非线程安全）
- FastAPI 端点只做入队/查询，绝不阻塞在计算上
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("webapp.jobs")

DB_PATH = Path(__file__).resolve().parents[2] / "tasks.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    user_id INTEGER,
    username TEXT,
    type TEXT NOT NULL,
    params_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    progress INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    stage TEXT NOT NULL DEFAULT '',
    result_json TEXT,
    result_ref TEXT,
    error TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
"""


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _conn() as c:
        c.executescript(_SCHEMA)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# -- 入队 / 查询 ---------------------------------------------------------------

def enqueue(job_type: str, params: dict, user_id: int, username: str,
            total: int = 0) -> str:
    job_id = uuid.uuid4().hex[:12]
    with _conn() as c:
        c.execute(
            "INSERT INTO jobs (id, user_id, username, type, params_json, total, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (job_id, user_id, username, job_type, json.dumps(params, ensure_ascii=False),
             total, _now()),
        )
    log.info("job %s enqueued: %s %s (by %s)", job_id, job_type, params, username)
    return job_id


def get_job(job_id: str) -> dict | None:
    with _conn() as c:
        row = c.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row else None


def list_jobs(user_id: int | None = None, status: str | None = None,
              limit: int = 50) -> list[dict]:
    sql = "SELECT * FROM jobs"
    where: list[str] = []
    params: list = []
    if user_id is not None:
        where.append("user_id = ?")
        params.append(user_id)
    if status:
        where.append("status = ?")
        params.append(status)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    with _conn() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def request_cancel(job_id: str) -> bool:
    with _conn() as c:
        cur = c.execute(
            "UPDATE jobs SET cancel_requested = 1 "
            "WHERE id = ? AND status IN ('queued', 'running')", (job_id,))
        return cur.rowcount > 0


def _update(job_id: str, **fields) -> None:
    sets = ", ".join(f"{k} = ?" for k in fields)
    with _conn() as c:
        c.execute(f"UPDATE jobs SET {sets} WHERE id = ?", (*fields.values(), job_id))


# -- worker 线程 ---------------------------------------------------------------

_worker_thread: threading.Thread | None = None
_wake = threading.Event()
_stop = threading.Event()


def start_worker() -> None:
    global _worker_thread
    init_db()
    if _worker_thread and _worker_thread.is_alive():
        return
    _stop.clear()
    _worker_thread = threading.Thread(target=_worker_loop, name="job-worker", daemon=True)
    _worker_thread.start()
    log.info("job worker started (db=%s)", DB_PATH)


def stop_worker() -> None:
    _stop.set()
    _wake.set()


def _worker_loop() -> None:
    from . import compute_runner

    while not _stop.is_set():
        job = _pop_next()
        if job is None:
            _wake.wait(timeout=2.0)
            _wake.clear()
            continue
        _run_one(job, compute_runner.execute_job)


def _pop_next() -> dict | None:
    with _conn() as c:
        row = c.execute(
            "SELECT * FROM jobs WHERE status = 'queued' ORDER BY created_at LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        c.execute(
            "UPDATE jobs SET status = 'running', started_at = ? WHERE id = ?",
            (_now(), row["id"]),
        )
    return dict(row)


def _run_one(job: dict, execute) -> None:
    job_id = job["id"]

    def progress(done: int, total: int, stage: str = "") -> None:
        _update(job_id, progress=done, total=total, stage=stage)

    def is_cancelled() -> bool:
        j = get_job(job_id)
        return bool(j and j["cancel_requested"])

    try:
        result = execute(job, progress, is_cancelled)
        j = get_job(job_id)
        if j and j["cancel_requested"]:
            _update(job_id, status="cancelled", finished_at=_now())
        else:
            _update(
                job_id,
                status="done",
                result_json=json.dumps(result, ensure_ascii=False, default=str)
                if result is not None else None,
                finished_at=_now(),
            )
            log.info("job %s done", job_id)
    except Exception as exc:
        log.exception("job %s failed", job_id)
        _update(job_id, status="failed", error=f"{type(exc).__name__}: {exc}",
                finished_at=_now())
