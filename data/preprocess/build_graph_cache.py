"""W3 路网预缓存：典型街道边界外扩 1250m → 本地 PBF 提取步行路网 → GraphML。

用法：python data/preprocess/build_graph_cache.py [街道1,街道2,...]
缺省 = 医疗 8 + 教育 3 典型街道。幂等：已有 GraphML 跳过。
"""

# 2026-12-15: input preparation logs stay with data, before importing project config.
import os as _preprocess_os
from pathlib import Path as _PreprocessPath
_preprocess_root = _PreprocessPath(__file__).resolve().parents[2]
_preprocess_os.environ.setdefault("SYNPLAN_OUTPUT_DIR", str(_preprocess_root / "data/preprocess/logs"))
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from synplan.db.postgis_client import PostGISClient  # noqa: E402
from synplan.network.accessibility import NetworkAccessibilityEngine  # noqa: E402

TYPICAL_STREETS = [
    # 医疗 8（T/X/H/V/D × hb/mb/lb，对齐 benchmark_case_configs）
    "佛祖岭街道", "四新地区管委会", "工人村街道", "滠口街道",
    "左岭街道", "龙泉街道", "舒安街道", "罗汉寺街道",
    # 教育 3（child_pop 前列 × 形态各异）
    "关东街道", "纸坊街道", "邾城街道",
]


def main() -> int:
    streets = sys.argv[1].split(",") if len(sys.argv) > 1 else TYPICAL_STREETS
    engine = NetworkAccessibilityEngine(show_progress=True)
    client = PostGISClient()
    ok, fail = 0, []
    try:
        for street in streets:
            row = client.query_one(
                "SELECT geom FROM data.data_boundaries WHERE district_name=%s", [street]
            )
            if not row:
                print(f"[缺] {street} 不在 data_boundaries")
                fail.append(street)
                continue
            # 用 walk 图加载并触发 GraphML 写缓存（占位设施→空网也会先建图，故直接建图）
            try:
                graph = engine._load_graph(street, row["geom"], "walk")
                print(f"[OK] {street}: {graph.number_of_nodes():,} 节点 / "
                      f"{graph.number_of_edges():,} 边")
                ok += 1
            except Exception as exc:  # noqa: BLE001
                print(f"[失败] {street}: {exc}")
                fail.append(street)
    finally:
        client.close()
    print(f"完成 {ok}/{len(streets)}；失败: {fail if fail else '无'}")
    return 0 if not fail else 1


if __name__ == "__main__":
    sys.exit(main())
