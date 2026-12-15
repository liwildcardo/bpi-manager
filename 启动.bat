@echo off
title BPi VIF Manager
cd /d "%~dp0"
if not exist "runtime\python\python.exe" (
    echo [错误] 缺少 runtime 目录 - 请把整个项目文件夹完整拷贝或解压后再双击本文件。
    echo.
    pause
    exit /b 1
)
"runtime\python\python.exe" -m bpi_vif_manager.webapp.launcher %*
echo.
echo 服务已退出。
pause
