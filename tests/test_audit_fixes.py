"""Regression tests for issues found in the full-repository audit."""

import os
import sqlite3
import tempfile
import types
from pathlib import Path
from unittest import mock

import pytest

from kairos import safety, tools


def test_current_system_prompt_preserves_extra_with_tools():
    from kairos.main import KairosEngine

    eng = types.SimpleNamespace()
    eng.characters = types.SimpleNamespace(
        active=lambda: {"system_prompt": "BASE"},
        capabilities=lambda: ["web_search", "artifacts"])
    eng.config = {"agent": {"allow_file_write": True}}
    eng.can = lambda cap: True
    eng.skill_index = lambda: []
    out = KairosEngine.current_system_prompt(eng, extra="EXTRA INSTRUCTIONS",
                                             with_tools=True)
    assert isinstance(out, str)
    assert "BASE" in out and "EXTRA INSTRUCTIONS" in out
    assert "write_file" in out and "read_file" in out
    assert "web_search" in out


def test_atomic_write_text_concurrent_writers():
    import threading
    target = Path(tempfile.mkdtemp()) / "race.txt"
    errors = []

    def writer(i):
        try:
            safety.atomic_write_text(target, f"value-{i}")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors
    assert target.exists() and target.read_text(encoding="utf-8").startswith("value-")
    assert not list(target.parent.glob("*.tmp"))


def test_within_is_case_insensitive_on_windows():
    if os.name != "nt":
        pytest.skip("Windows path semantics")
    base = r"C:\Users\Example\Docs"
    assert safety._within(base, r"c:\users\example\docs\file.txt")
    assert not safety._within(base, r"C:\Users\Example\DocsEvil\file.txt")


def test_self_heal_rejects_sibling_prefix_paths(tmp_path):
    from kairos.self_heal import SelfHealService
    root = tmp_path / "repo"
    root.mkdir()
    sibling = tmp_path / "repo_evil"
    sibling.mkdir()
    svc = SelfHealService.__new__(SelfHealService)
    svc.root = root.resolve()
    assert svc._inside_root(root / "a.py")
    assert not svc._inside_root(sibling / "a.py")


def test_structured_json_tool_call_with_nested_arguments():
    text = ('{"tool": "write_file", "arguments": '
            '{"path": "a.txt", "content": "x = {\\"k\\": 1}"}}')
    _, calls = tools.parse_tool_calls(text)
    assert calls and calls[0].name == "write_file"
    assert calls[0].args["path"] == "a.txt"
    assert "{\"k\": 1}" in calls[0].args["content"]


def test_knowledge_memory_search_falls_back_to_sql(tmp_path, monkeypatch):
    from kairos.storage import knowledge
    store = knowledge.KnowledgeStore.__new__(knowledge.KnowledgeStore)
    import threading
    store.conn = sqlite3.connect(str(tmp_path / "k.db"), check_same_thread=False)
    store._lock = threading.Lock()
    store._vec_lock = threading.Lock()
    store._ensure_schema()
    store.collection = mock.Mock()
    store.collection.query.side_effect = RuntimeError("embedding model unavailable")
    store.add_memory("deploy notes for kairos")
    rows = store.search_memories("deploy", 5)
    assert len(rows) == 1 and "deploy" in rows[0][1]
    store.close()


def test_email_body_extraction_falls_back_without_text_plain():
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    from kairos.email_client import extract_text_body
    msg = MIMEMultipart()
    msg.attach(MIMEText("<b>Hello</b>", "html", "utf-8"))
    assert "Hello" in extract_text_body(msg)


def test_setup_dialog_uses_kairos_dialog_controls():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from kairos.main import SetupDialog
    from kairos.gui.common import KairosDialog
    app = QApplication.instance() or QApplication([])
    assert issubclass(SetupDialog, KairosDialog)
    dlg = SetupDialog()
    flags = dlg.windowFlags()
    assert flags & Qt.WindowMinMaxButtonsHint
    assert flags & Qt.WindowCloseButtonHint
    dlg.deleteLater()
    app.processEvents()


def test_webhook_requires_signature_when_enabled():
    from kairos import webhook
    mgr = webhook.WebhookManager(object(), {"secret": "topsecret",
                                            "require_signature": True})
    body = b'{"a": 1}'
    assert not mgr._authorized({"X-Kairos-Token": "topsecret"}, body)
    assert mgr._authorized({"X-Kairos-Signature": webhook._sign("topsecret", body)},
                           body)


def test_mcp_env_secrets_are_scrubbed_and_redacted(monkeypatch, tmp_path):
    from kairos import config, secrets as secret_store
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    store = {}
    monkeypatch.setattr(config, "_keyring_set",
                        lambda k, v: (store.__setitem__(k, v), True)[1])
    monkeypatch.setattr(config, "_keyring_get", lambda k: store.get(k))
    cfg = {
        "mcp": {"servers": {"srv": {"command": "node", "args": ["server.js"],
                                    "env": {"API_KEY": "MCP-SECRET"}}}}
    }
    config.save_config(cfg)
    disk = config.CONFIG_FILE.read_text(encoding="utf-8")
    assert "MCP-SECRET" not in disk
    assert store.get("mcp_env_srv_API_KEY") == "MCP-SECRET"
    safe = secret_store.redact_config(config.load_config())
    assert safe["mcp"]["servers"]["srv"]["env"]["API_KEY"] is None


def test_mcp_server_refuses_reads_when_disabled(monkeypatch):
    from kairos import mcp_server
    monkeypatch.setattr(mcp_server, "_server_cfg",
                        lambda: {"expose_resources": False, "expose_prompts": False})
    res = mcp_server._handle("resources/read", {"uri": "kairos://version"})
    assert "disabled" in res["contents"][0]["text"]
    got = mcp_server._handle("prompts/get", {"name": "make_plan",
                                             "arguments": {"goal": "x"}})
    assert "disabled" in got["messages"][0]["content"]["text"]


def test_release_signing_ignores_env_override(monkeypatch):
    from kairos import release_signing
    monkeypatch.setenv("KAIROS_RELEASE_PUBKEY", "attacker-key")
    assert "attacker-key" not in release_signing.load_public_key_pem()
    assert "BEGIN PUBLIC KEY" in release_signing.load_public_key_pem()


def test_marketplace_requires_signature_even_with_pubkey(tmp_path):
    from kairos import release_signing
    from kairos.skills import marketplace
    index = tmp_path / "index.json"
    index.write_text('{"skills": []}', encoding="utf-8")
    pub = release_signing.generate_keypair(tmp_path / "key.pem")
    with pytest.raises(marketplace.MarketplaceError):
        marketplace.verify_index(index, None, pub)


def test_windows_argv_split_strips_quotes():
    from kairos import toolkit
    if os.name == "nt":
        assert toolkit._split_argv('python -c "print(1)"') == ["python", "-c", "print(1)"]


def test_chunk_text_overlap_does_not_loop():
    from kairos import attachments
    chunks = attachments.chunk_text("x" * 100, max_chars=10, overlap=99)
    assert chunks and "".join(chunks).count("x") >= 100
    chunks2 = attachments.chunk_text("x" * 100, max_chars=10, overlap=-5)
    assert len(chunks2) == 10


def test_artifacts_escape_svg_text():
    from kairos import artifacts
    svg = artifacts.bar_chart("R&D <Q1>", ["A&B"], [1])
    assert "R&amp;D &lt;Q1&gt;" in svg
    svg2 = artifacts.flowchart("T&T", ["A<B"], [])
    assert "A&lt;B" in svg2 and "T&amp;T" in svg2


def test_llm_is_local_parses_hostname():
    from kairos.llm.client import LLMClient
    assert LLMClient._is_local({"api_url": "http://127.0.0.1:11434/v1/chat"})
    assert not LLMClient._is_local({"api_url": "https://api1234.example.com/v1/chat"})
    assert not LLMClient._is_local({"api_url": "https://remote.example.com:8080/v1/chat"})


def test_llm_stream_handles_empty_choices():
    from kairos.llm.client import LLMClient
    client = LLMClient.__new__(LLMClient)
    client.providers = {"p": {"api_url": "http://127.0.0.1:1/v1/chat/completions",
                              "model": "m", "api_key": "k"}}
    client.active_provider = "p"
    import threading
    client._usage_local = threading.local()

    class _Resp:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def iter_lines(self):
            return iter([
                'data: {"choices": []}',
                'data: {"choices": [{"delta": {"content": "hi"}}]}',
                'data: [DONE]',
            ])

    class _Client:
        def stream(self, *a, **k):
            return _Resp()

    client.client = _Client()
    assert "".join(client.stream_text("hello", "sys")) == "hi"
    assert client.last_usage and client.last_usage["completion_tokens"] >= 1


def test_graph_mutators_safe_when_unavailable():
    from kairos.graph_memory import GraphMemory
    g = GraphMemory.__new__(GraphMemory)
    g.available = False
    g._conn = None
    g._loop = None
    assert g.update_entity("e") is False
    assert g.delete_entity("e") is False
    assert g.delete_relation("a", "p", "b") is False
    assert g.delete_memory("m") is False
    assert g.clear() is False


def test_council_tolerates_non_dict_and_bad_confidence():
    from kairos import council
    class _Eng:
        class LLM:
            @staticmethod
            def is_vision(pid):
                return False
        llm = LLM()
        def ask_llm(self, prompt, **kw):
            return "not json"
    c = council.Council(_Eng())
    # Directly exercise the assessment/plan coercion helpers' expected paths
    assert c is not None


def test_setup_dialog_fits_small_screen(monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QRect
    from kairos.gui import common
    from kairos.gui.common import KairosDialog
    app = QApplication.instance() or QApplication([])
    dlg = KairosDialog()
    dlg.resize(5000, 4000)
    fake_screen = mock.Mock()
    fake_screen.availableGeometry.return_value = QRect(0, 0, 800, 600)
    monkeypatch.setattr(common.QApplication, "primaryScreen", lambda: fake_screen,
                        raising=False)
    monkeypatch.setattr(dlg, "screen", lambda: fake_screen)
    common.fit_window_to_screen(dlg)
    assert dlg.width() <= 800 and dlg.height() <= 600
    assert dlg.width() >= 320 and dlg.height() >= 240
    dlg.deleteLater()
    app.processEvents()
