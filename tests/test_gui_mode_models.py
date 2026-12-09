"""GUI regression tests: mode dropdown is selectable; provider/model selector works."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from kairos.gui.main_window import KairosGUI  # noqa: E402


class _Chars:
    active_id = "general"

    def active(self):
        return {"id": "general", "name": "General", "system_prompt": "x",
                "capabilities": None}

    def capabilities(self):
        return ["web_search", "learn_web", "memory"]

    def can(self, cap):
        return True

    def allows_skill(self, name):
        return True


class _LLM:
    active_provider = "moonshot"
    providers = {"moonshot": {"model": "kimi-k3", "api_key": "x"}}


class _Engine:
    def __init__(self):
        self.llm = _LLM()
        self.characters = _Chars()
        self.collab = None
        self._mode = "chat"
        self.config = {"agent": {"mode": "chat"}, "council": {"members": []}}

    def list_skills(self):
        return []

    def list_providers(self):
        return ["moonshot"]

    def can(self, cap):
        return True

    def character_capabilities(self):
        return None

    def graph_pending_count(self):
        return 0

    def get_mode(self):
        return self._mode

    def set_mode(self, mode):
        self._mode = mode
        return mode

    def cached_models(self, pid):
        return ["kimi-k3", "kimi-k2-0905-preview"]


def _app():
    return QApplication.instance() or QApplication([])


def test_mode_dropdown_is_selectable():
    _app()
    gui = KairosGUI(_Engine())

    # Regression: the dropdown must remain enabled so Plan/Execute can be chosen.
    assert gui.mode_combo.isEnabled()
    assert gui.chat_mode_btn.isChecked()

    plan_idx = gui.mode_combo.findData("plan")
    assert plan_idx >= 0
    gui._on_mode_activated(plan_idx)
    assert gui._current_mode() == "plan"
    assert not gui.chat_mode_btn.isChecked()

    exec_idx = gui.mode_combo.findData("execute")
    gui._on_mode_activated(exec_idx)
    assert gui._current_mode() == "execute"

    gui._select_chat_mode()
    assert gui._current_mode() == "chat"
    # still selectable after returning to chat
    assert gui.mode_combo.isEnabled()

    gui.deleteLater()


def test_provider_model_selector_populated():
    _app()
    eng = _Engine()
    gui = KairosGUI(eng)

    assert gui.provider_combo.count() == 1
    assert gui.provider_combo.currentData() == "moonshot"
    models = [gui.model_combo.itemData(i) for i in range(gui.model_combo.count())]
    assert "kimi-k3" in models
    assert gui.model_combo.currentData() or gui.model_combo.currentText()

    gui.deleteLater()

def test_browser_agent_entry_present():
    _app()
    gui = KairosGUI(_Engine())
    texts = [gui.skills_list.item(i).text() for i in range(gui.skills_list.count())]
    assert "Browser Agent" in texts
    assert "Browser Agent" in gui._toolbar_buttons
    assert gui._toolbar_buttons["Browser Agent"][0].isEnabled()
    assert gui._designer_action.isEnabled()
    gui.deleteLater()


class _BrowserEngine:
    def __init__(self):
        self.config = {"browser": {"enabled": False, "mode": "ask"}}

    def can(self, cap):
        return True

    def active_character_profile(self):
        return {"name": "General", "capabilities": None}

    def browser_detect(self):
        return {"choices": [{"id": "msedge", "name": "Microsoft Edge", "running": True}],
                "debug_endpoint": None}

    def save_character(self, profile):
        return profile


def test_browser_agent_dialog_constructs():
    _app()
    from kairos.gui.dialogs import BrowserAgentDialog, DesignerDialog
    assert DesignerDialog is BrowserAgentDialog
    dlg = BrowserAgentDialog(_BrowserEngine())
    assert dlg.windowTitle() == "Browser Agent"
    assert dlg.mode_combo.count() == 3
    dlg.deleteLater()


def test_compact_layout_puts_status_and_actions_in_header():
    _app()
    gui = KairosGUI(_Engine())

    # The old fixed third column is gone; the console gets the freed space.
    assert gui.centralWidget().count() == 2
    assert "General" in gui.system_status.text()
    assert "moonshot" in gui.system_status.text()
    assert gui.quick_actions_btn.menu() is not None
    labels = [a.text() for a in gui.quick_actions_btn.menu().actions()]
    assert "Storage" in labels
    assert "KILL SWITCH" in labels
    # Update control moved from the menu corner into the lower-left status bar.
    assert gui.statusBar().isAncestorOf(gui.update_btn)
    assert gui.menuBar().cornerWidget(Qt.TopRightCorner) is None
    gui.deleteLater()


class _GraphEngine:
    def __init__(self):
        self.updated = None

    def graph_update_entity(self, eid, name=None, kind=None, summary=None):
        self.updated = (eid, name, kind, summary)
        return True


def test_graph_entity_editor_is_roomy_and_saves():
    _app()
    from kairos.gui.dialogs import GraphEntityDialog
    eng = _GraphEngine()
    dlg = GraphEntityDialog(eng, {"id": "e1", "name": "Ada", "kind": "person",
                                  "summary": "old", "mentions": 4})
    assert dlg.summary_edit.minimumHeight() >= 200
    assert "Ada" == dlg.name_edit.text()
    dlg.name_edit.setText("Ada Lovelace")
    dlg.summary_edit.setPlainText("Mathematician")
    dlg.save()
    assert eng.updated == ("e1", "Ada Lovelace", "person", "Mathematician")
    assert dlg.result() == QDialog.Accepted
    dlg.deleteLater()


class _AgentEngine:
    def __init__(self):
        self.config = {"agent": {}, "llm": {"routing": {}}, "mcp": {},
                       "connectors": {}, "discord": {}}

    class _LLM:
        @staticmethod
        def list_providers():
            return []

    llm = _LLM()


def test_agent_settings_scrolls_and_fits_parent():
    _app()
    from PySide6.QtWidgets import QScrollArea, QWidget
    from kairos.gui.dialogs import AgentSettingsDialog
    parent = QWidget()
    parent.resize(1200, 800)
    dlg = AgentSettingsDialog(_AgentEngine(), parent)
    assert dlg.findChild(QScrollArea) is not None
    assert dlg.height() <= parent.height()
    assert dlg.width() <= parent.width()
    dlg.deleteLater()
    parent.deleteLater()
