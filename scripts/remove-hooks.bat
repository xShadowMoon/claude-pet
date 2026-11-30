@echo off
rem Purpose: Remove only the Claude Code integration added by this pet.
chcp 65001 >nul
if exist "%~dp0claude-pet-cli.exe" (
    cd /d "%~dp0"
    "%~dp0claude-pet-cli.exe" remove-hooks %*
) else if exist "%~dp0..\claude-pet-cli.exe" (
    cd /d "%~dp0.."
    "%~dp0..\claude-pet-cli.exe" remove-hooks %*
) else (
    cd /d "%~dp0.."
    set "PYTHONPATH=%CD%\src;%PYTHONPATH%"
    python -m petapp.install_hooks --remove %*
)
pause
