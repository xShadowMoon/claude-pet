@echo off
rem Purpose: Forward lifecycle events and optionally wake the Windows pet.
rem Usage: claude-pet-notify.cmd <event> [port] [wake]
setlocal
set "EVT=%~1"
set "PORT=%~2"
if "%PORT%"=="" set "PORT=47828"
curl -s -m 2 --noproxy 127.0.0.1 -X POST -H "Content-Type: application/json" --data-binary @- -o NUL "http://127.0.0.1:%PORT%/e/%EVT%?src=claude-pet"
if errorlevel 1 if /i "%~3"=="wake" (
    if exist "%~dp0wake.vbs" (
        if not exist "%~dp0data\no-autowake" start "" wscript.exe "%~dp0wake.vbs"
    ) else if exist "%~dp0..\wake.vbs" (
        if not exist "%~dp0..\data\no-autowake" start "" wscript.exe "%~dp0..\wake.vbs"
    )
)
endlocal
exit /b 0
