"""Paired, encrypted LAN remote API for the Kairos mobile companion.

Security model
    * Off by default (``remote.enabled``). When on it listens on the LAN
      (``remote.host``, default ``0.0.0.0``) and only answers clients whose
      source address is loopback, private (RFC 1918 / ULA) or link-local.
    * Pairing: a random 32-byte secret, kept in the OS keyring
      (``remote_secret``) and shared once with the phone as a
      ``kairos://pair?...`` link or QR code. Re-pairing replaces the secret, which
      revokes the old phone.
    * Every request and response is sealed with AES-256-GCM using a key derived
      from the secret with HKDF-SHA256. Tampered, replayed (nonce seen) or stale
      (clock skew > 120 s) messages are rejected; repeated failures from one IP
      are rate limited. Without the secret nothing is readable or forgeable, even
      on an untrusted Wi-Fi.

Wire format (``POST /v1/rpc``, JSON)::

    request  {"v": 1, "kid": "<8 hex>", "ts": <unix s>, "n": "<b64url 12B>", "c": "<b64url>"}
             AAD = "kairos-remote-v1|req|<ts>"
    response {"v": 1, "n": "<b64url 12B>", "c": "<b64url>"}
             AAD = "kairos-remote-v1|resp|<request n>"
    plaintext request  {"op": "...", "args": {...}}
    plaintext response {"ok": true, "result": ...} | {"ok": false, "error": "..."}

Protocol v1 remains fully compatible. Protocol v2 is additive: ``GET /v1/hello``
publishes ``protocol``, ``features`` and ``appVersion``; new operations add job
events/cancel, plan handoff and media transfer.

Config (``remote``)::

    {"enabled": false, "host": "0.0.0.0", "port": 8766, "secret": null,
     "allow_chat": true, "allow_plan": true, "allow_execute": true,
     "allow_kill": true, "device_name": "", "last_seen": null}

CLI: ``python -m kairos.remote_api pair`` prints the pairing link and a QR code.
"""

import base64
import collections
import hashlib
import ipaddress
import json
import logging
import os
import re
import secrets as _secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlparse

from kairos.jobs import Job, JobQueue
from kairos import safety

logger = logging.getLogger(__name__)

PROTOCOL = 1                 # envelope version (unchanged for v1 compatibility)
PROTOCOL_MIN = 1
PROTOCOL_MAX = 2
FEATURES = [
    "jobs", "job_progress", "job_cancel", "job_events",
    "plans", "plan_handoff", "media_transfer", "mdns",
]
MAX_BODY = 1_000_000
MAX_SKEW = 120               # seconds
NONCE_TTL = 300              # seconds a nonce (and its cached reply) is remembered
MAX_FAILURES = 10            # per IP per minute before 429
MAX_RESULT = 200_000         # characters returned per job result
MAX_OUTPUT_TAIL = 4_096      # bytes of streamed output kept for mobile polling
MAX_EVENTS = 200             # events retained per job
MAX_JOBS_KEPT = 50
MAX_CONNECTIONS = 32         # concurrent handler threads
SOCKET_TIMEOUT = 30          # seconds a single request may take (anti-slowloris)
MAX_CHUNK = 256 * 1024       # media chunk hard cap
MAX_MEDIA_BYTES = 2 * 1024 * 1024 * 1024
TRANSFER_TTL = 600           # seconds a media transfer token remains valid
MAX_AUDIT = 50
_INFO = b"kairos-remote-v1 aes-256-gcm"
_SALT = b"kairos-remote"
_B64URL_RE = re.compile(r"^[A-Za-z0-9_-]+$")


# ---------------------------------------------------------------------------
# Crypto helpers (shared test vectors with android/.../remote/Remote.kt)
# ---------------------------------------------------------------------------
def b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def b64d(s: str) -> bytes:
    s = (s or "").strip()
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def b64d_strict(s: str) -> bytes:
    """Decode canonical, unpadded base64url, rejecting anything else.

    ``urlsafe_b64decode`` silently ignores non-alphabet characters and accepts
    both the standard and URL-safe alphabets, which would let an attacker change
    the wire string while it decodes to the same bytes. Rejecting non-canonical
    input closes that replay/aliasing gap.
    """
    s = (s or "").strip()
    if not _B64URL_RE.match(s):
        raise ValueError("invalid base64url")
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def new_secret() -> str:
    return b64e(_secrets.token_bytes(32))


def derive_key(secret: str) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    raw = b64d(secret)
    if len(raw) < 32:
        raise ValueError("pairing secret is too short")
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=_SALT, info=_INFO).derive(raw)


def key_id(key: bytes) -> str:
    return hashlib.sha256(key).hexdigest()[:8]


def seal(key: bytes, plaintext: bytes, aad: bytes, nonce: bytes = None):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = nonce or os.urandom(12)
    return nonce, AESGCM(key).encrypt(nonce, plaintext, aad)


def open_sealed(key: bytes, nonce: bytes, ciphertext: bytes, aad: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return AESGCM(key).decrypt(nonce, ciphertext, aad)


def req_aad(ts: int) -> bytes:
    return f"kairos-remote-v1|req|{int(ts)}".encode("ascii")


def resp_aad(req_nonce_b64: str) -> bytes:
    return f"kairos-remote-v1|resp|{req_nonce_b64}".encode("ascii")


def client_allowed(addr: str) -> bool:
    """Only same-LAN callers: loopback, private (RFC 1918/ULA) or link-local."""
    try:
        ip = ipaddress.ip_address((addr or "").split("%", 1)[0])
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return ip.is_loopback or ip.is_private or ip.is_link_local


def lan_address() -> str:
    """Best guess at this PC's LAN IP (no packets are sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def pairing_link(host: str, port: int, secret: str, name: str = None) -> str:
    name = name or socket.gethostname()
    return f"kairos://pair?host={quote(host)}&port={int(port)}&key={secret}&name={quote(name)}"


def _inside(base: Path, target: Path) -> bool:
    try:
        base = base.resolve()
        target = target.resolve()
        return target == base or target.is_relative_to(base)
    except Exception:
        return False


def _safe_error(value) -> str:
    """Redact secrets and local filesystem paths from client/log errors."""
    text = safety.redact_secrets(str(value or ""))
    text = re.sub(r"[A-Za-z]:\\[^\s\"']+", "[path]", text)
    text = re.sub(r"(?:/home|/Users|/tmp)/[^\s\"']+", "[path]", text)
    return text[:500]


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------
class RemoteServer:
    def __init__(self, engine, cfg: dict = None, clock=time.time):
        self.engine = engine
        self.cfg = cfg or {}
        self.clock = clock
        secret = self.cfg.get("secret")
        if not secret:
            raise ValueError("remote.secret is not set; pair a phone first")
        self.key = derive_key(secret)
        self.kid = key_id(self.key)
        self.queue = JobQueue(getattr(engine, "job_store", None))
        self.jobs = collections.OrderedDict()
        self._job_objs = {}
        self._jobs_lock = threading.Lock()
        self._nonces = {}
        self._replies = {}
        self._nonce_lock = threading.Lock()
        self._failures = collections.defaultdict(collections.deque)
        self._failures_lock = threading.Lock()
        self._conns = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self._server = None
        self._thread = None
        self._host = str(self.cfg.get("host") or "0.0.0.0")
        self._lan_address = lan_address()
        self.device_name = str(self.cfg.get("device_name") or "")
        self.last_seen = self.cfg.get("last_seen")
        self.audit_log = collections.deque(maxlen=MAX_AUDIT)
        self._audit_lock = threading.Lock()
        self._transfers = {}
        self._transfers_lock = threading.Lock()

    # -- lifecycle ------------------------------------------------------
    def start(self):
        host = self._host or "0.0.0.0"
        port = int(self.cfg.get("port", 8766))
        server = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "KairosRemote/2"
            timeout = SOCKET_TIMEOUT

            def log_message(self, *a):
                return

            def _send(self, code, obj):
                body = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                try:
                    self.wfile.write(body)
                except Exception:
                    pass

            def do_GET(self):
                if not server._conns.acquire(blocking=False):
                    return self._send(503, {"error": "busy"})
                try:
                    if not client_allowed(self.client_address[0]):
                        return self._send(403, {"error": "forbidden"})
                    if self.path == "/v1/hello":
                        return self._send(200, server.hello())
                    self._send(404, {"error": "not found"})
                finally:
                    server._conns.release()

            def do_POST(self):
                if not server._conns.acquire(blocking=False):
                    return self._send(503, {"error": "busy"})
                try:
                    ip = self.client_address[0]
                    if not client_allowed(ip):
                        return self._send(403, {"error": "forbidden"})
                    if self.path != "/v1/rpc":
                        return self._send(404, {"error": "not found"})
                    try:
                        length = int(self.headers.get("Content-Length") or 0)
                    except ValueError:
                        length = 0
                    if length <= 0 or length > MAX_BODY:
                        return self._send(413, {"error": "bad size"})
                    raw = self.rfile.read(length)
                    if server._rate_limited(ip):
                        return self._send(429, {"error": "too many failures"})
                    code, obj = server.handle_raw(raw, ip)
                    self._send(code, obj)
                finally:
                    server._conns.release()

        self._server = ThreadingHTTPServer((host, port), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True,
                                        name="kairos-remote")
        self._thread.start()
        return self

    @property
    def port(self) -> int:
        return self._server.server_address[1] if self._server else 0

    def stop(self):
        server, self._server = self._server, None
        if server:
            try:
                server.shutdown()
            except Exception:
                pass
            try:
                server.server_close()
            except Exception:
                pass
        self._thread = None
        with self._transfers_lock:
            self._transfers.clear()

    def status(self) -> dict:
        return {
            "running": self._server is not None,
            "host": self._host,
            "port": self.port or int(self.cfg.get("port", 8766)),
            "kid": self.kid,
            "device_name": self.device_name,
            "last_seen": self.last_seen,
            "queue_depth": self.queue.pending(),
        }

    def hello(self) -> dict:
        from kairos import __version__
        return {
            "service": "kairos-remote",
            "kid": self.kid,
            "protocol": {"min": PROTOCOL_MIN, "max": PROTOCOL_MAX},
            "appVersion": __version__,
            "platform": "desktop",
            "name": socket.gethostname(),
            "features": list(FEATURES),
            # Keep the v1 field for older clients.
            "v": PROTOCOL,
        }

    def audit(self, limit: int = MAX_AUDIT) -> list:
        with self._audit_lock:
            return list(self.audit_log)[-max(1, int(limit)):][::-1]

    def _record_audit(self, op, ok, error, ip, duration):
        with self._audit_lock:
            self.audit_log.append({
                "ts": self.clock(),
                "op": str(op or ""),
                "ok": bool(ok),
                "error": _safe_error(error)[:200],
                "source": str(ip or ""),
                "duration_ms": int(max(0.0, duration) * 1000),
            })

    # -- request handling ------------------------------------------------
    def _rate_limited(self, ip) -> bool:
        now = self.clock()
        with self._failures_lock:
            q = self._failures.get(ip)
            if q is None:
                return False
            while q and now - q[0] > 60:
                q.popleft()
            if not q:
                self._failures.pop(ip, None)
                return False
            return len(q) >= MAX_FAILURES

    def _fail(self, ip, code=401, msg="unauthorized"):
        with self._failures_lock:
            self._failures[ip].append(self.clock())
        return code, {"error": msg}

    def _claim_nonce(self, nonce: bytes):
        """Return ``(is_new, cached_reply)``.

        Nonces are keyed on the **raw bytes** (hex), not the base64 text, so an
        attacker cannot alias the wire string to bypass replay defence. A seen
        nonce returns the cached sealed reply while it is still fresh, so a
        client that retries after a lost response gets the same answer.
        """
        key = nonce.hex()
        now = self.clock()
        with self._nonce_lock:
            for k in [k for k, t in self._nonces.items() if now - t > NONCE_TTL]:
                del self._nonces[k]
            for k in [k for k, (t, _c, _o) in self._replies.items() if now - t > NONCE_TTL]:
                del self._replies[k]
            if key in self._nonces:
                cached = self._replies.get(key)
                return False, (cached[1], cached[2]) if cached else None
            self._nonces[key] = now
            return True, None

    def _remember_reply(self, nonce: bytes, code, obj):
        with self._nonce_lock:
            self._replies[nonce.hex()] = (self.clock(), code, obj)

    def handle_raw(self, raw: bytes, ip: str = "127.0.0.1"):
        started = self.clock()
        op = ""
        try:
            env = json.loads(raw.decode("utf-8"))
            ts = int(env["ts"])
            n = str(env.get("n") or "")
            nonce = b64d_strict(n)
            ct = b64d_strict(str(env.get("c") or ""))
        except Exception:
            self._record_audit("", False, "bad request", ip, self.clock() - started)
            return self._fail(ip, 400, "bad request")
        if env.get("v") != PROTOCOL or env.get("kid") != self.kid or len(nonce) != 12:
            self._record_audit("", False, "bad envelope", ip, self.clock() - started)
            return self._fail(ip)
        if abs(self.clock() - ts) > MAX_SKEW:
            self._record_audit("", False, "stale request", ip, self.clock() - started)
            return self._fail(ip, 401, "stale request (check the clocks)")
        try:
            req = json.loads(open_sealed(self.key, nonce, ct, req_aad(ts)).decode("utf-8"))
            if not isinstance(req, dict):
                raise ValueError("request payload must be an object")
        except Exception:
            self._record_audit("", False, "unauthorized", ip, self.clock() - started)
            return self._fail(ip)
        op = str(req.get("op") or "")
        fresh, cached = self._claim_nonce(nonce)
        if not fresh:
            if cached is not None:
                return cached
            self._record_audit(op, False, "replayed request", ip, self.clock() - started)
            return self._fail(ip, 401, "replayed request")
        try:
            args = req.get("args") or {}
            name = str(args.get("client_name") or "").strip()
            if name:
                self.device_name = name[:80]
            self.last_seen = self.clock()
            result = {"ok": True, "result": self.dispatch(op, args)}
            self._record_audit(op, True, "", ip, self.clock() - started)
        except Exception as e:  # noqa: BLE001 - reported to the paired client only
            safe_error = _safe_error(e)
            logger.warning("remote op %r failed: %s", op, safe_error)
            self._record_audit(op, False, safe_error, ip, self.clock() - started)
            result = {"ok": False, "error": safe_error}
        rn, rc = seal(self.key, json.dumps(result).encode("utf-8"), resp_aad(n))
        code, obj = 200, {"v": PROTOCOL, "n": b64e(rn), "c": b64e(rc)}
        self._remember_reply(nonce, code, obj)
        return code, obj

    # -- permissions -----------------------------------------------------
    def _allowed(self, key: str, default: bool = True) -> bool:
        return bool(self.cfg.get(key, default))

    def _require(self, key: str, default: bool = True):
        if not self._allowed(key, default):
            raise PermissionError(f"remote permission '{key}' is disabled")

    # -- operations ------------------------------------------------------
    def dispatch(self, op, args: dict):
        args = args or {}
        if op == "ping":
            from kairos import __version__
            character = None
            try:
                character = (self.engine.active_character_profile() or {}).get("name")
            except Exception:
                pass
            return {
                "name": socket.gethostname(), "version": __version__,
                "character": character, "busy": self.queue.pending(),
                "protocol": {"min": PROTOCOL_MIN, "max": PROTOCOL_MAX},
                "features": list(FEATURES),
            }
        if op == "chat":
            self._require("allow_chat")
            prompt = str(args.get("prompt") or "").strip()
            if not prompt:
                raise ValueError("prompt is required")
            return str(self.engine.chat(prompt))[:MAX_RESULT]
        if op == "submit":
            mode = str(args.get("mode") or "chat").strip().lower()
            if mode not in ("chat", "plan", "execute"):
                raise ValueError(f"unknown mode '{mode}'")
            if mode == "plan":
                self._require("allow_plan")
            elif mode == "execute":
                self._require("allow_execute")
            else:
                self._require("allow_chat")
            return self.submit(str(args.get("prompt") or ""), mode)
        if op == "job":
            return self.job(str(args.get("id") or ""))
        if op == "jobs":
            with self._jobs_lock:
                return [self._public(j) for j in reversed(self.jobs.values())]
        if op == "job_events":
            return self.job_events(str(args.get("id") or ""), int(args.get("after") or 0))
        if op == "cancel":
            return self.cancel(str(args.get("id") or ""))
        if op == "plans":
            self._require("allow_plan")
            return list(self.engine.plan_list(limit=int(args.get("limit") or 50)) or [])
        if op == "plan":
            self._require("allow_plan")
            plan = self.engine.plan_get(str(args.get("id") or ""))
            if not plan:
                raise KeyError(f"no plan '{args.get('id')}'")
            return plan
        if op == "plan_submit":
            self._require("allow_execute")
            return self.plan_submit(str(args.get("goal") or ""),
                                    args.get("steps") or [],
                                    str(args.get("mode") or "execute"))
        if op == "media_download":
            self._require("allow_media_transfer")
            return self.media_download(str(args.get("url") or ""),
                                       str(args.get("format") or "mp4"))
        if op == "file_chunk":
            self._require("allow_media_transfer")
            return self.file_chunk(str(args.get("token") or ""),
                                   int(args.get("offset") or 0),
                                   int(args.get("length") or MAX_CHUNK))
        if op == "kill":
            self._require("allow_kill")
            if args.get("confirm") is not True:
                raise ValueError("kill needs confirm=true")
            threading.Thread(target=self.engine.emergency_kill, daemon=True).start()
            return "Kill switch engaged on the PC."
        raise ValueError(f"unknown op '{op}'")

    def _new_record(self, prompt, mode):
        return {
            "id": None, "prompt": str(prompt)[:500], "mode": mode or "default",
            "status": "queued", "progress": "", "output_tail": "",
            "plan_id": None, "steps": [], "result": None, "error": None,
            "created": self.clock(), "finished": None,
            "events": [], "seq": 0,
        }

    def submit(self, prompt: str, mode: str = None) -> dict:
        prompt = str(prompt or "").strip()
        if not prompt:
            raise ValueError("prompt is required")
        mode = mode if mode in ("chat", "plan", "execute") else None
        rec = self._new_record(prompt, mode)
        job_ref = {}

        def run(emit_chunk, emit_progress):
            job = job_ref["job"]
            if job.cancelled():
                return {"cancelled": True, "text": "Cancelled."}
            if mode == "chat":
                return self.engine.chat(prompt, progress=emit_progress)
            try:
                return self.engine.run_agent(
                    prompt, mode=mode, progress=emit_progress,
                    cancel_event=job.cancel_event)
            except TypeError:
                # Older engines / test doubles may not accept cancel_event.
                return self.engine.run_agent(prompt, mode=mode, progress=emit_progress)

        def on_start(_id):
            rec["status"] = "running"
            self._append_event(rec, "status", "running")

        def on_progress(_id, text):
            rec["progress"] = str(text)[-500:]
            self._append_event(rec, "progress", rec["progress"])

        def on_chunk(_id, text):
            text = str(text or "")
            rec["output_tail"] = (rec["output_tail"] + text)[-MAX_OUTPUT_TAIL:]
            self._append_event(rec, "output", text[-1000:])

        def on_done(_id, result):
            if isinstance(result, dict):
                if result.get("cancelled"):
                    rec.update(status="cancelled", result=str(result.get("text") or ""),
                               finished=self.clock())
                    self._append_event(rec, "done", "cancelled")
                    return
                rec["plan_id"] = result.get("plan_id") or rec.get("plan_id")
                rec["steps"] = result.get("steps") or rec.get("steps") or []
                result = result.get("text") or json.dumps(result, default=str, indent=1)
            rec.update(status="done", result=str(result)[:MAX_RESULT],
                       finished=self.clock())
            self._append_event(rec, "done", "done")

        def on_error(_id, exc):
            rec.update(status="error", error=str(exc)[:500], finished=self.clock())
            self._append_event(rec, "error", rec["error"])

        def on_cancel(_id):
            rec.update(status="cancelled", finished=self.clock())
            self._append_event(rec, "done", "cancelled")

        job = Job(run, label="remote", on_start=on_start, on_progress=on_progress,
                  on_chunk=on_chunk, on_done=on_done, on_error=on_error,
                  on_cancel=on_cancel)
        job_ref["job"] = job
        rec["id"] = job.id
        with self._jobs_lock:
            self.jobs[job.id] = rec
            self._job_objs[job.id] = job
            while len(self.jobs) > MAX_JOBS_KEPT:
                old_id, _ = self.jobs.popitem(last=False)
                self._job_objs.pop(old_id, None)
        self.queue.submit(job)
        return {"id": job.id}

    def _append_event(self, rec, kind, text):
        with self._jobs_lock:
            if rec.get("id") is None:
                return
            rec["seq"] = int(rec.get("seq", 0)) + 1
            rec.setdefault("events", []).append({
                "seq": rec["seq"], "type": kind,
                "text": str(text or "")[:1000], "ts": self.clock(),
            })
            if len(rec["events"]) > MAX_EVENTS:
                del rec["events"][:len(rec["events"]) - MAX_EVENTS]

    def job(self, job_id: str) -> dict:
        with self._jobs_lock:
            rec = self.jobs.get(job_id)
            if rec is None:
                raise KeyError(f"no job '{job_id}'")
            return self._job_record(rec)

    def job_events(self, job_id: str, after: int = 0) -> dict:
        with self._jobs_lock:
            rec = self.jobs.get(job_id)
            if rec is None:
                raise KeyError(f"no job '{job_id}'")
            events = [e for e in rec.get("events", []) if int(e.get("seq", 0)) > after]
            return {
                "events": events,
                "next": int(events[-1]["seq"]) if events else int(after),
                "done": rec.get("status") in ("done", "error", "cancelled"),
            }

    def cancel(self, job_id: str) -> dict:
        status = self.queue.cancel(job_id)
        with self._jobs_lock:
            rec = self.jobs.get(job_id)
        if rec is None:
            return {"id": job_id, "status": "not_found"}
        if status == "queued":
            rec.update(status="cancelled", finished=self.clock())
            self._append_event(rec, "done", "cancelled")
            return {"id": job_id, "status": "cancelled"}
        if status == "running":
            rec["status"] = "cancelling"
            self._append_event(rec, "status", "cancellation_requested")
            return {"id": job_id, "status": "cancellation_requested"}
        return {"id": job_id, "status": "not_found"}

    def _job_record(self, rec) -> dict:
        return {
            "id": rec.get("id"), "prompt": rec.get("prompt"),
            "mode": rec.get("mode"), "status": rec.get("status"),
            "progress": rec.get("progress"), "output_tail": rec.get("output_tail"),
            "plan_id": rec.get("plan_id"), "steps": rec.get("steps") or [],
            "result": rec.get("result"), "error": rec.get("error"),
            "created": rec.get("created"), "finished": rec.get("finished"),
        }

    @staticmethod
    def _public(rec):
        return {k: rec.get(k) for k in
                ("id", "prompt", "mode", "status", "progress", "created")}

    # -- plan handoff -----------------------------------------------------
    def plan_submit(self, goal: str, steps, mode: str = "execute") -> dict:
        goal = str(goal or "").strip()
        if not goal:
            raise ValueError("goal is required")
        if not isinstance(steps, list):
            raise ValueError("steps must be a list")
        clean = [str(s).strip() for s in steps if str(s).strip()]
        if not clean:
            raise ValueError("at least one non-empty step is required")
        if len(clean) > 20:
            raise ValueError("too many steps (maximum 20)")
        plan_id = self.engine.plan_create(goal, clean)
        rec = self._new_record(goal, mode)
        rec["plan_id"] = plan_id
        rec["steps"] = clean
        job_ref = {}

        def run(emit_chunk, emit_progress):
            job = job_ref["job"]
            if job.cancelled():
                return {"cancelled": True, "plan_id": plan_id, "steps": clean,
                        "text": "Cancelled."}
            try:
                return self.engine.run_plan(plan_id, progress=emit_progress,
                                            cancel_event=job.cancel_event)
            except TypeError:
                return self.engine.run_plan(plan_id, progress=emit_progress)

        def on_start(_id):
            rec["status"] = "running"

        def on_progress(_id, text):
            rec["progress"] = str(text)[-500:]
            self._append_event(rec, "progress", rec["progress"])

        def on_chunk(_id, text):
            text = str(text or "")
            rec["output_tail"] = (rec["output_tail"] + text)[-MAX_OUTPUT_TAIL:]
            self._append_event(rec, "output", text[-1000:])

        def on_done(_id, result):
            if isinstance(result, dict):
                rec["plan_id"] = result.get("plan_id") or plan_id
                rec["steps"] = result.get("steps") or clean
                if result.get("cancelled"):
                    rec.update(status="cancelled", finished=self.clock(),
                               result=str(result.get("text") or ""))
                    self._append_event(rec, "done", "cancelled")
                    return
                result = result.get("text") or json.dumps(result, default=str, indent=1)
            rec.update(status="done", result=str(result)[:MAX_RESULT],
                       finished=self.clock())
            self._append_event(rec, "done", "done")

        def on_error(_id, exc):
            rec.update(status="error", error=str(exc)[:500], finished=self.clock())
            self._append_event(rec, "error", rec["error"])

        def on_cancel(_id):
            rec.update(status="cancelled", finished=self.clock())
            self._append_event(rec, "done", "cancelled")

        job = Job(run, label="remote-plan", on_start=on_start, on_progress=on_progress,
                  on_chunk=on_chunk, on_done=on_done, on_error=on_error,
                  on_cancel=on_cancel)
        job_ref["job"] = job
        rec["id"] = job.id
        with self._jobs_lock:
            self.jobs[job.id] = rec
            self._job_objs[job.id] = job
            while len(self.jobs) > MAX_JOBS_KEPT:
                old_id, _ = self.jobs.popitem(last=False)
                self._job_objs.pop(old_id, None)
        self.queue.submit(job)
        return {"id": job.id, "plan_id": plan_id}

    # -- media transfer ---------------------------------------------------
    def _media_root(self) -> Path:
        try:
            return Path(self.engine.media.media_dir).resolve()
        except Exception:
            root = self.cfg.get("media_root")
            if root:
                return Path(root).resolve()
            storage = (getattr(self.engine, "config", {}) or {}).get("storage_root")
            return (Path(storage or Path.home()) / "Kairos" / "Media").resolve()

    @staticmethod
    def _validate_media_url(url: str):
        parsed = urlparse(str(url or "").strip())
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("media URL must be http(s)")
        if parsed.username or parsed.password:
            raise ValueError("media URL must not contain credentials")
        host = (parsed.hostname or "").lower().strip(".")
        if (not host or host == "localhost" or host.endswith(".localhost")
                or host in ("169.254.169.254", "metadata.google.internal")):
            raise ValueError("media URL targets a blocked host")
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None and (ip.is_loopback or ip.is_private or ip.is_link_local
                               or ip.is_reserved or ip.is_unspecified
                               or ip.is_multicast):
            raise ValueError("media URL targets a private/blocked address")
        return url

    def media_download(self, url: str, fmt: str = "mp4") -> dict:
        url = self._validate_media_url(url)
        fmt = "mp3" if str(fmt).lower() == "mp3" else "mp4"
        data = self.engine.download_media(url, fmt)
        path = Path(str(data.get("path") or ""))
        root = self._media_root()
        if not path or not _inside(root, path) or not path.is_file():
            raise ValueError("downloaded file is outside the media root")
        size = path.stat().st_size
        if size > MAX_MEDIA_BYTES:
            raise ValueError("downloaded file is too large for remote transfer")
        token = _secrets.token_urlsafe(24)
        with self._transfers_lock:
            self._transfers[token] = {
                "kid": self.kid, "path": str(path), "size": size,
                "expires": self.clock() + TRANSFER_TTL,
            }
        return {
            "id": data.get("id"), "title": data.get("title") or path.stem,
            "size": size, "sha256": safety.sha256_file(path),
            "transfer_token": token, "expires": self.clock() + TRANSFER_TTL,
        }

    def file_chunk(self, token: str, offset: int = 0, length: int = MAX_CHUNK) -> dict:
        with self._transfers_lock:
            item = self._transfers.get(str(token))
            if not item or item["kid"] != self.kid:
                raise ValueError("invalid or expired transfer token")
            if self.clock() > item["expires"]:
                self._transfers.pop(str(token), None)
                raise ValueError("invalid or expired transfer token")
            path = Path(item["path"])
            size = int(item["size"])
        if offset < 0 or length <= 0:
            raise ValueError("invalid chunk range")
        length = min(int(length), MAX_CHUNK)
        if offset > size:
            raise ValueError("offset past end of file")
        with path.open("rb") as f:
            f.seek(offset)
            data = f.read(length)
        return {
            "data": base64.b64encode(data).decode("ascii"),
            "offset": offset, "length": len(data), "size": size,
            "eof": offset + len(data) >= size,
        }


# ---------------------------------------------------------------------------
# Client (used by tests and for PC-to-PC scripting)
# ---------------------------------------------------------------------------
def call(host: str, port: int, secret: str, op: str, args: dict = None, timeout: float = 30):
    import urllib.request
    key = derive_key(secret)
    ts = int(time.time())
    nonce, ct = seal(key, json.dumps({"op": op, "args": args or {}}).encode("utf-8"), req_aad(ts))
    n = b64e(nonce)
    body = json.dumps({"v": PROTOCOL, "kid": key_id(key), "ts": ts, "n": n, "c": b64e(ct)}).encode()
    req = urllib.request.Request(f"http://{host}:{port}/v1/rpc", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        env = json.loads(r.read().decode("utf-8"))
    out = json.loads(open_sealed(key, b64d(env["n"]), b64d(env["c"]), resp_aad(n)))
    if not out.get("ok"):
        raise RuntimeError(out.get("error"))
    return out.get("result")


def pair(cfg: dict, save) -> str:
    """Create a new secret (revoking any paired phone) and return the pairing link."""
    remote = cfg.setdefault("remote", {})
    secret = new_secret()
    remote["secret"] = secret
    save(cfg)
    try:
        from kairos.config import _keyring_get
        if _keyring_get("remote_secret") != secret:
            logger.warning("The pairing secret could not be stored in the OS keyring; "
                           "it will be lost on restart. Set it manually before pairing.")
    except Exception:
        pass
    host = remote.get("host") or "0.0.0.0"
    if host in ("0.0.0.0", "::", ""):
        host = lan_address()
    return pairing_link(host, int(remote.get("port", 8766)), secret)


class EchoEngine:
    """Deterministic stand-in engine for protocol tests (no LLM needed)."""

    def __init__(self):
        self._plans = {}

    def active_character_profile(self):
        return {"name": "Echo"}

    def chat(self, prompt, progress=None):
        return f"echo: {prompt}"

    def run_agent(self, prompt, mode=None, progress=None, cancel_event=None):
        if progress:
            progress("step 1/1")
        time.sleep(0.2)
        return {"mode": mode or "chat", "text": f"done [{mode or 'default'}]: {prompt}"}

    def plan_create(self, goal, steps=None):
        import uuid
        pid = uuid.uuid4().hex[:12]
        self._plans[pid] = {
            "id": pid, "goal": goal, "status": "pending",
            "steps": [{"id": f"{pid}-{i}", "idx": i, "title": str(s), "status": "pending",
                       "result": ""} for i, s in enumerate(steps or [], 1)],
        }
        return pid

    def plan_get(self, plan_id):
        return self._plans.get(plan_id)

    def plan_list(self, limit=50):
        return list(self._plans.values())[-limit:]

    def run_plan(self, plan_id, progress=None, cancel_event=None):
        plan = self._plans.get(plan_id)
        if not plan:
            raise KeyError(plan_id)
        for i, step in enumerate(plan.get("steps", []), 1):
            if cancel_event is not None and cancel_event.is_set():
                plan["status"] = "cancelled"
                return {"cancelled": True, "plan_id": plan_id, "steps": plan["steps"],
                        "text": "Cancelled."}
            step["status"] = "done"
            if progress:
                progress(f"step {i}/{len(plan['steps'])}")
        plan["status"] = "done"
        return {"mode": "execute", "plan_id": plan_id, "steps": plan["steps"],
                "text": f"done plan: {plan['goal']}"}

    def emergency_kill(self):
        return True


def _main(argv=None):
    import argparse
    p = argparse.ArgumentParser(prog="python -m kairos.remote_api")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pair", help="create a new pairing link/QR (revokes the old phone)")
    t = sub.add_parser("serve-test", help="serve with an echo engine (for app tests)")
    t.add_argument("--port", type=int, default=8766)
    t.add_argument("--host", default="127.0.0.1")
    t.add_argument("--secret", required=True)
    a = p.parse_args(argv)
    if a.cmd == "pair":
        from kairos.config import load_config, save_config
        cfg = load_config()
        link = pair(cfg, save_config)
        print("Pairing link (keep it private):\n" + link)
        try:
            import qrcode
            qr = qrcode.QRCode(border=1)
            qr.add_data(link)
            qr.print_ascii(invert=True)
        except Exception:
            pass
        print("Set remote.enabled to true in Kairos (Edit -> Mobile & Remote) and start it.")
        return 0
    srv = RemoteServer(EchoEngine(), {"host": a.host, "port": a.port,
                                      "secret": a.secret}).start()
    print(f"kairos-remote test server on {a.host}:{srv.port}", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
