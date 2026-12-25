@echo off
REM ========================================================
REM IdleGrid: run the usage logger now, in this window (Ctrl+C stops it)
REM Rows go to %USERPROFILE%\.idlegrid\usage\YYYY-MM-DD.csv
REM ========================================================
python -m idlegrid.agent log-only
pause
