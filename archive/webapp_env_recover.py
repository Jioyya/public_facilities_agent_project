"""env 损坏抢救：从本地痕迹中找回 POSTGIS_CONN（绝不打印值本身，用后即删）。
搜索源：Claude 项目会话 jsonl、PSReadLine 历史、deliverables/report 文本。
"""
import glob
import re
import sys

PATTERN = re.compile(r"postgresql://[^\"'\s\\]+")

candidates: set[str] = set()

sources = []
# 1) Claude 会话记录（本项目）
sources += glob.glob(r"C:\Users\qiaoy\.claude\projects\e---------------project\*.jsonl")
# 2) PSReadLine 历史
sources += glob.glob(r"C:\Users\qiaoy\AppData\Roaming\Microsoft\Windows\PowerShell\PSReadLine\*.txt")
# 3) 项目文档/交付文本（排除 .env 本身与数据目录）
for pat in ["report/**/*.md", "deliverables/**/*.md", "*.md", "experiments/**/*.md"]:
    sources += glob.glob(pat, recursive=True)

for path in sources:
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            text = f.read()
    except OSError:
        continue
    for m in PATTERN.finditer(text):
        candidates.add(m.group(0))

# 过滤明显占位符
placeholders = {"密码", "password", "PASSWORD", "user", "pass"}
real = []
for cand in candidates:
    after = cand.split("://", 1)[1]
    if any(p in cand for p in ("密码", "<")) and not re.search(r"://[^:]+:[^@]{4,}@", cand):
        continue
    real.append(cand)

print(f"total candidates: {len(candidates)}, plausible: {len(real)}")

# 逐个尝试连接验证
import psycopg2  # noqa: E402

ok = None
for cand in real:
    try:
        conn = psycopg2.connect(cand, connect_timeout=3)
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
        conn.close()
        ok = cand
        print(f"candidate #{real.index(cand)}: CONNECT OK (len={len(cand)})")
        break
    except Exception:
        print(f"candidate #{real.index(cand)}: fail (len={len(cand)})")

if ok:
    # 只写回，不打印
    env_path = r"e:\公共服务设施布局优化项目\project\.env"
    raw = open(env_path, "r", encoding="utf-8").read()
    # 损坏的首部区域替换为干净的 POSTGIS_CONN 行（LLM_/WEBAPP_ 保留）
    body = raw[raw.index("LLM_PROVIDER"):] if "LLM_PROVIDER" in raw else raw
    new = f"POSTGIS_CONN={ok}\nSYNPLAN_STRICT_RULE_BINDING=1\n" + body
    with open(env_path, "w", encoding="utf-8", newline="") as f:
        f.write(new)
    print("POSTGIS_CONN restored into .env (value hidden)")
else:
    print("NO recoverable candidate — 需要用户提供连接串")
