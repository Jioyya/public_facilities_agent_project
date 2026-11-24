"""worker 线程内执行计算：直调 synplan 的 optimize_street / run_loop / negotiate_street。

- 每个任务独立 PostGISClient + NetworkAccessibilityEngine（batch 内共享引擎提速）
- 结果只写 app schema（web_store），零污染正式表
- batch 任务通过 worker 内设置 SYNPLAN_OUTPUT_DIR 隔离产物目录
"""
from __future__ import annotations

import json
import logging
import os
from typing import Callable

log = logging.getLogger("webapp.compute")

ProgressCb = Callable[[int, int, str], None]
CancelCb = Callable[[], bool]


def _make_client():
    from synplan.db.postgis_client import PostGISClient

    return PostGISClient()


def execute_job(job: dict, progress: ProgressCb, is_cancelled: CancelCb) -> dict | None:
    from synplan.network.accessibility import NetworkAccessibilityEngine

    job_type = job["type"]
    params = json.loads(job["params_json"])

    if job_type == "optimize":
        return _run_optimize(job, params, progress, is_cancelled, NetworkAccessibilityEngine())
    if job_type == "loop":
        return _run_loop(job, params, progress, NetworkAccessibilityEngine())
    if job_type == "negotiate":
        return _run_negotiate(job, params, progress, NetworkAccessibilityEngine())
    if job_type == "batch":
        return _run_batch(job, params, progress, is_cancelled)
    raise ValueError(f"未知任务类型: {job_type}")


def _run_optimize(job: dict, params: dict, progress: ProgressCb,
                  is_cancelled: CancelCb, engine) -> dict:
    from synplan.optimization.optimizer import optimize_street

    from . import web_store

    street = params["street"]
    ftype = params["facility_type"]
    methods = tuple(params.get("methods") or ("greedy", "nsga2", "rules_nsga2"))

    progress(1, 4, "加载诊断与需求单元")
    client = _make_client()
    progress(2, 4, "路网矩阵加载")
    _ = engine  # 引擎在 optimize_street 内部按需加载图
    progress(3, 4, f"求解 {'/'.join(methods)}")
    rows = optimize_street(client, street, ftype, methods=methods,
                           use_cell_cache=True, net_engine=engine)
    if is_cancelled():
        return None  # type: ignore[return-value]
    progress(4, 4, "写入 web 结果表")
    n_saved = web_store.save_optimization(rows, job["id"], job["user_id"])
    return {"kind": "optimize", "street": street, "facility_type": ftype,
            "n_rows": n_saved, "rows": [_public_row(r) for r in rows]}


def _run_loop(job: dict, params: dict, progress: ProgressCb, engine) -> dict:
    from synplan.loop.closed_loop import run_loop

    street = params["street"]
    ftype = params["facility_type"]
    progress(1, 3, "R0 基线")
    client = _make_client()
    progress(2, 3, f"闭环推演 {street}×{ftype}")
    result = run_loop(client, street, ftype, net_engine=engine)
    progress(3, 3, "完成")
    rounds = getattr(result, "rounds", None)
    if rounds is not None:  # dataclass → dict
        result = {
            "street_name": getattr(result, "street_name", street),
            "facility_type": getattr(result, "facility_type", ftype),
            "rounds": [vars(r) if hasattr(r, "__dict__") else r for r in rounds],
        }
    return {"kind": "loop", "street": street, "facility_type": ftype, "result": result}


def _run_negotiate(job: dict, params: dict, progress: ProgressCb, engine) -> dict:
    from synplan.agents4d.session import negotiate_street

    street = params["street"]
    ftype = params["facility_type"]
    use_llm = bool(params.get("use_llm"))
    progress(1, 2, f"四维协商 {street}×{ftype}")
    client = _make_client()
    result = negotiate_street(client, street, ftype, use_llm=use_llm,
                              use_cell_cache=True, net_engine=engine)
    progress(2, 2, "完成")
    if hasattr(result, "__dict__"):
        result = vars(result)
    return {"kind": "negotiate", "street": street, "facility_type": ftype, "result": result}


def _run_batch(job: dict, params: dict, progress: ProgressCb, is_cancelled: CancelCb) -> dict:
    from synplan.optimization.optimizer import optimize_street

    from ..routers.meta import DATA_VERSION
    from . import web_store

    streets: list[str] = params["streets"]
    types: list[str] = params["types"]
    methods = tuple(params.get("methods") or ("greedy", "nsga2", "rules_nsga2"))
    combos = [(s, t) for s in streets for t in types]
    total = len(combos)

    # 产物目录隔离：不进 outputs/（webapp/runs 已 gitignore）
    os.environ["SYNPLAN_OUTPUT_DIR"] = str(
        __import__("pathlib").Path(__file__).resolve().parents[2] / "runs" / f"batch_{job['id']}"
    )

    saved_total = 0
    for i, (street, ftype) in enumerate(combos):
        if is_cancelled():
            progress(i, total, "已取消")
            return {"kind": "batch", "cancelled": True, "completed": i, "total": total}
        progress(i, total, f"{street}×{ftype}")
        try:
            client = _make_client()
            rows = optimize_street(client, street, ftype, methods=methods,
                                   use_cell_cache=True)
            saved_total += web_store.save_optimization(rows, job["id"], job["user_id"])
        except Exception as exc:  # 单组合失败不拖垮整批（对齐 diagnose_all 容错风格）
            log.warning("batch %s: %s×%s failed: %s", job["id"], street, ftype, exc)

    progress(total, total, "完成")
    return {"kind": "batch", "completed": total, "total": total,
            "n_rows_saved": saved_total, "data_version": DATA_VERSION}


def _public_row(r: dict) -> dict:
    """返回给前端的精简结果行（不含 audit/constraints 大字段）。"""
    import json as _json

    selected = r.get("selected_json")
    if isinstance(selected, str):
        try:
            selected = _json.loads(selected)
        except ValueError:
            selected = []
    return {
        "street_name": r.get("street_name"),
        "facility_type": r.get("facility_type"),
        "method": r.get("method"),
        "scenario_type": r.get("scenario_type"),
        "n_new": r.get("n_new"),
        "before_coverage": r.get("before_coverage"),
        "after_coverage": r.get("after_coverage"),
        "before_gini": r.get("before_gini"),
        "after_gini": r.get("after_gini"),
        "before_vulnerable": r.get("before_vulnerable"),
        "after_vulnerable": r.get("after_vulnerable"),
        "before_travel": r.get("before_travel"),
        "after_travel": r.get("after_travel"),
        "points": selected or [],
    }
