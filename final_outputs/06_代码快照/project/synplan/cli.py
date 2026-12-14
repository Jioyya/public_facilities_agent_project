"""synplan 命令行入口。

用法：python -m synplan {selfcheck|rule-audit|edu-import|diagnose|optimize|negotiate|simulate|deliver|ask} [options]
W0-W5 全部启用；negotiate（四维协商，W6+ 升级）已启用；report（结题报告生成）待启用。
"""
from __future__ import annotations

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="synplan", description="规则驱动公共服务设施诊断-优化系统")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("selfcheck", help="数据库连通与关键表行数核对")

    p = sub.add_parser("rule-audit", help="step1：教育+医疗规则绑定全量审计与消歧检查")
    p.add_argument("--skip-selfcheck", action="store_true")

    sub.add_parser("standards", help="step2a：装配四维诊断标准表（逐字段溯源，W1 验收物）")

    p = sub.add_parser("edu-import", help="step2：教育设施导入（OSM 试跑 / 用户文件）")
    p.add_argument("--file", help="用户数据文件路径（csv/xlsx/geojson/shp），缺省跑 OSM 试导入")
    p.add_argument("--source", default="user_file", help="数据源标识（幂等键）")
    p.add_argument("--coord", default="wgs84", choices=["wgs84", "gcj02"], help="输入坐标系")
    p.add_argument("--name-col", default="name")
    p.add_argument("--lon-col", default="lon")
    p.add_argument("--lat-col", default="lat")
    p.add_argument("--category-col", default=None, help="显式学段类别列（可选）")

    p = sub.add_parser("diagnose", help="step3：全域四维诊断（街道×类型→DB+CSV）")
    p.add_argument("--types", default=None, help="逗号分隔设施类型，缺省全部 4 类")
    p.add_argument("--streets", default=None, help="逗号分隔街道名，缺省全部 172 街道")
    p.add_argument("--no-cache", action="store_true", help="不使用人口格网磁盘缓存")
    p.add_argument("--skip-db", action="store_true", help="只导出 CSV 不写库")

    p = sub.add_parser("optimize", help="step4：典型街道规则约束优化（Greedy/NSGA-II/Rules+NSGA-II）")
    p.add_argument("--streets", default=None, help="逗号分隔街道名，缺省 11 条典型街道")
    p.add_argument("--types", default=None, help="逗号分隔设施类型，缺省医疗+小学")
    p.add_argument("--no-cache", action="store_true")
    p.add_argument("--skip-db", action="store_true", help="只导出 CSV 不写库")

    p = sub.add_parser("simulate", help="step5：三类仿真智能体闭环（居民/设施/规划者 + SimInformedLoop）")
    p.add_argument("--streets", default=None, help="逗号分隔街道名，缺省 11 条典型街道")
    p.add_argument("--types", default=None, help="逗号分隔设施类型，缺省医疗+小学")
    p.add_argument("--no-cache", action="store_true")
    p.add_argument("--skip-db", action="store_true", help="只导出 CSV/JSON 不写库")

    p = sub.add_parser("negotiate", help="step4b：四维价值智能体多轮协商（确定性，"
                                        "轮次 SYNPLAN_NEGOTIATION_ROUNDS / 缺省 3 轮）")
    p.add_argument("--streets", default=None, help="逗号分隔街道名，缺省 11 条典型街道")
    p.add_argument("--types", default=None, help="逗号分隔设施类型，缺省医疗+小学")
    p.add_argument("--llm", action="store_true",
                   help="允许 LLM 提案（LLM_PROPOSER=deepseek 时生效；全部过规则校验器）")
    p.add_argument("--no-cache", action="store_true")

    p = sub.add_parser("deliver", help="step6：结题成果包组装（deliverables/结题_202612/）")
    p.add_argument("--with-figures", action="store_true",
                   help="同时补生成缺失的 W5 图件（图 12-21）")

    p = sub.add_parser("ask", help="NL 问答：模板化意图路由（qa_router，确定性作答）")
    p.add_argument("question", help="自然语言问题，如「纸坊街道小学覆盖率怎么样」")
    return parser


def main(argv: list[str] | None = None) -> int:
    # Windows GBK 控制台下保持中文输出可读
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                pass
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 2

    if args.command == "selfcheck":
        from synplan.db.postgis_client import PostGISClient
        from synplan.db.selfcheck import run_selfcheck

        client = PostGISClient()
        try:
            return 0 if run_selfcheck(client, verbose=True) else 1
        finally:
            client.close()

    if args.command == "rule-audit":
        from synplan.db.postgis_client import PostGISClient
        from synplan.knowledge.binding_audit import run_binding_audit

        client = PostGISClient()
        try:
            if not getattr(args, "skip_selfcheck", False):
                from synplan.db.selfcheck import run_selfcheck as _sc

                _sc(client, verbose=True)
            stats = run_binding_audit(client)
            for k, v in stats.items():
                print(f"{k}: {v}")
            return 0
        finally:
            client.close()

    if args.command == "standards":
        import csv

        from synplan import config
        from synplan.db.postgis_client import PostGISClient
        from synplan.diagnosis.standards import load_all_standards, standards_table

        client = PostGISClient()
        try:
            all_stds = load_all_standards(client)
            rows = standards_table(all_stds)
            out = config.OUTPUT_DIR / "rule_audit" / "diagnostic_standards.csv"
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)
            for r in rows:
                tag = " [默认]" if r["source"] == "methodology_default" else ""
                print(
                    f"{r['facility_type']} | {r['dimension']} | {r['metric']} "
                    f"{'≤' if r['direction'] == 'upper' else '≥'} {r['standard_value']}{r['unit']}{tag}"
                )
            print(f"→ {out}")
            return 0
        finally:
            client.close()

    if args.command == "edu-import":
        import json

        from synplan.db.postgis_client import PostGISClient
        from synplan.dataio.edu_import import export_review_list, import_osm_trial, import_user_file

        client = PostGISClient()
        try:
            if args.file:
                stats = import_user_file(
                    client, args.file, source=args.source, coord=args.coord,
                    name_col=args.name_col, lon_col=args.lon_col, lat_col=args.lat_col,
                    category_col=args.category_col,
                )
            else:
                stats = import_osm_trial(client)
            print(json.dumps(stats.to_dict(), ensure_ascii=False, indent=2))
            review = export_review_list(client)
            print(f"人工清单 → {review}")
            return 0
        finally:
            client.close()

    if args.command == "diagnose":
        from synplan.db.postgis_client import PostGISClient
        from synplan.diagnosis.engine import diagnose_all, export_csv, persist

        types = args.types.split(",") if args.types else None
        streets = args.streets.split(",") if args.streets else None
        client = PostGISClient()
        try:
            results = diagnose_all(
                client, facility_types=types, streets=streets,
                use_cell_cache=not args.no_cache,
            )
            n = 0 if args.skip_db else persist(results, client)
            paths = export_csv(results)
            sev = {}
            for r in results:
                sev[r.severity_overall] = sev.get(r.severity_overall, 0) + 1
            print(f"诊断完成：{len(results)} 行；入库 {n} 行；严重度分布 {sev}")
            for p in paths:
                print(f"→ {p}")
            return 0
        finally:
            client.close()

    if args.command == "optimize":
        from synplan.db.postgis_client import PostGISClient
        from synplan.optimization.optimizer import export_csv, optimize_street, persist

        typical = {
            "基层医疗卫生机构": ["佛祖岭街道", "四新地区管委会", "工人村街道", "滠口街道",
                                "左岭街道", "龙泉街道", "舒安街道", "罗汉寺街道"],
            "小学": ["关东街道", "纸坊街道", "邾城街道"],
        }
        streets = args.streets.split(",") if args.streets else None
        types = args.types.split(",") if args.types else list(typical)
        client = PostGISClient()
        all_rows = []
        try:
            for ftype in types:
                targets = streets or typical.get(ftype, [])
                for st in targets:
                    rows = optimize_street(client, st, ftype, use_cell_cache=not args.no_cache)
                    all_rows.extend(rows)
                    if rows:
                        r = rows[-1]
                        print(f"  {st}/{ftype}: n_new={r['n_new']} "
                              f"cov {r['before_coverage']:.3f}→{r['after_coverage']:.3f} "
                              f"gini {r['before_gini']:.3f}→{r['after_gini']:.3f} "
                              f"({r['method']})")
            n = 0 if args.skip_db else persist(all_rows, client)
            out = export_csv(all_rows) if all_rows else None
            print(f"优化完成：{len(all_rows)} 行；入库 {n} 行" + (f"；→ {out}" if out else ""))
            return 0
        finally:
            client.close()

    if args.command == "simulate":
        from synplan import config
        from synplan.db.postgis_client import PostGISClient
        from synplan.loop.closed_loop import (
            export_audit_json,
            export_compare_csv,
            persist,
            run_loop,
        )
        from synplan.simulation.planner_agent import planner_report, rank_plans

        typical = {
            "基层医疗卫生机构": ["佛祖岭街道", "四新地区管委会", "工人村街道", "滠口街道",
                                "左岭街道", "龙泉街道", "舒安街道", "罗汉寺街道"],
            "小学": ["关东街道", "纸坊街道", "邾城街道"],
        }
        streets = args.streets.split(",") if args.streets else None
        types = args.types.split(",") if args.types else list(typical)
        client = PostGISClient()
        results = []
        report_parts = ["# 闭环仿真规划者排序（SimInformedLoop）", ""]
        try:
            for ftype in types:
                targets = streets or typical.get(ftype, [])
                for st in targets:
                    res = run_loop(client, st, ftype, use_cell_cache=not args.no_cache)
                    if res is None:
                        print(f"  {st}/{ftype}: 跳过（无需求或无候选）")
                        continue
                    results.append(res)
                    r0, r1 = res["rounds"][0], res["rounds"][1]
                    r2 = res["rounds"][-1]
                    print(f"  {st}/{ftype}: R0 eff={r0.effective_coverage:.3f} "
                          f"ov={r0.overflow_ratio:.3f} → R1 eff={r1.effective_coverage:.3f} "
                          f"ov={r1.overflow_ratio:.3f} → {r2.round_id} "
                          f"eff={r2.effective_coverage:.3f} ov={r2.overflow_ratio:.3f}")
                    top3 = rank_plans(res, res["constraints"], res["demand_total"])
                    report_parts.append(f"## {st} / {ftype}（{res.get('scenario_type')}）\n")
                    report_parts.append(planner_report(top3))
            n = 0 if args.skip_db else persist(results, client)
            csv_path = export_compare_csv(results)
            json_path = export_audit_json(results)
            report_path = config.OUTPUT_DIR / "loop" / "planner_top3.md"
            report_path.write_text("\n".join(report_parts), encoding="utf-8")
            print(f"闭环完成：{len(results)} 组合 × 3 轮；入库 {n} 行")
            print(f"→ {csv_path}")
            print(f"→ {json_path}")
            print(f"→ {report_path}")
            return 0
        finally:
            client.close()

    if args.command == "negotiate":
        from synplan.agents4d.session import export_results, negotiate_street
        from synplan.db.postgis_client import PostGISClient

        typical = {
            "基层医疗卫生机构": ["佛祖岭街道", "四新地区管委会", "工人村街道", "滠口街道",
                                "左岭街道", "龙泉街道", "舒安街道", "罗汉寺街道"],
            "小学": ["关东街道", "纸坊街道", "邾城街道"],
        }
        streets = args.streets.split(",") if args.streets else None
        types = args.types.split(",") if args.types else list(typical)
        client = PostGISClient()
        results = []
        try:
            for ftype in types:
                for st in (streets or typical.get(ftype, [])):
                    r = negotiate_street(client, st, ftype, use_llm=args.llm,
                                         use_cell_cache=not args.no_cache)
                    if r is None:
                        print(f"  {st}/{ftype}: 跳过（无需求或无候选）")
                        continue
                    results.append(r)
                    fin = r["final_bounds"]
                    print(f"  {st}/{ftype}: {len(r['rounds'])} 轮 "
                          f"converged={r['converged']} "
                          f"cov {r['base_bounds']['min_coverage']:.3f}→{fin['min_coverage']:.3f} "
                          f"gini {r['base_bounds']['max_gini']:.3f}→{fin['max_gini']:.3f} "
                          f"vul {r['base_bounds']['min_vulnerable']:.3f}→{fin['min_vulnerable']:.3f}"
                          + (f"（LLM 提案采纳 {len(r['llm_accepted'])}）" if args.llm else ""))
                    # 升级⑥：诊断感知摘要（SYNPLAN_DIAGNOSTIC_AGENTS=1 时显示调制因子）
                    from synplan import config as _cfg
                    if _cfg.DIAGNOSTIC_AGENTS:
                        for a in r["constraints"].audit:
                            if a.get("metric") == "diagnostic_perception":
                                dims = "；".join(
                                    f"{name} {v['severity']}×{v['step_factor']}"
                                    for name, v in a["value"].items())
                                print(f"    诊断感知：{dims}")
            paths = export_results(results) if results else []
            print(f"协商完成：{len(results)} 组合")
            for p in paths:
                print(f"→ {p}")
            return 0
        finally:
            client.close()

    if args.command == "deliver":
        from synplan.reporting.deliverables import run

        run(with_figures=args.with_figures)
        return 0

    if args.command == "ask":
        from synplan.db.postgis_client import PostGISClient
        from synplan.nl.llm_enhancer import enhance
        from synplan.nl.qa_router import route

        client = PostGISClient()
        try:
            answer = route(args.question, client)
        finally:
            client.close()
        answer = enhance(answer)   # mock=原样返回；deepseek 可选润色（失败回退）
        print(answer)
        return 0

    print(f"子命令 {args.command} 尚未启用（对应里程碑见项目计划）")
    return 3


if __name__ == "__main__":
    sys.exit(main())
