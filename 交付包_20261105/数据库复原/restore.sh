#!/usr/bin/env bash
# ============================================================
# 公共服务设施规则库 - 一键复原脚本 (Linux / macOS)
# 依赖: PostgreSQL 15+（推荐 18）并已安装 PostGIS 3.x
# ============================================================
set -euo pipefail

PG_BIN="${PG_BIN:-/usr/lib/postgresql/18/bin}"
DB_HOST="${DB_HOST:-127.0.0.1}"
DB_PORT="${DB_PORT:-5432}"
DB_SUPERUSER="${DB_SUPERUSER:-postgres}"
DB_NAME="${DB_NAME:-hx}"
SQL_FILE="${SQL_FILE:-hx_full_clean.sql}"

PSQL="$PG_BIN/psql"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [ ! -x "$PSQL" ]; then
  echo "未找到 psql: $PSQL" >&2
  echo "请通过环境变量 PG_BIN 指定 PostgreSQL 的 bin 目录，例如：" >&2
  echo "  PG_BIN=/usr/pgsql-18/bin ./restore.sh" >&2
  exit 1
fi
if [ ! -f "$SQL_FILE" ]; then
  echo "未找到 SQL 转储文件: $SQL_FILE" >&2
  exit 1
fi

# 交互读取超级用户密码（不落盘）
read -s -p "请输入 PostgreSQL 超级用户 [$DB_SUPERUSER] 的密码: " PGPASSWORD
echo
export PGPASSWORD

# 1) 若目标库不存在则创建
echo "==> 检查 / 创建数据库 '$DB_NAME' ..."
if ! "$PSQL" -h "$DB_HOST" -p "$DB_PORT" -U "$DB_SUPERUSER" -tAc "SELECT 1 FROM pg_database WHERE datname='$DB_NAME'" | grep -qx 1; then
  "$PSQL" -h "$DB_HOST" -p "$DB_PORT" -U "$DB_SUPERUSER" -c "CREATE DATABASE \"$DB_NAME\" WITH TEMPLATE template0 ENCODING 'UTF8'"
fi

# 2) 先创建所需扩展（PostGIS + pg_trgm）
#    转储文件已刻意剔除 CREATE EXTENSION 语句，故必须在此先建。
echo "==> 在 '$DB_NAME' 中创建扩展 postgis / pg_trgm ..."
"$PSQL" -h "$DB_HOST" -p "$DB_PORT" -U "$DB_SUPERUSER" -d "$DB_NAME" -c "CREATE EXTENSION IF NOT EXISTS postgis; CREATE EXTENSION IF NOT EXISTS pg_trgm;"

# 3) 恢复表结构与数据
echo "==> 恢复表结构与数据（可能需要几分钟）..."
"$PSQL" -h "$DB_HOST" -p "$DB_PORT" -U "$DB_SUPERUSER" -d "$DB_NAME" -v ON_ERROR_STOP=1 -f "$SQL_FILE"

echo "SUCCESS: 数据库 '$DB_NAME' 已复原，schema 'knowledge' 下全部表与数据就绪。"
echo "可用以下命令验证:  psql -d $DB_NAME -c \"SELECT count(*) FROM knowledge.rules_norm;\""
