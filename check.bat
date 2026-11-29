@echo off
rem Purpose: Run the desktop pet environment and integration self-check.
chcp 65001 >nul
cd /d "%~dp0"
if exist "%~dp0claude-pet-cli.exe" (
    "%~dp0claude-pet-cli.exe" check %*
    echo.
    pause
    exit /b 0
)
where python >nul 2>&1
if errorlevel 1 goto nopython
python check.py %*
echo.
pause
exit /b
:nopython
echo [ 问题 ] 没找到 Python。
echo         去 python.org 装一个，安装时勾上 Add Python to PATH。
echo         或者直接下载 Releases 里的便携版压缩包（无需安装 Python）。
echo.
pause
