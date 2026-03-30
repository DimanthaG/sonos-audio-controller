@echo off
setlocal EnableDelayedExpansion
title SonosStream – Setup
chcp 65001 >nul 2>&1

echo.
echo  =====================================================
echo    SonosStream  ^|  One-Time Setup
echo  =====================================================
echo.

:: ── Resolve the folder this script lives in ──────────────────────────────────
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

:: ── Check Python ─────────────────────────────────────────────────────────────
python --version >nul 2>&1
if errorlevel 1 (
    echo  [ERROR] Python was not found on PATH.
    echo          Download Python 3.10+ from https://www.python.org/downloads/
    echo          Make sure to tick "Add python.exe to PATH" during install.
    echo.
    pause & exit /b 1
)
for /f "tokens=*" %%V in ('python --version 2^>^&1') do set PYVER=%%V
echo  Found: %PYVER%
echo.

:: ── Create virtual environment ───────────────────────────────────────────────
if exist "%ROOT%\.venv\Scripts\python.exe" (
    echo  Virtual environment already exists – skipping creation.
) else (
    echo  Creating virtual environment...
    python -m venv "%ROOT%\.venv"
    if errorlevel 1 (
        echo  [ERROR] Could not create virtual environment.
        pause & exit /b 1
    )
    echo  Done.
)
echo.

:: ── Install / upgrade dependencies ───────────────────────────────────────────
echo  Installing dependencies (first run may take ~1–2 minutes)...
echo.

:: Redirect pip cache + temp to the project drive to avoid C:\ space issues
set "PIP_CACHE_DIR=%ROOT%\.pip-cache"
set "TEMP=%ROOT%\.tmp"
set "TMP=%ROOT%\.tmp"
if not exist "%ROOT%\.tmp"      mkdir "%ROOT%\.tmp"
if not exist "%ROOT%\.pip-cache" mkdir "%ROOT%\.pip-cache"

"%ROOT%\.venv\Scripts\pip" install --upgrade pip --quiet --no-warn-script-location
"%ROOT%\.venv\Scripts\pip" install -r "%ROOT%\requirements.txt" --cache-dir "%ROOT%\.pip-cache"
if errorlevel 1 (
    echo.
    echo  [ERROR] pip install failed. Check the output above for details.
    pause & exit /b 1
)

:: Clean up temp folder (keep cache for re-runs)
if exist "%ROOT%\.tmp" rmdir /s /q "%ROOT%\.tmp"
echo.

:: ── Create Desktop shortcut ───────────────────────────────────────────────────
echo  Creating Desktop shortcut...
set "VBS_PATH=%ROOT%\SonosStream.vbs"
set "ICON_PATH=%ROOT%\.venv\Scripts\pythonw.exe"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $lnk = $ws.CreateShortcut($env:USERPROFILE + '\Desktop\SonosStream.lnk'); $lnk.TargetPath = 'wscript.exe'; $lnk.Arguments = '\"' + $env:VBS_PATH + '\"'; $lnk.WorkingDirectory = $env:ROOT; $lnk.Description = 'Stream PC audio to any Sonos speaker'; $lnk.IconLocation = $env:ICON_PATH + ',0'; $lnk.Save()"
if errorlevel 1 (
    echo  [WARN] Could not create Desktop shortcut – double-click SonosStream.vbs instead.
) else (
    echo  Shortcut created on the Desktop.
)
echo.

:: ── Done ─────────────────────────────────────────────────────────────────────
echo  =====================================================
echo    Setup complete!
echo.
echo    To launch:  double-click "SonosStream" on the Desktop
echo                 –or–  double-click SonosStream.vbs here
echo.
echo    To auto-start on login: open the app, right-click the
echo    tray icon, and tick "Run at Startup".
echo  =====================================================
echo.

set /p LAUNCH="  Launch SonosStream now? [Y/N] "
if /i "%LAUNCH%"=="Y" (
    echo  Starting...
    wscript "%ROOT%\SonosStream.vbs"
)

endlocal
