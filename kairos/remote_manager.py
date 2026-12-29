"""Lifecycle owner for the paired LAN remote API.

The engine keeps ``engine.remote`` pointing at the active
:class:`kairos.remote_api.RemoteServer` for backward compatibility; this manager
adds the start/stop/restart/pair/revoke operations used by the Mobile & Remote
dialog and by app startup.
"""

import logging
import threading

from kairos import config
from kairos import remote_api

logger = logging.getLogger(__name__)


class RemoteManager:
    def __init__(self, engine):
        self.engine = engine
        self.server = None
        self._lock = threading.RLock()
        self.last_error = ""
        self._audit_cache = []

    # -- config helpers -------------------------------------------------
    def _cfg(self) -> dict:
        return (getattr(self.engine, "config", {}) or {}).get("remote", {}) or {}

    def _reload(self):
        self.engine.config = config.load_config()

    def _set_server(self, server):
        self.server = server
        self.engine.remote = server

    # -- lifecycle ------------------------------------------------------
    def start(self) -> dict:
        with self._lock:
            cfg = self._cfg()
            if not cfg.get("enabled"):
                self.last_error = ""
                return self.status()
            if not cfg.get("secret"):
                self.last_error = ("No pairing secret. Generate a pairing link "
                                   "before starting the remote API.")
                return self.status()
            if self.server is not None:
                return self.status()
            try:
                server = remote_api.RemoteServer(self.engine, cfg).start()
                self._set_server(server)
                self.last_error = ""
                logger.info("Remote API listening on %s:%s", cfg.get("host", "0.0.0.0"),
                            server.port)
            except Exception as exc:
                self.last_error = str(exc)
                self._set_server(None)
                logger.exception("Failed to start the remote API.")
            return self.status()

    def stop(self) -> dict:
        with self._lock:
            server, self.server = self.server, None
            if server:
                try:
                    self._audit_cache = server.audit(50)
                    self._persist_identity(server)
                    server.stop()
                except Exception as exc:
                    self.last_error = str(exc)
                    logger.exception("Failed to stop the remote API.")
            self.engine.remote = None
            return self.status()

    def _persist_identity(self, server):
        """Remember the phone name / last-seen time without ever storing the secret."""
        try:
            cfg = config.load_config()
            remote = cfg.setdefault("remote", {})
            remote["device_name"] = server.device_name or ""
            remote["last_seen"] = server.last_seen
            config.save_config(cfg)
            self.engine.config = config.load_config()
        except Exception:
            logger.debug("Could not persist remote device metadata.", exc_info=True)

    def restart(self) -> dict:
        self.stop()
        return self.start()

    # -- status / pairing ------------------------------------------------
    def status(self) -> dict:
        cfg = self._cfg()
        server = self.server
        host = str(cfg.get("host") or "0.0.0.0")
        reachable = remote_api.lan_address() if host in ("0.0.0.0", "::", "") else host
        base = {
            "enabled": bool(cfg.get("enabled")),
            "secret_configured": bool(cfg.get("secret")),
            "running": server is not None,
            "host": host,
            "port": server.port if server else int(cfg.get("port", 8766)),
            "reachable_host": reachable,
            "kid": server.kid if server else "",
            "device_name": server.device_name if server else str(cfg.get("device_name") or ""),
            "last_seen": server.last_seen if server else cfg.get("last_seen"),
            "queue_depth": server.queue.pending() if server else 0,
            "error": self.last_error,
            "allow_chat": bool(cfg.get("allow_chat", True)),
            "allow_plan": bool(cfg.get("allow_plan", True)),
            "allow_execute": bool(cfg.get("allow_execute", True)),
            "allow_kill": bool(cfg.get("allow_kill", True)),
            "allow_media_transfer": bool(cfg.get("allow_media_transfer", True)),
        }
        return base

    def pairing_link(self) -> str:
        cfg = self._cfg()
        secret = cfg.get("secret")
        if not secret:
            return ""
        host = str(cfg.get("host") or "0.0.0.0")
        if host in ("0.0.0.0", "::", ""):
            host = remote_api.lan_address()
        return remote_api.pairing_link(host, int(cfg.get("port", 8766)), secret,
                                       name=self.status().get("device_name") or None)

    def new_pairing(self) -> str:
        with self._lock:
            cfg = config.load_config()
            link = remote_api.pair(cfg, config.save_config)
            self._reload()
            if self.server is not None or self._cfg().get("enabled"):
                self.restart()
            self.last_error = ""
            return link

    def revoke(self) -> dict:
        with self._lock:
            cfg = config.load_config()
            remote = cfg.setdefault("remote", {})
            remote["secret"] = None
            remote["device_name"] = ""
            remote["last_seen"] = None
            config.save_config(cfg)
            delete_error = ""
            try:
                import keyring
                keyring.delete_password("kairos", "remote_secret")
            except Exception as exc:
                delete_error = str(exc)
            if delete_error:
                # Do not reload from a stale keyring entry and pretend revoke
                # succeeded; keep the error visible to the user.
                self.last_error = ("Could not remove the pairing secret from the "
                                   f"OS keyring: {delete_error}")
                self._reload()
                return self.status()
            self._reload()
            self.stop()
            self.last_error = ""
            return self.status()

    def audit(self, limit: int = 50) -> list:
        if self.server:
            return self.server.audit(limit)
        return list(self._audit_cache)[:max(1, int(limit))]

    def clear_audit(self) -> dict:
        self._audit_cache = []
        if self.server:
            with self.server._audit_lock:
                self.server.audit_log.clear()
        return self.status()

    def test_endpoint(self) -> dict:
        cfg = self._cfg()
        if self.server is None:
            return {"ok": False, "error": self.last_error or "Remote API is not running."}
        host = str(cfg.get("host") or "127.0.0.1")
        if host in ("0.0.0.0", "::", ""):
            host = "127.0.0.1"
        try:
            result = remote_api.call(host, self.server.port, cfg.get("secret"),
                                     "ping", {"client_name": "local-test"})
            return {"ok": True, "result": result}
        except Exception as exc:
            return {"ok": False, "error": remote_api._safe_error(exc)}

    def apply_settings(self, values: dict) -> dict:
        """Persist remote settings (never the secret) and restart if running."""
        with self._lock:
            def _apply(c):
                r = c.setdefault("remote", {})
                for key in ("enabled", "host", "port", "allow_chat", "allow_plan",
                            "allow_execute", "allow_kill", "allow_media_transfer"):
                    if key in values:
                        r[key] = values[key]
            self.engine.config = _merge_save(_apply)
            self._reload()
            if self._cfg().get("enabled"):
                self.restart()
            else:
                self.stop()
            return self.status()


def _merge_save(mutator):
    """Local import to avoid a GUI dependency in the manager module."""
    cfg = config.load_config()
    mutator(cfg)
    config.save_config(cfg)
    return config.load_config()
