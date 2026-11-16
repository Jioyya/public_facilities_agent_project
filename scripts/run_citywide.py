"""全市 172 街道 × 4 类型跑批（诊断 + 优化 + 可选闭环）。

⚠️ 2026-11-11 口径重构配套脚本——**只写不执行**（11 条典型街道验证通过、
用户确认后再跑）。典型街道入口仍是 `python -m synplan diagnose/optimize/simulate`。

设计：
- 组合 = all_street_names() × FACILITY_TYPES，逐组合 try/except——单点失败不中断，
  失败/跳过写 outputs/citywide/run_failures.jsonl（含 street/type/stage/error）；
- 路网矩阵层自动回退直线（basis=straightline_fallback，诊断 detail / 优化 audit_json
  留痕），GraphML 缺失时 build_graph_cache.py 可预构建；`--require-network` 则把
  回退记为 SKIP 不落指标（验收口径：宁可缺行不留直线数字）；
- 诊断行逐组合即时落库（同组合 optimize 紧接着从库读该诊断行——软约束回退
  diagnostic_relative 与升级⑥协商感知都依赖最新诊断），优化行每 10 组合批量落库
  （部分进度可 survive 中断；两表均幂等 upsert）；
- 共享一个 NetworkAccessibilityEngine（GraphML 内存 LRU=2，磁盘缓存幂等）；
- `--dry-run` 只枚举组合 + 检查 PBF/缓存目录，不做任何计算或写库；
- `--limit N` 冒烟（前 N 条街道）；`--types` 逗号筛选。

性能预估（11 街道实测外推）：GraphML 首建 ~1-2 min/街道；矩阵 1-5 s/份；
全市首跑（172×4 诊断 + 172×4 优化）约 8-12 h，缓存命中后复跑 <1 h。

用法：
  python scripts/run_citywide.py --dry-run
  python scripts/run_citywide.py --limit 3 --types 幼儿园,小学,中学,基层医疗卫生机构
  python scripts/run_citywide.py --stages diagnose,optimize
  python scripts/run_citywide.py --require-network --stages diagnose,optimize,simulate
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from synplan import config


def _log_failure(log_path, street: str, ftype: str, stage: str, exc: BaseException) -> None:
    rec = {
        "street": street, "facility_type": ftype, "stage": stage,
        "error": f"{type(exc).__name__}: {exc}",
        "traceback": traceback.format_exc(limit=4),
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    with log_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"  [FAIL] {street}/{ftype}/{stage}: {type(exc).__name__}: {exc}")


def main() -> int:
    ap = argparse.ArgumentParser(description="全市跑批（诊断+优化+闭环；幂等可续跑）")
    ap.add_argument("--stages", default="diagnose,optimize",
                    help="逗号分隔：diagnose,optimize,simulate（默认前两段）")
    ap.add_argument("--types", default=None, help="逗号分隔；缺省 = FACILITY_TYPES 全部")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 条街道（冒烟）")
    ap.add_argument("--dry-run", action="store_true", help="只枚举组合，不计算不写库")
    ap.add_argument("--require-network", action="store_true",
                    help="路网回退直线时跳过该组合并记 SKIP（默认回退并留痕）")
    args = ap.parse_args()
    stages = [s.strip() for s in args.stages.split(",") if s.strip()]
    types = ([t.strip() for t in args.types.split(",") if t.strip()]
             if args.types else list(config.FACILITY_TYPES))

    out_dir = config.OUTPUT_DIR / "citywide"
    out_dir.mkdir(parents=True, exist_ok=True)
    fail_log = out_dir / "run_failures.jsonl"

    if args.dry_run:
        from synplan.dataio import loaders
        from synplan.db.postgis_client import PostGISClient

        client = PostGISClient()
        try:
            streets = loaders.all_street_names(client)
        finally:
            client.close()
        if args.limit:
            streets = streets[: args.limit]
        print(f"[dry-run] 街道 {len(streets)} × 类型 {len(types)} = "
              f"{len(streets) * len(types)} 组合；阶段 {stages}")
        print(f"[dry-run] PBF 存在：{config.OSM_PBF_PATH.exists()}；"
              f"GraphML 缓存目录：{config.GRAPH_CACHE_DIR}")
        return 0

    from synplan.dataio import loaders
    from synplan.db.postgis_client import PostGISClient
    from synplan.diagnosis.engine import diagnose_street_type, export_csv as export_diag, persist as persist_diag
    from synplan.network.accessibility import NetworkAccessibilityEngine
    from synplan.optimization.optimizer import export_csv as export_opt, optimize_street, persist as persist_opt

    client = PostGISClient()
    engine = NetworkAccessibilityEngine()
    diag_results = []
    opt_rows = []
    all_opt_rows = []  # 全量累积仅供收尾导出 CSV（批量 flush 会清空 opt_rows）
    n_skip = 0
    t0 = time.time()
    try:
        streets = loaders.all_street_names(client)
        if args.limit:
            streets = streets[: args.limit]
        n_total = len(streets) * len(types)
        print(f"全市跑批：{len(streets)} 街道 × {len(types)} 类型 = {n_total} 组合；"
              f"阶段 {stages}；require_network={args.require_network}")
        done = 0
        for street in streets:
            for ftype in types:
                # -- 诊断 -------------------------------------------------------
                if "diagnose" in stages:
                    try:
                        r = diagnose_street_type(client, street, ftype,
                                                 load_standards_cached(client, ftype),
                                                 net_engine=engine)
                        if args.require_network:
                            basis = (r.access.detail.get("metric_basis") if r.access else None)
                            if basis != "network":
                                n_skip += 1
                                print(f"  [SKIP] {street}/{ftype}: basis={basis}")
                                done += 1
                                continue
                        persist_diag([r], client)  # 即时落库：同组合 optimize 紧接着要读最新诊断行
                        diag_results.append(r)
                    except Exception as exc:  # noqa: BLE001
                        _log_failure(fail_log, street, ftype, "diagnose", exc)
                # -- 优化 -------------------------------------------------------
                if "optimize" in stages:
                    try:
                        rows = optimize_street(client, street, ftype, net_engine=engine)
                        if args.require_network and rows:
                            audit = json.loads(rows[-1]["audit_json"])
                            if audit.get("metric_basis") != "network":
                                n_skip += 1
                                print(f"  [SKIP] {street}/{ftype}: basis="
                                      f"{audit.get('metric_basis')}")
                                done += 1
                                continue
                        opt_rows.extend(rows)
                        all_opt_rows.extend(rows)
                    except Exception as exc:  # noqa: BLE001
                        _log_failure(fail_log, street, ftype, "optimize", exc)
                done += 1
                if done % 10 == 0:
                    # 优化行批量落库（诊断行已逐组合即时落库；均幂等 upsert，中断可续）
                    if opt_rows:
                        persist_opt(opt_rows, client)
                        opt_rows = []
                    rate = done / max(time.time() - t0, 1)
                    eta_min = (n_total - done) / max(rate, 1e-9) / 60.0
                    print(f"  进度 {done}/{n_total}（{rate:.2f} 组合/s，ETA {eta_min:.0f} min）")
        # 收尾落库 + 导出
        if "diagnose" in stages and diag_results:
            for p in export_diag(diag_results):
                print(f"→ {p}")
        if "optimize" in stages and opt_rows:
            persist_opt(opt_rows, client)
            opt_rows = []
        if "optimize" in stages and all_opt_rows:
            print(f"→ {export_opt(all_opt_rows)}")
        # -- 闭环（可选；独立 try，量大时建议夜间单独跑） ----------------------
        if "simulate" in stages:
            from synplan.loop.closed_loop import (
                export_audit_json,
                export_compare_csv,
                persist as persist_loop,
                run_loop,
            )

            loop_results = []
            for street in streets:
                for ftype in types:
                    try:
                        res = run_loop(client, street, ftype, net_engine=engine)
                        if res:
                            loop_results.append(res)
                    except Exception as exc:  # noqa: BLE001
                        _log_failure(fail_log, street, ftype, "simulate", exc)
            if loop_results:
                persist_loop(loop_results, client)
                print(f"→ {export_compare_csv(loop_results)}")
                print(f"→ {export_audit_json(loop_results)}")
        print(f"跑批完成：{n_total} 组合，耗时 {(time.time() - t0) / 60:.1f} min，"
              f"SKIP {n_skip}；失败明细 {fail_log}")
        return 0
    finally:
        client.close()


_STANDARDS_CACHE: dict = {}


def load_standards_cached(client, ftype: str):
    """标准装配一次缓存（规则解析每类型只做一次；strict 语义不变）。"""
    if ftype not in _STANDARDS_CACHE:
        from synplan.diagnosis.standards import load_standards

        _STANDARDS_CACHE[ftype] = load_standards(client, ftype)
    return _STANDARDS_CACHE[ftype]


if __name__ == "__main__":
    sys.exit(main())
