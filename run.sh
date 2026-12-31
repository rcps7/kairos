#!/bin/bash
# run.sh (for Unix-like environments)
cd "$(dirname "$0")" || exit 1
PY="venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "[ERROR] Virtual environment 'venv' not found. Run 'python3 install.py' first."
  exit 1
fi
nohup "$PY" -m kairos.watchdog --quiet --restart-on-crash >/dev/null 2>&1 &
exec "$PY" -m kairos.main
