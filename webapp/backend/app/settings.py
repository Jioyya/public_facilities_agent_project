"""webapp 配置：复用项目根 .env（与 synplan.config 同一加载机制）。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# 保证可导入 synplan（app/__init__ 已做，但本模块可能被单独引用，双保险）
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from synplan.config import ENV_FILE, _load_dotenv  # noqa: E402

_FILE_ENV = _load_dotenv(ENV_FILE)


def _get(name: str, default: str = "") -> str:
    return os.environ.get(name) or _FILE_ENV.get(name) or default


def _get_bool(name: str, default: bool = False) -> bool:
    v = _get(name, "1" if default else "0").strip().lower()
    return v in ("1", "true", "yes", "on")


# -- webapp 开关 ------------------------------------------------------------

# 演示模式：静态数据固化 + 禁用执行类端点（在线优化/批跑/规则入库）
DEMO_MODE = _get_bool("WEBAPP_DEMO_MODE", False)

# JWT 签名密钥（.env 的 WEBAPP_JWT_SECRET；未配置则临时随机生成——重启后旧登录态失效）
import secrets  # noqa: E402

JWT_SECRET = _get("WEBAPP_JWT_SECRET", "") or secrets.token_hex(32)
JWT_SECRET_EPHEMERAL = not bool(_get("WEBAPP_JWT_SECRET", ""))
JWT_EXPIRE_DAYS = int(_get("WEBAPP_JWT_EXPIRE_DAYS", "7") or "7")

# 天地图 key（不入 git，经 /api/config 下发给前端）
TIANDITU_KEY = _get("TIANDITU_KEY", "")

# CORS 允许来源（逗号分隔；开发期默认放行 vite dev server）
CORS_ORIGINS = [
    o.strip() for o in _get(
        "WEBAPP_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",") if o.strip()
]

# web 结果表（app schema，与正式表隔离）
APP_SCHEMA = "app"

# 静态数据目录（前端 public/data：dev 由 Vite 服务，prod 由 FastAPI 静态兜底；单一副本）
STATIC_DATA_DIR = (
    Path(__file__).resolve().parents[2] / "frontend" / "public" / "data"
)

# 任务运行目录（batch 产物隔离，不进 outputs/）
WEB_RUNS_DIR = Path(__file__).resolve().parents[2] / "runs"

# LLM 助手（复用 synplan nl 层的 provider 约定：LLM_PROVIDER/LLM_API_KEY/LLM_BASE_URL/LLM_MODEL）
LLM_PROVIDER = _get("LLM_PROVIDER", "")
ASSISTANT_ENABLED = bool(LLM_PROVIDER)
