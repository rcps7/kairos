"""Local health snapshot used by Mission Control and the webhook /health route."""

import json
import os
import shutil
import time
from pathlib import Path


def snapshot(engine, jobs=None) -> dict:
    data = {
        "ok": True,
        "service": "kairos",
        "pid": os.getpid(),
        "uptime_seconds": int(max(0, time.time() - getattr(engine, "_started_at", time.time()))),
        "queue": {"pending": 0, "busy": False},
        "conversation": None,
        "graph": {"available": False},
        "scheduler": [],
        "remote": None,
        "watchdog": None,
        "usage": {},
        "disk": {},
    }
    try:
        from kairos import __version__
        data["version"] = __version__
    except Exception:
        data["version"] = ""
    try:
        if jobs is not None:
            data["queue"] = {"pending": jobs.pending(), "busy": jobs.is_busy()}
        data["conversation"] = getattr(engine, "conversation_id", None)
    except Exception:
        pass
    try:
        data["graph"] = engine.graph_stats()
    except Exception:
        pass
    try:
        data["scheduler"] = [
            {"name": t[1], "kind": t[2], "interval": t[4], "enabled": bool(t[6])}
            for t in (engine.list_scheduled_tasks() or [])
        ]
    except Exception:
        pass
    try:
        rm = getattr(engine, "remote_manager", None)
        data["remote"] = rm.status() if rm else None
    except Exception:
        pass
    try:
        from kairos.watchdog import is_running
        data["watchdog"] = is_running()
    except Exception:
        pass
    try:
        data["usage"] = engine.usage_summary(1)
    except Exception:
        pass
    try:
        root = Path((getattr(engine, "config", {}) or {}).get(
            "storage_root", str(Path.home())))
        usage = shutil.disk_usage(root if root.exists() else Path.home())
        data["disk"] = {"free": usage.free, "total": usage.total}
    except Exception:
        pass
    return data


def main():
    from kairos.main import KairosEngine
    engine = KairosEngine(headless=True)
    try:
        print(json.dumps(snapshot(engine), indent=2))
    finally:
        engine.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
