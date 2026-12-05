@echo off
REM run_console.bat - development/debug launch with visible logs.
cd /d "%~dp0"
if not exist venv (
    echo [ERROR] Virtual environment 'venv' not found.
    pause
    exit /b 1
)
call venv\Scripts\activate.bat
start "Kairos Watchdog (diagnostic)" python -m kairos.watchdog --console --no-restart
python -m kairos.main
pause
