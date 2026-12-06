"""Durable job records, health snapshot, structured logs and dashboard construction."""

import json
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kairos import health
from kairos.jobs import Job, JobQueue
from kairos.jobstore import JobStore
from kairos.log_setup import setup_logging


def test_jobstore_records_and_marks_interrupted(tmp_path):
    store = JobStore(tmp_path / "jobs.db")
    try:
        store.upsert("job-1", "chat", "running")
        store.upsert("job-2", "skill", "queued")
        assert store.mark_interrupted() == 2
        assert {j["status"] for j in store.list()} == {"interrupted"}
    finally:
        store.close()


def test_jobqueue_persists_transitions(tmp_path):
    store = JobStore(tmp_path / "jobs.db")
    q = JobQueue(store=store)
    try:
        q.submit(Job(lambda c, p: "done", label="test"))
        assert q.wait_idle(5)
        jobs = store.list()
        assert jobs and jobs[0]["status"] == "done"
    finally:
        store.close()


def test_health_snapshot_shape():
    class Eng:
        _started_at = time.time()
        conversation_id = "c1"
        config = {"storage_root": "."}

        def graph_stats(self):
            return {"available": True, "nodes": 1}

        def list_scheduled_tasks(self):
            return []

        def usage_summary(self, days=1):
            return {"total_tokens": 10, "by_provider": [], "by_model": [],
                    "budgets": {"limit": 100, "used": 10}}

    data = health.snapshot(Eng())
    assert data["ok"] is True and data["conversation"] == "c1"
    assert "version" in data and data["graph"]["nodes"] == 1
    assert "disk" in data


def test_json_log_redacts_secrets(tmp_path):
    path = setup_logging(quiet=True, log_path=tmp_path / "k.log")
    import logging
    logging.getLogger("kairos.test").info("key sk-1234567890123456")
    for h in logging.getLogger().handlers:
        h.flush()
    line = path.read_text(encoding="utf-8").splitlines()[-1]
    data = json.loads(line)
    assert "sk-1234567890123456" not in data["message"]
    assert "[REDACTED]" in data["message"]
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, "_kairos_handler", False):
            h.close()
            root.removeHandler(h)


def test_mission_control_dialog_constructs():
    try:
        from PySide6.QtWidgets import QApplication
        from kairos.gui.dialogs import MissionControlDialog
    except ImportError:
        return
    class Eng:
        def health(self):
            return {"version": "0.19.0", "pid": 1, "uptime_seconds": 1,
                    "queue": {"pending": 0, "busy": False}, "watchdog": True,
                    "remote": None, "graph": {}, "disk": {"free": 1},
                    "usage": {"total_tokens": 0, "budgets": {}}}
        def jobs_snapshot(self, limit=100):
            return []
        def plan_list(self, limit=30):
            return []
        def list_scheduled_tasks(self):
            return []
        def graph_pending_count(self):
            return 0
        def list_pending_graph(self, limit=30):
            return []
        def tracing(self):
            raise RuntimeError
        def clear_finished_jobs(self):
            pass

    app = QApplication.instance() or QApplication([])
    dlg = MissionControlDialog(Eng(), jobs=None)
    try:
        assert dlg.windowTitle() == "Mission Control"
        dlg.show()
        app.processEvents()
    finally:
        dlg.close()
        dlg.deleteLater()
        app.processEvents()
