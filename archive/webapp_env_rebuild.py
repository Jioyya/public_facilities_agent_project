"""安全重建 .env：只保留以 LLM_/WEBAPP_ 开头的完好行 + 重写天地图 key + 留 POSTGIS_CONN 占位。
全程不打印任何值，写文件用 UTF-8 无 BOM。用后即删。
"""
import re

env_path = r"e:\公共服务设施布局优化项目\project\.env"
raw = open(env_path, "r", encoding="utf-8", errors="ignore").read()

TIANDITU_KEY = "40badce3bb46749c2bfcd55404d68167"  # 用户本轮消息中明文提供

kept = []
for line in raw.splitlines():
    if re.match(r"^(LLM_|WEBAPP_)[A-Z_]+=.+", line):
        kept.append(line)

new_lines = [
    "# POSTGIS_CONN=postgresql://用户:密码@127.0.0.1:5432/hx  <-- 待用户补填（原值在 2026-11-22 编码事故中损坏）",
    "SYNPLAN_STRICT_RULE_BINDING=1",
    *kept,
    f"TIANDITU_KEY={TIANDITU_KEY}",
]
with open(env_path, "w", encoding="utf-8", newline="") as f:
    f.write("\n".join(new_lines) + "\n")

print("rebuilt .env, kept lines:", len(kept))
print("key names now:", [l.split("=", 1)[0] for l in new_lines if "=" in l and not l.startswith("#")])
