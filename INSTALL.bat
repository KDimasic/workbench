@echo off
cd /d "%~dp0"
call SETUP.bat install
exit /b %errorlevel%
