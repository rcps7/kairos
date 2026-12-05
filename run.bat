@echo off
REM run.bat - launches Kairos and its hidden watchdog.
cd /d "%~dp0"
if not exist venv (
    echo [ERROR] Virtual environment 'venv' not found.
    echo Please run install.bat first.
    pause
    exit /b 1
)

set "PYW=%~dp0venv\Scripts\pythonw.exe"
if not exist "%PYW%" set "PYW=%~dp0venv\Scripts\python.exe"

REM The watchdog is a separate process for kill-switch independence, but it is
REM launched hidden and logs to %USERPROFILE%\.kairos\logs\watchdog.log.
start "" /b "%PYW%" -m kairos.watchdog --quiet --restart-on-crash

REM pythonw keeps the GUI free of a console window. The engine also auto-starts
REM a hidden watchdog if this one is missing.
start "" "%PYW%" -m kairos.main
exit /b 0
