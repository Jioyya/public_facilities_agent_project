# webapp 后端开发启动脚本（在项目根执行：powershell -File webapp\backend\run_dev.ps1）
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\..")
python -m uvicorn app.main:app --app-dir webapp/backend --host 127.0.0.1 --port 8600 --reload
