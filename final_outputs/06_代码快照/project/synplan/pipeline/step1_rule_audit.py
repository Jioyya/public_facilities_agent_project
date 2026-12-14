"""step1：规则绑定审计（教育+医疗）。

用法：python -m synplan.pipeline.step1_rule_audit
验收：outputs/rule_audit/ 下 5 个 CSV + audit_stats.json；
     knowledge.disambiguation_audit 表写入；unmapped_metrics 预期少量。
"""
from __future__ import annotations

import sys

from synplan.db.postgis_client import PostGISClient
from synplan.db.selfcheck import run_selfcheck
from synplan.knowledge.binding_audit import run_binding_audit


def main() -> int:
    client = PostGISClient()
    try:
        print("=== step0: selfcheck ===")
        ok = run_selfcheck(client, verbose=True)
        print("\n=== step1: rule binding audit ===")
        stats = run_binding_audit(client)
        for k, v in stats.items():
            print(f"  {k}: {v}")
        print("\nDONE")
        return 0 if ok else 1
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
