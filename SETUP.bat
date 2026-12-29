@echo off
cd /d "%~dp0"
py -3 -m venv .venv
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto failed
echo Done. Use START.bat. Install Arduino CLI from official website separately.
pause
exit /b 0
:failed
echo Setup failed. Install Python 3.10+ from python.org and retry.
pause
exit /b 1
