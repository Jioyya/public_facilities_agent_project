"""P0 固定契约与基线（PLAN.md §P0）。

在重大改造前，对当前数据、规则、参数、代码做整体版本指纹存档，
供改造后对比与兼容性审计。指纹包含：

- 数据快照：``experiment_audit.collect_data_snapshot`` 的表白名单摘要；
- 规则库：rules_norm / rules_constraints / rules_priorities 的
  审核状态 × 绑定状态统计；
- 参数配置：``experiment_audit.config_snapshot``；
- 源码指纹：``experiment_audit.source_fingerprint``。

用法::

    python -m trade_off.legacy_four_agent.shared.common.baseline --label "P0 改造前基线"
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# 规则表白名单（不能接收外部字符串）
_RULE_TABLES = {
    "rules_norm": "knowledge.rules_norm",
    "rules_rule_constraints": "knowledge.rules_constraints",
    "rules_priorities": "knowledge.rules_priorities",
    "rules_runtime_bindings": "knowledge.rules_runtime_bindings",
}


def _git_commit() -> str:
    """当前 git commit（失败返回空串，不阻断指纹采集）。"""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=10,
            cwd=str(Path(__file__).resolve().parents[2]),
        )
        return (out.stdout or "").strip() if out.returncode == 0 else ""
    except Exception:
        return ""


def rule_binding_state_stats(client) -> dict:
    """按绑定状态统计 runtime bindings（P0 五分类显式化的落库统计）。

    状态集合含旧值 binding_required（历史行）与 v1.1 细分出的
    missing_data / missing_operator。
    """
    states = [
        "runtime_bound", "knowledge_only", "binding_required",
        "conflict_blocked", "missing_data", "missing_operator",
    ]
    rows = client.query(
        "SELECT binding_status, count(*) AS n FROM rules_runtime_bindings GROUP BY binding_status"
    )
    stats = {state: 0 for state in states}
    for row in rows or []:
        state = str(row.get("binding_status") or "").strip()
        if state in stats:
            stats[state] = int(row.get("n") or 0)
    stats["total"] = sum(stats.values())
    return stats


def capture_baseline(client, label: str = "", notes: str = "") -> dict:
    """采集基线指纹并落 benchmark.baseline_fingerprints。返回指纹字典。"""
    from trade_off.legacy_four_agent.shared.common.experiment_audit import (
        collect_data_snapshot,
        config_snapshot,
        source_fingerprint,
    )

    fingerprint = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "git_commit": _git_commit(),
        "data_snapshot": collect_data_snapshot(),
        "rule_binding_states": rule_binding_state_stats(client),
        "config": config_snapshot(),
        "source_fingerprint": source_fingerprint(),
    }

    digest = hashlib.sha256(
        json.dumps(fingerprint, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()[:16]
    baseline_id = f"base_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{digest}"

    client.execute(
        """
        INSERT INTO baseline_fingerprints
            (baseline_id, label, git_commit, fingerprint, notes)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (baseline_id, label or "", fingerprint["git_commit"],
         json.dumps(fingerprint, ensure_ascii=False, default=str), notes or ""),
    )
    fingerprint["baseline_id"] = baseline_id
    return fingerprint


def main() -> None:
    parser = argparse.ArgumentParser(description="采集改造前基线指纹（P0）")
    parser.add_argument("--label", default="", help="基线标签，如 'P0 改造前基线'")
    parser.add_argument("--notes", default="", help="备注")
    args = parser.parse_args()

    from trade_off.data.postgis_client import PostGISClient

    client = PostGISClient()
    try:
        fp = capture_baseline(client, label=args.label, notes=args.notes)
    finally:
        client.close()
    print(f"[OK] 基线指纹已落库: {fp['baseline_id']}")
    states = fp["rule_binding_states"]
    print(
        "  绑定状态统计: "
        + ", ".join(f"{k}={v}" for k, v in states.items() if k != "total")
        + f" (total={states.get('total', 0)})"
    )


if __name__ == "__main__":
    main()
