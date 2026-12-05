"""GUI-level checks for the Mobile & Remote dialog.

These are skipped when PySide6 is unavailable. They run headless with the
offscreen Qt platform so CI can exercise dialog construction without a display.
"""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kairos.gui.dialogs import MobileRemoteDialog  # noqa: E402


class _FakeManager:
    def __init__(self):
        self.started = False
        self.revoked = False

    def status(self):
        return {
            "enabled": True, "secret_configured": True, "running": self.started,
            "host": "0.0.0.0", "port": 8766, "reachable_host": "192.168.1.5",
            "kid": "deadbeef", "device_name": "Phone", "last_seen": 1700000000,
            "queue_depth": 0, "error": "",
            "allow_chat": True, "allow_plan": True, "allow_execute": True,
            "allow_kill": True, "allow_media_transfer": True,
        }

    def pairing_link(self):
        return "kairos://pair?host=192.168.1.5&port=8766&key=secret&name=PC"

    def audit(self, limit=50):
        return [{"ts": 1700000000, "op": "ping", "ok": True, "source": "192.168.1.9",
                 "duration_ms": 3, "error": ""}]

    def start(self):
        self.started = True
        return self.status()

    def stop(self):
        self.started = False
        return self.status()

    def restart(self):
        return self.start()

    def apply_settings(self, values):
        return self.start()

    def new_pairing(self):
        return self.pairing_link()

    def revoke(self):
        self.revoked = True
        return self.status()

    def clear_audit(self):
        return self.status()

    def test_endpoint(self):
        return {"ok": True, "result": {"version": "0.17.0",
                                       "protocol": {"min": 1, "max": 2},
                                       "features": ["jobs"]}}


class _FakeEngine:
    def __init__(self, manager):
        self.remote_manager = manager
        self.config = {"remote": {"enabled": True, "host": "0.0.0.0",
                                  "port": 8766, "allow_chat": True,
                                  "allow_plan": True, "allow_execute": True,
                                  "allow_kill": True, "allow_media_transfer": True}}


def test_mobile_remote_dialog_constructs_without_secret_leak():
    app = QApplication.instance() or QApplication([])
    mgr = _FakeManager()
    dlg = MobileRemoteDialog(_FakeEngine(mgr))
    try:
        assert dlg.windowTitle() == "Mobile & Remote"
        assert dlg.link_edit.echoMode().name == "Password"
        assert dlg.status_label.text() in ("Running", "Stopped")
        assert "192.168.1.5" in dlg.reachable_label.text()
        # The secret is present in the field for copying but masked by default.
        assert "secret" in dlg.link_edit.text()
        assert dlg.allow_chat.isChecked()
        dlg.show()
        app.processEvents()
    finally:
        dlg.close()
        dlg.deleteLater()
        app.processEvents()
