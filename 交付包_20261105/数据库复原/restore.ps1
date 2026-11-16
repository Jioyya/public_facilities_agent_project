# ============================================================
# Public Service Facility Rules Database - One-click Restore (Windows)
# Requires: PostgreSQL 15+ (recommended 18) with PostGIS 3.x installed
# ============================================================
param(
    [string]$PgBin       = 'C:\Program Files\PostgreSQL\18\bin',
    [string]$DbHost      = '127.0.0.1',
    [int]   $DbPort      = 5432,
    [string]$DbSuperUser = 'postgres',
    [string]$DbName      = 'hx',
    [string]$SqlFile     = 'hx_full_clean.sql'
)

$ErrorActionPreference = 'Stop'
$PgBin = $PgBin.TrimEnd('\')
$psql  = Join-Path $PgBin 'psql.exe'
if (-not (Test-Path $psql)) {
    Write-Error "psql not found at: $psql`nPlease set -PgBin to your PostgreSQL bin directory, e.g.`n  .\restore.ps1 -PgBin 'D:\PostgreSQL\18\bin'"
    exit 1
}

# Read superuser password interactively (never echoed to disk)
$PgPassword = Read-Host -Prompt "Enter password for PostgreSQL superuser [$DbSuperUser]" -AsSecureString
$BSTR = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($PgPassword)
$env:PGPASSWORD = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($BSTR)

Push-Location $PSScriptRoot
if (-not (Test-Path $SqlFile)) { Write-Error "SQL dump not found: $SqlFile"; exit 1 }

# 1) Create the target database if it does not exist
Write-Host "==> Checking / creating database '$DbName' ..."
$exists = & $psql -h $DbHost -p $DbPort -U $DbSuperUser -tAc "SELECT 1 FROM pg_database WHERE datname='$DbName'" 2>$null
if ($exists -ne '1') {
    & $psql -h $DbHost -p $DbPort -U $DbSuperUser -c "CREATE DATABASE `"$DbName`" WITH TEMPLATE template0 ENCODING 'UTF8'" 2>$null
    if ($LASTEXITCODE -ne 0) {
        & $psql -h $DbHost -p $DbPort -U $DbSuperUser -c "CREATE DATABASE `"$DbName`""
    }
}

# 2) Create required extensions BEFORE importing (PostGIS + pg_trgm)
#    The dump itself has its CREATE EXTENSION lines stripped on purpose,
#    so extensions must be created here first.
Write-Host "==> Creating extensions postgis / pg_trgm in '$DbName' ..."
& $psql -h $DbHost -p $DbPort -U $DbSuperUser -d $DbName -c "CREATE EXTENSION IF NOT EXISTS postgis; CREATE EXTENSION IF NOT EXISTS pg_trgm;"
if ($LASTEXITCODE -ne 0) {
    Write-Error "Failed to create extensions. Make sure the PostGIS package is installed for your PostgreSQL version."
    exit 1
}

# 3) Restore schema + data
Write-Host "==> Restoring schema and data (this may take a few minutes) ..."
& $psql -h $DbHost -p $DbPort -U $DbSuperUser -d $DbName -v ON_ERROR_STOP=1 -f $SqlFile
if ($LASTEXITCODE -eq 0) {
    Write-Host "SUCCESS: Database '$DbName' restored. All tables under schema 'knowledge' are ready."
    Write-Host "You can verify with:  SELECT count(*) FROM knowledge.rules_norm;"
} else {
    Write-Error "Restore finished with errors. Check the output above."
}
Pop-Location
