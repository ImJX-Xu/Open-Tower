@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
for %%I in ("%SCRIPT_DIR%.") do set "REPO_ROOT=%%~fI"

set "LAUNCHER=%REPO_ROOT%\opentower-console.ps1"

if not exist "%LAUNCHER%" (
    echo Launcher script not found: %LAUNCHER%
    exit /b 1
)

set "PS_COMMAND="
where powershell >nul 2>nul
if not errorlevel 1 (
    set "PS_COMMAND=powershell"
)

if not defined PS_COMMAND (
    where pwsh >nul 2>nul
    if not errorlevel 1 (
        set "PS_COMMAND=pwsh"
    )
)

if not defined PS_COMMAND (
    echo PowerShell was not found on PATH.
    exit /b 1
)

if "%~1"=="" (
    %PS_COMMAND% -NoProfile -ExecutionPolicy Bypass -File "%LAUNCHER%"
) else (
    %PS_COMMAND% -NoProfile -ExecutionPolicy Bypass -File "%LAUNCHER%" %*
)

exit /b %ERRORLEVEL%
