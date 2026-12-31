"""Regression tests for the GUI redesign: theme, composer, welcome state, tabs."""

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QScrollArea  # noqa: E402

from kairos.gui.common import (  # noqa: E402
    BG_DARK, BG_PANEL, BORDER, GREEN, TEXT, ChatComposer, app_stylesheet,
)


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


class _AgentEngine:
    def __init__(self):
        self.config = {"agent": {}, "llm": {"routing": {}}, "mcp": {},
                       "connectors": {}, "discord": {}}

    class _LLM:
        @staticmethod
        def list_providers():
            return []

    llm = _LLM()


def _app():
    return QApplication.instance() or QApplication([])


def test_stylesheet_uses_central_design_tokens():
    css = app_stylesheet()
    for token in (BG_DARK, BG_PANEL, BORDER, GREEN, TEXT):
        assert token in css
    for selector in ('variant="primary"', 'variant="danger"', "QTabWidget::pane",
                     "QScrollBar:vertical"):
        assert selector in css


def test_no_replacement_characters_in_gui_sources():
    repo = Path(__file__).resolve().parents[1]
    paths = list((repo / "kairos" / "gui").glob("*.py")) + [repo / "kairos" / "main.py"]
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert "\ufffd" not in text, f"corrupted text in {path.name}"


def test_gui_uses_shared_stylesheet_and_welcome_state():
    _app()
    from kairos.gui.main_window import KairosGUI

    gui = KairosGUI(_Engine())
    css = gui.styleSheet()
    assert BG_DARK in css and "QFrame#welcomeCard" in css
    assert gui._welcome is not None
    assert not gui._welcome.isHidden()

    gui._append_bubble("You", "hello", "user", "#58a6ff")
    assert gui._welcome.isHidden()

    gui._clear_bubbles()
    assert not gui._welcome.isHidden()
    gui.deleteLater()


def test_chat_composer_multiline_enter_sends_shift_enter_newline():
    _app()
    composer = ChatComposer()
    composer.show()
    composer.setFocus()
    _app().processEvents()

    sent = []
    composer.returnPressed.connect(lambda: sent.append(composer.text()))

    QTest.keyClicks(composer, "first line")
    QTest.keyClick(composer, Qt.Key_Return, Qt.ShiftModifier)
    QTest.keyClicks(composer, "second line")
    assert composer.text() == "first line\nsecond line"
    assert sent == []

    QTest.keyClick(composer, Qt.Key_Return)
    assert sent == ["first line\nsecond line"]
    composer.setText("replaced")
    assert composer.text() == "replaced"
    composer.close()
    composer.deleteLater()


def test_main_window_composer_and_controls_present():
    _app()
    from kairos.gui.main_window import KairosGUI

    gui = KairosGUI(_Engine())
    assert isinstance(gui.chat_input, ChatComposer)
    assert gui.send_btn.property("variant") == "primary"
    assert gui.attach_btn.text() == "Attach"
    assert "Enter" in gui.chat_input.placeholderText()
    assert gui.chat_mode_btn.isChecked()
    assert gui.mode_combo.isEnabled()
    gui.deleteLater()


def test_skill_description_dialog_is_roomy_and_multiline():
    _app()
    from kairos.gui.dialogs import SkillDescriptionDialog

    dlg = SkillDescriptionDialog(None, "my_skill")
    assert dlg.minimumWidth() >= 560
    assert dlg.minimumHeight() >= 400
    assert dlg.desc_edit.minimumHeight() >= 170
    assert not dlg.desc_edit.isReadOnly()
    assert "Search the web" in dlg.desc_edit.placeholderText()
    assert dlg.generate_btn.property("variant") == "primary"

    # Secondary window controls + screen fitting.
    flags = dlg.windowFlags()
    assert flags & Qt.WindowMinMaxButtonsHint
    assert flags & Qt.WindowCloseButtonHint
    dlg.show()
    _app().processEvents()
    avail = _app().primaryScreen().availableGeometry()
    assert dlg.width() <= avail.width()
    assert dlg.height() <= avail.height()

    dlg.desc_edit.setPlainText("Summarize a web page into bullet points")
    assert dlg.description() == "Summarize a web page into bullet points"
    QTest.keyClick(dlg.desc_edit, Qt.Key_Return, Qt.ControlModifier)
    _app().processEvents()
    assert dlg.result() == QDialog.Accepted
    assert dlg.description() == "Summarize a web page into bullet points"
    dlg.close()
    dlg.deleteLater()
    _app().processEvents()


def test_new_skill_flow_uses_description_dialog(monkeypatch):
    _app()
    from kairos.gui import dialogs

    class _Engine:
        def list_skills(self):
            return []

    captured = {}

    class _FakeDescriptionDialog:
        def __init__(self, parent, skill_name):
            captured["dialog_name"] = skill_name

        def exec(self):
            return QDialog.Accepted

        def description(self):
            return "Summarize a web page into bullet points"

    class _FakeSignal:
        def connect(self, slot):
            pass

    class _FakeWorker:
        finished = _FakeSignal()

        def __init__(self, engine, name, description):
            captured["worker"] = (name, description)

        def start(self):
            captured["started"] = True

    monkeypatch.setattr(dialogs, "SkillDescriptionDialog", _FakeDescriptionDialog)
    monkeypatch.setattr(dialogs, "SkillGenWorker", _FakeWorker)

    dlg = dialogs.SkillDialog(_Engine())
    monkeypatch.setattr(dlg, "_input", lambda *a, **k: ("summarize_web", True))
    dlg._new_skill()

    assert captured["dialog_name"] == "summarize_web"
    assert captured["worker"] == ("summarize_web",
                                  "Summarize a web page into bullet points")
    assert captured["started"] is True
    dlg.deleteLater()
    _app().processEvents()


def test_agent_settings_uses_section_tabs():
    _app()
    from kairos.gui.dialogs import AgentSettingsDialog

    dlg = AgentSettingsDialog(_AgentEngine())
    labels = [dlg.tabs.tabText(i).replace("&&", "&") for i in range(dlg.tabs.count())]
    assert labels == ["General", "Models & Routing", "Media", "Integrations", "Advanced"]
    assert dlg.findChild(QScrollArea) is not None
    for attr in ("streaming", "native_tools", "allow_write", "allow_shell",
                 "sandbox", "routing_enabled", "planner_provider",
                 "executor_provider", "offline_mode", "llm_mode", "llm_chain",
                 "mcp_enabled", "mcp_edit", "gh_enabled", "gh_token",
                 "img_enabled", "vid_enabled", "dc_enabled"):
        assert hasattr(dlg, attr), attr
    dlg.deleteLater()
