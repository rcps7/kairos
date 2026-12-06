"""Structured, redacted logging for the desktop agent."""

import json
import logging
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from kairos import safety

LOG_DIR = Path.home() / ".kairos" / "logs"
LOG_FILE = LOG_DIR / "kairos.log"


class JsonFormatter(logging.Formatter):
    def format(self, record):
        try:
            message = record.getMessage()
        except Exception:
            message = str(record.msg)
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": safety.redact_secrets(message)[:8000],
        }
        if record.exc_info:
            payload["exc"] = safety.redact_secrets(
                self.formatException(record.exc_info))[:12000]
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(quiet: bool = False, log_path=None, level=logging.INFO):
    root = logging.getLogger()
    root.setLevel(level)
    for h in list(root.handlers):
        if getattr(h, "_kairos_handler", False):
            root.removeHandler(h)
    path = Path(log_path) if log_path else LOG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = RotatingFileHandler(path, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(JsonFormatter())
    fh._kairos_handler = True
    root.addHandler(fh)
    if not quiet and sys.stderr is not None:
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter(
            "%(asctime)s - %(name)s - %(levelname)s - %(message)s"))
        sh._kairos_handler = True
        root.addHandler(sh)
    return path
