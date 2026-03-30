@echo off
title SonosStream – Debug Launch
cd /d "%~dp0"

echo Checking environment...
echo.
echo Python (venv):
.venv\Scripts\python.exe --version
echo.
echo Working dir: %CD%
echo.
echo Starting app (errors will appear below)...
echo ============================================================
.venv\Scripts\python.exe main.py
echo ============================================================
echo.
echo App exited with code: %errorlevel%
pause
