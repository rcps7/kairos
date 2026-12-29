"""Execute-mode reliability: DSML parsing, file writing, JSON scraping, UI order."""

import os
import tempfile
from pathlib import Path
from unittest import mock

import pytest

from kairos import tools, toolkit
from kairos.tools import ToolCall


BAR = "\uff5c\uff5c"


def _dsml(body):
    return f"<{BAR}DSML{BAR} calls>\n{body}\n</{BAR}DSML{BAR} calls>"


def _invoke(name, *params):
    ps = "".join(
        f"<{BAR}DSML{BAR} parameter name=\"{k}\">{v}"
        f"</{BAR}DSML{BAR} parameter>\n" for k, v in params)
    return (f"<{BAR}DSML{BAR} invoke name=\"{name}\">\n{ps}"
            f"</{BAR}DSML{BAR} invoke>")


def test_parse_dsml_scrape_invokes_and_strips_markup():
    text = _dsml(
        _invoke("scrape_page", ("url", "https://api.github.com/search/repositories?q=pentest"))
        + "\n"
        + _invoke("scrape_page", ("url", "https://api.github.com/search/repositories?q=osint")))
    clean, calls = tools.parse_tool_calls(text)
    assert clean == ""
    assert [c.name for c in calls] == ["scrape", "scrape"]
    assert calls[0].url.endswith("q=pentest")
    assert calls[1].url.endswith("q=osint")
    assert tools.first_tool_marker(text) == 0
    assert tools.tool_marker_holdback("answer <\uff5c\uff5cDSML") > 0


def test_parse_dsml_malformed_name_and_json_args():
    text = (f"<{BAR}DSML{BAR} calls>\n"
            f"<{BAR}DSML{BAR} invoke name=\"tool name=\"github_search_repos\">"
            f"{{\"query\": \"pentest stars:>20000\"}}</{BAR}DSML{BAR} parameter>\n"
            f"</{BAR}DSML{BAR} calls>")
    clean, calls = tools.parse_tool_calls(text)
    assert clean == ""
    assert len(calls) == 1
    assert calls[0].name == "github_search_repos"
    assert calls[0].args["query"] == "pentest stars:>20000"


def test_parse_dsml_write_file_keeps_nested_braces():
    text = _dsml(_invoke("write_file",
                         ("path", "code/app.py"),
                         ("content", "def f():\n    return {'a': 1}")))
    clean, calls = tools.parse_tool_calls(text)
    assert clean == ""
    assert calls and calls[0].name == "write_file"
    assert calls[0].args["path"] == "code/app.py"
    assert "{'a': 1}" in calls[0].args["content"]


def test_tool_loop_executes_dsml_and_returns_final(monkeypatch):
    from kairos.main import KairosEngine

    replies = [
        _dsml(_invoke("write_file", ("path", "report.txt"), ("content", "hello"))),
        "Saved to report.txt",
    ]
    eng = mock.Mock()
    eng.ask_llm.side_effect = lambda *a, **k: replies.pop(0)
    executed = {}

    def fake_run_tool(call):
        executed[call.name] = call.args
        return "Wrote C:/Users/user1/report.txt"

    eng._run_tool.side_effect = fake_run_tool
    out = KairosEngine._tool_loop(eng, "write report", progress=None)
    assert out == "Saved to report.txt"
    assert executed == {"write_file": {"path": "report.txt", "content": "hello"}}


def test_write_file_alias_and_case_insensitive_confine(monkeypatch):
    root = Path(tempfile.mkdtemp())
    cfg = {"agent": {"file_root": str(root), "allow_file_write": True}}
    monkeypatch.setattr("kairos.config.load_config", lambda: cfg)

    class _E:
        def can(self, cap):
            return True

    out = toolkit.execute(_E(), "write_file",
                          {"file_path": "notes/a.txt", "text": "hello"})
    assert out.startswith("Wrote")
    target = root / "notes" / "a.txt"
    assert target.read_text(encoding="utf-8") == "hello"
    if os.name == "nt":
        lower = str(target).lower()
        assert toolkit.execute(_E(), "read_file", {"path": lower}) == "hello"
    with pytest.raises(PermissionError):
        toolkit.execute(_E(), "write_file",
                        {"path": "../outside.txt", "content": "nope"})


def test_scrape_page_keeps_json_payload(monkeypatch):
    from kairos import web
    monkeypatch.setattr(web, "validate_url", lambda url, allow_private=None: url)

    class _Resp:
        status_code = 200
        headers = {"content-type": "application/json; charset=utf-8"}
        text = '{"items": [{"full_name": "a/b", "stargazers_count": 5}]}'
        encoding = "utf-8"

        def raise_for_status(self):
            return None

    scraper = web.WebScraper()
    scraper.client = mock.Mock()
    scraper.client.get.return_value = _Resp()
    data = scraper.fetch("https://api.github.com/search/repositories?q=x")
    assert data["text"] == _Resp.text
    assert "stargazers_count" in data["text"]


def test_native_tool_content_dsml_falls_back_to_text_loop(monkeypatch):
    from kairos.main import KairosEngine
    text = _dsml(_invoke("git_status"))
    eng = mock.Mock()
    eng.config = {"agent": {"native_tools_fallback": True}}
    eng.llm = mock.Mock()
    eng.llm.providers = {"p": {"model": "m"}}
    eng.llm.generate_messages.return_value = {"content": text}
    eng.current_system_prompt.return_value = "sys"
    eng.budget_status.return_value = {"blocked": False}
    eng._record_usage.return_value = None
    eng._tool_loop.return_value = "FINAL"
    monkeypatch.setattr("kairos.toolkit.available_tools", lambda engine: [])
    assert KairosEngine._chat_native(eng, "status") == "FINAL"
    assert eng._tool_loop.called


def test_agent_tool_protocol_documents_file_write_root(monkeypatch, tmp_path):
    from kairos.main import KairosEngine
    eng = mock.Mock()
    eng.characters = mock.Mock()
    eng.characters.capabilities.return_value = ["web_search"]
    eng.config = {"agent": {"file_root": str(tmp_path), "allow_file_write": True},
                  "artifacts": {"enabled": True}}
    eng.can.return_value = True
    monkeypatch.setattr("kairos.config.load_config", lambda: eng.config)
    monkeypatch.setattr(toolkit, "available_tools", lambda e: toolkit.TOOL_SCHEMAS)
    proto = KairosEngine._agent_tool_protocol(eng)
    assert str(tmp_path) in proto
    assert "write_file" in proto


def test_agent_job_has_no_top_pending_bubble():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from kairos.gui.main_window import KairosGUI

    app = QApplication.instance() or QApplication([])

    class _Chars:
        active_id = "general"

        def active(self):
            return {"id": "general", "name": "General", "system_prompt": "x",
                    "capabilities": None}

        def capabilities(self):
            return None

        def can(self, cap):
            return True

        def allows_skill(self, name):
            return True

    class _LLM:
        active_provider = "p"
        providers = {"p": {"model": "m"}}

    class _Eng:
        def __init__(self):
            self.llm = _LLM()
            self.characters = _Chars()
            self.collab = None
            self.config = {"agent": {"mode": "execute"}}

        def list_skills(self):
            return []

        def list_providers(self):
            return ["p"]

        def can(self, cap):
            return True

        def character_capabilities(self):
            return None

        def graph_pending_count(self):
            return 0

        def get_mode(self):
            return "execute"

        def set_mode(self, mode):
            return mode

        def cached_models(self, pid):
            return ["m"]

    gui = KairosGUI(_Eng())
    captured = {}
    gui._submit_job = lambda runner, label, **kw: captured.update(label=label, **kw)
    gui._submit_agent_job("do it", "execute", [])
    assert captured["pending"] is None
    assert captured["label"] == "Execute"
    # Plan mode uses the same chronological ordering.
    captured.clear()
    gui._submit_agent_job("plan it", "plan", [])
    assert captured["pending"] is None
    assert captured["label"] == "Plan"
    # Talk/voice replies in Plan/Execute modes stay flagged for TTS.
    captured.clear()
    gui._voice_reply = True
    gui._submit_agent_job("speak plan", "plan", [])
    assert captured["voice"] is True
    gui._voice_reply = False
    gui.deleteLater()
    app.processEvents()


def test_stream_chat_executes_dsml_tool_calls(monkeypatch):
    from kairos.main import KairosEngine

    text = _dsml(_invoke("scrape_page",
                         ("url", "https://api.github.com/search/repositories?q=x")))
    eng = mock.Mock()
    eng.list_providers.return_value = []
    eng.attach_context.return_value = ("", [])
    eng._build_user_content.return_value = "user q"
    eng.current_system_prompt.return_value = "sys"
    eng.llm.stream_text.return_value = iter([text])
    eng._record_usage.return_value = None
    eng.spawn_graph_extract.return_value = None
    eng._activity_lock = None
    called = {}

    def fake_run_tool(call):
        called["tool"] = (call.name, call.args)
        return "REPO LIST"

    eng._run_tool.side_effect = fake_run_tool
    monkeypatch.setattr("kairos.main._read_conversation_context", lambda *a, **k: "")
    monkeypatch.setattr("kairos.main._write_conversation_message", lambda *a, **k: None)

    def fake_tool_loop(conv, **kw):
        called["conversation"] = conv
        return "FINAL ANSWER WITH REPOS"

    eng._tool_loop = fake_tool_loop
    out = "".join(KairosEngine.stream_chat(eng, "search github"))
    assert called["tool"] == (
        "scrape", {"url": "https://api.github.com/search/repositories?q=x"})
    assert "REPO LIST" in called["conversation"]
    assert "DSML" not in out
    assert "FINAL ANSWER WITH REPOS" in out
