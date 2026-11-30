@echo off
rem Purpose: Run the lightweight multi-device usage sync agent.
chcp 65001 >nul
if exist "%~dp0claude-pet-cli.exe" (
    cd /d "%~dp0"
    "%~dp0claude-pet-cli.exe" agent %*
    pause
    exit /b 0
)
if exist "%~dp0..\claude-pet-cli.exe" (
    cd /d "%~dp0.."
    "%~dp0..\claude-pet-cli.exe" agent %*
    pause
    exit /b 0
)
cd /d "%~dp0.."
set "PYTHONPATH=%CD%\src;%PYTHONPATH%"
where python >nul 2>nul
if %errorlevel%==0 (
    python -m petapp.agent %*
) else (
    py -3 -m petapp.agent %*
)
pause
