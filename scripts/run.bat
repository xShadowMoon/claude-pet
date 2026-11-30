@echo off
rem Purpose: Start the pet in the background without a console window.
if exist "%~dp0claude-pet.exe" (
    cd /d "%~dp0"
    start "" "%~dp0claude-pet.exe" %*
    exit /b 0
)
if exist "%~dp0..\claude-pet.exe" (
    cd /d "%~dp0.."
    start "" "%~dp0..\claude-pet.exe" %*
    exit /b 0
)
cd /d "%~dp0.."
set "PYTHONPATH=%CD%\src;%PYTHONPATH%"
start "" pythonw -m petapp %*
