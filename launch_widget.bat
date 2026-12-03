@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"

set "PYTHONW="
if exist "%~dp0.venv\Scripts\pythonw.exe" (
    set "PYTHONW=%~dp0.venv\Scripts\pythonw.exe"
)

if not defined PYTHONW (
    for /f "delims=" %%P in ('where pythonw.exe 2^>nul') do (
        echo %%P | findstr /I "WindowsApps" >nul
        if errorlevel 1 (
            set "PYTHONW=%%P"
            goto :launch
        )
    )
)

if not defined PYTHONW (
    for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
        if exist "%%D\pythonw.exe" set "PYTHONW=%%D\pythonw.exe"
    )
)

if not defined PYTHONW set "PYTHONW=pyw.exe"

:launch
start "" "%PYTHONW%" "%~dp0main.py" %*
