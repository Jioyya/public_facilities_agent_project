"""全市 172 街道路网 GraphML 全量预构建（正式实验跑前步骤，2026-11-15 启用）。

与 build_graph_cache.py 同引擎同缓存（cache/osmnx/*.graphml），仅街道清单改为
data_boundaries 全表。幂等：已有 GraphML 的街道秒级跳过。

用法：
  python data/preprocess/build_graph_cache_all.py            # 全量（首跑约 3-6 h）
  python data/preprocess/build_graph_cache_all.py --limit 2  # 冒烟
"""

# 2026-12-15: input preparation logs stay with data, before importing project config.
import os as _preprocess_os
from pathlib import Path as _PreprocessPath
_preprocess_root = _PreprocessPath(__file__).resolve().parents[2]
_preprocess_os.environ.setdefault("SYNPLAN_OUTPUT_DIR", str(_preprocess_root / "data/preprocess/logs"))
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                pass
    ap = argparse.ArgumentParser(description="全市路网 GraphML 预构建（幂等可续跑）")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 条街道（冒烟）")
    args = ap.parse_args()

    from synplan import config
    from synplan.dataio.loaders import all_street_names
    from synplan.db.postgis_client import PostGISClient
    from synplan.network.accessibility import NetworkAccessibilityEngine

    client = PostGISClient()
    try:
        streets = all_street_names(client)
    finally:
        client.close()
    if args.limit:
        streets = streets[: args.limit]

    engine = NetworkAccessibilityEngine(show_progress=True)
    ok, fail = 0, []
    t0 = time.time()
    try:
        for i, street in enumerate(streets, 1):
            row = client.query_one(
                "SELECT geom FROM data.data_boundaries WHERE district_name=%s", [street]
            )
            if not row:
                print(f"[缺] {street}: 不在 data_boundaries", flush=True)
                fail.append(street)
                continue
            ts = time.time()
            try:
                graph = engine._load_graph(street, row["geom"], "walk")
                print(f"[{i}/{len(streets)}] {street}: "
                      f"{graph.number_of_nodes():,} 节点 / {graph.number_of_edges():,} 边 "
                      f"({time.time() - ts:.0f}s)", flush=True)
                ok += 1
            except Exception as exc:  # noqa: BLE001
                print(f"[失败] {street}: {type(exc).__name__}: {exc}", flush=True)
                fail.append(street)
    finally:
        client.close()
    print(f"完成 {ok}/{len(streets)}，总耗时 {(time.time() - t0) / 60:.1f} min；"
          f"失败 {len(fail)}: {fail if fail else '无'}")
    fail_dir = config.OUTPUT_DIR / "citywide"
    fail_dir.mkdir(parents=True, exist_ok=True)
    (fail_dir / "graph_build_failures.txt").write_text("\n".join(fail), encoding="utf-8")
    return 0 if not fail else 1


if __name__ == "__main__":
    sys.exit(main())
