@echo off
rem Purpose: Install the pet hooks and status line for Claude Code.
chcp 65001 >nul
if exist "%~dp0claude-pet-cli.exe" (
    cd /d "%~dp0"
    "%~dp0claude-pet-cli.exe" install-hooks %*
) else if exist "%~dp0..\claude-pet-cli.exe" (
    cd /d "%~dp0.."
    "%~dp0..\claude-pet-cli.exe" install-hooks %*
) else (
    cd /d "%~dp0.."
    set "PYTHONPATH=%CD%\src;%PYTHONPATH%"
    python -m petapp.install_hooks %*
)
pause
