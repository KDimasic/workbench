@echo off
cd /d "%~dp0"
where py.exe >nul 2>&1
if not errorlevel 1 (
  py -3 bootstrap.py uninstall
) else (
  python.exe bootstrap.py uninstall
)
if errorlevel 1 echo Uninstall incomplete. Reinstall Python or see README.
pause
