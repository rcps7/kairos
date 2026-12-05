"""Shell tool isolation (F5): deny by default, argv mode, scrubbed environment."""

from types import SimpleNamespace

import pytest

from kairos import toolkit


def _cfg(**overrides):
    cfg = {"allow_shell": True, "shell_mode": "argv", "shell_timeout": 5,
           "shell_max_output": 2000, "file_root": "."}
    cfg.update(overrides)
    return cfg


def test_shell_disabled_by_default(monkeypatch):
    monkeypatch.setattr(toolkit, "_agent_cfg", lambda: {"allow_shell": False})
    with pytest.raises(PermissionError, match="allow_shell"):
        toolkit._run_command("echo hi")


def test_shell_mode_deny_blocks_even_when_allowed(monkeypatch):
    monkeypatch.setattr(toolkit, "_agent_cfg", lambda: _cfg(shell_mode="deny"))
    with pytest.raises(PermissionError, match="shell_mode"):
        toolkit._run_command("echo hi")


def test_argv_mode_uses_no_shell_and_confined_cwd(monkeypatch, tmp_path):
    captured = {}

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        captured.update(kwargs)
        return SimpleNamespace(stdout="ok", stderr="")

    monkeypatch.setattr(toolkit, "_agent_cfg",
                        lambda: _cfg(file_root=str(tmp_path)))
    monkeypatch.setattr(toolkit.subprocess, "run", fake_run)
    monkeypatch.setenv("KAIROS_SECRET_SENTINEL", "must-not-leak")
    assert toolkit._run_command("echo hello") == "ok"
    assert captured["shell"] is False
    assert captured["argv"] == ["echo", "hello"]
    assert captured["cwd"] == str(tmp_path)
    assert "KAIROS_SECRET_SENTINEL" not in captured["env"]


def test_full_mode_is_explicit(monkeypatch, tmp_path):
    captured = {}

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        captured.update(kwargs)
        return SimpleNamespace(stdout="ok", stderr="")

    monkeypatch.setattr(toolkit, "_agent_cfg",
                        lambda: _cfg(file_root=str(tmp_path), shell_mode="full"))
    monkeypatch.setattr(toolkit.subprocess, "run", fake_run)
    toolkit._run_command("echo hello && echo bye")
    assert captured["shell"] is True
    assert captured["argv"] == "echo hello && echo bye"
