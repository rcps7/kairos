"""Signed skill bundles: install, verify, list, revoke.

Bundle layout::

    skill.json          # manifest
    skill.py            # entrypoint
    tests/...           # optional
    README.md           # optional

The detached ``<bundle>.zip.sig`` is an Ed25519 signature over the ZIP bytes.
Unsigned bundles require an explicit ``allow_unsigned=True`` trust decision.
"""

import hashlib
import json
import logging
import shutil
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from kairos import safety
from kairos import release_signing
from kairos.skills.manifest import validate_manifest

logger = logging.getLogger(__name__)


class BundleError(RuntimeError):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat()


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class SkillBundleManager:
    def __init__(self, skills_dir):
        self.skills_dir = Path(skills_dir)
        self.packages = self.skills_dir / "packages"
        self.packages.mkdir(parents=True, exist_ok=True)
        self.revoke_file = self.skills_dir / "revoked.json"

    # -- revocation ------------------------------------------------------
    def revocations(self) -> list:
        try:
            data = json.loads(self.revoke_file.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def revoke(self, name: str = None, digest: str = None):
        items = self.revocations()
        entry = {"name": name, "digest": digest, "revoked_at": _now()}
        if entry not in items:
            items.append(entry)
            safety.atomic_write_text(self.revoke_file, json.dumps(items, indent=2))

    def is_revoked(self, name: str, digest: str = None) -> bool:
        for r in self.revocations():
            if r.get("digest") and digest and r["digest"] == digest:
                return True
            if r.get("name") and str(r["name"]) == str(name):
                return True
        return False

    # -- install / list --------------------------------------------------
    def install(self, bundle_path, signature_path=None, allow_unsigned=False,
                trusted=False, pubkey_pem=None) -> dict:
        bundle_path = Path(bundle_path)
        if not bundle_path.is_file():
            raise BundleError("Bundle file not found.")
        raw = bundle_path.read_bytes()
        digest = _digest(raw)
        signed = False
        if signature_path:
            sig = Path(signature_path).read_bytes()
            if not release_signing.verify_bytes(raw, sig, pubkey_pem):
                raise BundleError("Bundle signature verification failed.")
            signed = True
        elif not allow_unsigned:
            raise BundleError("Unsigned skill bundle. Explicit trust is required.")
        if not trusted:
            raise BundleError("Skill installation requires an explicit trust confirmation.")

        with tempfile.TemporaryDirectory(prefix="kairos_skill_bundle_") as tmp:
            tmp_path = Path(tmp)
            import uuid as _uuid
            verified = tmp_path / f"verified-{_uuid.uuid4().hex}.zip"
            verified.write_bytes(raw)
            try:
                safety.safe_extract(verified, tmp_path)
            finally:
                try:
                    verified.unlink(missing_ok=True)
                except Exception:
                    pass
            manifests = list(tmp_path.rglob("skill.json"))
            if len(manifests) != 1:
                raise BundleError("Bundle must contain exactly one skill.json.")
            root = manifests[0].parent
            try:
                manifest = validate_manifest(
                    json.loads(manifests[0].read_text(encoding="utf-8")))
            except Exception as e:
                raise BundleError(f"Invalid skill manifest: {e}") from e
            root_resolved = root.resolve()
            entry = (root_resolved / manifest["entrypoint"]).resolve()
            try:
                inside = entry.is_relative_to(root_resolved)
            except AttributeError:
                inside = root_resolved in entry.parents or entry == root_resolved
            if not inside or not entry.is_file():
                raise BundleError("Manifest entrypoint is missing or escapes the bundle.")
            if self.is_revoked(manifest["name"], digest):
                raise BundleError("This skill bundle has been revoked.")
            target = self.packages / manifest["name"] / manifest["version"]
            if target.exists():
                shutil.rmtree(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(root, target)
            meta = {
                "name": manifest["name"], "version": manifest["version"],
                "digest": digest, "signed": signed, "trusted": True,
                "installed_at": _now(), "manifest": manifest,
            }
            safety.atomic_write_text(target / "_kairos_bundle.json",
                                     json.dumps(meta, indent=2))
            safety.atomic_write_text(target / "bundle.sha256", digest)
            return meta

    def list(self) -> list:
        out = []
        for manifest in self.packages.glob("*/*/skill.json"):
            try:
                data = validate_manifest(json.loads(manifest.read_text(encoding="utf-8")))
                meta_path = manifest.parent / "_kairos_bundle.json"
                meta = json.loads(meta_path.read_text(encoding="utf-8")) \
                    if meta_path.exists() else {}
                digest = meta.get("digest")
                if self.is_revoked(data["name"], digest):
                    continue
                out.append({
                    "name": data["name"], "version": data["version"],
                    "description": data["description"], "author": data["author"],
                    "permissions": data["permissions"], "path": str(manifest.parent),
                    "entrypoint": data["entrypoint"], "manifest": data,
                    "signed": bool(meta.get("signed")), "digest": digest,
                })
            except Exception:
                logger.exception("Unreadable skill bundle %s", manifest)
        return out

    def uninstall(self, name: str, version: str = None) -> bool:
        from kairos.skills.manifest import _VERSION_RE
        if not safety.safe_id(str(name or "").lower()):
            return False
        base = (self.packages / str(name).lower()).resolve()
        root = self.packages.resolve()
        try:
            if base.parent != root:
                return False
        except Exception:
            return False
        if version:
            ver = str(version)
            if not _VERSION_RE.match(ver):
                return False
            target = (base / ver).resolve()
            if target.parent != base:
                return False
            if target.exists():
                shutil.rmtree(target)
                return True
            return False
        if base.exists():
            shutil.rmtree(base)
            return True
        return False

    def get(self, name: str):
        for item in self.list():
            if item["name"] == name:
                return item
        return None
