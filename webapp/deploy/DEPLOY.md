# webapp 部署手册（本机 Windows 10 → 个人域名）

架构：Cloudflare Tunnel（免费 HTTPS、无公网 IP 要求）→ 本机 127.0.0.1:8600（FastAPI 单进程同时服务 API 与前端 dist，无需 nginx）。

## 0. 前置（一次性）

```powershell
# Python 依赖（主环境）
pip install -r webapp\backend\requirements.txt
# 前端构建（产物进 webapp\frontend\dist，FastAPI 自动挂载）
cd webapp\frontend; npm install; npm run build; cd ..\..
# NSSM（服务守护）
winget install nssm.nssm
```

`.env` 检查清单（均已就位）：`POSTGIS_CONN` / `WEBAPP_JWT_SECRET` / `TIANDITU_KEY` / `LLM_*`

## 1. 本地验证

```powershell
python -m uvicorn app.main:app --app-dir webapp/backend --host 127.0.0.1 --port 8600
# 浏览器 http://127.0.0.1:8600 全功能走查
```

## 2. Cloudflare Tunnel

1. 域名 DNS 托管到 Cloudflare（免费计划即可）
2. `winget install Cloudflare.cloudflared`
3. `cloudflared tunnel login`（浏览器授权）
4. `cloudflared tunnel create synplan-webapp` → 记下 Tunnel ID 与凭证 json 路径
5. 编辑 `webapp\deploy\install-service-cloudflared.ps1` 顶部三个变量（TunnelId / CredentialsPath / Hostname）
6. 管理员 PowerShell 执行该脚本 → `cloudflared tunnel route dns synplan-webapp webapp.<域名>`
7. 外网访问 `https://webapp.<域名>` 验证 HTTPS

## 3. Windows 服务（开机自启）

```powershell
# 管理员 PowerShell
powershell -File webapp\deploy\install-service-webapp.ps1
# PostgreSQL 服务设为自动启动（services.msc → postgresql-x64-xx → 属性 → 自动）
```

服务管理：`nssm restart synplan-webapp` / 日志在 `webapp\logs\`。

## 4. 安全建议

- 写端点（优化/批跑/规则入库）已有登录门槛；建议再加 Cloudflare Access（Zero Trust → Applications → 邮箱白名单）保护整个站点或 `/api/compute*` 路径
- uvicorn 只绑 127.0.0.1，不直接暴露端口
- `.env` 不入 git；天地图 key 若泄露可在天地图控制台重置并绑定域名

## 5. 更新 checklist（重跑正式批后）

1. `python webapp\scripts\export_static_results.py`（刷新静态 JSON）
2. （边界/POI/热力有变才需要）`export_boundaries.py` / `export_facilities.py` / `export_pop_heat.py`
3. `cd webapp\frontend; npm run build; cd ..\..`
4. `nssm restart synplan-webapp`
5. `python webapp\scripts\check_api_vs_csv.py`（API 与新 CSV 交叉核对）
6. /about 数据版本号确认（`webapp\backend\app\routers\meta.py` 的 DATA_VERSION）

## 6. 演示模式（汇报现场保险）

`.env` 设 `WEBAPP_DEMO_MODE=1` 后重启服务：
- 地图/检索/问答全部可用（静态数据固化，断 DB 也能跑）
- 在线优化/批跑/规则入库端点返回 403（防止现场误触计算或写库）
- AI 助手自动降级 qa_router 确定性问答（不依赖 LLM 额度）
