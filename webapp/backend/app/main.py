"""webapp 后端入口：FastAPI 应用装配。

启动：webapp/backend/run_dev.ps1（uvicorn app.main:app --port 8600）
"""
from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pathlib import Path

from . import settings
from .routers import assistant, auth_routes, compute, meta, results, rules_tool

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("webapp")

app = FastAPI(title="武汉公共服务设施布局优化平台", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _startup() -> None:
    if settings.JWT_SECRET_EPHEMERAL:
        log.warning("WEBAPP_JWT_SECRET 未配置：本次使用临时密钥，重启后已有登录态失效")
    if settings.DEMO_MODE:
        log.info("WEBAPP_DEMO_MODE=1：静态数据固化，执行类端点已禁用")
    try:
        from .services.ensure_schema import ensure_schema
        ensure_schema()
        log.info("app schema 就绪（web_users / web_optimization_results / rules_ingest_drafts）")
    except Exception as exc:  # DB 不可达时不阻塞启动（浏览/静态模式仍可用）
        log.error("app schema 初始化失败（DB 不可达？）：%s", exc)


app.include_router(auth_routes.router)
app.include_router(meta.router)
app.include_router(results.router)
app.include_router(results.router_opt)
app.include_router(compute.router)
app.include_router(assistant.router)
app.include_router(rules_tool.router)


@app.on_event("startup")
def _start_worker() -> None:
    if not settings.DEMO_MODE:
        try:
            from .services.job_queue import start_worker
            start_worker()
        except Exception as exc:
            log.error("任务队列 worker 启动失败: %s", exc)


@app.on_event("shutdown")
def _stop_worker() -> None:
    try:
        from .services.job_queue import stop_worker
        stop_worker()
    except Exception:
        pass

# 前端构建产物（frontend/dist）：存在则单端口服务（部署形态，无需 nginx）
_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _DIST.exists():
    app.mount("/assets", StaticFiles(directory=_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def _spa(full_path: str):
        file = _DIST / full_path
        if full_path and file.is_file():
            return FileResponse(file)
        return FileResponse(_DIST / "index.html")
