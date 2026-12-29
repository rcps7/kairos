"""Self-update via GitHub Releases.

Kairos checks the latest **desktop** release of ``rcps7/kairos``. Mobile releases
(tags such as ``v0.16.6-android.1``) live in the same repository but are ignored
here: they carry APK assets, not the desktop update bundle. When a newer desktop
version is available, the release ZIP is downloaded and a small batch script
replaces the program files and restarts Kairos. User data (config, keys, skills,
media) is never touched.
"""

import logging
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Optional

import httpx

from kairos import safety
from kairos import config

logger = logging.getLogger(__name__)

GITHUB_REPO = "rcps7/kairos"
API_LATEST = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
API_RELEASES = f"https://api.github.com/repos/{GITHUB_REPO}/releases?per_page=30"
HEADERS = {"User-Agent": "kairos-updater", "Accept": "application/vnd.github+json"}

# Android/iOS builds share the repository but must never be offered to the
# desktop updater: they have no desktop ZIP asset and a different version line.
MOBILE_TAG_RE = re.compile(r"-(?:android|ios)(?:[.\-]|$)", re.IGNORECASE)
# The exact desktop bundle published by the release workflow. Never accept a
# generic ZIP (or GitHub's source zipball) as an update.
DESKTOP_ASSET_NAME = "KAIROS-agent-bundle.zip"


# Program files copied during an update (never user data).
PROGRAM_FILES = [
    "requirements.txt",
    "requirements.lock",
    "run.bat",
    "run_console.bat",
    "watchdog.bat",
    "kill.bat",
    "install.bat",
    "install.py",
    "run.sh",
    "README.md",
    "ROADMAP.md",
    "SECURITY.md",
    "LICENSE",
    "NOTICE",
    "CONTRIBUTING.md",
    "setup.cfg",
]


def install_root() -> Path:
    """The folder that contains the ``kairos`` package and the launch scripts."""
    import kairos
    return Path(kairos.__file__).resolve().parent.parent


def local_version() -> str:
    from kairos import __version__
    return __version__


def _parse_version(v: str):
    v = (v or "").strip().lstrip("vV")
    parts = re.split(r"[.\-+]", v)
    out = []
    for p in parts:
        if p.isdigit():
            out.append(int(p))
        else:
            break
    while len(out) < 3:
        out.append(0)
    return tuple(out[:3])


def is_mobile_tag(tag: str) -> bool:
    """True for Android/iOS release tags (never a desktop update)."""
    return bool(MOBILE_TAG_RE.search(tag or ""))


def _desktop_asset(assets) -> Optional[dict]:
    """The signed desktop update bundle of a release, if it has one."""
    for asset in assets or []:
        name = str(asset.get("name", ""))
        if name.strip().lower() == DESKTOP_ASSET_NAME.lower():
            return asset
    return None


def _fetch_json(url: str, timeout: float):
    response = httpx.get(url, headers=HEADERS, timeout=timeout, follow_redirects=True)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return response.json()


def select_desktop_release(releases) -> Optional[dict]:
    """Newest published desktop release that actually ships the update bundle."""
    for release in releases or []:
        if release.get("draft") or release.get("prerelease"):
            continue
        if is_mobile_tag(str(release.get("tag_name", ""))):
            continue
        if _desktop_asset(release.get("assets")) is None:
            continue
        return release
    return None


def check_for_update(timeout: float = 10.0) -> dict:
    """Return info about the newest desktop release and whether it is newer."""
    local = local_version()
    no_update = {
        "update_available": False,
        "local_version": local,
        "latest_version": local,
        "notes": "",
        "published_at": "",
        "html_url": "",
        "download_url": None,
        "asset_name": None,
        "asset_digest": None,
        "signature_url": None,
        "error": None,
    }

    try:
        # /releases/latest is convenient, but it returns the newest release of
        # any kind - including Android builds. Fall back to the full list when
        # the newest one is not a desktop release.
        data = _fetch_json(API_LATEST, timeout)
        if data is not None and (
            is_mobile_tag(str(data.get("tag_name", "")))
            or _desktop_asset(data.get("assets")) is None
        ):
            data = None
        if data is None:
            releases = _fetch_json(API_RELEASES, timeout)
            if not releases:
                return {**no_update, "error": "No releases published yet."}
            data = select_desktop_release(releases)
            if data is None:
                return no_update
    except Exception as e:
        return {**no_update, "error": str(e)}

    latest = str(data.get("tag_name", ""))
    if is_mobile_tag(latest):
        return no_update

    asset = _desktop_asset(data.get("assets")) or {}
    asset_url = asset.get("browser_download_url")
    asset_name = asset.get("name")
    asset_digest = None
    digest = str(asset.get("digest") or "")
    if digest.startswith("sha256:"):
        asset_digest = digest.split(":", 1)[1].strip().lower()

    sig_url = None
    for other in data.get("assets", []):
        if asset_name and str(other.get("name", "")) == asset_name + ".sig":
            sig_url = other.get("browser_download_url")
            break

    return {
        "update_available": _parse_version(latest) > _parse_version(local),
        "local_version": local,
        "latest_version": latest,
        "notes": (data.get("body") or "")[:1500],
        "published_at": data.get("published_at", ""),
        "html_url": data.get("html_url", ""),
        "download_url": asset_url,
        "asset_name": asset_name,
        "asset_digest": asset_digest,
        "signature_url": sig_url,
        "error": None,
    }


MAX_UPDATE_BYTES = 256 * 1024 * 1024


def download_and_extract(url: str, dest: str, expected_sha256: str = None,
                         signature_url: str = None, require_signature: bool = None) -> Path:
    """Download a ZIP, verify its sha256 AND Ed25519 signature, then extract."""
    import uuid as _uuid
    dest_path = Path(dest)
    dest_path.mkdir(parents=True, exist_ok=True)
    zip_path = dest_path / "update.zip"
    total = 0
    with httpx.stream("GET", url, headers={"User-Agent": "kairos-updater"},
                      timeout=120.0, follow_redirects=True) as r:
        r.raise_for_status()
        with zip_path.open("wb") as f:
            for chunk in r.iter_bytes():
                total += len(chunk)
                if total > MAX_UPDATE_BYTES:
                    raise RuntimeError("Update bundle exceeds the maximum allowed size.")
                f.write(chunk)

    data = zip_path.read_bytes()

    if expected_sha256:
        import hashlib
        actual = hashlib.sha256(data).hexdigest()
        if actual.lower() != expected_sha256.lower():
            raise RuntimeError("Update integrity check failed (sha256 mismatch); aborting.")
        logger.info("Update sha256 verified: %s", actual)

    from kairos.release_signing import verify_bytes
    if signature_url:
        sig_resp = httpx.get(signature_url, headers={"User-Agent": "kairos-updater"},
                             timeout=60.0, follow_redirects=True)
        sig_resp.raise_for_status()
        if not verify_bytes(data, sig_resp.content):
            raise RuntimeError("Release signature verification FAILED; aborting update.")
        logger.info("Release signature verified (Ed25519).")
    else:
        if require_signature is None:
            try:
                require_signature = bool(config.load_config().get("update", {}).get(
                    "require_signature", True))
            except Exception:
                require_signature = True
        if require_signature:
            raise RuntimeError(
                "No signature asset found for this release and update.require_signature "
                "is enabled; aborting.")

    # Extract from the exact verified bytes via a private temp copy (no TOCTOU).
    verified_path = dest_path / f".verified-{_uuid.uuid4().hex}.zip"
    try:
        verified_path.write_bytes(data)
        safety.safe_extract(verified_path, dest_path)
    finally:
        try:
            verified_path.unlink(missing_ok=True)
        except Exception:
            pass
    return dest_path


def find_update_root(dest: str) -> Path:
    """Locate the folder inside the extracted archive that holds the program."""
    dest_path = Path(dest)
    if (dest_path / "run.bat").exists() or (dest_path / "kairos").is_dir():
        return dest_path
    subdirs = [p for p in dest_path.iterdir() if p.is_dir()]
    # GitHub source archives wrap everything in a single top-level folder.
    for sub in subdirs:
        if (sub / "run.bat").exists() or (sub / "kairos").is_dir():
            return sub
    if len(subdirs) == 1:
        return subdirs[0]
    return dest_path


def create_updater_batch(update_root: str, root: Optional[Path] = None) -> Path:
    """Write a batch script that replaces program files and restarts Kairos."""
    root = Path(root or install_root()).resolve()
    update_root = Path(update_root).resolve()
    bat = root / "apply_update.bat"

    lines = [
        "@echo off",
        "timeout /t 2 /nobreak >nul",
        'taskkill /FI "WINDOWTITLE eq Kairos Watchdog" /F >nul 2>nul',
        f'robocopy "{update_root}\\kairos" "{root}\\kairos" /E /XD __pycache__ /XF *.pyc /NFL /NDL /NJH /NJS /NP >nul',
    ]
    for fname in PROGRAM_FILES:
        lines.append(f'if exist "{update_root}\\{fname}" copy /Y "{update_root}\\{fname}" "{root}\\{fname}" >nul')
    # Install any new dependencies, then relaunch.
    lines.append(f'"{root}\\venv\\Scripts\\python.exe" -m pip install -r "{root}\\requirements.txt"')
    lines.append(f'start "" "{root}\\run.bat"')
    lines.append('del "%~f0"')

    bat.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    return bat


def launch_updater(bat_path: Path):
    """Launch the updater batch detached, then the caller should exit Kairos."""
    subprocess.Popen(["cmd", "/c", str(bat_path)], cwd=str(bat_path.parent),
                     creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
