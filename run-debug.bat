@echo off
rem Purpose: Start the pet with a visible console for troubleshooting.
chcp 65001 >nul
cd /d "%~dp0"
if exist "%~dp0claude-pet-cli.exe" (
    "%~dp0claude-pet-cli.exe" run %*
) else (
    python main.py %*
)
pause
