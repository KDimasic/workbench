@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
set "MODE=%~1"
if not "%MODE%"=="install" set "MODE=setup"
set "CHECK=import sys,tkinter; sys.exit(0 if sys.version_info[:2] >= (3,10) else 1)"
call :findpython
if defined PY goto run
echo Python 3.10+ with Tk is missing. Installing Python 3.12 via Microsoft WinGet.
where winget.exe >nul 2>&1
if errorlevel 1 goto manual
winget install --id Python.Python.3.12 --exact --source winget --scope user --no-upgrade
if errorlevel 1 goto manual
call :findpython
if not defined PY goto manual
:run
if "%PY%"=="py" (
  py -3 bootstrap.py %MODE%
) else (
  "%PY%" bootstrap.py %MODE%
)
if errorlevel 1 goto failed
if "%MODE%"=="setup" echo Setup complete. Double-click START.bat.
pause
exit /b 0
:manual
echo Install Python 3.10+ with Tk from https://www.python.org/downloads/windows/
echo If WinGet is missing, update Microsoft App Installer. Reopen this window and retry.
:failed
echo Setup failed. See setup.log if available. No boards have been flashed.
pause
exit /b 1
:findpython
set "PY="
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
  "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" -c "%CHECK%" >nul 2>&1
  if not errorlevel 1 set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
)
if defined PY exit /b 0
where py.exe >nul 2>&1
if not errorlevel 1 (
  py -3 -c "%CHECK%" >nul 2>&1
  if not errorlevel 1 set "PY=py"
)
if defined PY exit /b 0
where python.exe >nul 2>&1
if not errorlevel 1 (
  python.exe -c "%CHECK%" >nul 2>&1
  if not errorlevel 1 set "PY=python.exe"
)
exit /b 0
