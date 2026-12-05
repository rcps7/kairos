@echo off
REM Kairos Watchdog - diagnostic console. Normal launches use run.bat (hidden).
cd /d "%~dp0"
call venv\Scripts\activate.bat
python -m kairos.watchdog --console %*
