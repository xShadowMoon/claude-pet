@echo off
rem Purpose: Install dependencies and register the src/ petapp package in editable mode.
chcp 65001 >nul
cd /d "%~dp0.."
echo Installing dependencies (PySide6, psutil, tzdata)...
python -m pip install -e .
echo.
echo Done! Next run scripts\install-hooks.bat to connect Claude Code.
pause
