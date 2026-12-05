"""Crash containment: sanitized reports and grouped error memory."""

import json

from kairos import faults, learning


class _Engine:
    def __init__(self):
        self.recorded = []

    def record_error(self, context, error):
        self.recorded.append((context, str(error)))


def test_crash_report_is_sanitized(tmp_path):
    eng = _Engine()
    reporter = faults.CrashReporter(eng, directory=tmp_path)
    payload = reporter.report("ui.event", ValueError("token sk-1234567890123456"))
    assert payload["context"] == "ui.event"
    assert "sk-1234567890123456" not in json.dumps(payload)
    assert "[REDACTED]" in payload["traceback"] or "[REDACTED]" in payload["error"]
    assert eng.recorded and eng.recorded[0][0] == "ui.event"
    assert list(tmp_path.glob("*.json"))


def test_error_memory_groups_duplicates(tmp_path, monkeypatch):
    monkeypatch.setattr(learning, "DB_PATH", tmp_path / "learning.db")
    mem = learning.ErrorMemory()
    try:
        mem.record("chat", "same failure")
        mem.record("chat", "same failure")
        rows = mem.recent_errors(10)
        assert len(rows) == 1
        row = mem.conn.execute(
            "SELECT count, fingerprint FROM errors ORDER BY id DESC LIMIT 1").fetchone()
        assert row[0] == 2 and row[1]
    finally:
        mem.close()
