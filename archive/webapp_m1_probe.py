"""M1 勘察探针：设施表结构 + selected_json 样例（用后即删，不打印敏感值）。"""
import json
import sys

sys.path.insert(0, ".")
from synplan.db.postgis_client import PostGISClient

c = PostGISClient()

for schema, table in [("data", "data_facilities_edu"), ("data", "data_facilities_health")]:
    cols = c.query(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position",
        [schema, table],
    )
    n = c.count(schema, table)
    print(f"== {schema}.{table} ({n} rows)")
    print("  ", [(r["column_name"], r["data_type"]) for r in cols])

row = c.query_one(
    "SELECT street_name, facility_type, method, selected_json "
    "FROM optimization.street_optimization_v2 WHERE selected_json IS NOT NULL LIMIT 1"
)
print("== selected_json sample ==")
print(row["street_name"], "|", row["facility_type"], "|", row["method"])
print(json.dumps(row["selected_json"], ensure_ascii=False)[:500])

n_total = c.count("optimization", "street_optimization_v2")
n_pts = c.count("optimization", "street_optimization_v2", "selected_json IS NOT NULL")
print(f"rows with points: {n_pts}/{n_total}")

# 教育设施 type_level3 分布（初/高中细分）
try:
    rows = c.query(
        "SELECT type_level3, COUNT(*) AS n FROM data.data_facilities_edu "
        "WHERE type_level3 IS NOT NULL GROUP BY type_level3 ORDER BY n DESC"
    )
    print("edu type_level3:", [(r["type_level3"], r["n"]) for r in rows])
except Exception as e:
    print("type_level3 query failed:", type(e).__name__)
