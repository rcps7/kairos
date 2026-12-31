"""Run a Kairos skill in an isolated subprocess.

The child gets a *proxy* engine that can only call a small, whitelisted subset
of engine methods (RPC back to the parent, which enforces the active
character's capabilities). The child runs in a fresh interpreter, a temporary
working directory, and a stripped environment (no secrets), with a hard
timeout.

Note: this is process isolation, not a hardened OS sandbox; container isolation
is planned. Use it to contain accidental damage and keep secrets out of skills.
"""

import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from kairos import safety

logger = logging.getLogger(__name__)

ALLOWED_METHODS = {
    "ask_llm", "search_web", "scrape_page", "learn_from_page",
    "add_memory", "recall",
    "download_media", "read_email", "send_email",
    "list_ports", "open_port", "close_port", "write_port", "read_port",
}

PERMISSION_METHODS = {
    "llm": {"ask_llm"},
    "network": {"search_web", "scrape_page", "learn_from_page",
                "download_media", "read_email", "send_email"},
    "memory": {"add_memory", "recall"},
    "serial": {"list_ports", "open_port", "close_port", "write_port", "read_port"},
}


def allowed_methods(permissions) -> set:
    """Flat/legacy skills keep the historical allowlist; packaged skills are
    restricted to their manifest permissions."""
    if permissions is None:
        return set(ALLOWED_METHODS)
    out = set()
    for perm in permissions:
        out |= PERMISSION_METHODS.get(str(perm), set())
    return out


class SandboxUnavailable(RuntimeError):
    """Raised when the sandbox itself cannot run (not a skill error)."""

_CHILD = r'''
import json, sys
repo, skill_path, args_json = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, repo)


def _emit(obj):
    print(json.dumps(obj))
    sys.stdout.flush()


def rpc(method, **kwargs):
    sys.stdout.write(json.dumps({"rpc": {"method": method, "args": kwargs}}) + "\n")
    sys.stdout.flush()
    line = sys.stdin.readline()
    if not line:
        raise RuntimeError("parent closed the connection")
    msg = json.loads(line)
    if "error" in msg:
        raise RuntimeError(msg["error"])
    return msg.get("result")


class ProxyEngine:
    def ask_llm(self, prompt, **k): return rpc("ask_llm", prompt=prompt)
    def search_web(self, query, max_results=10): return rpc("search_web", query=query, max_results=max_results)
    def scrape_page(self, url): return rpc("scrape_page", url=url)
    def learn_from_page(self, url): return rpc("learn_from_page", url=url)
    def add_memory(self, content): return rpc("add_memory", content=content)
    def recall(self, query, limit=8): return rpc("recall", query=query, limit=limit)
    def download_media(self, url, fmt="mp4"): return rpc("download_media", url=url, fmt=fmt)
    def read_email(self, limit=10): return rpc("read_email", limit=limit)
    def send_email(self, to, subject, body): return rpc("send_email", to=to, subject=subject, body=body)
    def list_ports(self): return rpc("list_ports")
    def open_port(self, device, baudrate=None): return rpc("open_port", device=device, baudrate=baudrate)
    def close_port(self, device): return rpc("close_port", device=device)
    def write_port(self, device, text): return rpc("write_port", device=device, text=text)
    def read_port(self, device, size=1024): return rpc("read_port", device=device, size=size)


try:
    import importlib.util
    spec = importlib.util.spec_from_file_location("kairos_sandbox_skill", skill_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load skill module")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    from kairos.skills.base import Skill
    cls = None
    for v in vars(mod).values():
        if isinstance(v, type) and issubclass(v, Skill) and v is not Skill:
            cls = v
            break
    if cls is None:
        _emit({"done": True, "error": "no Skill subclass found"})
        sys.exit(0)
    args = json.loads(args_json)
    out = cls().run(ProxyEngine(), **args)
    _emit({"done": True, "result": str(out)})
except Exception as e:
    _emit({"done": True, "error": str(e)})
'''


def _install_root() -> str:
    import kairos
    return str(Path(kairos.__file__).resolve().parent.parent)


def _child_env(platform: str = None):
    """Build a stripped, non-secret environment for skill subprocesses.

    Must behave the same on Windows and POSIX: provide a usable PATH and
    temporary directory, preserve the user's home, and on Linux/macOS keep the
    display/session variables so generated skills that open Qt windows work.
    """
    platform = platform or sys.platform
    env = {
        "TEMP": tempfile.gettempdir(),
        "TMP": tempfile.gettempdir(),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    if platform == "win32":
        sysroot = os.environ.get("SystemRoot", "")
        if sysroot:
            env["SystemRoot"] = sysroot
        parts = []
        exe_dir = os.path.dirname(sys.executable)
        if exe_dir:
            parts.append(exe_dir)
        if sysroot:
            parts.append(os.path.join(sysroot, "System32"))
        env["PATH"] = os.pathsep.join(parts)
    else:
        base_path = os.environ.get("PATH") or "/usr/local/bin:/usr/bin:/bin"
        exe_dir = os.path.dirname(sys.executable)
        env["PATH"] = (os.pathsep.join([exe_dir, base_path])
                       if exe_dir else base_path)
        for key in ("LANG", "LC_ALL", "LANGUAGE", "TZ",
                    "DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR",
                    "DBUS_SESSION_BUS_ADDRESS", "QT_QPA_PLATFORM",
                    "QT_QPA_PLATFORM_PLUGIN_PATH"):
            if os.environ.get(key):
                env[key] = os.environ[key]
    # Non-secret profile paths are needed for Python/pathlib on both systems.
    for key in ("USERPROFILE", "HOME", "HOMEDRIVE", "HOMEPATH",
                "APPDATA", "LOCALAPPDATA", "USER", "USERNAME"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    if platform != "win32" and "HOME" not in env:
        env["HOME"] = str(Path.home())
    return env


def pump_rpc(proc, engine, timeout: float = 30.0, permissions=None) -> str:
    """Serve a running child's stdio RPC requests until it returns a result."""
    permitted = allowed_methods(permissions)
    killer = threading.Timer(timeout, proc.kill)
    killer.start()
    try:
        saw_output = False
        while True:
            line = proc.stdout.readline()
            if not line:
                break
            saw_output = True
            try:
                msg = json.loads(line)
            except Exception:
                continue
            if msg.get("done"):
                if msg.get("error"):
                    raise RuntimeError(safety.redact_secrets(str(msg["error"])))
                return msg.get("result", "")
            rpc = msg.get("rpc")
            if rpc:
                method = rpc.get("method")
                a = rpc.get("args", {})
                try:
                    if method not in permitted:
                        raise PermissionError(
                            f"skill permission denied for method '{method}'")
                    result = getattr(engine, method)(**a)
                    if not isinstance(result, (str, int, float, bool, type(None),
                                               dict, list)):
                        result = str(result)
                    proc.stdin.write(json.dumps({"result": result}) + "\n")
                except Exception as e:
                    proc.stdin.write(json.dumps({"error": safety.redact_secrets(str(e))}) + "\n")
                proc.stdin.flush()
        if not saw_output:
            raise SandboxUnavailable("skill sandbox produced no output")
        raise RuntimeError("skill sandbox ended without a result")
    finally:
        killer.cancel()
        try:
            proc.kill()
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except Exception:
            pass


def run_skill_sandboxed(skill_path, engine, args=None, timeout: float = 30.0,
                        permissions=None) -> str:
    skill_path = Path(skill_path)
    with tempfile.TemporaryDirectory(prefix="kairos_skill_") as cwd:
        errf = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
        try:
            proc = subprocess.Popen(
                [sys.executable, "-c", _CHILD, _install_root(), str(skill_path),
                 json.dumps(args or {})],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errf,
                text=True, encoding="utf-8", errors="replace",
                cwd=cwd, env=_child_env(),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as e:
            errf.close()
            raise SandboxUnavailable(str(e)) from e
        job = None
        try:
            from kairos.win_job import WindowsJob
            job = WindowsJob()
            if job.assign(proc):
                logger.debug("Skill subprocess assigned to Windows Job Object.")
        except Exception:
            job = None
        try:
            return pump_rpc(proc, engine, timeout, permissions=permissions)
        except SandboxUnavailable:
            detail = ""
            try:
                errf.seek(0)
                detail = errf.read()[-1500:].strip()
            except Exception:
                pass
            if detail:
                raise SandboxUnavailable(
                    "skill sandbox produced no output: "
                    + safety.redact_secrets(detail)) from None
            raise
        finally:
            if job:
                job.close()
            try:
                errf.close()
            except Exception:
                pass