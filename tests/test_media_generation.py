"""Image/video generation tool wiring, protocol parsing and settings."""

import base64
import json
import os
import tempfile
from pathlib import Path
from unittest import mock

import pytest

from kairos import imagegen, videogen, tools, toolkit


def _fake_resp(status=200, payload=None, text=""):
    r = mock.Mock(status_code=status)
    r.text = text
    if payload is not None:
        r.json.return_value = payload
    return r


def test_seedream_defaults_to_2k_and_normalizes_base_url():
    assert imagegen._default_size({"model": "dola-seedream-5-5-261028"}) == "2K"
    assert imagegen._default_size({"model": "gpt-image-1"}) == "1024x1024"
    assert imagegen._default_size({"model": "seedream-5-5", "size": "1.5K"}) == "1.5K"
    assert (imagegen._endpoint("https://ark.example.com/api/v3")
            == "https://ark.example.com/api/v3/images/generations")
    assert (imagegen._endpoint("https://x/v1/images/generations")
            == "https://x/v1/images/generations")


def test_imagegen_seedream_uses_valid_size_and_retries_without_size():
    cfg = {"agent": {"image": {"enabled": True,
                               "api_url": "https://ark.example.com/api/v3",
                               "model": "dola-seedream-5-5-261028", "api_key": None}},
           "storage_root": tempfile.mkdtemp()}
    b64 = base64.b64encode(b"\x89PNG\r\n").decode()
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append((url, json))
        if json and "size" in json:
            return _fake_resp(400, text="invalid size")
        return _fake_resp(200, {"data": [{"b64_json": b64}]})

    with mock.patch("kairos.config.load_config", return_value=cfg), \
         mock.patch("kairos.config._keyring_get", return_value="sk-key"), \
         mock.patch("kairos.imagegen.httpx.post", side_effect=fake_post):
        out = imagegen.generate("a red fox", save_dir=tempfile.mkdtemp())
    assert Path(out).exists() and Path(out).read_bytes().startswith(b"\x89PNG")
    assert calls[0][0] == "https://ark.example.com/api/v3/images/generations"
    assert calls[0][1]["size"] == "2K"
    assert "size" not in calls[1][1]


def test_video_ark_task_flow(monkeypatch, tmp_path):
    cfg = {"agent": {"video": {"enabled": True,
                               "api_url": "https://ark.example.com/api/v3",
                               "model": "seedance-1-0-pro", "api_key": None}},
           "storage_root": str(tmp_path)}
    task = _fake_resp(200, {"id": "task-1"})
    poll = _fake_resp(200, {"status": "succeeded",
                            "content": {"video_url": "https://cdn.example.com/v.mp4"}})

    class _Stream:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def iter_bytes(self):
            yield b"MP4DATA"

    with mock.patch("kairos.config.load_config", return_value=cfg), \
         mock.patch("kairos.config._keyring_get", return_value="sk-key"), \
         mock.patch("kairos.videogen.httpx.post", return_value=task) as post, \
         mock.patch("kairos.videogen.httpx.get", return_value=poll), \
         mock.patch("kairos.videogen.httpx.stream", return_value=_Stream()), \
         mock.patch("kairos.videogen._sleep", lambda s: None):
        out = videogen.generate("a sunrise", save_dir=str(tmp_path))
    assert Path(out).suffix == ".mp4"
    assert Path(out).read_bytes() == b"MP4DATA"
    url = post.call_args[0][0]
    assert url.endswith("/api/v3/contents/generations/tasks")
    payload = post.call_args[1]["json"]
    assert payload["model"] == "seedance-1-0-pro"
    assert payload["content"][0]["text"] == "a sunrise"


def test_video_openai_job_flow(tmp_path):
    cfg = {"agent": {"video": {"enabled": True,
                               "api_url": "https://api.example.com/v1",
                               "model": "sora-2", "api_key": None}},
           "storage_root": str(tmp_path)}
    post = _fake_resp(200, {"id": "vid_1", "status": "queued"})
    poll = _fake_resp(200, {"id": "vid_1", "status": "completed"})

    class _Stream:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def iter_bytes(self):
            yield b"VIDEO"

    with mock.patch("kairos.config.load_config", return_value=cfg), \
         mock.patch("kairos.config._keyring_get", return_value="sk-key"), \
         mock.patch("kairos.videogen.httpx.post", return_value=post) as post_mock, \
         mock.patch("kairos.videogen.httpx.get", return_value=poll), \
         mock.patch("kairos.videogen.httpx.stream", return_value=_Stream()), \
         mock.patch("kairos.videogen._sleep", lambda s: None):
        out = videogen.generate("a cat surfing", save_dir=str(tmp_path))
    assert Path(out).read_bytes() == b"VIDEO"
    assert post_mock.call_args[0][0] == "https://api.example.com/v1/videos"


def test_video_sync_flow(tmp_path):
    cfg = {"agent": {"video": {"enabled": True,
                               "api_url": "https://gw.example.com/v1/videos/generations",
                               "model": "veo", "api_key": None}},
           "storage_root": str(tmp_path)}
    b64 = base64.b64encode(b"SYNCVID").decode()
    post = _fake_resp(200, {"data": [{"b64_json": b64}]})
    with mock.patch("kairos.config.load_config", return_value=cfg), \
         mock.patch("kairos.config._keyring_get", return_value="sk-key"), \
         mock.patch("kairos.videogen.httpx.post", return_value=post):
        out = videogen.generate("waves", save_dir=str(tmp_path))
    assert Path(out).read_bytes() == b"SYNCVID"


def test_protocol_advertises_and_parses_image_tool():
    proto = tools.build_tool_protocol(["web_search"], extra_tools=["generate_image"])
    assert "<generate_image>" in proto
    assert "SVG" in proto

    _, calls = tools.parse_tool_calls(
        "<generate_image>a red fox in snow</generate_image>")
    assert calls and calls[0].name == "generate_image"
    assert calls[0].prompt == "a red fox in snow"

    _, calls = tools.parse_tool_calls(
        '<tool name="generate_image">{"prompt": "a blue whale"}</tool>')
    assert calls and calls[0].name == "generate_image"
    assert calls[0].args.get("prompt") == "a blue whale"

    _, calls = tools.parse_tool_calls('generate_video("a rocket launch")')
    assert calls and calls[0].name == "generate_video"
    assert calls[0].prompt == "a rocket launch"

    out = tools.format_tool_results([(calls[0], "Video saved: x.mp4")])
    assert "generate_video" in out


def test_protocol_without_web_caps_still_advertises_media():
    proto = tools.build_tool_protocol([], extra_tools=["generate_video"])
    assert "<generate_video>" in proto
    assert "No external tools" not in proto


def test_run_tool_allows_generate_image_without_learn_web(monkeypatch):
    from kairos.main import KairosEngine
    from kairos.tools import ToolCall

    called = {}

    def fake_execute(engine, name, args):
        called[name] = args
        return "Image saved: /tmp/x.png"

    monkeypatch.setattr(toolkit, "execute", fake_execute)
    eng = mock.Mock()
    eng.can.return_value = False
    eng.require.side_effect = AssertionError("learn_web must not be required")
    call = ToolCall("generate_image", {"prompt": "a fox"})
    assert "Image saved" in KairosEngine._run_tool(eng, call)
    assert called["generate_image"] == {"prompt": "a fox"}


def test_toolkit_execute_generate_video(monkeypatch, tmp_path):
    class _E:
        def can(self, cap):
            return True

    monkeypatch.setattr(videogen, "generate",
                        lambda prompt, size=None, seconds=None: str(tmp_path / "v.mp4"))
    out = toolkit.execute(_E(), "generate_video", {"prompt": "hi", "seconds": 4})
    assert out.startswith("Video saved: ")


def test_media_tools_only_advertised_when_configured():
    class _E:
        config = {"agent": {"image": {"enabled": True, "api_url": "https://x",
                                      "api_key": "k"},
                            "video": {"enabled": False, "api_url": ""}}}

        def can(self, cap):
            return True

    names = [t["function"]["name"] for t in toolkit.available_tools(_E())]
    assert "generate_image" in names
    assert "generate_video" not in names
    assert "generate_video" in [t["function"]["name"] for t in toolkit.TOOL_SCHEMAS]


def test_secrets_include_video_key(monkeypatch, tmp_path):
    from kairos import config, secrets as secret_store
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    store = {}
    monkeypatch.setattr(config, "_keyring_set",
                        lambda k, v: (store.__setitem__(k, v), True)[1])
    monkeypatch.setattr(config, "_keyring_get", lambda k: store.get(k))
    cfg = json.loads(json.dumps(config.DEFAULT_CONFIG))
    cfg["agent"]["video"]["api_key"] = "VID-SENTINEL"
    config.save_config(cfg)
    assert store.get("video_api_key") == "VID-SENTINEL"
    assert "VID-SENTINEL" not in config.CONFIG_FILE.read_text(encoding="utf-8")
    safe = secret_store.redact_config(cfg)
    assert safe["agent"]["video"].get("api_key") is None
    hydrated = config.load_config()
    assert hydrated["agent"]["video"]["api_key"] == "VID-SENTINEL"


class _CharEngine:
    active_character = "c1"

    def __init__(self):
        self.profiles = {
            "c1": {"id": "c1", "name": "Demo", "icon": "", "description": "desc",
                   "system_prompt": "prompt", "disclaimer": None,
                   "capabilities": None, "skills": None, "builtin": False}
        }
        self.created = []

    @property
    def characters(self):
        outer = self

        class _C:
            def get(self, cid):
                return outer.profiles.get(cid)

            def active(self):
                return outer.profiles.get(outer.active_character)

        return _C()

    def list_characters(self):
        return list(self.profiles.values())

    def save_character(self, profile):
        self.profiles[profile["id"]] = profile
        return profile

    def create_character(self, name, description="", system_prompt=None, icon="",
                         disclaimer=None, capabilities=None, skills=None):
        prof = {"id": "new_char", "name": name, "icon": icon,
                "description": description, "system_prompt": system_prompt or "template",
                "disclaimer": disclaimer, "capabilities": capabilities,
                "skills": skills, "builtin": False}
        self.profiles[prof["id"]] = prof
        self.created.append(prof)
        return prof


def test_character_dialog_roomier_with_edit_buttons_and_fits_screen():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from kairos.gui.dialogs import CharacterDialog

    app = QApplication.instance() or QApplication([])
    dlg = CharacterDialog(_CharEngine())
    assert not dlg.prompt_edit.isReadOnly()
    labels = [b.text() for b in dlg._edit_buttons]
    for expected in ("Undo", "Redo", "Cut", "Copy", "Paste", "Select All", "Clear"):
        assert expected in labels
    # Secondary window controls: minimise/maximise/close.
    flags = dlg.windowFlags()
    assert flags & Qt.WindowMinMaxButtonsHint
    assert flags & Qt.WindowCloseButtonHint
    # Fitting to screen: never larger than available geometry.
    dlg.show()
    app.processEvents()
    avail = app.primaryScreen().availableGeometry()
    assert dlg.width() <= avail.width()
    assert dlg.height() <= avail.height()
    assert dlg.geometry().left() >= avail.left()
    assert dlg.geometry().top() >= avail.top()
    dlg.desc_edit.setPlainText("new description")
    dlg._last_editor = dlg.desc_edit
    dlg._edit_action("select_all")
    assert dlg.desc_edit.textCursor().selectedText() == "new description"
    prof = dlg._collect()
    assert prof["description"] == "new description"
    dlg.close()
    dlg.deleteLater()
    app.processEvents()


def test_new_character_uses_full_editor_with_text_tools():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from kairos.gui.dialogs import CharacterDialog

    app = QApplication.instance() or QApplication([])
    eng = _CharEngine()
    dlg = CharacterDialog(eng)
    dlg._new()
    assert dlg._creating and dlg._current_id is None
    assert dlg.save_btn.text() == "Create"
    assert dlg.desc_edit.isEnabled() and dlg.prompt_edit.isEnabled()
    assert all(b.isEnabled() for b in dlg._edit_buttons)
    dlg.name_edit.setText("Writer")
    dlg.desc_edit.setPlainText("Writes crisp technical docs")
    dlg.prompt_edit.setPlainText("You are a technical writer.")
    dlg._last_editor = dlg.desc_edit
    dlg._edit_action("clear")
    assert dlg.desc_edit.toPlainText() == ""
    dlg.desc_edit.setPlainText("Writes crisp technical docs")
    dlg._save()
    assert eng.created and eng.created[0]["name"] == "Writer"
    assert eng.created[0]["description"] == "Writes crisp technical docs"
    assert dlg.save_btn.text() == "Save"
    dlg.close()
    dlg.deleteLater()
    app.processEvents()


def test_all_secondary_dialogs_use_kairos_dialog_base():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QDialog
    from kairos.gui import dialogs, widgets
    from kairos.gui.common import KairosDialog
    import inspect
    for mod in (dialogs, widgets):
        found = 0
        for name, obj in vars(mod).items():
            if (inspect.isclass(obj) and issubclass(obj, QDialog)
                    and obj.__module__ == mod.__name__):
                found += 1
                assert issubclass(obj, KairosDialog), name
        assert found > 0
