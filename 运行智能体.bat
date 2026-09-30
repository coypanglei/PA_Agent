@echo off
chcp 936 >nul 2>&1
title PA Agent - AI K�߷�������
cd /d "%~dp0"
set "XTQUANT_BIG_CONVERT_SRC=%~dp0..\..\xtquant_big_convert\src"
set "PYTHONPATH=%XTQUANT_BIG_CONVERT_SRC%;%PYTHONPATH%"
python run.py
if errorlevel 1 (
    echo.
    echo [����] �����쳣�˳�����鿴�Ϸ�������Ϣ��
    pause
)
