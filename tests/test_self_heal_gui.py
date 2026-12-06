"""Headless construction check for the Self-Repair dialog."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kairos.gui.dialogs import SelfHealDialog  # noqa: E402


class _Engine:
    def __init__(self):
        self.config = {"agent": {"self_heal": {
            "enabled": False, "allow_code_patches": False, "idle_minutes": 10,
            "daily_token_budget": 20000, "max_proposals_per_day": 3,
            "run_tests": True}}}
        self.self_heal = object()

    def self_heal_status(self):
        return {"enabled": False, "busy": False, "idle": True, "proposals": 0,
                "pending": 0, "budget_used": 0, "budget": 20000}

    def self_heal_proposals(self, limit=50):
        return []


def test_self_repair_dialog_constructs():
    app = QApplication.instance() or QApplication([])
    dlg = SelfHealDialog(_Engine())
    try:
        assert dlg.windowTitle() == "Self-Repair"
        assert dlg.enabled.isChecked() is False
        assert "Disabled" in dlg.status_label.text() or "Enabled: False" in dlg.status_label.text()
        dlg.show()
        app.processEvents()
    finally:
        dlg.close()
        dlg.deleteLater()
        app.processEvents()
