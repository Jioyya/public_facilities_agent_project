"""全市 172 街道 × 4 类型跑批（诊断 + 优化 + 可选闭环）。

⚠️ 2026-11-11 口径重构配套脚本——**只写不执行**（11 条典型街道验证通过、
用户确认后再跑）。典型街道入口仍是 `python -m synplan diagnose/optimize/simulate`。

设计：
- 组合 = all_street_names() × FACILITY_TYPES，逐组合 try/except——单点失败不中断，
  失败/跳过写 experiments/outputs/ego/supplementary/run_citywide/citywide/run_failures.jsonl（含 street/type/stage/error）；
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
  python experiments/ego/run_citywide.py --dry-run
  python experiments/ego/run_citywide.py --limit 3 --types 幼儿园,小学,中学,基层医疗卫生机构
  python experiments/ego/run_citywide.py --stages diagnose,optimize
  python experiments/ego/run_citywide.py --require-network --stages diagnose,optimize,simulate
"""
from __future__ import annotations

# Migrated 2026-12-15: keep supplemental outputs outside retired project/outputs.
import os as _supp_os
import sys as _supp_sys
import argparse as _supp_argparse
from pathlib import Path as _SuppPath
_supp_root = _SuppPath(__file__).resolve().parents[2]
_supp_output = _supp_root / 'experiments/outputs/ego/supplementary/run_citywide'
_supp_os.environ["SYNPLAN_OUTPUT_DIR"] = str(_supp_output)
if "--help" not in _supp_sys.argv and "-h" not in _supp_sys.argv:
    _supp_output.mkdir(parents=True, exist_ok=True)

import argparse
import csv
import json
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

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
    ap.add_argument("--no-persist", action="store_true",
                    help="不落库（诊断/优化行均不写 DB，仅导出 CSV）——实验性跑批零落库纪律")
    ap.add_argument("--resume", action="store_true",
                    help="断点续跑：跳过检查点中已完成的组合；CSV 每 10 组合增量落盘，"
                         "中断后重跑不丢进度（与 --no-persist 兼容——检查点文件替代 DB 持久化）")
    args = ap.parse_args()
    stages = [s.strip() for s in args.stages.split(",") if s.strip()]
    types = ([t.strip() for t in args.types.split(",") if t.strip()]
             if args.types else list(config.EXPERIMENT_TYPES))
    invalid_types = sorted(set(types) - set(config.EXPERIMENT_TYPES))
    if invalid_types:
        ap.error("正式实验只接受五类设施：" + ",".join(config.EXPERIMENT_TYPES)
                 + "；不支持：" + ",".join(invalid_types))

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
    n_llm = 0      # LLM 提案参与的组合数（audit 含 llm_proposals 且非空）
    n_fb = 0       # LLM 回退/无提案的组合数（含开关关闭——汇总口径见收尾打印）
    t0 = time.time()
    ck_path = out_dir / "checkpoint.jsonl"
    done_set: set[tuple[str, str]] = set()
    csv_by_key: dict[tuple[str, str, str], dict] = {}   # (street, ftype, method) → row
    csv_out = out_dir / "optimization" / "street_optimization_v2.csv"
    if args.resume and ck_path.exists():
        for line in ck_path.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
                done_set.add((rec["street"], rec["ftype"]))
            except Exception:  # noqa: BLE001
                continue
        if csv_out.exists():   # 恢复既有 CSV 行（合并，防跨会话丢行）
            with csv_out.open(encoding="utf-8-sig") as f:
                for r in csv.DictReader(f):
                    csv_by_key[(r["street_name"], r["facility_type"], r["method"])] = r
        print(f"[resume] 检查点已有 {len(done_set)} 个已完成组合，将跳过；"
              f"既有 CSV 行 {len(csv_by_key)}")
    elif not args.resume and ck_path.exists():
        ck_path.unlink()   # 全新跑批：清掉旧检查点
    try:
        streets = loaders.all_street_names(client)
        if args.limit:
            streets = streets[: args.limit]
        n_total = len(streets) * len(types)
        print(f"全市跑批：{len(streets)} 街道 × {len(types)} 类型 = {n_total} 组合；"
              f"阶段 {stages}；require_network={args.require_network}；"
              f"no_persist={args.no_persist}；resume={args.resume}")

        def _flush_csv() -> None:
            """CSV 增量落盘（主从字典合并重写）——中断/续跑后 CSV 始终最新且不丢行。"""
            for r in all_opt_rows:
                csv_by_key[(r["street_name"], r["facility_type"], r["method"])] = r
            all_opt_rows.clear()
            if csv_by_key:
                csv_out.parent.mkdir(parents=True, exist_ok=True)
                fields = [k for k in csv_by_key[next(iter(csv_by_key))].keys()
                          if not k.endswith("_json")]
                with csv_out.open("w", newline="", encoding="utf-8-sig") as f:
                    w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
                    w.writeheader()
                    w.writerows(csv_by_key.values())
                print(f"  [csv] 增量落盘 {len(csv_by_key)} 行 → {csv_out.name}")

        done = 0
        for street in streets:
            for ftype in types:
                # -- 断点续跑：已完成组合跳过 ------------------------------------
                if (street, ftype) in done_set:
                    done += 1
                    print(f"  [RESUME] {street}/{ftype}: 检查点已完成，跳过")
                    continue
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
                        if not args.no_persist:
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
                        # LLM 参与计数（quota/断网回退可观测）
                        if rows:
                            try:
                                a = json.loads(rows[-1]["audit_json"])
                                lp = a.get("llm_proposals")
                                if lp and (lp.get("accepted") or lp.get("rejected")):
                                    n_llm += 1
                                else:
                                    n_fb += 1
                            except Exception:  # noqa: BLE001
                                n_fb += 1
                        # 检查点追加（optimize 完成即记，含 require_network SKIP 之外的正常完成）
                        with ck_path.open("a", encoding="utf-8") as f:
                            f.write(json.dumps({"street": street, "ftype": ftype,
                                                "n_rows": len(rows),
                                                "ts": time.strftime("%Y-%m-%dT%H:%M:%S")},
                                               ensure_ascii=False) + "\n")
                    except Exception as exc:  # noqa: BLE001
                        if (getattr(config, "LLM_REQUIRED", False)
                                and getattr(config, "LLM_IN_LOOP", False)):
                            # LLM 必需模式：提案调用失败即中止（检查点已保存，修复后 --resume 续跑）
                            _log_failure(fail_log, street, ftype, "optimize(llm_required)", exc)
                            if opt_rows and not args.no_persist:
                                persist_opt(opt_rows, client)
                                opt_rows = []
                            _flush_csv()
                            print(f"[ABORT] LLM 必需模式下提案调用失败：{street}/{ftype} "
                                  f"{type(exc).__name__}: {exc}")
                            print("[ABORT] 已完成组合已保存（检查点+CSV）；"
                                  "修复网络/额度后以原命令 + --resume 重跑续跑。")
                            return 2
                        _log_failure(fail_log, street, ftype, "optimize", exc)
                done += 1
                if done % 10 == 0:
                    # 优化行批量落库（诊断行已逐组合即时落库；均幂等 upsert，中断可续）
                    if opt_rows and not args.no_persist:
                        persist_opt(opt_rows, client)
                        opt_rows = []
                    if args.no_persist:
                        _flush_csv()   # 零落库模式下 CSV 即唯一持久层，增量落盘
                    rate = done / max(time.time() - t0, 1)
                    eta_min = (n_total - done) / max(rate, 1e-9) / 60.0
                    print(f"  进度 {done}/{n_total}（{rate:.2f} 组合/s，ETA {eta_min:.0f} min）")
        # 收尾落库 + 导出
        if "diagnose" in stages and diag_results:
            for p in export_diag(diag_results):
                print(f"→ {p}")
        if "optimize" in stages and opt_rows and not args.no_persist:
            persist_opt(opt_rows, client)
            opt_rows = []
        if "optimize" in stages:
            _flush_csv()   # 合并检查点跨会话行 + 本会话行，全量重写
            if csv_by_key:
                print(f"→ {csv_out}（{len(csv_by_key)} 行）")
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
                        res = run_loop(client, street, ftype, net_engine=engine,
                                       persist_memory=not args.no_persist)
                        if res:
                            loop_results.append(res)
                    except Exception as exc:  # noqa: BLE001
                        _log_failure(fail_log, street, ftype, "simulate", exc)
            if loop_results:
                if not args.no_persist:
                    persist_loop(loop_results, client)
                print(f"→ {export_compare_csv(loop_results)}")
                print(f"→ {export_audit_json(loop_results)}")
        print(f"跑批完成：{n_total} 组合，耗时 {(time.time() - t0) / 60:.1f} min，"
              f"SKIP {n_skip}；LLM 提案参与 {n_llm} / 回退或未启用 {n_fb}；"
              f"失败明细 {fail_log}")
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
