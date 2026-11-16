"""从冻结配置加载 benchmark 用例（P3 v4.0：场景=「形态层|问题标签」动态分组键）。"""
from __future__ import annotations

import csv
from pathlib import Path

from trade_off.legacy_four_agent.shared.common.core_types import TaskConfig


CONFIG_PATH = Path(__file__).resolve().parents[2] / "outputs" / "tables" / "benchmark_case_configs.csv"
EXPECTED_ROLES = ["T", "X", "H", "V", "D"]


def _load_cases() -> list[TaskConfig]:
    if not CONFIG_PATH.exists():
        raise RuntimeError(
            f"缺少冻结 benchmark 配置：{CONFIG_PATH}。"
            "请导入经过审核的 benchmark_case_configs.csv，或直接通过 main.py 运行单任务。"
        )
    with CONFIG_PATH.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise RuntimeError("benchmark_case_configs.csv 为空，不能运行批量 benchmark")
    if len(rows) != 25:
        # 下游按实际冻结名单运行，不再依赖外置案例选择脚本。
        print(f"[注意] 目标25例，实际冻结 {len(rows)} 例")
    pairs = [(row["scenario_type"], row["selection_role"]) for row in rows]
    if len(set(pairs)) != len(pairs):
        dupes = sorted(p for p in set(pairs) if pairs.count(p) > 1)
        raise RuntimeError(f"benchmark 场景×角色重复：{dupes}")
    if len({row["street_name"] for row in rows}) != len(rows):
        raise RuntimeError("benchmark 街道存在重复")

    cases = []
    for row in rows:
        cases.append(
            TaskConfig(
                task_id=row["case_id"],
                district=row["street_name"],
                facility_type=row["facility_type"],
                n_new=int(row["n_new"]),
                scenario=row["scenario_type"],
                existing_facilities=int(row["existing_facilities"]),
                coverage_rate=float(row["baseline_coverage"]),
                gini=float(row["baseline_gini"]),
                elderly_ratio=float(row["elderly_ratio"]),
                selection_role=row["selection_role"],
                cluster_id=int(row["cluster_id"]),
                selection_version=row["selection_version"],
                n_new_basis=row["n_new_basis"],
                random_seed=42,
                # v5.7: 场景自适应所需字段
                marginal_coverage_reference=float(row.get("marginal_coverage_reference", 0.1) or 0.1),
                candidate_count=int(row.get("candidate_count", 30) or 30),
            )
        )
    return cases


try:
    TEST_CASES = _load_cases()
except RuntimeError:
    # Keep the compatibility package importable after generated benchmark
    # artifacts have been cleaned; execution checks this explicitly below.
    TEST_CASES = []
CASE_BY_ID = {case.task_id: case for case in TEST_CASES}
# 场景组从冻结案例动态回填（形态层|问题标签），不再假设旧五场景枚举
SCENARIOS = {
    scenario: [case for case in TEST_CASES if case.scenario == scenario]
    for scenario in sorted({case.scenario for case in TEST_CASES})
}


def require_test_cases() -> list[TaskConfig]:
    if not TEST_CASES:
        raise RuntimeError(
            f"缺少冻结 benchmark 配置：{CONFIG_PATH}。"
            "请导入经过审核的 benchmark_case_configs.csv 后再运行旧 benchmark。"
        )
    return TEST_CASES
