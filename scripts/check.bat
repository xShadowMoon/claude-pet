@echo off
rem Purpose: Run the desktop pet environment and integration self-check.
chcp 65001 >nul
if exist "%~dp0claude-pet-cli.exe" (
    cd /d "%~dp0"
    "%~dp0claude-pet-cli.exe" check %*
    echo.
    pause
    exit /b 0
)
if exist "%~dp0..\claude-pet-cli.exe" (
    cd /d "%~dp0.."
    "%~dp0..\claude-pet-cli.exe" check %*
    echo.
    pause
    exit /b 0
)
where python >nul 2>&1
if errorlevel 1 goto nopython
cd /d "%~dp0.."
set "PYTHONPATH=%CD%\src;%PYTHONPATH%"
python -m petapp.check %*
echo.
pause
exit /b
:nopython
echo [ Error ] Python was not found in PATH.
echo           Install Python 3.9+ with "Add Python to PATH" checked,
echo           or download the portable Windows ZIP from GitHub Releases.
echo.
pause
