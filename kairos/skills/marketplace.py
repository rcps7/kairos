"""Signed static skill marketplace index.

The index is a JSON document signed with the same Ed25519 release key (or an
explicit public key). It contains no executable content; each entry points to a
signed skill bundle and its SHA-256 digest.
"""

import hashlib
import json
import logging
from pathlib import Path

from kairos import release_signing

logger = logging.getLogger(__name__)


class MarketplaceError(RuntimeError):
    pass


def verify_index(index_path, signature_path=None, pubkey_pem=None) -> dict:
    raw = Path(index_path).read_bytes()
    if not signature_path:
        raise MarketplaceError("Marketplace index signature is required.")
    if not release_signing.verify_bytes(raw, Path(signature_path).read_bytes(),
                                        pubkey_pem):
        raise MarketplaceError("Marketplace index signature is invalid.")
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as e:
        raise MarketplaceError(f"Invalid marketplace JSON: {e}") from e
    if not isinstance(data, dict) or not isinstance(data.get("skills"), list):
        raise MarketplaceError("Marketplace must contain a skills list.")
    return data


def entries(index: dict) -> list:
    out = []
    for item in index.get("skills") or []:
        if not isinstance(item, dict):
            continue
        out.append({
            "name": str(item.get("name") or ""),
            "version": str(item.get("version") or ""),
            "description": str(item.get("description") or ""),
            "permissions": item.get("permissions") or [],
            "url": item.get("url"),
            "sha256": item.get("sha256"),
            "signature_url": item.get("signature_url"),
        })
    return out


def install_entry(manager, entry: dict, bundle_path, signature_path=None,
                  trusted=False, allow_unsigned=False, pubkey_pem=None):
    path = Path(bundle_path)
    raw = path.read_bytes()
    expected = str(entry.get("sha256") or "").lower()
    if not expected:
        raise MarketplaceError("Marketplace entry is missing a sha256 digest.")
    actual = hashlib.sha256(raw).hexdigest()
    if actual != expected:
        raise MarketplaceError("Marketplace bundle sha256 mismatch.")
    return manager.install(path, signature_path, allow_unsigned=allow_unsigned,
                           trusted=trusted, pubkey_pem=pubkey_pem)


def main(argv=None):
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("usage: python -m kairos.skills.marketplace verify <index.json> [index.json.sig]")
        return 2
    if argv[0] == "verify":
        data = verify_index(argv[1], argv[2] if len(argv) > 2 else None)
        print(json.dumps(entries(data), indent=2))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
