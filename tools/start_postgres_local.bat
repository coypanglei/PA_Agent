@echo off
REM 开机后若服务未起：用 pg_ctl 启动本机 PG16（无需管理员，若数据目录可写）
set PGBIN=C:\Program Files\PostgreSQL\16\bin
set PGDATA=C:\Program Files\PostgreSQL\16\data
"%PGBIN%\pg_isready.exe" -h 127.0.0.1 -p 5432 >nul 2>&1
if %errorlevel%==0 (
  echo PostgreSQL already accepting connections on 5432
  exit /b 0
)
net start postgresql-x64-16 2>nul
if %errorlevel%==0 (
  echo Started Windows service postgresql-x64-16
  exit /b 0
)
"%PGBIN%\pg_ctl.exe" start -D "%PGDATA%" -w
exit /b %errorlevel%