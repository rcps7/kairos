"""Persistent conversation history for multi-turn chat.

The GUI, Telegram and remote clients can share one engine without sharing one
chat transcript: :meth:`ConversationStore.for_channel` maps a stable channel key
(for example ``telegram:12345``) to its own conversation.
"""

import logging
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from kairos import safety

logger = logging.getLogger(__name__)

DEFAULT_DB = Path.home() / ".kairos" / "conversations.db"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ConversationStore:
    def __init__(self, db_path=None, max_turns: int = 20, max_chars: int = 6000):
        self.path = Path(db_path) if db_path else DEFAULT_DB
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_turns = max(1, int(max_turns or 20))
        self.max_chars = max(500, int(max_chars or 6000))
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._lock = threading.Lock()
        self._init_schema()
        try:
            safety.restrict_file(self.path)
        except Exception:
            pass

    def _init_schema(self):
        with self._lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS conversations ("
                "id TEXT PRIMARY KEY, title TEXT, created_at TEXT, updated_at TEXT, "
                "summary TEXT)")
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS messages ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id TEXT, "
                "role TEXT, content TEXT, created_at TEXT)")
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS channels ("
                "key TEXT PRIMARY KEY, conversation_id TEXT, updated_at TEXT)")
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_conversation "
                "ON messages(conversation_id, id)")
            cols = {r[1] for r in self.conn.execute(
                "PRAGMA table_info(conversations)").fetchall()}
            if "summary" not in cols:
                self.conn.execute("ALTER TABLE conversations ADD COLUMN summary TEXT")
            self.conn.commit()

    # -- conversations ---------------------------------------------------
    def create(self, title: str = "New session") -> str:
        cid = uuid.uuid4().hex
        now = _now()
        with self._lock:
            self.conn.execute(
                "INSERT INTO conversations (id, title, created_at, updated_at) "
                "VALUES (?,?,?,?)", (cid, (title or "New session")[:120], now, now))
            self.conn.commit()
        return cid

    def latest(self):
        with self._lock:
            row = self.conn.execute(
                "SELECT id FROM conversations ORDER BY updated_at DESC, rowid DESC LIMIT 1"
            ).fetchone()
        return row[0] if row else None

    def get(self, conversation_id: str):
        with self._lock:
            row = self.conn.execute(
                "SELECT id, title, created_at, updated_at FROM conversations WHERE id=?",
                (conversation_id,)).fetchone()
        if not row:
            return None
        return {"id": row[0], "title": row[1], "created_at": row[2],
                "updated_at": row[3]}

    def list(self, limit: int = 50) -> list:
        with self._lock:
            rows = self.conn.execute(
                "SELECT id, title, created_at, updated_at FROM conversations "
                "ORDER BY updated_at DESC, rowid DESC LIMIT ?", (max(1, int(limit)),)
            ).fetchall()
        return [{"id": r[0], "title": r[1], "created_at": r[2],
                 "updated_at": r[3]} for r in rows]

    def set_title(self, conversation_id: str, title: str):
        with self._lock:
            self.conn.execute("UPDATE conversations SET title=? WHERE id=?",
                              ((title or "")[:120], conversation_id))
            self.conn.commit()

    def delete(self, conversation_id: str):
        with self._lock:
            self.conn.execute("DELETE FROM messages WHERE conversation_id=?",
                              (conversation_id,))
            self.conn.execute("DELETE FROM channels WHERE conversation_id=?",
                              (conversation_id,))
            self.conn.execute("DELETE FROM conversations WHERE id=?", (conversation_id,))
            self.conn.commit()

    # -- messages --------------------------------------------------------
    def append(self, conversation_id: str, role: str, content: str,
               attachments=None) -> bool:
        if not conversation_id:
            return False
        text = str(content or "")
        if role == "user" and attachments:
            text += "\n[Attachments: " + ", ".join(str(a) for a in attachments) + "]"
        now = _now()
        with self._lock:
            try:
                if not self.conn.execute(
                        "SELECT 1 FROM conversations WHERE id=?",
                        (conversation_id,)).fetchone():
                    self.conn.execute(
                        "INSERT INTO conversations (id, title, created_at, updated_at) "
                        "VALUES (?,?,?,?)",
                        (conversation_id, (text[:60] or "New session"), now, now))
                self.conn.execute(
                    "INSERT INTO messages (conversation_id, role, content, created_at) "
                    "VALUES (?,?,?,?)", (conversation_id, role, text[:200000], now))
                title = text.strip().splitlines()[0][:80] if role == "user" else None
                if title:
                    self.conn.execute(
                        "UPDATE conversations SET updated_at=?, "
                        "title=CASE WHEN title='New session' OR title='' THEN ? ELSE title END "
                        "WHERE id=?", (now, title, conversation_id))
                else:
                    self.conn.execute(
                        "UPDATE conversations SET updated_at=? WHERE id=?",
                        (now, conversation_id))
                self.conn.commit()
                return True
            except Exception:
                logger.exception("Failed to append conversation message")
                return False

    def messages(self, conversation_id: str, limit: int = 50) -> list:
        with self._lock:
            rows = self.conn.execute(
                "SELECT role, content, created_at FROM ("
                "SELECT role, content, created_at, id FROM messages "
                "WHERE conversation_id=? ORDER BY id DESC LIMIT ?) ORDER BY id ASC",
                (conversation_id, max(1, int(limit)))).fetchall()
        return [{"role": r[0], "content": r[1], "created_at": r[2]} for r in rows]

    def needs_summary(self, conversation_id: str) -> bool:
        if not conversation_id:
            return False
        with self._lock:
            count, chars = self.conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(LENGTH(content)), 0) FROM messages "
                "WHERE conversation_id=?", (conversation_id,)).fetchone()
        return int(count or 0) > self.max_turns * 2 or int(chars or 0) > self.max_chars

    def compact(self, conversation_id: str, summarize_fn, keep_messages: int = 12):
        """Summarise older turns and keep the recent tail verbatim."""
        if not conversation_id or not callable(summarize_fn):
            return ""
        keep = max(4, int(keep_messages))
        with self._lock:
            rows = self.conn.execute(
                "SELECT id, role, content FROM messages WHERE conversation_id=? "
                "ORDER BY id ASC", (conversation_id,)).fetchall()
        if len(rows) <= keep:
            return ""
        old = rows[:-keep]
        transcript = "\n".join(
            f"{'USER' if role == 'user' else 'ASSISTANT'}: {str(content)[:1200]}"
            for _mid, role, content in old)
        summary = str(summarize_fn(transcript) or "").strip()
        if not summary:
            return ""
        with self._lock:
            self.conn.execute(
                "UPDATE conversations SET summary=? WHERE id=?",
                (summary[:4000], conversation_id))
            self.conn.execute(
                "DELETE FROM messages WHERE id IN (%s)" %
                ",".join("?" for _ in old), [r[0] for r in old])
            self.conn.commit()
        return summary

    def context_text(self, conversation_id: str, max_turns: int = None,
                     max_chars: int = None) -> str:
        """Return a compact chronological transcript for prompt injection."""
        if not conversation_id:
            return ""
        max_turns = max(1, int(max_turns or self.max_turns))
        max_chars = max(500, int(max_chars or self.max_chars))
        with self._lock:
            summary_row = self.conn.execute(
                "SELECT summary FROM conversations WHERE id=?",
                (conversation_id,)).fetchone()
            rows = self.conn.execute(
                "SELECT role, content FROM messages WHERE conversation_id=? "
                "ORDER BY id DESC LIMIT ?", (conversation_id, max_turns * 2)
            ).fetchall()
        lines = []
        used = 0
        summary = str(summary_row[0] or "").strip() if summary_row else ""
        if summary:
            line = f"SUMMARY OF EARLIER CONVERSATION: {summary[:2000]}"
            lines.append(line)
            used += len(line) + 1
        for role, content in rows:  # newest first
            text = str(content or "").strip()
            if not text:
                continue
            label = "USER" if role == "user" else "ASSISTANT" if role == "assistant" else role.upper()
            line = f"{label}: {text[:1500]}"
            if used + len(line) + 1 > max_chars:
                break
            lines.append(line)
            used += len(line) + 1
        # The summary line is already oldest-first; reverse only the recent rows.
        if summary:
            head = lines[:1]
            tail = list(reversed(lines[1:]))
            return "\n".join(head + tail)
        return "\n".join(reversed(lines))

    def forget_all(self):
        with self._lock:
            self.conn.execute("DELETE FROM messages")
            self.conn.execute("DELETE FROM channels")
            self.conn.execute("DELETE FROM conversations")
            self.conn.commit()

    # -- channels --------------------------------------------------------
    def for_channel(self, key: str, title: str = None) -> str:
        key = str(key or "").strip()
        if not key:
            return self.create(title or "Channel session")
        with self._lock:
            row = self.conn.execute(
                "SELECT conversation_id FROM channels WHERE key=?", (key,)).fetchone()
        if row and self.get(row[0]):
            return row[0]
        cid = self.create(title or f"Session {key}")
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO channels (key, conversation_id, updated_at) "
                "VALUES (?,?,?)", (key, cid, _now()))
            self.conn.commit()
        return cid

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass
