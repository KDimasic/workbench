@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run INSTALL.bat or SETUP.bat first.
  exit /b 1
)
.venv\Scripts\python.exe flash_cli.py %*
exit /b %errorlevel%
