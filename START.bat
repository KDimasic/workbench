@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run INSTALL.bat or SETUP.bat first.
  pause
  exit /b 1
)
.venv\Scripts\python.exe bootstrap.py launch
if errorlevel 1 pause
