@echo off
setlocal
cd /d "%~dp0"
python -B -X utf8 module_panel.py %*
set "panel_result=%errorlevel%"
if not "%panel_result%"=="0" if "%~1"=="" pause
exit /b %panel_result%
