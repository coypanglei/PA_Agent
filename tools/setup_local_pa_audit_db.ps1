# 本机 PostgreSQL 16 + PA 审计库 pa_agent（与 settings.json DSN 对齐）
# 用法（PowerShell）:
#   cd PA_Agent
#   .\tools\setup_local_pa_audit_db.ps1
# 需已安装: C:\Program Files\PostgreSQL\16

$ErrorActionPreference = "Stop"
$PgRoot = "C:\Program Files\PostgreSQL\16"
$PgBin  = Join-Path $PgRoot "bin"
$PgData = Join-Path $PgRoot "data"
$ServiceName = "postgresql-x64-16"
$ProjectRoot = Split-Path $PSScriptRoot -Parent

function Ensure-PostgresRunning {
    if (Get-Service $ServiceName -ErrorAction SilentlyContinue) {
        if ((Get-Service $ServiceName).Status -ne "Running") {
            try {
                Start-Service $ServiceName
                Start-Sleep -Seconds 4
            } catch {
                Write-Host "无法启动 Windows 服务（需管理员）。尝试 pg_ctl …"
                & "$PgBin\pg_ctl.exe" start -D $PgData -w | Out-Null
            }
        }
    } else {
        & "$PgBin\pg_ctl.exe" start -D $PgData -w | Out-Null
    }
    & "$PgBin\pg_isready.exe" -h 127.0.0.1 -p 5432
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL 未在 5432 监听" }
}

Ensure-PostgresRunning

$pgpass = Join-Path $PgData "pg_hba.conf"
$bak = "$pgpass.bak_pa_audit"
if (-not (Test-Path $bak)) { Copy-Item $pgpass $bak }

$hba = Get-Content $pgpass -Raw
$trustLine = "host    all             all             127.0.0.1/32            trust"
if ($hba -notmatch [regex]::Escape($trustLine)) {
    $hba = $hba -replace (
        "(?m)^host\s+all\s+all\s+127\.0\.0\.1/32\s+scram-sha-256",
        "$trustLine`r`nhost    all             all             127.0.0.1/32            scram-sha-256"
    )
    Set-Content -Path $pgpass -Value $hba -Encoding utf8 -NoNewline
    & "$PgBin\psql.exe" -h 127.0.0.1 -U postgres -d postgres -c "SELECT pg_reload_conf();" | Out-Null
}

& "$PgBin\psql.exe" -h 127.0.0.1 -U postgres -d postgres -v ON_ERROR_STOP=1 -c "ALTER USER postgres WITH PASSWORD 'postgres';"
$dbExists = & "$PgBin\psql.exe" -h 127.0.0.1 -U postgres -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='pa_agent'"
if (-not $dbExists) {
    & "$PgBin\psql.exe" -h 127.0.0.1 -U postgres -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE pa_agent OWNER postgres ENCODING 'UTF8';"
}

# 恢复 scram（去掉 trust 首行）
$hba2 = Get-Content $pgpass -Raw
$hba2 = $hba2 -replace "(?m)^host\s+all\s+all\s+127\.0\.0\.1/32\s+trust\r?\n", ""
Set-Content -Path $pgpass -Value $hba2 -Encoding utf8 -NoNewline
& "$PgBin\psql.exe" -h 127.0.0.1 -U postgres -d postgres -c "SELECT pg_reload_conf();" 2>&1 | Out-Null

$env:PGPASSWORD = "postgres"
& "$PgBin\psql.exe" -h 127.0.0.1 -U postgres -d pa_agent -c "SELECT 1 AS ok;"

Push-Location $ProjectRoot
python tools/pa_audit_db.py init
python tools/pa_audit_db.py backfill
python tools/pa_audit_db.py backfill-plans
Pop-Location

Write-Host ""
Write-Host "完成: postgresql://postgres:postgres@127.0.0.1:5432/pa_agent"
Write-Host "请将 serve 进程重启以便实时写入 PG。"