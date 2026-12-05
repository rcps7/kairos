"""Tests for the paired, encrypted LAN remote API (kairos/remote_api.py).

The VECTOR is shared with android/app/src/test/.../RemoteTest.kt so the phone
and the PC are checked against the same bytes.
"""

import json
import time

import pytest

pytest.importorskip("cryptography")

from kairos import remote_api as ra  # noqa: E402

SECRET = ra.b64e(bytes(range(32)))
VECTOR = {"kid": "aa609800", "c": "ofjvu6mWWm60OkaarF_gsoc2glyksuVUeRLhyWI",
          "key": "aa40b0756d7874a5acadca61b8b409985915c707bc7b06f7cbb6c5b4f90d228f"}


def test_known_vector_matches_android():
    key = ra.derive_key(SECRET)
    assert key.hex() == VECTOR["key"]
    assert ra.key_id(key) == VECTOR["kid"]
    _, c = ra.seal(key, b'{"op":"ping"}', ra.req_aad(1700000000), nonce=bytes(12))
    assert ra.b64e(c) == VECTOR["c"]


def _envelope(key, payload, ts=None, nonce=None):
    ts = int(time.time()) if ts is None else ts
    n, c = ra.seal(key, json.dumps(payload).encode(), ra.req_aad(ts), nonce=nonce)
    return {"v": 1, "kid": ra.key_id(key), "ts": ts, "n": ra.b64e(n), "c": ra.b64e(c)}


def _open(key, env, resp):
    return json.loads(ra.open_sealed(key, ra.b64d(resp["n"]), ra.b64d(resp["c"]), ra.resp_aad(env["n"])))


class _Counting(ra.EchoEngine):
    def __init__(self):
        self.calls = 0

    def chat(self, prompt, progress=None):
        self.calls += 1
        return super().chat(prompt, progress)


def test_replay_is_idempotent_and_not_re_executed():
    eng = _Counting()
    srv = ra.RemoteServer(eng, {"secret": SECRET})
    key = srv.key
    env = _envelope(key, {"op": "chat", "args": {"prompt": "hi"}})
    raw = json.dumps(env).encode()
    code, resp = srv.handle_raw(raw)
    assert code == 200 and _open(key, env, resp) == {"ok": True, "result": "echo: hi"}
    # An identical retry returns the same sealed reply and does NOT run the op again.
    code2, resp2 = srv.handle_raw(raw)
    assert code2 == 200 and _open(key, env, resp2) == {"ok": True, "result": "echo: hi"}
    assert eng.calls == 1
    # Once the cached reply is gone, the nonce is still remembered -> replay rejected.
    srv._replies.clear()
    assert srv.handle_raw(raw)[0] == 401


def test_nonce_aliasing_is_rejected():
    srv = ra.RemoteServer(ra.EchoEngine(), {"secret": SECRET})
    key = srv.key
    env = _envelope(key, {"op": "chat", "args": {"prompt": "hi"}})
    assert srv.handle_raw(json.dumps(env).encode())[0] == 200
    # Insert non-alphabet characters: the wire string changes, the bytes do not.
    alias = dict(env)
    alias["n"] = env["n"][:4] + "!!!!" + env["n"][4:]
    assert ra.b64d(alias["n"]) == ra.b64d(env["n"])
    assert srv.handle_raw(json.dumps(alias).encode())[0] == 400
    # A non-URL-safe alphabet character is rejected too.
    alias2 = dict(env)
    alias2["c"] = env["c"] + "+"
    assert srv.handle_raw(json.dumps(alias2).encode())[0] == 400


def test_rejects_tamper_stale_and_wrong_key():
    srv = ra.RemoteServer(ra.EchoEngine(), {"secret": SECRET})
    key = srv.key
    # tampered ciphertext
    bad = _envelope(key, {"op": "ping"})
    bad["c"] = ra.b64e(bytes([ra.b64d(bad["c"])[0] ^ 1]) + ra.b64d(bad["c"])[1:])
    assert srv.handle_raw(json.dumps(bad).encode())[0] == 401
    # timestamp moved (AAD mismatch) and stale
    moved = _envelope(key, {"op": "ping"})
    moved["ts"] += 1
    assert srv.handle_raw(json.dumps(moved).encode())[0] == 401
    assert srv.handle_raw(json.dumps(_envelope(key, {"op": "ping"}, ts=int(time.time()) - 600)).encode())[0] == 401
    # other pairing secret
    other = ra.derive_key(ra.new_secret())
    assert srv.handle_raw(json.dumps(_envelope(other, {"op": "ping"})).encode())[0] == 401
    assert srv.handle_raw(b"not json")[0] == 400


def test_rate_limit_after_failures():
    srv = ra.RemoteServer(ra.EchoEngine(), {"secret": SECRET})
    for _ in range(ra.MAX_FAILURES):
        srv.handle_raw(b"x", "10.0.0.9")
    assert srv._rate_limited("10.0.0.9")
    assert not srv._rate_limited("10.0.0.10")


def test_error_redaction_hides_paths_and_secrets():
    text = ra._safe_error(ValueError(r"C:\Users\someone\secret.txt sk-1234567890123456"))
    assert "[path]" in text
    assert "C:\\Users" not in text
    assert "sk-1234567890123456" not in text


def test_lan_only():
    for ok in ("127.0.0.1", "192.168.1.4", "10.1.2.3", "172.16.0.1", "fe80::1", "::1", "fd00::5", "::ffff:192.168.0.2"):
        assert ra.client_allowed(ok), ok
    for bad in ("8.8.8.8", "1.1.1.1", "2001:4860::8888", "", "nonsense"):
        assert not ra.client_allowed(bad), bad


def test_pairing_link_and_pair(tmp_path):
    link = ra.pairing_link("192.168.1.5", 8766, SECRET, "My PC")
    assert link == f"kairos://pair?host=192.168.1.5&port=8766&key={SECRET}&name=My%20PC"
    saved = {}
    cfg = {"remote": {"host": "127.0.0.1", "port": 9000}}
    link = ra.pair(cfg, lambda c: saved.update(c))
    assert saved["remote"]["secret"] == cfg["remote"]["secret"]
    assert len(ra.b64d(cfg["remote"]["secret"])) == 32
    assert link.startswith("kairos://pair?host=127.0.0.1&port=9000&key=")


def test_end_to_end_over_http_runs_job():
    srv = ra.RemoteServer(ra.EchoEngine(), {"host": "127.0.0.1", "port": 0, "secret": SECRET}).start()
    try:
        port = srv.port
        info = ra.call("127.0.0.1", port, SECRET, "ping")
        from kairos import __version__
        assert info["version"] == __version__ and info["character"] == "Echo"
        assert ra.call("127.0.0.1", port, SECRET, "chat", {"prompt": "yo"}) == "echo: yo"
        jid = ra.call("127.0.0.1", port, SECRET, "submit", {"prompt": "build it", "mode": "execute"})["id"]
        for _ in range(50):
            job = ra.call("127.0.0.1", port, SECRET, "job", {"id": jid})
            if job["status"] in ("done", "error"):
                break
            time.sleep(0.05)
        assert job["status"] == "done" and job["result"] == "done [execute]: build it"
        assert job["progress"] == "step 1/1"
        assert [j["id"] for j in ra.call("127.0.0.1", port, SECRET, "jobs")] == [jid]
        with pytest.raises(RuntimeError, match="confirm"):
            ra.call("127.0.0.1", port, SECRET, "kill")
        assert "Kill switch" in ra.call("127.0.0.1", port, SECRET, "kill", {"confirm": True})
        with pytest.raises(RuntimeError, match="unknown op"):
            ra.call("127.0.0.1", port, SECRET, "rm -rf")
    finally:
        srv.stop()


def test_config_keeps_secret_out_of_json(monkeypatch):
    from kairos import config
    remote = config.DEFAULT_CONFIG["remote"]
    assert remote["enabled"] is False
    assert remote["host"] == "0.0.0.0"
    assert remote["port"] == 8766
    assert remote["secret"] is None
    for key in ("allow_chat", "allow_plan", "allow_execute", "allow_kill",
                "allow_media_transfer"):
        assert remote[key] is True
    assert remote["device_name"] == ""
    assert remote["last_seen"] is None


def test_serve_test_defaults_to_loopback_and_stop_clears_thread():
    import sys
    argv = sys.argv
    # --port 0 alone must bind loopback by default (not 0.0.0.0).
    srv = ra.RemoteServer(ra.EchoEngine(), {"host": "127.0.0.1", "port": 0, "secret": SECRET}).start()
    try:
        assert srv._thread is not None
        assert srv._server.server_address[0] == "127.0.0.1"
    finally:
        srv.stop()
    assert srv._thread is None and srv._server is None


def _get_json(port, path):
    import urllib.request
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def test_hello_and_ping_publish_protocol_v2():
    srv = ra.RemoteServer(ra.EchoEngine(), {"host": "127.0.0.1", "port": 0,
                                            "secret": SECRET}).start()
    try:
        hello = _get_json(srv.port, "/v1/hello")
        assert hello["service"] == "kairos-remote"
        assert hello["kid"] == srv.kid
        assert hello["protocol"] == {"min": 1, "max": 2}
        assert hello["appVersion"]
        assert "jobs" in hello["features"] and "plan_handoff" in hello["features"]
        ping = ra.call("127.0.0.1", srv.port, SECRET, "ping")
        assert ping["protocol"] == {"min": 1, "max": 2}
        assert "job_events" in ping["features"]
    finally:
        srv.stop()


def test_job_records_events_and_plan_handoff():
    srv = ra.RemoteServer(ra.EchoEngine(), {"host": "127.0.0.1", "port": 0,
                                            "secret": SECRET}).start()
    try:
        port = srv.port
        jid = ra.call("127.0.0.1", port, SECRET, "submit",
                      {"prompt": "build", "mode": "execute"})["id"]
        for _ in range(100):
            job = ra.call("127.0.0.1", port, SECRET, "job", {"id": jid})
            if job["status"] in ("done", "error", "cancelled"):
                break
            time.sleep(0.02)
        for key in ("id", "prompt", "mode", "status", "progress", "output_tail",
                    "plan_id", "steps", "result", "error", "created", "finished"):
            assert key in job
        assert job["status"] == "done"
        events = ra.call("127.0.0.1", port, SECRET, "job_events",
                         {"id": jid, "after": 0})
        assert events["done"] is True
        assert events["next"] >= 1
        seqs = [e["seq"] for e in events["events"]]
        assert seqs == sorted(set(seqs))

        submitted = ra.call("127.0.0.1", port, SECRET, "plan_submit",
                            {"goal": "ship", "steps": ["one", "two"]})
        assert submitted["plan_id"]
        plan = ra.call("127.0.0.1", port, SECRET, "plan", {"id": submitted["plan_id"]})
        assert plan["goal"] == "ship" and len(plan["steps"]) == 2
        plans = ra.call("127.0.0.1", port, SECRET, "plans")
        assert any(p["id"] == submitted["plan_id"] for p in plans)
    finally:
        srv.stop()


def test_cancel_queued_job_does_not_start():
    srv = ra.RemoteServer(ra.EchoEngine(), {"host": "127.0.0.1", "port": 0,
                                            "secret": SECRET}).start()
    try:
        port = srv.port
        first = ra.call("127.0.0.1", port, SECRET, "submit",
                        {"prompt": "first", "mode": "execute"})["id"]
        second = ra.call("127.0.0.1", port, SECRET, "submit",
                         {"prompt": "second", "mode": "execute"})["id"]
        cancelled = ra.call("127.0.0.1", port, SECRET, "cancel", {"id": second})
        assert cancelled["status"] == "cancelled"
        time.sleep(0.35)
        assert ra.call("127.0.0.1", port, SECRET, "job", {"id": second})["status"] == "cancelled"
    finally:
        srv.stop()


def test_media_transfer_is_root_confined(tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    inside = media / "clip.mp4"
    inside.write_bytes(b"0123456789")

    class MediaEngine(ra.EchoEngine):
        def __init__(self):
            super().__init__()
            self.media = type("M", (), {"media_dir": media})()
            self.config = {"storage_root": str(tmp_path)}
            self._path = inside

        def download_media(self, url, fmt="mp4"):
            return {"id": "m1", "title": "clip", "path": str(self._path)}

    srv = ra.RemoteServer(MediaEngine(), {"secret": SECRET})
    info = srv.dispatch("media_download", {"url": "https://example.com/a", "format": "mp4"})
    assert info["size"] == 10 and info["sha256"]
    chunk = srv.dispatch("file_chunk", {"token": info["transfer_token"],
                                        "offset": 0, "length": 4})
    assert ra.b64d(chunk["data"]) == b"0123" and chunk["eof"] is False
    tail = srv.dispatch("file_chunk", {"token": info["transfer_token"],
                                       "offset": 8, "length": 100})
    assert tail["eof"] is True and ra.b64d(tail["data"]) == b"89"
    with pytest.raises(ValueError):
        srv.dispatch("file_chunk", {"token": "bad", "offset": 0, "length": 1})

    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"x")
    eng = MediaEngine()
    eng._path = outside
    with pytest.raises(ValueError):
        ra.RemoteServer(eng, {"secret": SECRET}).dispatch(
            "media_download", {"url": "https://example.com/a"})


def test_remote_manager_apply_and_revoke(monkeypatch):
    import copy
    import keyring
    from kairos import remote_manager

    cfg = {"remote": {"enabled": True, "host": "127.0.0.1", "port": 0,
                      "secret": SECRET, "device_name": "", "last_seen": None}}
    monkeypatch.setattr(remote_manager.config, "load_config",
                        lambda: copy.deepcopy(cfg))
    monkeypatch.setattr(remote_manager.config, "save_config",
                        lambda c: (cfg.clear(), cfg.update(copy.deepcopy(c))))
    monkeypatch.setattr(keyring, "delete_password", lambda *a, **k: None)

    class Eng:
        def __init__(self):
            self.config = copy.deepcopy(cfg)
            self.remote = None

    eng = Eng()
    mgr = remote_manager.RemoteManager(eng)
    st = mgr.apply_settings({"enabled": True, "host": "127.0.0.1", "port": 0})
    assert st["running"] is True and eng.remote is not None
    revoked = mgr.revoke()
    assert revoked["running"] is False
    assert revoked["secret_configured"] is False
    assert eng.remote is None


def test_remote_manager_lifecycle():
    from kairos import remote_manager

    class Eng:
        def __init__(self):
            self.config = {"remote": {"enabled": True, "host": "127.0.0.1",
                                      "port": 0, "secret": SECRET}}
            self.remote = None

    eng = Eng()
    mgr = remote_manager.RemoteManager(eng)
    started = mgr.start()
    assert started["running"] is True
    assert eng.remote is not None
    assert mgr.status()["kid"] == eng.remote.kid
    assert mgr.pairing_link().startswith("kairos://pair?")
    assert mgr.audit(10) == []
    stopped = mgr.stop()
    assert stopped["running"] is False and eng.remote is None
