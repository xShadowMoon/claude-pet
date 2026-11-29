@echo off
rem Purpose: Start the pet in the background without a console window.
cd /d "%~dp0"
if exist "%~dp0claude-pet.exe" (
    start "" "%~dp0claude-pet.exe" %*
    exit /b 0
)
start "" pythonw main.py %*
