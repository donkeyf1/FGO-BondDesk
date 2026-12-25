@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
title BondDesk
echo 羁绊手帐  /  首装自检
echo.
echo 使用空白配置检查程序文件、识别库、网页和本机接口。
echo 不读取现有手帐设置，不连接 BBC 或模拟器，也不会开启周回。
echo.
set "LOCALAPPDATA=%TEMP%\BondDesk-Check-%RANDOM%-%RANDOM%-%RANDOM%"
set "PYTHONHOME="
set "PYTHONPATH="
set "PATH=%SystemRoot%\System32;%SystemRoot%"
if exist "%LOCALAPPDATA%" goto failed
if not exist "%~dp0BondDesk.exe" goto failed
if not exist "%~dp0runtime\web\index.html" goto failed
"%~dp0BondDesk.exe" --self-check --empty-profile
set "QA_EXIT=%ERRORLEVEL%"
if "%QA_EXIT%"=="21" goto network
if "%QA_EXIT%"=="22" goto library
if "%QA_EXIT%"=="23" goto failed
if "%QA_EXIT%"=="24" goto permission
if not "%QA_EXIT%"=="0" goto other
echo [通过] 发布包可在本机空白配置下启动。
echo 实际周回还需在手帐设置中选择组件并检查连接。
if /i not "%~1"=="--quiet" pause
exit /b 0
:network
echo [失败 21] 无法使用本机回环地址 127.0.0.1，请检查当前环境是否限制本机连接。
echo 不需要连接外网，也无需开放外部端口。
goto stop
:library
echo [失败 22] 未能载入随包的运行库，请核对完整解压和 Windows x64 系统环境。
goto stop
:permission
echo [失败 24] 无权读取程序或临时文件。请在当前用户有权限的本地目录重试。
goto stop
:other
echo [失败 %QA_EXIT%] 基础组件自检未完成，请核对压缩包和系统版本。
goto stop
:failed
echo [失败] 请完整解压 Windows x64 包，确认 BondDesk.exe 和 runtime 在同一目录。
echo.
:stop
echo 若仍然失败，请记录系统版本和弹窗内容，反馈前遮盖个人信息。
if /i not "%~1"=="--quiet" pause
exit /b 1
