"""Durable job metadata for Mission Control and restart recovery.

The callables themselves stay in memory, but every queue transition is recorded
so a restarted process can show what was running/queued and mark it interrupted.
"""

import logging
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

DB_PATH = Path.home() / ".kairos" / "jobs.db"


def _now():
    return datetime.now(timezone.utc).isoformat()


class JobStore:
    def __init__(self, db_path=None):
        self.path = Path(db_path) if db_path else DB_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS jobs ("
                "id TEXT PRIMARY KEY, label TEXT, status TEXT, detail TEXT, "
                "created TEXT, updated TEXT, finished TEXT)")
            self.conn.commit()

    def upsert(self, job_id: str, label: str, status: str, detail: str = ""):
        now = _now()
        with self._lock:
            try:
                self.conn.execute(
                    "INSERT INTO jobs (id,label,status,detail,created,updated,finished) "
                    "VALUES (?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                    "label=excluded.label, status=excluded.status, "
                    "detail=excluded.detail, updated=excluded.updated, "
                    "finished=CASE WHEN excluded.status IN ('done','error','cancelled','interrupted') "
                    "THEN excluded.updated ELSE jobs.finished END",
                    (job_id, str(label or "")[:200], status, str(detail or "")[:1000],
                     now, now, None))
                self.conn.commit()
            except Exception:
                logger.exception("Failed to persist job %s", job_id)

    def set_status(self, job_id: str, status: str, detail: str = ""):
        self.upsert(job_id, self.get(job_id).get("label", "") if self.get(job_id) else "",
                    status, detail)

    def get(self, job_id: str):
        with self._lock:
            row = self.conn.execute(
                "SELECT id,label,status,detail,created,updated,finished FROM jobs "
                "WHERE id=?", (job_id,)).fetchone()
        return self._row(row) if row else None

    @staticmethod
    def _row(row):
        return {"id": row[0], "label": row[1], "status": row[2], "detail": row[3],
                "created": row[4], "updated": row[5], "finished": row[6]}

    def list(self, limit: int = 100) -> list:
        with self._lock:
            rows = self.conn.execute(
                "SELECT id,label,status,detail,created,updated,finished FROM jobs "
                "ORDER BY created DESC LIMIT ?", (max(1, int(limit)),)).fetchall()
        return [self._row(r) for r in rows]

    def mark_interrupted(self) -> int:
        now = _now()
        with self._lock:
            cur = self.conn.execute(
                "UPDATE jobs SET status='interrupted', updated=?, finished=? "
                "WHERE status IN ('queued','running','cancelling')", (now, now))
            self.conn.commit()
            return cur.rowcount or 0

    def clear_finished(self):
        with self._lock:
            self.conn.execute(
                "DELETE FROM jobs WHERE status IN ('done','error','cancelled','interrupted')")
            self.conn.commit()

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass
