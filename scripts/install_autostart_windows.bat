@echo off
REM ========================================================
REM Phase 0 (A-P0-2): start the usage logger at login (Windows)
REM Run with the project's virtual environment activated.
REM Rows go to %USERPROFILE%\.idlegrid\usage\YYYY-MM-DD.csv
REM ========================================================
setlocal
cd /d "%~dp0"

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
> "%LAUNCHER%" echo CreateObject("WScript.Shell").Run """%PYTHON_EXE%"" -m idlegrid.agent log-only", 0, False

echo [SUCCESS] The usage logger will start silently at your next login.
echo To start it now, run: "%LAUNCHER%"
pause
