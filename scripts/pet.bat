@echo off
rem Purpose: Forward command-line arguments to the pet remote controller.
chcp 65001 >nul
cd /d "%~dp0"
if exist "%~dp0claude-pet-cli.exe" (
    "%~dp0claude-pet-cli.exe" pet %*
    exit /b %errorlevel%
)
cd /d "%~dp0.."
set "PYTHONPATH=%CD%\src;%PYTHONPATH%"
python -m petapp.pet_cli %*
