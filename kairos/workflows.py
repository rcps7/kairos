"""Durable workflows: triggers, conditions, actions, approvals and run history.

Triggers: schedule, webhook, file, email and git.
Actions: agent/ask, skill, notify and artifact.
Workflows are stored in SQLite; runs are durable and may wait for approval.
"""

import json
import logging
import re
import sqlite3
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

DB_PATH = Path.home() / ".kairos" / "workflows.db"
TRIGGERS = {"schedule", "webhook", "file", "email", "git", "manual"}


def _now():
    return datetime.now(timezone.utc).isoformat()


class WorkflowStore:
    def __init__(self, db_path=None):
        self.path = Path(db_path) if db_path else DB_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS workflows ("
                "id TEXT PRIMARY KEY, name TEXT, enabled INTEGER, trigger_type TEXT, "
                "trigger_config TEXT, condition TEXT, actions TEXT, "
                "require_approval INTEGER, created TEXT, updated TEXT, last_run TEXT)")
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS runs ("
                "id TEXT PRIMARY KEY, workflow_id TEXT, status TEXT, trigger TEXT, "
                "payload TEXT, output TEXT, error TEXT, started TEXT, finished TEXT)")
            self.conn.commit()

    @staticmethod
    def _workflow(row):
        return {"id": row[0], "name": row[1], "enabled": bool(row[2]),
                "trigger_type": row[3], "trigger": json.loads(row[4] or "{}"),
                "condition": json.loads(row[5] or "{}"),
                "actions": json.loads(row[6] or "[]"),
                "require_approval": bool(row[7]), "created": row[8],
                "updated": row[9], "last_run": row[10]}

    @staticmethod
    def _run(row):
        return {"id": row[0], "workflow_id": row[1], "status": row[2],
                "trigger": row[3], "payload": json.loads(row[4] or "{}"),
                "output": row[5], "error": row[6], "started": row[7],
                "finished": row[8]}

    def add(self, name, trigger_type, trigger=None, condition=None, actions=None,
            require_approval=False, enabled=True) -> dict:
        wid = uuid.uuid4().hex[:12]
        now = _now()
        with self._lock:
            self.conn.execute(
                "INSERT INTO workflows (id,name,enabled,trigger_type,trigger_config,"
                "condition,actions,require_approval,created,updated,last_run) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,NULL)",
                (wid, name, 1 if enabled else 0, trigger_type,
                 json.dumps(trigger or {}), json.dumps(condition or {}),
                 json.dumps(actions or []), 1 if require_approval else 0, now, now))
            self.conn.commit()
        return self.get(wid)

    def update(self, wid, **changes) -> dict:
        w = self.get(wid)
        if not w:
            return {}
        fields = {
            "name": changes.get("name", w["name"]),
            "enabled": 1 if changes.get("enabled", w["enabled"]) else 0,
            "trigger_type": changes.get("trigger_type", w["trigger_type"]),
            "trigger_config": json.dumps(changes.get("trigger", w["trigger"])),
            "condition": json.dumps(changes.get("condition", w["condition"])),
            "actions": json.dumps(changes.get("actions", w["actions"])),
            "require_approval": 1 if changes.get("require_approval",
                                                  w["require_approval"]) else 0,
            "updated": _now(),
        }
        with self._lock:
            self.conn.execute(
                "UPDATE workflows SET name=?,enabled=?,trigger_type=?,trigger_config=?,"
                "condition=?,actions=?,require_approval=?,updated=? WHERE id=?",
                (fields["name"], fields["enabled"], fields["trigger_type"],
                 fields["trigger_config"], fields["condition"], fields["actions"],
                 fields["require_approval"], fields["updated"], wid))
            self.conn.commit()
        return self.get(wid)

    def get(self, wid):
        with self._lock:
            row = self.conn.execute(
                "SELECT id,name,enabled,trigger_type,trigger_config,condition,actions,"
                "require_approval,created,updated,last_run FROM workflows WHERE id=?",
                (wid,)).fetchone()
        return self._workflow(row) if row else None

    def list(self, limit=100) -> list:
        with self._lock:
            rows = self.conn.execute(
                "SELECT id,name,enabled,trigger_type,trigger_config,condition,actions,"
                "require_approval,created,updated,last_run FROM workflows "
                "ORDER BY created DESC LIMIT ?", (max(1, int(limit)),)).fetchall()
        return [self._workflow(r) for r in rows]

    def delete(self, wid) -> bool:
        with self._lock:
            cur = self.conn.execute("DELETE FROM workflows WHERE id=?", (wid,))
            self.conn.execute("DELETE FROM runs WHERE workflow_id=?", (wid,))
            self.conn.commit()
            return bool(cur.rowcount)

    def mark_run(self, wid, when=None):
        with self._lock:
            self.conn.execute("UPDATE workflows SET last_run=? WHERE id=?",
                              (when or _now(), wid))
            self.conn.commit()

    def add_run(self, wid, status, trigger="manual", payload=None) -> dict:
        rid = uuid.uuid4().hex[:12]
        with self._lock:
            self.conn.execute(
                "INSERT INTO runs (id,workflow_id,status,trigger,payload,output,error,"
                "started,finished) VALUES (?,?,?,?,?,NULL,NULL,?,NULL)",
                (rid, wid, status, trigger, json.dumps(payload or {}), _now()))
            self.conn.commit()
        return self.get_run(rid)

    def finish_run(self, rid, status, output="", error=""):
        with self._lock:
            self.conn.execute(
                "UPDATE runs SET status=?,output=?,error=?,finished=? WHERE id=?",
                (status, str(output)[:20000], str(error)[:4000], _now(), rid))
            self.conn.commit()

    def get_run(self, rid):
        with self._lock:
            row = self.conn.execute(
                "SELECT id,workflow_id,status,trigger,payload,output,error,started,"
                "finished FROM runs WHERE id=?", (rid,)).fetchone()
        return self._run(row) if row else None

    def runs(self, limit=50, status=None) -> list:
        query = ("SELECT id,workflow_id,status,trigger,payload,output,error,started,"
                 "finished FROM runs")
        params = []
        if status:
            query += " WHERE status=?"
            params.append(status)
        query += " ORDER BY started DESC LIMIT ?"
        params.append(max(1, int(limit)))
        with self._lock:
            rows = self.conn.execute(query, params).fetchall()
        return [self._run(r) for r in rows]

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass


class WorkflowEngine:
    def __init__(self, engine, store=None, poll_seconds=5):
        self.engine = engine
        self.store = store or WorkflowStore()
        self.poll_seconds = max(1, int(poll_seconds))
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._file_state = {}
        self._email_state = {}
        self._git_state = {}
        self.last_error = ""

    # -- lifecycle ------------------------------------------------------
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="kairos-workflows")
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                logger.exception("Workflow tick failed")
            self._stop.wait(self.poll_seconds)

    # -- CRUD -----------------------------------------------------------
    def add(self, name, trigger_type, trigger=None, condition=None, actions=None,
            require_approval=False, enabled=True):
        if trigger_type not in TRIGGERS:
            raise ValueError(f"Unknown trigger type '{trigger_type}'.")
        if not isinstance(actions, list) or not actions:
            raise ValueError("A workflow needs at least one action.")
        return self.store.add(name, trigger_type, trigger, condition, actions,
                              require_approval, enabled)

    def update(self, wid, **changes):
        return self.store.update(wid, **changes)

    def list(self, limit=100):
        return self.store.list(limit)

    def delete(self, wid):
        return self.store.delete(wid)

    def runs(self, limit=50, status=None):
        return self.store.runs(limit, status)

    # -- conditions / templating ---------------------------------------
    @staticmethod
    def _text(payload):
        try:
            return json.dumps(payload or {}, ensure_ascii=False)
        except Exception:
            return str(payload)

    def _condition_ok(self, condition, payload) -> bool:
        condition = condition or {}
        text = self._text(payload)
        try:
            if condition.get("contains"):
                vals = condition["contains"]
                vals = [vals] if isinstance(vals, str) else list(vals)
                if not all(str(v) in text for v in vals):
                    return False
            if condition.get("not_contains"):
                vals = condition["not_contains"]
                vals = [vals] if isinstance(vals, str) else list(vals)
                if any(str(v) in text for v in vals):
                    return False
            if condition.get("equals"):
                key, value = next(iter(condition["equals"].items()))
                if str(payload.get(key)) != str(value):
                    return False
            if condition.get("regex") and not re.search(condition["regex"], text, re.I):
                return False
            if condition.get("min_length") and len(text) < int(condition["min_length"]):
                return False
        except Exception as exc:
            logger.warning("Workflow condition failed: %s", exc)
            return False
        return True

    @staticmethod
    def _render(text, payload, context=None) -> str:
        context = context or {}
        vals = {"payload": WorkflowEngine._text(payload),
                "trigger": context.get("trigger", ""),
                "workflow": context.get("workflow", ""),
                "output": context.get("output", "")}
        out = str(text or "")
        for key, value in vals.items():
            out = out.replace("{" + key + "}", str(value))
        return out

    # -- execution ------------------------------------------------------
    def run(self, workflow, trigger="manual", payload=None, approved=False,
            run_id=None):
        wid = workflow["id"]
        payload = payload or {}
        if not workflow.get("enabled", True) and trigger != "manual":
            return {"ok": False, "error": "Workflow is disabled."}
        if not approved and workflow.get("require_approval"):
            rec = self.store.add_run(wid, "pending_approval", trigger, payload)
            return {"ok": True, "run": rec, "pending_approval": True}
        rec = self.store.get_run(run_id) if run_id else None
        if rec is None:
            rec = self.store.add_run(wid, "running", trigger, payload)
        else:
            rec = self.store.get_run(run_id)
        if not self._condition_ok(workflow.get("condition"), payload):
            self.store.finish_run(rec["id"], "skipped", "", "condition not met")
            return {"ok": True, "run": self.store.get_run(rec["id"]), "skipped": True}
        outputs = []
        status, error = "done", ""
        try:
            for action in workflow.get("actions") or []:
                outputs.append(self._execute_action(action, payload, workflow,
                                                    previous="\n\n".join(outputs)))
        except Exception as exc:
            status, error = "error", str(exc)
            logger.exception("Workflow '%s' failed.", workflow.get("name"))
        output = "\n\n".join(str(x) for x in outputs if x)
        self.store.finish_run(rec["id"], status, output, error)
        self.store.mark_run(wid)
        try:
            self.engine.notify_webhook("workflow.run", {
                "workflow": workflow.get("name"), "status": status,
                "run_id": rec["id"]})
        except Exception:
            pass
        return {"ok": status == "done", "run": self.store.get_run(rec["id"]),
                "status": status, "error": error}

    def _execute_action(self, action, payload, workflow, previous=""):
        kind = str((action or {}).get("type") or "ask").lower()
        ctx = {"trigger": "workflow", "workflow": workflow.get("name", ""),
               "output": previous}
        if kind in ("ask", "agent"):
            prompt = self._render(action.get("prompt") or self._text(payload),
                                  payload, ctx)
            mode = str(action.get("mode") or "").lower()
            if mode in ("plan", "execute"):
                result = self.engine.run_agent(prompt, mode=mode)
                return result.get("text", str(result))
            return str(self.engine.chat(prompt))
        if kind == "skill":
            name = self._render(action.get("name") or "", payload, ctx)
            args = action.get("args") or {}
            return str(self.engine.run_skill(name, **args))
        if kind == "notify":
            message = self._render(action.get("message") or "{payload}", payload, ctx)
            self._notify(message)
            return f"notified: {message[:500]}"
        if kind == "artifact":
            name = self._render(action.get("name") or "workflow-output.md", payload, ctx)
            content = self._render(action.get("content") or "{payload}", payload, ctx)
            return "artifact: " + str(self.engine.write_document(name, content))
        if kind == "webhook":
            self.engine.notify_webhook(action.get("event") or "workflow", payload)
            return "webhook sent"
        raise ValueError(f"Unknown workflow action '{kind}'.")

    def _notify(self, text):
        try:
            self.engine.notify_webhook("workflow.notify", {"text": text[:3000]})
        except Exception:
            pass
        try:
            tg = getattr(self.engine, "telegram", None)
            if tg and tg.running and getattr(self.engine, "_loop", None):
                import asyncio
                asyncio.run_coroutine_threadsafe(
                    tg.notify_task("Workflow", text), self.engine._loop)
        except Exception:
            pass

    def handle_event(self, trigger_type, key, payload):
        """Called by webhooks or external pollers."""
        out = []
        for w in self.store.list(500):
            if not w.get("enabled") or w.get("trigger_type") != trigger_type:
                continue
            cfg = w.get("trigger") or {}
            expected = cfg.get("hook") or cfg.get("name")
            if trigger_type == "webhook" and expected and str(expected) != str(key):
                continue
            out.append(self.run(w, trigger=f"{trigger_type}:{key}", payload=payload))
        return out

    def approve(self, run_id):
        rec = self.store.get_run(run_id)
        if not rec or rec.get("status") != "pending_approval":
            return {"ok": False, "error": "Run is not pending approval."}
        workflow = self.store.get(rec["workflow_id"])
        if not workflow:
            return {"ok": False, "error": "Workflow not found."}
        return self.run(workflow, trigger=rec.get("trigger", "manual"),
                        payload=rec.get("payload") or {}, approved=True,
                        run_id=run_id)

    def reject(self, run_id):
        rec = self.store.get_run(run_id)
        if not rec or rec.get("status") != "pending_approval":
            return {"ok": False, "error": "Run is not pending approval."}
        self.store.finish_run(run_id, "rejected", "", "rejected by user")
        return {"ok": True, "run": self.store.get_run(run_id)}

    # -- triggers -------------------------------------------------------
    def tick(self, now=None):
        now = time.time() if now is None else now
        for w in self.store.list(500):
            if not w.get("enabled"):
                continue
            try:
                if w["trigger_type"] == "schedule":
                    self._tick_schedule(w, now)
                elif w["trigger_type"] == "file":
                    self._tick_file(w)
                elif w["trigger_type"] == "email":
                    self._tick_email(w)
                elif w["trigger_type"] == "git":
                    self._tick_git(w)
            except Exception:
                logger.exception("Workflow trigger '%s' failed.", w.get("name"))

    def _tick_schedule(self, w, now):
        cfg = w.get("trigger") or {}
        interval = max(10, int(cfg.get("interval_seconds", 3600) or 3600))
        hour = cfg.get("hour")
        last = w.get("last_run")
        now_dt = datetime.fromtimestamp(now).astimezone()
        if hour is not None:
            try:
                if now_dt.hour < int(hour):
                    return
            except Exception:
                pass
        if last:
            try:
                last_dt = datetime.fromisoformat(last)
                if last_dt.tzinfo is None:
                    last_dt = last_dt.replace(tzinfo=timezone.utc)
                if hour is not None and last_dt.astimezone(now_dt.tzinfo).date() == now_dt.date():
                    return
                if now - last_dt.timestamp() < interval:
                    return
            except Exception:
                pass
        self.run(w, trigger="schedule", payload={"schedule": w.get("name")})

    def _tick_file(self, w):
        cfg = w.get("trigger") or {}
        path = Path(cfg.get("path") or ".")
        pattern = cfg.get("pattern") or "*"
        try:
            files = list(path.rglob(pattern)) if cfg.get("recursive") else list(path.glob(pattern))
            state = {str(p): (p.stat().st_mtime_ns, p.stat().st_size)
                     for p in files if p.is_file()}
        except Exception:
            return
        previous = self._file_state.get(w["id"])
        self._file_state[w["id"]] = state
        if previous is not None and state != previous:
            changed = [p for p, m in state.items() if previous.get(p) != m]
            self.run(w, trigger="file", payload={"path": cfg.get("path"),
                                                  "changed": changed[:50]})

    def _tick_email(self, w):
        try:
            messages = self.engine.email.read_mail(limit=1)
        except Exception:
            return
        if not messages:
            return
        msg = messages[0]
        key = f"{msg.get('from')}|{msg.get('subject')}|{msg.get('date')}"
        previous = self._email_state.get(w["id"])
        self._email_state[w["id"]] = key
        if previous is not None and key != previous:
            self.run(w, trigger="email", payload=msg)

    def _tick_git(self, w):
        cfg = w.get("trigger") or {}
        repo = cfg.get("repo") or (self.engine.config.get("git", {}) or {}).get("repo_root")
        if not repo:
            return
        try:
            r = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                               capture_output=True, text=True, timeout=15)
            head = (r.stdout or "").strip()
        except Exception:
            return
        previous = self._git_state.get(w["id"])
        self._git_state[w["id"]] = head
        if previous is not None and head and head != previous:
            self.run(w, trigger="git", payload={"repo": repo, "head": head})

    # -- proactivity ----------------------------------------------------
    def ensure_daily_briefing(self, hour=8):
        existing = next((w for w in self.store.list(500)
                         if w.get("name") == "Daily briefing"), None)
        trigger = {"interval_seconds": 86400, "hour": max(0, min(23, int(hour)))}
        actions = [
            {"type": "agent",
             "prompt": "Produce a concise daily briefing for the user: important "
                       "calendar items, recent tasks, pending approvals and anything "
                       "that needs attention. Be factual and brief."},
            {"type": "notify", "message": "{output}"},
        ]
        if existing:
            return self.update(existing["id"], enabled=True, trigger=trigger,
                               actions=actions)
        return self.add("Daily briefing", "schedule", trigger=trigger,
                        actions=actions, require_approval=False, enabled=True)
