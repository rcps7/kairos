"""Watchdog launcher and process checks (no real kill)."""

import logging
import os
import sys
from pathlib import Path

from kairos import watchdog


def test_run_bat_uses_hidden_pythonw():
    root = Path(__file__).resolve().parent.parent
    text = (root / "run.bat").read_text(encoding="utf-8").lower()
    assert "pythonw.exe" in text
    assert "cmd /k" not in text
    assert "kairos.watchdog" in text and "--quiet" in text
    assert "kairos.main" in text


def test_console_launcher_is_explicit():
    root = Path(__file__).resolve().parent.parent
    text = (root / "run_console.bat").read_text(encoding="utf-8").lower()
    assert "--console" in text
    assert "--no-restart" in text


def test_pid_liveness_and_agent_python():
    assert watchdog._pid_alive(os.getpid())
    assert watchdog._pid_alive(0) is False
    exe = watchdog._agent_python()
    assert Path(exe).exists()
    if sys.platform == "win32":
        assert Path(exe).name.lower() in ("python.exe", "pythonw.exe")


def test_quiet_logging_writes_file(tmp_path):
    path = tmp_path / "watchdog.log"
    watchdog._setup_logging(quiet=True, log_path=path)
    watchdog.logger.info("hello-watchdog")
    for h in watchdog.logger.handlers:
        h.flush()
    assert "hello-watchdog" in path.read_text(encoding="utf-8")
    # Avoid leaking a file handler into other tests.
    for h in list(watchdog.logger.handlers):
        h.close()
        watchdog.logger.removeHandler(h)
    logging.getLogger("kairos.watchdog").propagate = False
