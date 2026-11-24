# 注册 cloudflared 隧道为 Windows 服务（先完成 DEPLOY.md 第 2 步的 tunnel 创建）
# 用法：管理员 PowerShell：powershell -File webapp\deploy\install-service-cloudflared.ps1
# 前置：winget install Cloudflare.cloudflared；cloudflared tunnel login 已完成；
#       cloudflared tunnel create <tunnel名> 已生成凭证 JSON（路径见输出）
$ErrorActionPreference = "Stop"

$TunnelName = "synplan-webapp"
$TunnelId = "7c0a7455-f121-4eae-a92d-4f2297124ba7"
$CredentialsPath = "C:\Users\qiaoy\.cloudflared\7c0a7455-f121-4eae-a92d-4f2297124ba7.json"
$Hostname = "web.jioyya.space"   # jioyya.space 的二级域名（DNS 已托管于 Cloudflare）

nssm install cloudflared-webapp "cloudflared" "tunnel --no-autoupdate run"
# config 方式：写入 %ProgramData%\cloudflared\config.yml 后以服务运行
# 坑1：PS5.1 的 Out-File -Encoding utf8 带 BOM，cloudflared 解析 ﻿tunnel 失败会回落到
#      ~/.cloudflared/config.yml（可能连到别的 tunnel！），必须无 BOM 写入
# 坑2：服务命令必须显式 --config，否则 cloudflared 按默认搜索路径找 config
$ConfigDir = "$env:ProgramData\cloudflared"
New-Item -ItemType Directory -Force $ConfigDir | Out-Null
$ConfigYml = @"
tunnel: $TunnelId
credentials-file: $CredentialsPath

ingress:
  - hostname: $Hostname
    service: http://127.0.0.1:8600
  - service: http_status:404
"@
[IO.File]::WriteAllText("$ConfigDir\config.yml", $ConfigYml, (New-Object Text.UTF8Encoding($false)))

nssm set cloudflared-webapp AppDirectory $ConfigDir
nssm set cloudflared-webapp AppParameters "tunnel --no-autoupdate --config $ConfigDir\config.yml run"
nssm set cloudflared-webapp AppStdout "$ConfigDir\tunnel-out.log"
nssm set cloudflared-webapp AppStderr "$ConfigDir\tunnel-err.log"
nssm set cloudflared-webapp AppRotateFiles 1
nssm set cloudflared-webapp AppRotateOnline 1
nssm set cloudflared-webapp AppRotateBytes 10485760
nssm set cloudflared-webapp Start SERVICE_AUTO_START
nssm start cloudflared-webapp

Write-Host @"
cloudflared service installed.
别忘了 DNS 路由：
  cloudflared tunnel route dns $TunnelName $Hostname
"@
