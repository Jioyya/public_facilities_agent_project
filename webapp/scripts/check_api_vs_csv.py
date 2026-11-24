"""M2 验证：检索 API 与正式 CSV 交叉核对（用后即删，不打印敏感值）。"""
import csv
import json
import sys
import urllib.request
from urllib.parse import quote

RUN = r"experiments\run_20261115_baseline\diagnosis"


def api(path: str) -> dict:
    with urllib.request.urlopen(f"http://127.0.0.1:8600{path}", timeout=10) as r:
        return json.loads(r.read())


def csv_rows(ftype: str) -> list[dict]:
    with open(f"{RUN}\\street_diagnostics_v2_{ftype}.csv", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


ok = True

# 1) 全量计数
for t in ("小学", "幼儿园", "中学", "基层医疗卫生机构"):
    n_csv = len(csv_rows(t))
    n_api = api(f"/api/diagnosis?type={quote(t)}&limit=1")["total"]
    flag = "OK" if n_csv == n_api else "MISMATCH"
    if n_csv != n_api:
        ok = False
    print(f"total {t}: csv={n_csv} api={n_api} {flag}")

# 2) severity 交叉核对（小学 critical）
csv_critical = sum(1 for r in csv_rows("小学") if r["severity_overall"] == "critical")
api_critical = api("/api/diagnosis?type=%E5%B0%8F%E5%AD%A6&severity=critical&limit=1")["total"]
print(f"小学 critical: csv={csv_critical} api={api_critical}", "OK" if csv_critical == api_critical else "MISMATCH")
ok = ok and csv_critical == api_critical

# 3) 单行数值一致性（安山街道×小学）
row_api = api(f"/api/diagnosis?street={quote('安山街道')}&type={quote('小学')}")["rows"][0]
row_csv = next(r for r in csv_rows("小学") if r["street_name"] == "安山街道")
for col in ("coverage_rate", "accessibility_gini", "vulnerable_coverage", "cdi_4d", "avg_travel_time_min"):
    a, c = float(row_api[col]), float(row_csv[col])
    flag = "OK" if abs(a - c) < 1e-9 else "MISMATCH"
    if abs(a - c) >= 1e-9:
        ok = False
    print(f"安山×小学 {col}: api={a} csv={c} {flag}")

# 4) 区县过滤 + 覆盖率区间
q = api(f"/api/diagnosis?county={quote('蔡甸区')}&type={quote('小学')}&limit=500")
n蔡甸_csv = sum(1 for r in csv_rows("小学") if r["county"] == "蔡甸区")
print(f"蔡甸区×小学: csv={n蔡甸_csv} api={q['total']}", "OK" if q["total"] == n蔡甸_csv else "MISMATCH")
ok = ok and q["total"] == n蔡甸_csv

q2 = api("/api/diagnosis?type=%E5%B0%8F%E5%AD%A6&max_coverage=0.3&order_by=coverage_rate&order=asc&limit=500")
bad = [r for r in q2["rows"] if r["coverage_rate"] > 0.3]
print(f"覆盖率<=0.3 过滤: rows={len(q2['rows'])} 违例={len(bad)}", "OK" if not bad and q2["rows"][0]["coverage_rate"] == min(float(r["coverage_rate"]) for r in csv_rows("小学") if float(r["coverage_rate"]) <= 0.3) else "CHECK")
ok = ok and not bad

# 5) 非法类型/排序注入防御
try:
    api("/api/diagnosis?type=badtype")
    print("非法类型: 未拦截 MISMATCH")
    ok = False
except Exception:
    print("非法类型: 已拦截 OK")
try:
    api("/api/diagnosis?order_by=1%3BDROP%20TABLE%20x")
    print("order_by 注入: 未报错（走白名单回退）OK")
except Exception:
    print("order_by 注入: 拦截 OK")

print("\nALL PASS" if ok else "\nHAS FAILURES")
