"""数据库自检：连通性 + 关键表行数核对（W0 验收脚本）。

预期行数来自 交付包_20261105/README_数据库复原.md 验收清单（2026-11-05 导出口径），
活库计数如因新增写入（诊断结果表、审计表）与转储不一致属正常，仅核对只读基准表。
"""
from __future__ import annotations

from .. import config
from .postgis_client import PostGISClient

# (schema, table, 预期行数或 None, 说明)
EXPECTED = [
    ("data", "data_boundaries", 172, "武汉街道边界"),
    ("data", "data_facilities_health", 17050, "医疗设施"),
    ("data", "data_poi", 1860, "OSM POI"),
    ("data", "street_isf", 172, "街道形态指数"),
    ("knowledge", "rules_norm", 929, "核心量化规则"),
    ("knowledge", "rules_service_requirements", 391, "服务配套要求"),
    ("knowledge", "rules_priorities", 48, "选址优先导向"),
    ("knowledge", "rules_constraints", 20, "硬空间约束"),
    ("knowledge", "rules_runtime_bindings", 1383, "运行时绑定"),
    ("knowledge", "standards_clauses", 21115, "条款原文"),
    ("knowledge", "standards_clause_scopes", 51714, "条款-设施绑定"),
    ("knowledge", "words_facility_types", 122, "设施分类词表"),
]


def run_selfcheck(client: PostGISClient | None = None, verbose: bool = True) -> bool:
    """逐项核对，全部通过返回 True。只读，不写任何表。"""
    own = client is None
    client = client or PostGISClient()
    ok = True

    try:
        ver = client.query_one("SELECT version() AS v")
        postgis = client.query_one("SELECT PostGIS_Full_Version() AS v")
        if verbose:
            print(f"[ok] 连接成功: {ver['v'][:60]}")
            print(f"[ok] {postgis['v'][:60]}")
    except Exception as exc:
        print(f"[FAIL] 连接失败: {exc}")
        return False

    for schema, table, expected, note in EXPECTED:
        try:
            actual = client.count(schema, table)
            if expected is None or actual == expected:
                if verbose:
                    print(f"[ok] {schema}.{table}: {actual} ({note})")
            else:
                ok = False
                print(f"[DIFF] {schema}.{table}: 实际 {actual} ≠ 预期 {expected} ({note})")
        except Exception as exc:
            ok = False
            print(f"[FAIL] {schema}.{table}: {exc}")

    # 视图核对
    try:
        row = client.query_one("SELECT count(*) AS n FROM knowledge.v_rules_all")
        n = int(row["n"])
        status = "ok" if n == 1413 else "DIFF"
        if status != "ok":
            ok = False
        if verbose:
            print(f"[{status}] knowledge.v_rules_all: {n} (预期 1413)")
    except Exception as exc:
        ok = False
        print(f"[FAIL] knowledge.v_rules_all: {exc}")

    # 目标设施类型数据存在性
    for ftype, meta in config.FACILITY_TYPES.items():
        if meta["domain"] == "edu":
            schema, tbl = "data", "data_facilities_edu"
        else:
            schema, tbl = "data", "data_facilities_health"
        try:
            if not client.table_exists(schema, tbl):
                if verbose:
                    print(f"[SKIP] {schema}.{tbl} 不存在（教育表待 W1 导入）")
                continue
            n = client.count(schema, tbl, where="type_level2 = %s", params=[ftype])
            flag = "ok" if n > 0 else "WARN"
            if verbose:
                print(f"[{flag}] {schema}.{tbl} [{ftype}]: {n}")
        except Exception as exc:
            client.conn.rollback()  # 错误后恢复事务，避免级联中止
            if verbose:
                print(f"[WARN] {schema}.{tbl} [{ftype}]: {exc}")

    if own:
        client.close()
    if verbose:
        print("selfcheck:", "PASS" if ok else "WITH DIFFERENCES (见上)")
    return ok
