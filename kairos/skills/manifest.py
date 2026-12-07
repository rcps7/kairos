"""Skill bundle manifest and permission declarations."""

import json
import re

from kairos import safety

MANIFEST_VERSION = 1
PERMISSIONS = {
    "llm", "network", "memory", "files_read", "files_write",
    "serial", "browser", "artifact", "shell",
}
PERMISSION_LABELS = {
    "llm": "Call the configured LLM",
    "network": "Fetch/search the web",
    "memory": "Read/write retained memory",
    "files_read": "Read files in the skill folder",
    "files_write": "Write files in the skill folder",
    "serial": "Use serial peripherals",
    "browser": "Control the browser",
    "artifact": "Write artifacts",
    "shell": "Run shell commands",
}
_VERSION_RE = re.compile(r"^[0-9][0-9A-Za-z._-]{0,39}$")


def validate_manifest(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Manifest must be a JSON object.")
    version = int(data.get("manifest_version", MANIFEST_VERSION) or MANIFEST_VERSION)
    if version != MANIFEST_VERSION:
        raise ValueError(f"Unsupported manifest version {version}.")
    name = str(data.get("name") or "").strip().lower()
    if not safety.safe_id(name):
        raise ValueError("Skill name must be lowercase letters/digits/underscore.")
    ver = str(data.get("version") or "").strip()
    if not _VERSION_RE.match(ver):
        raise ValueError("Skill version is invalid.")
    entrypoint = str(data.get("entrypoint") or "skill.py").replace("\\", "/").strip()
    if (not entrypoint or entrypoint.startswith("/") or ".." in entrypoint.split("/")
            or ":" in entrypoint or not entrypoint.endswith(".py")):
        raise ValueError("Invalid skill entrypoint.")
    perms = data.get("permissions") or []
    if not isinstance(perms, list):
        raise ValueError("permissions must be a list.")
    unknown = sorted(set(str(p).lower() for p in perms) - PERMISSIONS)
    if unknown:
        raise ValueError(f"Unknown permissions: {', '.join(unknown)}")
    return {
        "manifest_version": MANIFEST_VERSION,
        "name": name,
        "version": ver,
        "description": str(data.get("description") or "")[:500],
        "author": str(data.get("author") or "")[:120],
        "entrypoint": entrypoint,
        "permissions": sorted(set(str(p).lower() for p in perms)),
        "min_kairos": str(data.get("min_kairos") or "")[:40],
    }


def permission_labels(permissions) -> list:
    return [PERMISSION_LABELS.get(p, p) for p in (permissions or [])]


def manifest_json(manifest: dict) -> bytes:
    return json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")
