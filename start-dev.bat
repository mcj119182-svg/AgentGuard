@echo off
chcp 936 >nul
title AgentGuard 启动器
setlocal

set "PATH=%PATH%;C:\Program Files\nodejs"
cd /d D:\agentguard

echo.
echo ============================================
echo    AgentGuard 本地开发环境
echo ============================================
echo.

echo [1/4] 检查 Docker Desktop ...
docker info >nul 2>&1
if errorlevel 1 goto no_docker
echo        OK - Docker 运行中
echo.

echo [2/4] 启动 MySQL 容器 ...
docker compose up -d mysql >nul 2>&1
if errorlevel 1 goto no_mysql
docker ps --filter "name=agentguard-mysql" --format "{{.Names}}" | findstr /c:"agentguard-mysql" >nul
if errorlevel 1 goto no_mysql
echo        OK - MySQL 运行中  (127.0.0.1:3307)
echo.

echo [3/4] 后端 API ...
netstat -ano | findstr /c:":8000 " | findstr /c:"LISTENING" >nul
if errorlevel 1 (
    echo        正在打开新窗口 ...
    start "AgentGuard-API" cmd /k "cd /d D:\agentguard && .venv\Scripts\activate.bat && uvicorn app.main:app --reload --port 8000"
) else (
    echo        8000 已在监听，跳过
)
echo.

echo [4/4] 前端 Vite ...
netstat -ano | findstr /c:":5173 " | findstr /c:"LISTENING" >nul
if errorlevel 1 (
    echo        正在打开新窗口 ...
    start "AgentGuard-WEB" cmd /k "cd /d D:\agentguard\frontend && npm run dev"
) else (
    echo        5173 已在监听，跳过
)
echo.

echo 等待服务就绪 ...
set /a tries=0
:waitloop
timeout /t 2 /nobreak >nul
set /a tries+=1
netstat -ano | findstr /c:":8000 " | findstr /c:"LISTENING" >nul
if errorlevel 1 goto wait_next
netstat -ano | findstr /c:":5173 " | findstr /c:"LISTENING" >nul
if errorlevel 1 goto wait_next
goto ready

:wait_next
if %tries% lss 15 goto waitloop
echo        等待超时，请查看新窗口里的报错信息。

:ready
echo.
echo ============================================
echo    前端页面 : http://localhost:5173
echo    接口文档 : http://127.0.0.1:8000/docs
echo ============================================
echo.
echo 注意: 标题为 AgentGuard-API 和 AgentGuard-WEB 的两个黑窗口不要关。
echo.
start "" http://localhost:5173
pause
exit /b 0

:no_docker
echo.
echo   [失败] Docker Desktop 没有运行。
echo   请先打开 Docker Desktop，等状态变成 engine running 后再双击本脚本。
echo.
pause
exit /b 1

:no_mysql
echo.
echo   [失败] MySQL 容器没能启动。
echo   手动执行这条命令看详细报错: docker compose up mysql
echo.
pause
exit /b 1