"""复现 getResult 失败（用后即删）。"""
import json
import sys
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
BASE = "http://127.0.0.1:8600"


def req(method, path, body=None, token=None):
    r = urllib.request.Request(f"{BASE}{path}", method=method)
    r.add_header("Content-Type", "application/json")
    if token:
        r.add_header("Authorization", f"Bearer {token}")
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urllib.request.urlopen(r, data=data, timeout=120) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        body = e.read()
        try:
            return e.code, json.loads(body)
        except Exception:
            return e.code, {"raw": body.decode("utf-8", "replace")[:300]}


sys.path.insert(0, ".")
from synplan.db.postgis_client import PostGISClient  # noqa: E402

dbc = PostGISClient()
dbc.execute("DELETE FROM app.web_users WHERE username = 'repro_u1'")

_, reg = req("POST", "/api/auth/register", {"username": "repro_u1", "password": "test123456"})
tok = reg["token"]

code, resp = req("POST", "/api/compute/optimize",
                 {"street": "安山街道", "facility_type": "小学", "methods": ["rules_nsga2"]}, tok)
job_id = resp["job_id"]
print("submitted:", job_id)
for _ in range(60):
    _, j = req("GET", f"/api/jobs/{job_id}")
    if j["status"] in ("done", "failed"):
        break
    time.sleep(2)
print("status:", j["status"])

code, r = req("GET", f"/api/compute/result/{job_id}")
print(f"getResult: HTTP {code}")
if code != 200:
    print("error body:", json.dumps(r, ensure_ascii=False)[:400])

# 清理
dbc.execute("DELETE FROM app.web_users WHERE username = 'repro_u1'")
dbc.execute("DELETE FROM app.web_optimization_results WHERE job_id = %s", [job_id])
conn = __import__("sqlite3").connect(r"webapp\backend\tasks.db")
conn.execute("DELETE FROM jobs WHERE id = %s", (job_id,))
conn.commit()
conn.close()
print("cleaned")
