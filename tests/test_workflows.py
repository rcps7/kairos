"""Durable workflows: triggers, conditions, actions, approvals and history."""

import os
import subprocess
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kairos.workflows import WorkflowEngine, WorkflowStore


class _Email:
    def __init__(self):
        self.msg = None
    def read_mail(self, limit=1):
        return [self.msg] if self.msg else []


class _Engine:
    def __init__(self):
        self.email = _Email()
        self.notified = []
        self.ran = []
    def chat(self, prompt, **kw):
        self.ran.append(("chat", prompt))
        return f"answer:{prompt}"
    def run_agent(self, prompt, mode=None, **kw):
        self.ran.append(("agent", prompt, mode))
        return {"text": f"executed:{prompt}"}
    def run_skill(self, name, **kw):
        self.ran.append(("skill", name))
        return f"skill:{name}"
    def write_document(self, name, content, fmt=None):
        self.ran.append(("artifact", name, content))
        return f"/tmp/{name}"
    def notify_webhook(self, event, data=None):
        self.notified.append((event, data))
    telegram = None
    _loop = None


def _store(tmp_path):
    return WorkflowStore(tmp_path / "workflows.db")


def test_store_crud(tmp_path):
    store = _store(tmp_path)
    try:
        w = store.add("Daily", "schedule", trigger={"interval_seconds": 60},
                      actions=[{"type": "ask", "prompt": "hi"}])
        assert store.get(w["id"])["name"] == "Daily"
        store.update(w["id"], enabled=False)
        assert store.get(w["id"])["enabled"] is False
        assert store.list()
        assert store.delete(w["id"]) is True
    finally:
        store.close()


def test_condition_and_actions(tmp_path):
    eng = _Engine()
    wf = WorkflowEngine(eng, _store(tmp_path))
    w = wf.add("Conditional", "webhook", trigger={"hook": "build"},
               condition={"contains": "ok"},
               actions=[{"type": "ask", "prompt": "Got {payload}"}])
    out = wf.handle_event("webhook", "build", {"status": "ok"})
    assert out[0]["ok"] is True
    assert "Got" in eng.ran[0][1]
    assert wf.runs(10)[0]["status"] == "done"

    w2 = wf.add("Skip", "webhook", condition={"contains": "never"},
                actions=[{"type": "ask", "prompt": "x"}])
    out = wf.handle_event("webhook", "skip", {"status": "ok"})
    assert out and out[0].get("skipped")


def test_acceptance_approval_flow(tmp_path):
    eng = _Engine()
    wf = WorkflowEngine(eng, _store(tmp_path))
    w = wf.add("Approval", "manual", actions=[{"type": "ask", "prompt": "do"}],
               require_approval=True)
    pending = wf.run(w, trigger="manual", payload={})
    assert pending["pending_approval"] is True
    rid = pending["run"]["id"]
    assert wf.runs(10, "pending_approval")[0]["id"] == rid
    done = wf.approve(rid)
    assert done["ok"] is True and done["run"]["status"] == "done"

    w2 = wf.add("Reject", "manual", actions=[{"type": "ask", "prompt": "do"}],
                require_approval=True)
    r2 = wf.run(w2, trigger="manual", payload={})["run"]["id"]
    assert wf.reject(r2)["ok"] is True
    assert wf.store.get_run(r2)["status"] == "rejected"


def test_file_trigger(tmp_path):
    eng = _Engine()
    wf = WorkflowEngine(eng, _store(tmp_path))
    p = tmp_path / "watched.txt"
    p.write_text("one", encoding="utf-8")
    w = wf.add("File", "file", trigger={"path": str(tmp_path), "pattern": "*.txt"},
               actions=[{"type": "notify", "message": "changed"}])
    wf.tick()
    time.sleep(0.02)
    p.write_text("two-two", encoding="utf-8")
    wf.tick()
    assert any(r["trigger"].startswith("file") for r in wf.runs(10))


def test_email_and_git_triggers(tmp_path):
    eng = _Engine()
    wf = WorkflowEngine(eng, _store(tmp_path))
    wf.add("Email", "email", actions=[{"type": "ask", "prompt": "{payload}"}])
    eng.email.msg = {"from": "a@b", "subject": "old", "date": "yesterday",
                     "body": "x"}
    wf.tick()  # establishes baseline
    eng.email.msg = {"from": "a@b", "subject": "new", "date": "today", "body": "x"}
    wf.tick()
    assert any(r["trigger"].startswith("email") for r in wf.runs(10))

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "a@b"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "A"], cwd=repo, check=True)
    (repo / "f.txt").write_text("1", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "one"], cwd=repo, check=True)
    wf.add("Git", "git", trigger={"repo": str(repo)},
           actions=[{"type": "notify", "message": "commit"}])
    wf.tick()
    (repo / "f.txt").write_text("2", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "two"], cwd=repo, check=True)
    wf.tick()
    assert any(r["trigger"].startswith("git") for r in wf.runs(20))


def test_daily_briefing_installed(tmp_path):
    eng = _Engine()
    wf = WorkflowEngine(eng, _store(tmp_path))
    w = wf.ensure_daily_briefing(8)
    assert w["name"] == "Daily briefing"
    assert w["trigger_type"] == "schedule"


def test_workflow_dialog_constructs():
    try:
        from PySide6.QtWidgets import QApplication
        from kairos.gui.dialogs import WorkflowDialog
    except ImportError:
        return
    class E(_Engine):
        def list_workflows(self, limit=100):
            return []
        def workflow_runs(self, limit=50, status=None):
            return []
    app = QApplication.instance() or QApplication([])
    dlg = WorkflowDialog(E())
    try:
        assert dlg.windowTitle() == "Workflows & Proactivity"
        dlg.show()
        app.processEvents()
    finally:
        dlg.close()
        dlg.deleteLater()
        app.processEvents()

