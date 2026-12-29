"""Shared safety helpers: id/path validation, safe archive extraction, atomic
writes, and secret redaction. Used by skills, the updater, bootstraps and config.
"""

import hashlib
import logging
import os
import re
import stat
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

logger = logging.getLogger(__name__)

MAX_ARCHIVE_ENTRIES = 10_000
MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100

_ID_RE = re.compile(r"^[a-z0-9_]{1,40}$")
_SECRET_RE = re.compile(
    r"(sk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_\-]{12,}|"
    r"ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}|ghs_[A-Za-z0-9]{20,}|"
    r"github_pat_[A-Za-z0-9_]{20,}|AIza[A-Za-z0-9_\-]{20,}|"
    r"AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|"
    r"xox[baprs]-[A-Za-z0-9\-]{10,}|[0-9]{8,10}:[A-Za-z0-9_\-]{30,}|"
    r"(?i:Bearer\s+[A-Za-z0-9._\-]{12,})|"
    r"(?i:(?:api[_-]?key|token|secret|password)\s*[=:]\s*[\"']?[^\s\"'&,;]{6,}))"
)


def safe_id(name: str) -> bool:
    return bool(_ID_RE.match((name or "").strip()))


def confine_path(base, name: str, ext: str = ".py") -> Path:
    """Return base/<name><ext>, guaranteed to stay inside base."""
    if not safe_id(name):
        raise ValueError(f"Invalid name '{name}': use lowercase letters, digits and _ only.")
    base = Path(base).resolve()
    target = (base / f"{name}{ext}").resolve()
    if target.parent != base:
        raise ValueError("Path escapes the allowed directory.")
    return target


def _within(base: str, target: str) -> bool:
    base = os.path.normcase(os.path.abspath(base))
    target = os.path.normcase(os.path.abspath(target))
    try:
        return os.path.commonpath([base, target]) == base
    except ValueError:
        return False


def _safe_member_name(name: str) -> bool:
    """Reject absolute paths, traversal, drive letters, UNC and NTFS ADS names."""
    name = str(name or "")
    if not name or "\x00" in name:
        return False
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or normalized.startswith("//"):
        return False
    if re.match(r"^[A-Za-z]:", normalized):
        return False
    if ":" in normalized:
        return False
    parts = [p for p in normalized.split("/") if p not in ("", ".")]
    return ".." not in parts


def safe_extract(archive, dest):
    """Extract a .zip/.tar(.gz) archive with traversal, link and bomb limits."""
    archive = Path(archive)
    dest = Path(dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    if archive.suffix.lower() == ".zip":
        with zipfile.ZipFile(archive) as z:
            infos = z.infolist()
            if len(infos) > MAX_ARCHIVE_ENTRIES:
                raise ValueError("Archive contains too many entries.")
            seen = set()
            total = 0
            compressed = 0
            for info in infos:
                if not _safe_member_name(info.filename):
                    raise ValueError(f"Unsafe path in archive: {info.filename}")
                if info.filename in seen:
                    raise ValueError(f"Duplicate entry in archive: {info.filename}")
                seen.add(info.filename)
                mode = (info.external_attr >> 16) & 0o170000
                if stat.S_ISLNK(mode):
                    raise ValueError(f"Archive contains a link: {info.filename}")
                if not info.is_dir():
                    total += max(0, int(info.file_size))
                    compressed += max(0, int(info.compress_size))
                target = (dest / info.filename).resolve()
                if not _within(str(dest), str(target)):
                    raise ValueError(f"Unsafe path in archive: {info.filename}")
            if total > MAX_UNCOMPRESSED_BYTES:
                raise ValueError("Archive expands beyond the allowed size.")
            if compressed and total / max(1, compressed) > MAX_COMPRESSION_RATIO:
                raise ValueError("Archive compression ratio is suspiciously high.")
            z.extractall(dest)
        return dest
    with tarfile.open(archive) as t:
        members = t.getmembers()
        if len(members) > MAX_ARCHIVE_ENTRIES:
            raise ValueError("Archive contains too many entries.")
        seen = set()
        total = 0
        for member in members:
            if not _safe_member_name(member.name):
                raise ValueError(f"Unsafe path in archive: {member.name}")
            if member.name in seen:
                raise ValueError(f"Duplicate entry in archive: {member.name}")
            seen.add(member.name)
            target = (dest / member.name).resolve()
            if not _within(str(dest), str(target)):
                raise ValueError(f"Unsafe path in archive: {member.name}")
            if member.issym() or member.islnk():
                raise ValueError(f"Archive contains a link: {member.name}")
            if member.isdev() or member.isfifo():
                raise ValueError(f"Archive contains a special file: {member.name}")
            if member.isfile():
                total += max(0, int(member.size))
        if total > MAX_UNCOMPRESSED_BYTES:
            raise ValueError("Archive expands beyond the allowed size.")
        t.extractall(dest)
    return dest


def sha256_file(path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def atomic_write_text(path, data: str, encoding: str = "utf-8"):
    import tempfile
    import time
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp",
                                    dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding) as f:
            f.write(data)
        for attempt in range(20):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                # Windows can briefly lock the destination while another
                # process/thread replaces or reads it.
                if attempt == 19:
                    raise
                time.sleep(0.005 * (attempt + 1))
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        raise
    return path


def redact_secrets(text: str) -> str:
    try:
        return _SECRET_RE.sub("[REDACTED]", text or "")
    except Exception:
        return text or ""


def log_exception(msg: str):
    logger.exception(redact_secrets(msg))


def restrict_file(path):
    """Best-effort: restrict a file to the current user only."""
    try:
        if sys.platform == "win32":
            me = ""
            try:
                r = subprocess.run(["whoami"], capture_output=True, text=True,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                me = (r.stdout or "").strip()
            except Exception:
                me = ""
            if me:
                subprocess.run(["icacls", str(path), "/inheritance:r",
                                "/grant:r", f"{me}:(F)"],
                               capture_output=True, check=False,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            os.chmod(path, 0o600)
    except Exception:
        logger.debug("Could not restrict %s", path)