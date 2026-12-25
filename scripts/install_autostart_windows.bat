@echo off
REM ========================================================
REM Start IdleGrid at login (Windows). Run with the project's virtual environment activated.
REM   install_autostart_windows.bat          only log usage, no jobs
REM   install_autostart_windows.bat run      share this laptop (after: idlegrid-agent connect)
REM Rows go to %USERPROFILE%\.idlegrid\usage\YYYY-MM-DD.csv
REM ========================================================
setlocal
cd /d "%~dp0"

set "MODE=%~1"
if "%MODE%"=="" set "MODE=log-only"
if not "%MODE%"=="log-only" if not "%MODE%"=="run" (
    echo [ERROR] Use log-only or run, not %MODE%
    exit /b 1
)

REM Full path of the active Python, because the login session does not activate the venv.
set "PYTHON_EXE="
for /f "delims=" %%P in ('python -c "import sys; print(sys.executable)"') do set "PYTHON_EXE=%%P"
python -c "import psutil, idlegrid.agent"
if errorlevel 1 (
    echo [ERROR] Python cannot import idlegrid. Activate the venv and run: pip install -e . --no-deps
    pause
    exit /b 1
)

set "LAUNCHER=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\IdleGridLogger.vbs"
echo Creating startup launcher in: "%LAUNCHER%"
> "%LAUNCHER%" echo CreateObject("WScript.Shell").Run """%PYTHON_EXE%"" -m idlegrid.agent %MODE%", 0, False

echo [SUCCESS] IdleGrid (%MODE%) will start silently at your next login.
echo To start it now, run: "%LAUNCHER%"
pause
