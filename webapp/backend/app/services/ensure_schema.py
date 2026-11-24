"""启动时确保 app schema 与 webapp 三张表存在（幂等，读 webapp/scripts/init_app_schema.sql）。"""
from __future__ import annotations

import re
from pathlib import Path

from ..db import get_client

SQL_FILE = Path(__file__).resolve().parents[3] / "scripts" / "init_app_schema.sql"


def ensure_schema() -> None:
    sql = SQL_FILE.read_text(encoding="utf-8")
    # 去注释后按分号切分（DDL 无存储过程，可安全切分）
    sql = re.sub(r"--.*$", "", sql, flags=re.M)
    statements = [s.strip() for s in sql.split(";") if s.strip()]
    client = get_client()
    client.execute_many([(s, None) for s in statements])
