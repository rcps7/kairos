"""Crash containment: global exception hooks and a sanitized crash reporter.

Python exceptions in Qt slots are caught by :class:`KairosApplication` so they
do not terminate the process. Worker-thread and uncaught exceptions are recorded
to ``~/.kairos/crashes`` and, when an engine is available, to the learning/error
memory. Native faults are captured by ``faulthandler``; the watchdog can restart
the process after an unexpected exit (never after an intentional kill).
"""

import faulthandler
import json
import logging
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from kairos import safety

logger = logging.getLogger(__name__)

try:
    from PySide6.QtWidgets import QApplication, QMessageBox
except Exception:  # pragma: no cover - headless/import fallback
    QApplication = None
    QMessageBox = None

CRASH_DIR = Path.home() / ".kairos" / "crashes"
_fault_file = None


def _safe(value) -> str:
    try:
        return safety.redact_secrets(str(value or ""))[:4000]
    except Exception:
        return "[unprintable]"


class CrashReporter:
    def __init__(self, engine=None, directory=None):
        self.engine = engine
        self.directory = Path(directory) if directory else CRASH_DIR
        self.directory.mkdir(parents=True, exist_ok=True)

    def report(self, context: str, exc, tb=None, thread_name: str = None) -> dict:
        try:
            if tb is None and isinstance(exc, BaseException):
                tb = exc.__traceback__
            text = "".join(traceback.format_exception(type(exc), exc, tb)) \
                if isinstance(exc, BaseException) else _safe(exc)
            payload = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "context": _safe(context),
                "thread": _safe(thread_name or threading.current_thread().name),
                "error_type": type(exc).__name__ if isinstance(exc, BaseException) else "Error",
                "error": _safe(exc),
                "traceback": _safe(text),
            }
            try:
                from kairos import __version__
                payload["version"] = __version__
            except Exception:
                payload["version"] = ""
            name = f"{int(time.time() * 1000)}-{threading.get_ident()}.json"
            (self.directory / name).write_text(
                json.dumps(payload, indent=2), encoding="utf-8")
            try:
                safety.restrict_file(self.directory / name)
            except Exception:
                pass
            if self.engine is not None:
                try:
                    self.engine.record_error(context, f"{type(exc).__name__}: {exc}")
                except Exception:
                    logger.debug("Could not record crash in learning memory.", exc_info=True)
            logger.error("Crash contained (%s): %s", context, _safe(exc))
            return payload
        except Exception:
            logger.exception("Crash reporter failed.")
            return {}


def install_exception_hooks(engine=None, reporter: CrashReporter = None) -> CrashReporter:
    """Install uncaught/thread hooks and enable faulthandler."""
    global _fault_file
    reporter = reporter or CrashReporter(engine)
    previous = sys.excepthook

    def excepthook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            previous(exc_type, exc, tb)
            return
        reporter.report("uncaught", exc, tb)

    def threadhook(args):
        if args.exc_type is SystemExit:
            return
        reporter.report(f"thread:{getattr(args.thread, 'name', 'worker')}",
                        args.exc_value, args.exc_traceback,
                        thread_name=getattr(args.thread, "name", "worker"))

    sys.excepthook = excepthook
    try:
        threading.excepthook = threadhook
    except Exception:
        pass
    try:
        if _fault_file is None:
            CRASH_DIR.mkdir(parents=True, exist_ok=True)
            _fault_file = open(CRASH_DIR / "native-faults.log", "a", encoding="utf-8")
            faulthandler.enable(file=_fault_file, all_threads=True)
    except Exception:
        logger.debug("Could not enable faulthandler.", exc_info=True)
    return reporter


if QApplication is not None:
    class KairosApplication(QApplication):
        """QApplication that contains exceptions raised inside Qt slots."""

        def __init__(self, argv, engine=None):
            super().__init__(argv)
            self.engine = engine
            self._reporter = CrashReporter(engine)
            self._showing_error = False
            self._last_error = 0.0

        def attach_engine(self, engine):
            self.engine = engine
            self._reporter.engine = engine

        def notify(self, receiver, event):
            try:
                return super().notify(receiver, event)
            except Exception as exc:
                now = time.time()
                if now - self._last_error > 1.0:
                    self._last_error = now
                    self._reporter.report("ui.event", exc)
                    if QMessageBox is not None and not self._showing_error:
                        self._showing_error = True
                        try:
                            QMessageBox.warning(
                                self.activeWindow(), "Kairos recovered",
                                "An error was contained and recorded for self-reflection.\n"
                                f"{type(exc).__name__}: {_safe(exc)[:300]}")
                        except Exception:
                            pass
                        finally:
                            self._showing_error = False
                return False
else:  # pragma: no cover
    class KairosApplication:  # type: ignore
        def __init__(self, argv, engine=None):
            raise RuntimeError("PySide6 is required for the GUI")
