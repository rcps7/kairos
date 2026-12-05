#!/bin/bash
# run.sh (for Unix-like environments)
cd "$(dirname "$0")" || exit 1
if [ ! -d venv ]; then
  echo "[ERROR] Virtual environment 'venv' not found. Run install.py first."
  exit 1
fi
source venv/bin/activate
nohup python -m kairos.watchdog --quiet --restart-on-crash >/dev/null 2>&1 &
exec python -m kairos.main
