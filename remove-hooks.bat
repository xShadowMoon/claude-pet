@echo off
rem Purpose: Remove only the Claude Code integration added by this pet.
chcp 65001 >nul
cd /d "%~dp0"
if exist "%~dp0claude-pet-cli.exe" (
    "%~dp0claude-pet-cli.exe" remove-hooks %*
) else (
    python install_hooks.py --remove %*
)
pause
