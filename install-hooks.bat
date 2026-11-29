@echo off
rem Purpose: Install the pet hooks and status line for Claude Code.
chcp 65001 >nul
cd /d "%~dp0"
if exist "%~dp0claude-pet-cli.exe" (
    "%~dp0claude-pet-cli.exe" install-hooks %*
) else (
    python install_hooks.py %*
)
pause
