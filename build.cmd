@echo off
setlocal
cd /d "%~dp0"
python -B -X utf8 make_icon.py || exit /b 1
python -B -X utf8 -m PyInstaller --noconfirm BondDesk.spec || exit /b 1
python -B -X utf8 finish.py || exit /b 1
start /wait "" "dist\BondDesk\BondDesk.exe" --self-check
exit /b %errorlevel%
