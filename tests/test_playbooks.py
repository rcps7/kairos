"""Reusable playbooks distilled from successful plans."""

from kairos.main import KairosEngine
from kairos.playbooks import PlaybookStore


def test_playbook_store_roundtrip(tmp_path):
    store = PlaybookStore(tmp_path / "playbooks.json")
    p = store.save("Build a report", ["gather", "write"], name="Report")
    assert store.get(p["id"])["name"] == "Report"
    assert store.get("report")["id"] == p["id"]
    assert len(store.list()) == 1
    assert store.delete("report") is True
    assert store.list() == []


def test_auto_save_playbook_respects_config():
    class Eng:
        config = {"agent": {"playbooks": {"auto_save": True}}}
        def __init__(self):
            self.saved = []
        def save_playbook(self, name, goal, steps, source_plan_id=None):
            self.saved.append((name, goal, steps))
    eng = Eng()
    result = KairosEngine._maybe_save_playbook(
        eng, "Goal", [{"title": "one"}, {"title": "two"}])
    assert result is None
    assert eng.saved == [("Goal", "Goal", ["one", "two"])]

    eng.config["agent"]["playbooks"]["auto_save"] = False
    KairosEngine._maybe_save_playbook(eng, "Goal", [{"title": "one"}])
    assert len(eng.saved) == 1
