@echo off
rem Double-click to install the required Python libraries
rem Install Python first! (https://www.python.org/downloads/)
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 -m pip install -r requirements.txt
) else (
    python -m pip install -r requirements.txt
)

if errorlevel 1 (
    echo.
    echo Install failed... Check that a recent Python version is installed, then run this again
) else (
    echo.
    echo Libraries installed!
)
echo.
pause
