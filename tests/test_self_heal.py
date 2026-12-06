"""Idle self-healing: proposal, approval, apply and rollback."""

import json

from kairos.self_heal import SelfHealService


class _Learning:
    def __init__(self):
        self.statuses = []
        self.lessons = []

    def groups(self, limit=50):
        return [{"fingerprint": "fp1", "context": "chat", "error": "boom",
                 "count": 2, "status": "new"}]

    def mark_status(self, fingerprint, status):
        self.statuses.append((fingerprint, status))

    def add_lesson(self, text):
        self.lessons.append(text)


class _Engine:
    def __init__(self, cfg, proposal):
        self.config = {"agent": {"self_heal": cfg}}
        self.learning = _Learning()
        self.proposal = proposal
        self.asked = []
        self.marks = []

    def is_idle(self, minutes=10):
        return True

    def ask_llm(self, prompt, use_character=True):
        self.asked.append(prompt)
        return json.dumps(self.proposal)

    def usage_summary(self, days=1):
        return {"total_tokens": 0}


def _cfg(**overrides):
    cfg = {
        "enabled": True,
        "idle_minutes": 0,
        "daily_token_budget": 0,
        "max_proposals_per_day": 3,
        "allow_code_patches": True,
        "run_tests": False,
        "protected_paths": ["kairos/config.py"],
    }
    cfg.update(overrides)
    return cfg


def _proposal(path="kairos/sample.py", old="VALUE = 1", new="VALUE = 2",
              fix_type="code"):
    return {
        "diagnosis": "value is wrong", "fix_type": fix_type,
        "files": [path],
        "edits": [{"path": path, "old": old, "new": new}],
        "tests": [], "risk": "low", "rollback": "restore backup",
        "confidence": 0.9, "estimated_tokens": 10,
    }


def _service(tmp_path, cfg, proposal):
    root = tmp_path / "root"
    pkg = root / "kairos"
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "sample.py").write_text("VALUE = 1\n", encoding="utf-8")
    (pkg / "config.py").write_text("VALUE = 1\n", encoding="utf-8")
    eng = _Engine(cfg, proposal)
    svc = SelfHealService(eng, root=root, directory=tmp_path / "heal")
    return svc, eng, pkg


def test_disabled_and_budget_guard(tmp_path):
    svc, eng, _ = _service(tmp_path, _cfg(enabled=False), _proposal())
    assert svc.analyze()["ok"] is False
    svc, eng, _ = _service(tmp_path, _cfg(daily_token_budget=1), _proposal())
    eng.usage_summary = lambda days=1: {"total_tokens": 99}
    assert "budget" in svc.analyze()["error"].lower()
    assert eng.asked == []


def test_analysis_creates_validated_proposal(tmp_path):
    svc, eng, _ = _service(tmp_path, _cfg(), _proposal())
    result = svc.analyze()
    assert result["ok"] is True
    p = result["proposal"]
    assert p["status"] == "proposed" and p["edits"]
    assert eng.learning.statuses == [("fp1", "proposed")]


def test_path_escape_and_protected_file_are_rejected(tmp_path):
    svc, eng, _ = _service(tmp_path, _cfg(), _proposal(path="../evil.py"))
    assert svc.analyze()["ok"] is False
    svc, eng, _ = _service(tmp_path, _cfg(), _proposal(path="kairos/config.py"))
    assert svc.analyze()["ok"] is False


def test_apply_requires_approval_and_code_permission(tmp_path):
    svc, eng, _ = _service(tmp_path, _cfg(allow_code_patches=False), _proposal())
    p = svc.analyze()["proposal"]
    assert svc.apply(p["id"], approved=False)["ok"] is False
    assert svc.apply(p["id"], approved=True)["ok"] is False
    assert (tmp_path / "root" / "kairos" / "sample.py").read_text().startswith("VALUE = 1")


def test_apply_and_rollback(tmp_path):
    svc, eng, pkg = _service(tmp_path, _cfg(), _proposal())
    p = svc.analyze()["proposal"]
    applied = svc.apply(p["id"], approved=True)
    assert applied["ok"] is True
    assert (pkg / "sample.py").read_text().strip() == "VALUE = 2"
    assert svc.store.get(p["id"])["status"] == "applied"
    rolled = svc.rollback(p["id"])
    assert rolled["ok"] is True
    assert (pkg / "sample.py").read_text().strip() == "VALUE = 1"


def test_reject_and_defer(tmp_path):
    svc, eng, _ = _service(tmp_path, _cfg(), _proposal())
    p = svc.analyze()["proposal"]
    assert svc.reject(p["id"])["ok"] is True
    assert svc.store.get(p["id"])["status"] == "rejected"
