"""只读验证 .env：键名清单 + DB 连通性 + 关键开关（绝不打印值，用后即删）。"""
import sys

sys.path.insert(0, ".")
from synplan import config

print("POSTGIS_CONN present:", bool(config.POSTGIS_CONN))
print("TIANDITU present:", bool(config._get("TIANDITU_KEY")))
print("LLM_PROVIDER present:", bool(config._get("LLM_PROVIDER")))
print("WEBAPP_JWT_SECRET present:", bool(config._get("WEBAPP_JWT_SECRET")))
print("SYNPLAN_STRICT_RULE_BINDING:", repr(config._get("SYNPLAN_STRICT_RULE_BINDING", "(default)")))

try:
    from synplan.db.postgis_client import PostGISClient

    c = PostGISClient()
    print("DB connect: OK, data_boundaries =", c.count("data", "data_boundaries"))
    print("web_users =", c.count("app", "web_users"))
except Exception as e:
    print("DB connect FAILED:", type(e).__name__)
