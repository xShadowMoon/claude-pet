@echo off
rem 双击运行轻量上报器：把这台电脑的用量推给主电脑上的桌宠同步中心。第一次会问地址和密钥。
chcp 65001 >nul
cd /d "%~dp0"
if exist "%~dp0claude-pet-cli.exe" (
    "%~dp0claude-pet-cli.exe" agent %*
    pause
    exit /b 0
)
where python >nul 2>nul
if %errorlevel%==0 (
    python agent.py %*
) else (
    py -3 agent.py %*
)
pause
