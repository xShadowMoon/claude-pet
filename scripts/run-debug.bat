@echo off
rem Purpose: Start the pet with a visible console for troubleshooting.
chcp 65001 >nul
if exist "%~dp0claude-pet-cli.exe" (
    cd /d "%~dp0"
    "%~dp0claude-pet-cli.exe" run %*
    pause
    exit /b %errorlevel%
)
if exist "%~dp0..\claude-pet-cli.exe" (
    cd /d "%~dp0.."
    "%~dp0..\claude-pet-cli.exe" run %*
    pause
    exit /b %errorlevel%
)
cd /d "%~dp0.."
set "PYTHONPATH=%CD%\src;%PYTHONPATH%"
python -m petapp %*
pause
