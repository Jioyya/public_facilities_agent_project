"""隔离运行 A0-A3 全市配对实验；只读数据库，结果按 run_id 写入独立目录。"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


ARM_METHODS = {"A0": "greedy", "A1": "nsga2", "A2": "rules_nsga2"}


def _append_jsonl(path: Path, row: dict) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def _remove_partial_rows(out_dir: Path, done: set[tuple[str, str]]) -> None:
    """Discard uncommitted output before retrying incomplete combinations."""
    for filename in ("results.jsonl", "audit.jsonl", "status.jsonl"):
        path = out_dir / filename
        if not path.exists():
            continue
        kept = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                if filename == "status.jsonl" or (row.get("street_name"), row.get("facility_type")) in done:
                    kept.append(line)
            except ValueError:
                continue
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text("".join(line + "\n" for line in kept), encoding="utf-8")
        temp.replace(path)
    path = out_dir / "results.csv"
    if path.exists():
        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            fields = reader.fieldnames
            rows = [row for row in reader if (row["street_name"], row["facility_type"]) in done]
        if fields:
            temp = path.with_suffix(".csv.tmp")
            with temp.open("w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
            temp.replace(path)


def _completed_combos(path: Path) -> set[tuple[str, str]]:
    done: set[tuple[str, str]] = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                if row.get("completed"):
                    done.add((row["street_name"], row["facility_type"]))
            except (ValueError, KeyError):
                continue
    return done


def _append_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    fields = ["run_id", "phase", "arm", "street_name", "facility_type", "status",
              "method", "round_id", "n_new", "before_coverage", "after_coverage",
              "before_gini", "after_gini", "before_vulnerable", "after_vulnerable",
              "before_travel", "after_travel", "effective_coverage", "overflow_ratio",
              "rule_violation", "rule_feasible", "final_selection",
              "selected_json", "constraints_json", "audit_json"]
    write_header = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        if write_header:
            writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    from synplan import config
    from synplan.dataio import loaders
    from synplan.db.postgis_client import PostGISClient

    ap = argparse.ArgumentParser(description="A0-A3 配对消融面板（不写业务数据库）")
    ap.add_argument("--phase", choices=("A", "B"), required=True,
                    help="A=完整协商+闭环；B=A0/A1/A2 三个消融臂")
    ap.add_argument("--run-id", required=True, help="本批次唯一编号，用于隔离输出与续跑")
    ap.add_argument("--types", default=None, help="五类设施逗号分隔，默认全部")
    ap.add_argument("--streets", default=None,
                    help="街道名单逗号分隔（须为库内街道全名）；缺省=全部街道")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 个街道，供预演")
    ap.add_argument("--llm-off", action="store_true",
                    help="phase A 专用：确定性协商（四维协商开、LLM 提案与主体会议关）——"
                         "全市 A3 先行交付口径")
    ap.add_argument("--llm-streets", default=None,
                    help="phase A 混合口径：'街道|类型' 逗号分隔白名单（白名单内实时 LLM，"
                         "其余街道确定性协商）；与 --llm-off 互斥")
    ap.add_argument("--resume", action="store_true", help="跳过已成功完成的组合")
    ap.add_argument("--dry-run", action="store_true", help="只核对组合数与运行配置")
    ap.add_argument("--smoke", action="store_true", help="缩小搜索参数，仅用于正式启动前链路预演")
    args = ap.parse_args()

    run_id = args.run_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", run_id):
        ap.error("run-id 仅允许字母、数字、点、下划线和短横线")
    types = ([x.strip() for x in args.types.split(",") if x.strip()]
             if args.types else list(config.EXPERIMENT_TYPES))
    if not types or len(set(types)) != len(types) or set(types) - set(config.EXPERIMENT_TYPES):
        ap.error("设施类型必须从正式实验五类中选择且不可重复：" + ",".join(config.EXPERIMENT_TYPES))

    llm_pairs: set[tuple[str, str]] = set()
    if args.phase == "A":
        if args.llm_off and args.llm_streets:
            ap.error("--llm-off 与 --llm-streets 互斥")
        if args.llm_streets:
            for item in args.llm_streets.split(","):
                item = item.strip()
                if not item:
                    continue
                if "|" not in item:
                    ap.error("--llm-streets 条目须为 '街道|类型'：" + item)
                s, t = item.split("|", 1)
                s, t = s.strip(), t.strip()
                if t not in types:
                    ap.error(f"--llm-streets 类型不在本批次：{t}")
                llm_pairs.add((s, t))
        if args.llm_off:
            # 确定性协商：四维协商层开（NEGOTIATION_ROUNDS>0），LLM 提案/主体会议关
            config.LLM_IN_LOOP = False
            config.LLM_REQUIRED = False
            config.AGENT_REASONING = False
        elif args.llm_streets:
            if not config.LLM_API_KEY:
                ap.error("--llm-streets 白名单组合需要 LLM_API_KEY")
            config.LLM_PROPOSER = config.LLM_PROVIDER
            # LLM_IN_LOOP/AGENT_REASONING/LLM_REQUIRED 按组合在主循环内切换
        else:
            if not config.LLM_API_KEY:
                ap.error("A3 要求可用的 LLM_API_KEY；未设置时不能静默退化为非智能体结果"
                         "（确定性协商请显式加 --llm-off 或 --llm-streets）")
            config.LLM_PROPOSER = config.LLM_PROVIDER
            config.LLM_IN_LOOP = True
            config.LLM_REQUIRED = True
            config.AGENT_REASONING = True
        if config.NEGOTIATION_ROUNDS <= 0:
            config.NEGOTIATION_ROUNDS = max(1, config.NEGOTIATION_ROUNDS)
    else:
        config.NEGOTIATION_ROUNDS = 0
        config.LLM_IN_LOOP = False
        config.LLM_REQUIRED = False
        if args.llm_streets:
            ap.error("--llm-streets 仅用于 phase A")
    if args.smoke:
        config.NSGA2_POP_SIZE = 8
        config.NSGA2_GENERATIONS = 2
        config.AGENT_MAX_TURNS = min(config.AGENT_MAX_TURNS, 8)
        config.AGENT_MAX_TOOL_CALLS = min(config.AGENT_MAX_TOOL_CALLS, 12)

    client = PostGISClient()
    try:
        streets = loaders.all_street_names(client)
        if len(streets) != len(set(streets)):
            raise SystemExit("街道名称存在重复，无法安全用街道名和设施类型作为续跑键")
        if llm_pairs:
            missing = [f"{s}|{t}" for s, t in sorted(llm_pairs) if s not in set(streets)]
            if missing:
                raise SystemExit("--llm-streets 含库外街道：" + "、".join(missing))
        if args.streets:
            wanted = [x.strip() for x in args.streets.split(",") if x.strip()]
            missing = [x for x in wanted if x not in set(streets)]
            if missing:
                raise SystemExit("--streets 含库外街道：" + "、".join(missing))
            streets = [s for s in streets if s in set(wanted)]
        if args.limit:
            streets = streets[:args.limit]
        combos = [(s, t) for s in streets for t in types]
        print(f"Pass {args.phase} / {run_id}: {len(streets)} 街道 × {len(types)} 类型 = {len(combos)} 组合")
        llm_label = ("off(deterministic)" if args.llm_off
                     else "required" if args.phase == "A" else "disabled")
        print(f"LLM={llm_label}；cap_mode={config.N_NEW_CAP_MODE}；"
              f"network={config.ACCESSIBILITY_MODE}；seed={config.RANDOM_SEED}")
        if args.dry_run:
            return 0

        out_dir = config.OUTPUT_DIR / "experiments" / run_id / f"Pass{args.phase}"
        if out_dir.exists() and any(out_dir.iterdir()) and not args.resume:
            raise SystemExit(f"输出目录非空，请换 run-id 或使用 --resume：{out_dir}")
        out_dir.mkdir(parents=True, exist_ok=True)
        status_path = out_dir / "status.jsonl"
        result_path = out_dir / "results.jsonl"
        audit_path = out_dir / "audit.jsonl"
        done = _completed_combos(status_path) if args.resume else set()
        manifest = {
            "run_id": run_id, "phase": args.phase, "types": types,
            "streets": len(streets), "planned_combos": len(combos),
            "street_names": streets,
            "seed": config.RANDOM_SEED, "accessibility_mode": config.ACCESSIBILITY_MODE,
            "negotiation_rounds": config.NEGOTIATION_ROUNDS,
            "llm_required": config.LLM_REQUIRED,
            "llm_provider": config.LLM_PROPOSER if args.phase == "A" else None,
            "llm_model": config.LLM_MODEL if args.phase == "A" else None,
            "agent_max_turns": config.AGENT_MAX_TURNS if args.phase == "A" else None,
            "agent_max_tool_calls": config.AGENT_MAX_TOOL_CALLS if args.phase == "A" else None,
            "smoke_parameters": bool(args.smoke),
            "nsga2_population": config.NSGA2_POP_SIZE,
            "nsga2_generations": config.NSGA2_GENERATIONS,
            "n_new_cap_mode": config.N_NEW_CAP_MODE,
            "citywide_quota": config.CITYWIDE_QUOTA if config.N_NEW_CAP_MODE == "policy" else None,
            "llm_mode": ("deterministic" if args.llm_off
                         else "llm_streets" if args.llm_streets
                         else "all" if args.phase == "A" else "disabled"),
            "llm_streets": sorted(f"{s}|{t}" for s, t in llm_pairs) or None,
            "network_pbf_exists": config.OSM_PBF_PATH.exists(),
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        manifest_path = out_dir / "manifest.json"
        if args.resume and manifest_path.exists():
            previous = json.loads(manifest_path.read_text(encoding="utf-8"))
            keys = ("run_id", "phase", "types", "streets", "street_names", "seed", "accessibility_mode",
                    "llm_model", "smoke_parameters", "nsga2_population", "nsga2_generations",
                    "agent_max_turns", "agent_max_tool_calls", "negotiation_rounds",
                    "n_new_cap_mode", "citywide_quota", "llm_mode")
            changed = [k for k in keys if previous.get(k) != manifest.get(k)]
            if changed:
                raise SystemExit("续跑配置与原批次不一致：" + ", ".join(changed))
            _remove_partial_rows(out_dir, done)
        (out_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

        from synplan.diagnosis.engine import diagnose_street_type
        from synplan.diagnosis.standards import load_standards
        from synplan.network.accessibility import NetworkAccessibilityEngine
        from synplan.optimization.optimizer import optimize_street
        from synplan.loop.closed_loop import run_loop

        engine = NetworkAccessibilityEngine()
        csv_rows: list[dict] = []
        start = time.time()
        failures = 0
        for n, (street, ftype) in enumerate(combos, 1):
            key = (street, ftype)
            if key in done:
                continue
            stage_status = {"diagnosis": "pending",
                            "optimization": "pending" if args.phase == "B" else "not_applicable",
                            "loop": "not_applicable" if args.phase == "B" else "pending"}
            try:
                diagnosis_obj = diagnose_street_type(
                    client, street, ftype, load_standards(client, ftype),
                    net_engine=engine)
                diagnosis = diagnosis_obj.to_rule_context()
                stage_status["diagnosis"] = "ok"
                if args.phase == "B":
                    # -- policy 模式：池外街道（K_s=0）记"规模达标·本期不建"，不进搜索 --
                    pol = None
                    if config.N_NEW_CAP_MODE == "policy":
                        from synplan.optimization.policy_caps import street_policy_cap

                        pol = street_policy_cap(
                            load_standards(client, ftype), diagnosis, ftype)
                    if pol is not None and not pol["in_pool"]:
                        gate_json = json.dumps(pol["audit"], ensure_ascii=False)
                        arm_status = {}
                        for arm in ARM_METHODS:
                            arm_status[arm] = "pool_out"
                            payload = {"status": "pool_out_no_new", "n_new": 0,
                                       "note": gate_json}
                            _append_jsonl(result_path, {"run_id": run_id, "phase": "B",
                                "arm": arm, "street_name": street,
                                "facility_type": ftype, **payload})
                            csv_rows.append({"run_id": run_id, "phase": "B", "arm": arm,
                                "street_name": street, "facility_type": ftype,
                                "status": "pool_out_no_new", "method": ARM_METHODS[arm],
                                "round_id": "", "n_new": 0, "selected_json": "[]",
                                "audit_json": gate_json})
                        stage_status["optimization"] = "ok"
                        stage_status["arms"] = arm_status
                        stage_status["policy_gate"] = pol["audit"]
                    else:
                        arm_status = {}
                        for arm, method in ARM_METHODS.items():
                            arm_rows = optimize_street(
                                client, street, ftype, methods=(method,),
                                net_engine=engine, diagnosis=diagnosis)
                            row = next((x for x in arm_rows if x["method"] == method), None)
                            if row is None:
                                payload = {"status": "empty", "note": "无候选点或无可输出方案"}
                                arm_status[arm] = "empty"
                            else:
                                payload = {"status": "ok", **row}
                                arm_status[arm] = "ok"
                                csv_rows.append({"run_id": run_id, "phase": "B", "arm": arm,
                                    "street_name": street, "facility_type": ftype, "status": "ok",
                                    "method": method, "round_id": "", "n_new": row.get("n_new"),
                                    "before_coverage": row.get("before_coverage"),
                                    "after_coverage": row.get("after_coverage"),
                                    "before_gini": row.get("before_gini"), "after_gini": row.get("after_gini"),
                                    "before_vulnerable": row.get("before_vulnerable"),
                                    "after_vulnerable": row.get("after_vulnerable"),
                                    "before_travel": row.get("before_travel"), "after_travel": row.get("after_travel"),
                                    "rule_violation": row.get("common_rule_violation"),
                                    "rule_feasible": row.get("common_rule_feasible"),
                                    "selected_json": row.get("selected_json"),
                                    "constraints_json": row.get("constraints_json"),
                                    "audit_json": row.get("audit_json")})
                            _append_jsonl(result_path, {"run_id": run_id, "phase": "B", "arm": arm,
                                "street_name": street, "facility_type": ftype, **payload})
                        stage_status["optimization"] = "ok" if all(
                            v in {"ok", "empty"} for v in arm_status.values()) else "failed"
                        stage_status["arms"] = arm_status
                else:
                    # 混合口径：白名单内实时 LLM，其余确定性协商（LLM_IN_LOOP 逐组合切换）
                    use_llm = (((street, ftype) in llm_pairs) if args.llm_streets
                               else not args.llm_off)
                    config.LLM_IN_LOOP = use_llm
                    config.AGENT_REASONING = use_llm
                    config.LLM_REQUIRED = use_llm
                    from synplan.loop.after_action_review import memories_for_negotiation
                    memory_snapshot = memories_for_negotiation(
                        client, street, ftype, scenario=diagnosis.get("scenario_type", "")) or []
                    loop = run_loop(client, street, ftype, net_engine=engine,
                                    diagnosis=diagnosis, memory_snapshot=memory_snapshot,
                                    persist_memory=False)
                    if loop is None:
                        stage_status["loop"] = "empty"
                    else:
                        stage_status["loop"] = "ok"
                        audit = {k: v for k, v in loop.items() if k not in {"rounds", "constraints"}}
                        audit["diagnosis_snapshot"] = diagnosis
                        audit["memory_snapshot"] = memory_snapshot
                        _append_jsonl(audit_path, {"run_id": run_id, **audit})
                        for rnd in loop["rounds"]:
                            arm = f"A3_{rnd.round_id}"
                            csv_rows.append({"run_id": run_id, "phase": "A", "arm": arm,
                                "street_name": street, "facility_type": ftype, "status": "ok",
                                "method": rnd.method, "round_id": rnd.round_id, "n_new": rnd.n_new,
                                "before_coverage": None, "after_coverage": rnd.coverage,
                                "before_gini": None, "after_gini": rnd.accessibility_gini,
                                "before_vulnerable": None, "after_vulnerable": rnd.vulnerable_coverage,
                                "before_travel": None, "after_travel": rnd.travel_min,
                                "effective_coverage": rnd.effective_coverage,
                                "overflow_ratio": rnd.overflow_ratio,
                                "rule_violation": rnd.rule_violation,
                                "rule_feasible": rnd.rule_feasible,
                                "final_selection": rnd.final_selection,
                                "selected_json": json.dumps(rnd.selected, ensure_ascii=False),
                                "constraints_json": "", "audit_json": ""})
                            extra = {}
                            if rnd.final_selection and config.N_NEW_CAP_MODE == "policy":
                                extra["audit_json"] = json.dumps({
                                    "policy_gate": loop["audit"].get("policy_gate"),
                                    "street_cap": loop["audit"].get("street_cap"),
                                    "selection_increment":
                                        loop["audit"].get("selection_increment_final"),
                                }, ensure_ascii=False)
                            _append_jsonl(result_path, {"run_id": run_id, "phase": "A", "arm": arm,
                                "street_name": street, "facility_type": ftype,
                                "status": "ok", **asdict(rnd), **extra})
                completed = stage_status["diagnosis"] == "ok" and all(
                    stage_status[k] in ("ok", "empty", "not_applicable")
                    for k in ("optimization", "loop"))
                status_record = {"run_id": run_id, "street_name": street,
                    "facility_type": ftype, "completed": completed,
                    "stage_status": stage_status, "elapsed_s": round(time.time() - start, 2)}
            except Exception as exc:
                failures += 1
                stage_status["error"] = f"{type(exc).__name__}: {exc}"
                status_record = {"run_id": run_id, "street_name": street,
                    "facility_type": ftype, "completed": False,
                    "stage_status": stage_status, "elapsed_s": round(time.time() - start, 2)}
                _append_jsonl(audit_path, {"run_id": run_id, "street_name": street,
                    "facility_type": ftype, "error": stage_status["error"]})
            if csv_rows:
                _append_csv(out_dir / "results.csv", csv_rows)
                csv_rows.clear()
            _append_jsonl(status_path, status_record)
            if n % 10 == 0 or n == len(combos):
                print(f"Progress {n}/{len(combos)} ({time.time() - start:.0f}s)", flush=True)
        manifest["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        (out_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Results: {out_dir}")
        print(f"Failed combinations: {failures}")
        return 0 if failures == 0 else 2
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
