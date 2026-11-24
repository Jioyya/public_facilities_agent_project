"""在线计算：提交任务（需登录）/ 查询任务 / 取消 / 取结果。演示模式全部禁用。"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from synplan.config import FACILITY_TYPES

from ..auth import optional_user, require_user
from ..db import get_client
from ..services import job_queue, quota, web_store

router = APIRouter(prefix="/api", tags=["compute"])

VALID_METHODS = {"greedy", "nsga2", "rules_nsga2"}
MAX_BATCH_COMBOS = 700  # 全市 172×4=688 在内；防止恶意超大任务


def _demo_guard() -> None:
    from .. import settings

    if settings.DEMO_MODE:
        raise HTTPException(403, "演示模式：在线计算已禁用（静态数据固化）")


def _validate_street(street: str) -> None:
    row = get_client().query_one(
        "SELECT 1 AS ok FROM data.data_boundaries WHERE district_name = %s", [street]
    )
    if row is None:
        raise HTTPException(400, f"未知街道: {street}（须与库内名称逐字一致，含'街道'后缀）")


def _validate_ftype(ftype: str) -> None:
    if ftype not in FACILITY_TYPES:
        raise HTTPException(400, f"未知设施类型: {ftype}")


class OptimizeIn(BaseModel):
    street: str
    facility_type: str
    methods: list[str] = Field(default_factory=lambda: ["greedy", "nsga2", "rules_nsga2"])


class StreetTypeIn(BaseModel):
    street: str
    facility_type: str


class BatchIn(BaseModel):
    streets: list[str] | None = None      # 缺省=全部 172 街道
    types: list[str] | None = None        # 缺省=全部 4 类型
    methods: list[str] | None = None
    confirm_citywide: bool = False        # 全市批跑需显式确认


def client_ip(request: Request) -> str:
    """Cloudflare Tunnel 场景取 X-Forwarded-For 首段；本机直连取 client.host。"""
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def submit_optimize_job(user: dict | None, ip: str, street: str, ftype: str,
                        methods: list[str]) -> dict:
    """统一的在线优化提交入口（端点与 AI 助手工具共用，配额在此消费）。"""
    _demo_guard()
    _validate_street(street)
    _validate_ftype(ftype)
    methods = [m for m in methods if m in VALID_METHODS]
    if not methods:
        raise HTTPException(400, f"methods 须为 {sorted(VALID_METHODS)} 的子集")
    if user is not None:
        identity, logged_in = f"user:{user['user_id']}", True
        username = user["username"]
    else:
        identity, logged_in = f"guest:{ip}", False
        username = f"guest:{ip}"
    try:
        quota.check_and_consume(identity, logged_in)
    except quota.QuotaExceeded as exc:
        raise HTTPException(429, str(exc))
    job_id = job_queue.enqueue(
        "optimize",
        {"street": street, "facility_type": ftype, "methods": methods},
        user["user_id"] if user else 0, username, total=4,
    )
    return {"job_id": job_id, "eta_seconds": 15, "guest_trial": user is None}


@router.post("/compute/optimize")
def submit_optimize(body: OptimizeIn, request: Request,
                    user: dict | None = Depends(optional_user)):
    """访客可试用（每日限次），登录用户额度更高；闭环/协商/批跑仍需登录。"""
    return submit_optimize_job(user, client_ip(request), body.street,
                               body.facility_type, body.methods)


@router.get("/quota")
def my_quota(request: Request, user: dict | None = Depends(optional_user)):
    return quota.quota_view(user["user_id"] if user else None, client_ip(request))


@router.post("/compute/loop")
def submit_loop(body: StreetTypeIn, user: dict = Depends(require_user)):
    _demo_guard()
    _validate_street(body.street)
    _validate_ftype(body.facility_type)
    job_id = job_queue.enqueue(
        "loop", {"street": body.street, "facility_type": body.facility_type},
        user["user_id"], user["username"], total=3,
    )
    return {"job_id": job_id, "eta_seconds": 60}


@router.post("/compute/negotiate")
def submit_negotiate(body: StreetTypeIn, user: dict = Depends(require_user)):
    _demo_guard()
    _validate_street(body.street)
    _validate_ftype(body.facility_type)
    job_id = job_queue.enqueue(
        "negotiate", {"street": body.street, "facility_type": body.facility_type},
        user["user_id"], user["username"], total=2,
    )
    return {"job_id": job_id, "eta_seconds": 30}


@router.post("/batch")
def submit_batch(body: BatchIn, user: dict = Depends(require_user)):
    _demo_guard()
    all_streets = [
        r["district_name"] for r in
        get_client().query("SELECT district_name FROM data.data_boundaries ORDER BY district_name")
    ]
    streets = body.streets or all_streets
    for s in streets:
        _validate_street(s)
    types = body.types or list(FACILITY_TYPES)
    for t in types:
        _validate_ftype(t)
    n = len(streets) * len(types)
    if n > MAX_BATCH_COMBOS:
        raise HTTPException(400, f"组合数 {n} 超过上限 {MAX_BATCH_COMBOS}")
    if n >= 100 and not body.confirm_citywide:
        raise HTTPException(400, f"批跑 {n} 组合耗时约 {n * 14 // 60} 分钟，请传 confirm_citywide=true 确认")
    methods = [m for m in (body.methods or []) if m in VALID_METHODS] or list(VALID_METHODS)
    job_id = job_queue.enqueue(
        "batch", {"streets": streets, "types": types, "methods": methods},
        user["user_id"], user["username"], total=n,
    )
    return {"job_id": job_id, "n_combos": n, "eta_minutes": n * 14 // 60 + 1}


@router.get("/jobs")
def list_jobs(status: str | None = None, limit: int = Query(default=50, le=200),
              user: dict | None = Depends(optional_user)):
    """登录用户看自己的任务；未登录拒绝（任务中心需登录）。"""
    _demo_guard()
    if user is None:
        raise HTTPException(401, "任务中心需要登录")
    from ..auth import require_admin  # admin 视角预留

    rows = job_queue.list_jobs(user_id=user["user_id"], status=status, limit=limit)
    return {"jobs": [_job_view(r) for r in rows]}


@router.get("/jobs/{job_id}")
def get_job(job_id: str):
    job = job_queue.get_job(job_id)
    if job is None:
        raise HTTPException(404, "任务不存在")
    return _job_view(job)


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, user: dict = Depends(require_user)):
    _demo_guard()
    job = job_queue.get_job(job_id)
    if job is None:
        raise HTTPException(404, "任务不存在")
    if job["user_id"] != user["user_id"] and user["role"] != "admin":
        raise HTTPException(403, "只能取消自己的任务")
    if not job_queue.request_cancel(job_id):
        raise HTTPException(409, "任务已结束或不存在于可取消状态")
    return {"ok": True}


@router.get("/compute/result/{job_id}")
def compute_result(job_id: str):
    job = job_queue.get_job(job_id)
    if job is None:
        raise HTTPException(404, "任务不存在")
    if job["status"] != "done":
        raise HTTPException(409, f"任务状态为 {job['status']}，尚未完成")
    if job["type"] == "optimize":
        from ..services.rule_provenance import provenance_for_row

        rows = web_store.query_result(job_id)
        out = []
        for r in rows:
            v = _row_view(r)
            prov = provenance_for_row(r)
            v["rule_audit"] = prov["rule_audit"]
            v["rules"] = prov["rules"]
            out.append(v)
        return {"kind": "optimize", "rows": out}
    result_json = job.get("result_json")
    return {"kind": job["type"], "result": json.loads(result_json) if result_json else None}


def _row_view(r: dict) -> dict:
    selected = r.get("selected_json")
    if isinstance(selected, str):
        try:
            selected = json.loads(selected)
        except ValueError:
            selected = []
    return {
        "street": r["street_name"], "facility_type": r["facility_type"],
        "method": r["method"], "scenario_type": r["scenario_type"], "n_new": r["n_new"],
        "before_coverage": float(r["before_coverage"]) if r["before_coverage"] is not None else None,
        "after_coverage": float(r["after_coverage"]) if r["after_coverage"] is not None else None,
        "before_gini": float(r["before_gini"]) if r["before_gini"] is not None else None,
        "after_gini": float(r["after_gini"]) if r["after_gini"] is not None else None,
        "job_id": r["job_id"],
        "points": selected or [],
    }


def _job_view(job: dict) -> dict:
    return {
        "id": job["id"], "type": job["type"], "status": job["status"],
        "progress": job["progress"], "total": job["total"], "stage": job["stage"],
        "error": job["error"], "username": job.get("username"),
        "params": json.loads(job["params_json"]),
        "created_at": job["created_at"], "finished_at": job["finished_at"],
    }
