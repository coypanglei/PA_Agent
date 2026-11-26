@echo off
cd /d "%~dp0.."
python tools\pa_hourly_health_check.py --hours 1 --save >> logs\health\hourly_task.log 2>&1
exit /b %ERRORLEVEL%
