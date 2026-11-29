@echo off
rem Purpose: Install the pet hooks and status line for Claude Code.
chcp 65001 >nul
cd /d "%~dp0"
if exist "%~dp0claude-pet-cli.exe" (
    "%~dp0claude-pet-cli.exe" install-hooks %*
) else (
    cd /d "%~dp0.."
    set "PYTHONPATH=%CD%\src;%PYTHONPATH%"
    python -m petapp.install_hooks %*
)
pause
