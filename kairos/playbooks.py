"""Reusable plans ("playbooks") distilled from successful executions."""

import json
import logging
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from kairos import safety

logger = logging.getLogger(__name__)

DB_PATH = Path.home() / ".kairos" / "playbooks.json"


class PlaybookStore:
    def __init__(self, path=None):
        self.path = Path(path) if path else DB_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _load(self) -> list:
        try:
            if self.path.exists():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return data
        except Exception:
            logger.exception("Could not read playbooks.")
        return []

    def _save(self, items: list):
        safety.atomic_write_text(self.path, json.dumps(items, indent=2))

    def save(self, goal: str, steps: list, name: str = None,
             source_plan_id: str = None) -> dict:
        item = {
            "id": uuid.uuid4().hex[:12],
            "name": (name or goal or "Playbook")[:120],
            "goal": str(goal or "")[:2000],
            "steps": [str(s)[:500] for s in (steps or []) if str(s).strip()][:30],
            "source_plan_id": source_plan_id,
            "created": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            items = self._load()
            items.append(item)
            self._save(items)
        return item

    def list(self, limit: int = 100) -> list:
        with self._lock:
            return list(reversed(self._load()))[:max(1, int(limit))]

    def get(self, identifier: str):
        ident = str(identifier or "").lower()
        for p in self._load():
            if p.get("id") == ident or str(p.get("name", "")).lower() == ident:
                return p
        return None

    def delete(self, identifier: str) -> bool:
        ident = str(identifier or "").lower()
        with self._lock:
            items = self._load()
            kept = [p for p in items
                    if p.get("id") != ident and str(p.get("name", "")).lower() != ident]
            if len(kept) == len(items):
                return False
            self._save(kept)
            return True
