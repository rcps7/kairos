"""Idle self-healing with explicit approval.

The service never changes code automatically:

1. It waits until the engine is idle and the user has opted in.
2. It picks a grouped error and asks the configured LLM for a strict JSON
   proposal (diagnosis, edits, tests, risk, rollback).
3. It validates paths and writes the proposal to ``~/.kairos/self_heal``.
4. A GUI approval is required to apply. Code edits additionally require
   ``allow_code_patches``. Before applying, files are backed up; on a failed
   compile/evaluation the original files are restored.

Telegram only exposes status/config toggles, never code approval.
"""

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from kairos import safety, structured

logger = logging.getLogger(__name__)

DEFAULT_PROTECTED = [
    "kairos/config.py",
    "kairos/safety.py",
    "kairos/watchdog.py",
    "kairos/remote_api.py",
    "kairos/webhook.py",
    "kairos/release_signing.py",
    "kairos/updater.py",
    "kairos/secrets.py",
]
MAX_EDITS = 8
MAX_EDIT_CHARS = 30_000


def _now():
    return datetime.now(timezone.utc).isoformat()


class ProposalStore:
    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "proposals.json"
        self._lock = threading.Lock()

    def _load(self) -> list:
        try:
            if self.path.exists():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                return data if isinstance(data, list) else []
        except Exception:
            logger.exception("Could not read self-heal proposals.")
        return []

    def _save(self, items: list):
        safety.atomic_write_text(self.path, json.dumps(items, indent=2))

    def add(self, proposal: dict) -> dict:
        with self._lock:
            items = self._load()
            items.append(proposal)
            self._save(items)
        return proposal

    def list(self, limit: int = 50) -> list:
        with self._lock:
            return list(reversed(self._load()))[:max(1, int(limit))]

    def get(self, proposal_id: str):
        for p in self._load():
            if p.get("id") == proposal_id:
                return p
        return None

    def update(self, proposal_id: str, **changes):
        with self._lock:
            items = self._load()
            for p in items:
                if p.get("id") == proposal_id:
                    p.update(changes)
                    self._save(items)
                    return p
        return None

    def today_count(self) -> int:
        today = datetime.now(timezone.utc).date().isoformat()
        return sum(1 for p in self._load()
                   if str(p.get("created", "")).startswith(today))


class SelfHealService:
    def __init__(self, engine, root=None, directory=None, clock=time.time):
        self.engine = engine
        self.clock = clock
        self.root = Path(root) if root else Path(__file__).resolve().parent.parent
        self.root = self.root.resolve()
        if directory:
            self.directory = Path(directory)
        else:
            try:
                from kairos import config
                self.directory = Path(config.CONFIG_DIR) / "self_heal"
            except Exception:
                self.directory = Path.home() / ".kairos" / "self_heal"
        self.store = ProposalStore(self.directory)
        self._busy = threading.Lock()
        self.last_error = ""

    # -- config / status -------------------------------------------------
    def cfg(self) -> dict:
        return (((getattr(self.engine, "config", {}) or {}).get("agent", {}) or {})
                .get("self_heal", {}) or {})

    def enabled(self) -> bool:
        return bool(self.cfg().get("enabled", False))

    def status(self) -> dict:
        items = self.store.list(50)
        return {
            "enabled": self.enabled(),
            "busy": self._busy.locked(),
            "proposals": len(items),
            "pending": sum(1 for p in items if p.get("status") == "proposed"),
            "today": self.store.today_count(),
            "last_error": self.last_error,
            "idle": self.engine.is_idle(int(self.cfg().get("idle_minutes", 10) or 10)),
            "budget_used": self._budget_used(),
            "budget": int(self.cfg().get("daily_token_budget", 20000) or 0),
        }

    def _budget_used(self) -> int:
        try:
            return int(self.engine.usage_summary(1).get("total_tokens", 0) or 0)
        except Exception:
            return 0

    def _budget_exceeded(self) -> bool:
        budget = int(self.cfg().get("daily_token_budget", 0) or 0)
        return budget > 0 and self._budget_used() >= budget

    def _proposal_cap_reached(self) -> bool:
        cap = int(self.cfg().get("max_proposals_per_day", 3) or 0)
        return cap > 0 and self.store.today_count() >= cap

    # -- analysis --------------------------------------------------------
    def analyze(self, force: bool = False) -> dict:
        if not self.enabled():
            return {"ok": False, "error": "Self-healing is disabled."}
        if not self._busy.acquire(blocking=False):
            return {"ok": False, "error": "Self-healing is already running."}
        try:
            idle_minutes = int(self.cfg().get("idle_minutes", 10) or 10)
            if not force and not self.engine.is_idle(idle_minutes):
                return {"ok": False, "error": "KAIROS is busy; self-healing waits for idle."}
            if self._budget_exceeded():
                return {"ok": False, "error": "Daily self-heal token budget exhausted."}
            if self._proposal_cap_reached():
                return {"ok": False, "error": "Daily proposal limit reached."}
            group = self._next_error()
            if not group:
                return {"ok": False, "error": "No unhandled errors to analyse."}
            prompt = self._build_prompt(group)
            reply = self.engine.ask_llm(prompt, use_character=False)
            data = structured.extract_json(reply)
            if not isinstance(data, dict):
                raise ValueError("LLM did not return a JSON proposal object.")
            proposal = self._normalise(data, group)
            self._validate(proposal)
            self.store.add(proposal)
            try:
                self.engine.learning.mark_status(group.get("fingerprint"), "proposed")
            except Exception:
                pass
            self.last_error = ""
            return {"ok": True, "proposal": proposal}
        except Exception as exc:
            self.last_error = safety.redact_secrets(str(exc))[:500]
            logger.exception("Self-heal analysis failed.")
            return {"ok": False, "error": self.last_error}
        finally:
            self._busy.release()

    def maybe_run(self) -> dict:
        if not self.enabled():
            return {"ok": False, "error": "disabled"}
        if self._proposal_cap_reached() or self._budget_exceeded():
            return {"ok": False, "error": "limit"}
        return self.analyze()

    def _next_error(self):
        try:
            groups = self.engine.learning.groups(50)
        except Exception:
            groups = []
        for g in groups:
            if g.get("status") in ("proposed", "applied", "rejected", "fixed", "deferred"):
                continue
            return g
        return None

    def _build_prompt(self, group) -> str:
        context = group.get("context", "")
        error = group.get("error", "")
        excerpt = self._source_excerpt(context, error)
        return (
            "You are the self-repair module of the KAIROS desktop agent. Analyse one "
            "recurring error and return ONLY a strict JSON object, no markdown.\n\n"
            "Required JSON fields:\n"
            '  "diagnosis": short root cause,\n'
            '  "fix_type": "code" | "config" | "skill" | "dependency" | "environment",\n'
            '  "files": ["relative/path", ...],\n'
            '  "edits": [{"path": "relative/path", "old": "exact current text", '
            '"new": "replacement text"}],\n'
            '  "tests": ["pytest path", ...],\n'
            '  "risk": "low" | "medium" | "high",\n'
            '  "rollback": "how to undo",\n'
            '  "confidence": 0.0,\n'
            '  "estimated_tokens": 0\n\n'
            "Rules: prefer the smallest safe edit; never modify tests to hide failures; "
            "never touch secrets, release keys or user data; paths must stay inside the "
            "KAIROS install root. If no safe edit is possible, return an empty edits list "
            "and explain the limitation in diagnosis.\n\n"
            f"ERROR GROUP (count {group.get('count', 1)}):\n"
            f"context: {context}\n"
            f"error: {error}\n\n"
            + (f"RELEVANT SOURCE EXCERPT:\n{excerpt}\n\n" if excerpt else "")
        )

    def _inside_root(self, target: Path) -> bool:
        target = target.resolve()
        try:
            return target == self.root or target.is_relative_to(self.root)
        except AttributeError:
            return (str(target).lower().startswith(str(self.root).lower() + os.sep)
                    or target == self.root)

    def _source_excerpt(self, context: str, error: str) -> str:
        text = f"{context}\n{error}"
        match = re.search(r"(kairos[\\/][\w./\\-]+\.py)", text)
        if not match:
            return ""
        path = (self.root / match.group(1).replace("\\", "/")).resolve()
        try:
            if not self._inside_root(path) or not path.is_file():
                return ""
            return path.read_text(encoding="utf-8", errors="replace")[:6000]
        except Exception:
            return ""

    def _normalise(self, data: dict, group: dict) -> dict:
        pid = uuid.uuid4().hex[:12]
        edits = data.get("edits") or []
        if not isinstance(edits, list):
            edits = []
        clean = []
        for e in edits[:MAX_EDITS]:
            if not isinstance(e, dict):
                continue
            clean.append({
                "path": str(e.get("path") or "").replace("\\", "/").strip(),
                "old": str(e.get("old") or "")[:MAX_EDIT_CHARS],
                "new": str(e.get("new") or "")[:MAX_EDIT_CHARS],
            })
        return {
            "id": pid,
            "created": _now(),
            "status": "proposed",
            "fingerprint": group.get("fingerprint"),
            "context": str(group.get("context") or "")[:500],
            "error": str(group.get("error") or "")[:2000],
            "count": int(group.get("count", 1) or 1),
            "diagnosis": str(data.get("diagnosis") or "")[:2000],
            "fix_type": str(data.get("fix_type") or "code").lower(),
            "files": [str(f) for f in (data.get("files") or [])][:MAX_EDITS],
            "edits": clean,
            "tests": [str(t) for t in (data.get("tests") or [])][:10],
            "risk": str(data.get("risk") or "medium").lower(),
            "rollback": str(data.get("rollback") or "restore backup")[:1000],
            "confidence": float(data.get("confidence") or 0.0),
            "estimated_tokens": int(data.get("estimated_tokens") or 0),
            "result": "",
        }

    def _protected(self) -> set:
        paths = self.cfg().get("protected_paths") or DEFAULT_PROTECTED
        return {str(p).replace("\\", "/") for p in paths}

    def _validate(self, proposal: dict):
        if proposal["fix_type"] not in ("code", "config", "skill", "dependency",
                                        "environment"):
            raise ValueError("Invalid fix_type.")
        if proposal["fix_type"] == "code" and not proposal["edits"]:
            raise ValueError("Code proposal has no edits.")
        protected = self._protected()
        for e in proposal["edits"]:
            rel = e["path"]
            if not rel or rel.startswith("/") or ".." in Path(rel).parts:
                raise ValueError(f"Invalid path: {rel}")
            target = (self.root / rel).resolve()
            inside = self._inside_root(target)
            if not inside:
                raise ValueError(f"Path escapes install root: {rel}")
            try:
                rel_norm = target.relative_to(self.root).as_posix()
            except Exception:
                rel_norm = rel
            if rel_norm in protected or rel in protected:
                raise ValueError(f"Protected file requires manual review: {rel}")
            if not target.is_file():
                raise ValueError(f"Proposed file does not exist: {rel}")
            if not e["old"]:
                raise ValueError(f"Edit for {rel} has no 'old' text.")
            current = target.read_text(encoding="utf-8", errors="replace")
            if e["old"] not in current:
                raise ValueError(f"Edit context not found in {rel}.")
        if proposal["fix_type"] == "code" and not self.cfg().get("allow_code_patches", False):
            # Keep the proposal, but make the approval requirement explicit.
            proposal["requires_code_permission"] = True

    # -- approval / application -----------------------------------------
    def _code_allowed(self) -> bool:
        return bool(self.cfg().get("allow_code_patches", False))

    def apply(self, proposal_id: str, approved: bool = False) -> dict:
        if not approved:
            return {"ok": False, "error": "Explicit approval is required."}
        p = self.store.get(proposal_id)
        if not p:
            return {"ok": False, "error": "Proposal not found."}
        if p.get("status") != "proposed":
            return {"ok": False, "error": f"Proposal is {p.get('status')}."}
        if not self._busy.acquire(blocking=False):
            return {"ok": False, "error": "Self-healing is already running."}
        backup = self.directory / "backups" / p["id"]
        changed = []
        try:
            edits = p.get("edits") or []
            needs_code_permission = (p.get("fix_type") == "code"
                                     or any(str(e.get("path", "")).endswith(".py")
                                            for e in edits))
            if needs_code_permission and not self._code_allowed():
                return {"ok": False, "error": "Code patches are disabled by policy."}
            if not edits:
                return {"ok": False, "error": "Proposal has no applicable edits."}
            backup.mkdir(parents=True, exist_ok=True)
            for e in edits:
                target = (self.root / e["path"]).resolve()
                if not self._inside_root(target) or not target.is_file():
                    raise ValueError(f"Unsafe path: {e['path']}")
                dest = backup / e["path"]
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, dest)
                current = target.read_text(encoding="utf-8", errors="replace")
                if e["old"] not in current:
                    raise ValueError(f"Edit context changed: {e['path']}")
                updated = current.replace(e["old"], e["new"], 1)
                safety.atomic_write_text(target, updated)
                changed.append(target)
            check = self._run_checks(changed, p.get("tests") or [])
            if not check.get("ok"):
                self._restore(backup, p.get("edits") or [])
                self.store.update(p["id"], status="rolled_back",
                                  result=check.get("error", "checks failed"),
                                  finished=_now())
                return {"ok": False, "error": check.get("error"), "rolled_back": True}
            self.store.update(p["id"], status="applied", result=check.get("output", ""),
                              finished=_now())
            try:
                self.engine.learning.mark_status(p.get("fingerprint"), "fixed")
                self.engine.learning.add_lesson(
                    f"Self-repair {p['id']}: {p.get('diagnosis', '')[:500]}")
            except Exception:
                pass
            return {"ok": True, "proposal": self.store.get(p["id"]),
                    "output": check.get("output", "")}
        except Exception as exc:
            self._restore(backup, p.get("edits") or [])
            self.store.update(p["id"], status="failed",
                              result=safety.redact_secrets(str(exc))[:1000],
                              finished=_now())
            return {"ok": False, "error": safety.redact_secrets(str(exc))}
        finally:
            self._busy.release()

    def _restore(self, backup: Path, edits: list):
        for e in edits:
            src = backup / e["path"]
            dst = (self.root / e["path"]).resolve()
            try:
                if src.exists() and self._inside_root(dst):
                    shutil.copy2(src, dst)
            except Exception:
                logger.exception("Could not restore %s", e.get("path"))

    def _run_checks(self, changed: list, tests: list) -> dict:
        if not self.cfg().get("run_tests", True):
            return {"ok": True, "output": "checks disabled"}
        try:
            for path in changed:
                if path.suffix == ".py":
                    r = subprocess.run([sys.executable, "-m", "py_compile", str(path)],
                                       capture_output=True, text=True, timeout=60)
                    if r.returncode != 0:
                        return {"ok": False, "error": (r.stderr or "py_compile failed")[-2000:]}
            r = subprocess.run([sys.executable, "-m", "compileall", "-q", "kairos"],
                               cwd=str(self.root), capture_output=True, text=True,
                               timeout=180)
            if r.returncode != 0:
                return {"ok": False, "error": (r.stderr or "compileall failed")[-2000:]}
            r = subprocess.run([sys.executable, "-m", "kairos.evaluation"],
                               cwd=str(self.root), capture_output=True, text=True,
                               timeout=180)
            if r.returncode != 0:
                return {"ok": False, "error": (r.stdout + r.stderr)[-3000:]}
            for test in tests[:5]:
                test = str(test).strip()
                if test.lower().startswith("pytest "):
                    test = test[7:].strip()
                test_path = (self.root / test).resolve()
                if not self._inside_root(test_path) or not test_path.exists():
                    continue
                r = subprocess.run([sys.executable, "-m", "pytest", "-q", str(test_path)],
                                   cwd=str(self.root), capture_output=True, text=True,
                                   timeout=300)
                if r.returncode != 0:
                    return {"ok": False, "error": (r.stdout + r.stderr)[-3000:]}
            return {"ok": True, "output": "compile/tests passed"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def reject(self, proposal_id: str) -> dict:
        p = self.store.update(proposal_id, status="rejected", finished=_now())
        if p:
            try:
                self.engine.learning.mark_status(p.get("fingerprint"), "rejected")
            except Exception:
                pass
            return {"ok": True, "proposal": p}
        return {"ok": False, "error": "Proposal not found."}

    def defer(self, proposal_id: str) -> dict:
        p = self.store.update(proposal_id, status="deferred", finished=_now())
        return {"ok": True, "proposal": p} if p else {"ok": False, "error": "Proposal not found."}

    def rollback(self, proposal_id: str) -> dict:
        p = self.store.get(proposal_id)
        if not p:
            return {"ok": False, "error": "Proposal not found."}
        backup = self.directory / "backups" / p["id"]
        self._restore(backup, p.get("edits") or [])
        self.store.update(p["id"], status="rolled_back", finished=_now())
        return {"ok": True, "proposal": self.store.get(p["id"])}
