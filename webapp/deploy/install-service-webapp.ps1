# 注册 webapp 后端为 Windows 服务（NSSM）
# 用法：以管理员 PowerShell 执行  powershell -File webapp\deploy\install-service-webapp.ps1
# 前置：choco install nssm（或从 nssm.cc 下载 nssm.exe 放入 PATH）
$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
# 坑：UAC 提权 shell 的 PATH 会把 python 解析到别的解释器（本机曾解析到 C:\Python315 无 uvicorn），
# 因此写死带 uvicorn 的解释器；换环境时先确认该解释器装了 requirements.txt 再改这里
$PythonExe = "C:\Users\qiaoy\AppData\Local\Programs\Python\Python313\python.exe"
$ServiceName = "synplan-webapp"

nssm install $ServiceName "$PythonExe" "-m uvicorn app.main:app --app-dir webapp/backend --host 127.0.0.1 --port 8600"
nssm set $ServiceName AppDirectory "$ProjectRoot"
nssm set $ServiceName DisplayName "Synplan WebApp (Wuhan facility optimization)"
nssm set $ServiceName Description "wuhan gonggong sheshi buju youhua web platform backend"
nssm set $ServiceName Start SERVICE_AUTO_START
nssm set $ServiceName AppStdout "$ProjectRoot\webapp\logs\webapp-out.log"
nssm set $ServiceName AppStderr "$ProjectRoot\webapp\logs\webapp-err.log"
nssm set $ServiceName AppRotateFiles 1
nssm set $ServiceName AppRotateOnline 1
nssm set $ServiceName AppRotateBytes 10485760

New-Item -ItemType Directory -Force "$ProjectRoot\webapp\logs" | Out-Null
nssm start $ServiceName
Write-Host "service $ServiceName installed and started (127.0.0.1:8600)"
