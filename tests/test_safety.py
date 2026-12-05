"""Hardening tests (Plan A). These avoid GUI/heavy deps where possible."""

import json
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

from kairos import safety


def test_safe_id_and_confine_path():
    assert safety.safe_id("good_name")
    assert not safety.safe_id("../evil")
    assert not safety.safe_id("bad name")
    d = Path(tempfile.mkdtemp())
    assert safety.confine_path(d, "ok").parent == d.resolve()
    try:
        safety.confine_path(d, "../evil")
        assert False, "traversal not blocked"
    except ValueError:
        pass


def test_safe_extract_zip_slip():
    d = Path(tempfile.mkdtemp())
    z = d / "bad.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("../evil.txt", "x")
    try:
        safety.safe_extract(z, d / "out")
        assert False, "zip slip not blocked"
    except ValueError:
        pass


def test_safe_extract_rejects_zip_bomb(monkeypatch):
    monkeypatch.setattr(safety, "MAX_UNCOMPRESSED_BYTES", 16)
    d = Path(tempfile.mkdtemp())
    z = d / "bomb.zip"
    with zipfile.ZipFile(z, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("payload.txt", "A" * 1000)
    try:
        safety.safe_extract(z, d / "out")
        assert False, "zip bomb not blocked"
    except ValueError:
        pass


def test_safe_extract_rejects_ads_and_links():
    d = Path(tempfile.mkdtemp())
    ads = d / "ads.zip"
    with zipfile.ZipFile(ads, "w") as zf:
        zf.writestr("file.txt:evil", "x")
    try:
        safety.safe_extract(ads, d / "out1")
        assert False, "ADS name not blocked"
    except ValueError:
        pass

    link = d / "link.zip"
    info = zipfile.ZipInfo("link")
    info.external_attr = (0o120777 << 16)
    with zipfile.ZipFile(link, "w") as zf:
        zf.writestr(info, "target")
    try:
        safety.safe_extract(link, d / "out2")
        assert False, "symlink not blocked"
    except ValueError:
        pass


def test_safe_extract_rejects_duplicate_entries(monkeypatch):
    import warnings
    d = Path(tempfile.mkdtemp())
    z = d / "dup.zip"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("same.txt", "a")
            zf.writestr("same.txt", "b")
    try:
        safety.safe_extract(z, d / "out")
        assert False, "duplicate entry not blocked"
    except ValueError:
        pass


def test_atomic_write_and_redact():
    d = Path(tempfile.mkdtemp())
    p = d / "f.json"
    safety.atomic_write_text(p, '{"a": 1}')
    assert json.loads(p.read_text())["a"] == 1
    assert "sk-1234567890123456" not in safety.redact_secrets("key sk-1234567890123456 here")
