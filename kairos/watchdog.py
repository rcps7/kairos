"""Kairos Watchdog / Kill Switch.

A lightweight, standalone process (stdlib only) that supervises the Kairos
agent. It can:

  * force-terminate Kairos on demand (kill switch), triggered by:
      - creating the kill-switch file
      - sending "KILL" to the local kill socket
      - running with ``--kill``
  * auto-kill Kairos if its heartbeat goes stale (hung / rogue process);
  * restart Kairos after an unexpected process exit, capped by default at three
    restarts per hour. Intentional exits, the kill-switch file and ``--kill``
    never trigger a restart.

Usage:
  python -m kairos.watchdog                 # visible diagnostics
  python -m kairos.watchdog --quiet         # log file only (used by run.bat)
  python -m kairos.watchdog --kill          # engage the kill switch immediately
"""

import argparse
import collections
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

CONFIG_DIR = Path.home() / ".kairos"
HEARTBEAT_FILE = CONFIG_DIR / "heartbeat"
PID_FILE = CONFIG_DIR / "kairos.pid"
KILLSWITCH_FILE = CONFIG_DIR / "KILLSWITCH"
TOKEN_FILE = CONFIG_DIR / "watchdog.token"
LOCK_FILE = CONFIG_DIR / "watchdog.lock"
LOG_DIR = CONFIG_DIR / "logs"
LOG_FILE = LOG_DIR / "watchdog.log"

DEFAULT_HEARTBEAT_TIMEOUT = 60  # seconds
DEFAULT_KILL_PORT = 50055
DEFAULT_MAX_RESTARTS = 3
RESTART_WINDOW = 3600  # seconds

logger = logging.getLogger("kairos.watchdog")


def _setup_logging(quiet: bool = False, log_path: Path = None):
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    fmt = logging.Formatter("%(asctime)s [watchdog] %(levelname)s %(message)s")
    if quiet:
        path = Path(log_path or LOG_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3,
                                      encoding="utf-8")
    else:
        handler = logging.StreamHandler()
    handler.setFormatter(fmt)
    logger.addHandler(handler)
    logger.propagate = False


def read_pid():
    if PID_FILE.exists():
        try:
            return int(PID_FILE.read_text().strip())
        except (ValueError, OSError):
            return None
    return None


def read_token():
    try:
        if TOKEN_FILE.exists():
            return TOKEN_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    return ""


def _pid_alive(pid) -> bool:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            out = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).stdout
            return str(pid) in out
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _is_python_process(pid) -> bool:
    """Best-effort: confirm the PID is a Python process before killing it."""
    if sys.platform != "win32":
        return True
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout.lower()
        return "python" in out
    except Exception:
        return True  # if we cannot check, don't block the kill


def kill_process(pid):
    """Terminate the process with the given PID. Returns True on success."""
    if pid is None:
        logger.error("no kairos.pid found.")
        return False
    if not _is_python_process(pid):
        logger.error("PID %s is not a Python process; refusing to kill "
                     "(possible PID reuse).", pid)
        return False
    if sys.platform == "win32":
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                           capture_output=True, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            logger.info("terminated Kairos PID %s.", pid)
            return True
        except Exception as e:
            logger.error("taskkill failed: %s", e)
            return False
    import signal
    try:
        os.kill(pid, signal.SIGKILL)
        logger.info("terminated Kairos PID %s.", pid)
        return True
    except Exception as e:
        logger.error("kill failed: %s", e)
        return False


class KillSocketServer(threading.Thread):
    """Listens on localhost and triggers the kill switch on a KILL command."""

    def __init__(self, port, on_kill, host="127.0.0.1", token_provider=None):
        super().__init__(daemon=True)
        self.port = port
        self.host = host
        self.on_kill = on_kill
        self.token_provider = token_provider or read_token
        self._stop = threading.Event()

    def run(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            srv.bind((self.host, self.port))
        except OSError as e:
            logger.error("kill socket bind failed: %s", e)
            return
        srv.listen(5)
        srv.settimeout(1.0)
        while not self._stop.is_set():
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                try:
                    data = conn.recv(128).decode("utf-8", "ignore").strip()
                except OSError:
                    continue
                parts = data.split()
                verb = parts[0].upper() if parts else ""
                supplied = parts[1] if len(parts) > 1 else ""
                if verb in ("KILL", "SHUTDOWN", "STOP"):
                    try:
                        token = self.token_provider() if callable(self.token_provider) else ""
                    except Exception:
                        token = ""
                    if token and supplied != token:
                        logger.warning("rejected unauthenticated KILL from %s", addr)
                        continue
                    if not token:
                        logger.warning("no watchdog token configured; accepting unauthenticated KILL.")
                    logger.info("authenticated KILL received from %s", addr)
                    self.on_kill()
                    break
        try:
            srv.close()
        except OSError:
            pass

    def stop(self):
        self._stop.set()


def _agent_python() -> str:
    """Prefer pythonw on Windows so the restarted agent has no console window."""
    exe = Path(sys.executable)
    if sys.platform == "win32" and exe.name.lower() == "python.exe":
        pyw = exe.with_name("pythonw.exe")
        if pyw.exists():
            return str(pyw)
    return str(exe)


def _launch_agent():
    try:
        HEARTBEAT_FILE.unlink(missing_ok=True)
    except Exception:
        pass
    cwd = Path(__file__).resolve().parent.parent
    flags = 0
    if sys.platform == "win32":
        flags = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                 | getattr(subprocess, "DETACHED_PROCESS", 0))
    try:
        subprocess.Popen([_agent_python(), "-m", "kairos.main"],
                         cwd=str(cwd), creationflags=flags,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=True)
        logger.info("restarted Kairos.")
        return True
    except Exception as e:
        logger.error("could not restart Kairos: %s", e)
        return False


def is_running() -> bool:
    try:
        pid = int(LOCK_FILE.read_text().strip())
    except Exception:
        return False
    return _pid_alive(pid)


def ensure_running() -> bool:
    """Start a hidden watchdog if one is not already running."""
    if KILLSWITCH_FILE.exists() or is_running():
        return False
    flags = 0
    if sys.platform == "win32":
        flags = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                 | getattr(subprocess, "DETACHED_PROCESS", 0))
    try:
        subprocess.Popen([_agent_python(), "-m", "kairos.watchdog", "--quiet",
                          "--restart-on-crash"],
                         cwd=str(Path(__file__).resolve().parent.parent),
                         creationflags=flags,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=True)
        return True
    except Exception as e:
        logger.error("could not start watchdog: %s", e)
        return False


def _acquire_lock() -> bool:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if LOCK_FILE.exists():
        try:
            pid = int(LOCK_FILE.read_text().strip())
        except Exception:
            pid = None
        if pid and _pid_alive(pid):
            return False
    try:
        LOCK_FILE.write_text(str(os.getpid()), encoding="utf-8")
        return True
    except Exception as e:
        logger.error("could not create watchdog lock: %s", e)
        return False


def _release_lock():
    try:
        if LOCK_FILE.exists():
            LOCK_FILE.unlink()
    except Exception:
        pass


def monitor(timeout=DEFAULT_HEARTBEAT_TIMEOUT, port=DEFAULT_KILL_PORT,
            restart_on_crash=True, max_restarts=DEFAULT_MAX_RESTARTS):
    killed = threading.Event()

    def do_kill():
        kill_process(read_pid())
        killed.set()

    logger.info("Kairos watchdog active.")
    logger.info("kill switch file : %s", KILLSWITCH_FILE)
    logger.info("kill socket      : 127.0.0.1:%s (send 'KILL')", port)
    logger.info("heartbeat timeout: %ss", timeout)
    logger.info("crash restart    : %s (max %s/hour)", restart_on_crash, max_restarts)

    kill_srv = KillSocketServer(port, do_kill, token_provider=read_token)
    kill_srv.start()
    seen_pid = False
    restarts = collections.deque()

    try:
        while not killed.is_set():
            if KILLSWITCH_FILE.exists():
                try:
                    KILLSWITCH_FILE.unlink()
                except OSError:
                    pass
                logger.info("kill-switch file detected.")
                do_kill()
                break

            pid = read_pid()
            if pid:
                seen_pid = True
                if not _pid_alive(pid):
                    now = time.time()
                    while restarts and now - restarts[0] > RESTART_WINDOW:
                        restarts.popleft()
                    if restart_on_crash and len(restarts) < max(0, int(max_restarts)):
                        restarts.append(now)
                        logger.warning("Kairos PID %s exited unexpectedly; restarting (%s/%s in the last hour).",
                                       pid, len(restarts), max_restarts)
                        _launch_agent()
                        time.sleep(5)
                        continue
                    logger.error("Kairos PID %s exited; restart disabled or crash-loop limit reached.", pid)
                    break
                if HEARTBEAT_FILE.exists():
                    try:
                        age = time.time() - HEARTBEAT_FILE.stat().st_mtime
                    except OSError:
                        age = 0
                    if age > timeout:
                        logger.error("heartbeat stale (%ss). Kairos unresponsive - engaging kill switch.",
                                     int(age))
                        do_kill()
                        break
            elif seen_pid:
                logger.info("Kairos exited cleanly.")
                break

            time.sleep(1)
    finally:
        kill_srv.stop()
    logger.info("exiting.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Kairos watchdog / kill switch")
    parser.add_argument("--kill", action="store_true",
                        help="engage the kill switch immediately and exit")
    parser.add_argument("--timeout", type=int, default=DEFAULT_HEARTBEAT_TIMEOUT,
                        help="heartbeat timeout in seconds (default 60)")
    parser.add_argument("--port", type=int, default=DEFAULT_KILL_PORT,
                        help="kill socket port (default 50055)")
    parser.add_argument("--quiet", action="store_true",
                        help="log to file only (used by run.bat)")
    parser.add_argument("--console", action="store_true",
                        help="log to the console")
    parser.add_argument("--restart-on-crash", dest="restart", action="store_true",
                        default=True, help="restart Kairos after an unexpected exit")
    parser.add_argument("--no-restart", dest="restart", action="store_false",
                        help="never restart Kairos")
    parser.add_argument("--max-restarts", type=int, default=DEFAULT_MAX_RESTARTS,
                        help="maximum restarts per hour (default 3)")
    parser.add_argument("--log", default=None, help="watchdog log path")
    args = parser.parse_args(argv)

    quiet = bool(args.quiet and not args.console)
    _setup_logging(quiet=quiet, log_path=Path(args.log) if args.log else None)

    if args.kill:
        if not _acquire_lock():
            logger.info("another watchdog is running; asking it to kill via socket.")
            try:
                with socket.create_connection(("127.0.0.1", args.port), timeout=5) as s:
                    s.sendall(("KILL " + read_token()).encode())
                return 0
            except Exception:
                pass
        kill_process(read_pid())
        _release_lock()
        return 0

    if not _acquire_lock():
        logger.info("another watchdog is already running.")
        return 0
    try:
        monitor(args.timeout, args.port, restart_on_crash=args.restart,
                max_restarts=args.max_restarts)
    finally:
        _release_lock()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
