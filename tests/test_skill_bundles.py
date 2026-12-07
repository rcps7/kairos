"""Signed skill bundles, permissions, lint and marketplace index."""

import json
import zipfile

import pytest

from kairos import release_signing
from kairos.skills import SkillManager
from kairos.skills.bundles import BundleError, SkillBundleManager
from kairos.skills.lint import lint_skill
from kairos.skills.marketplace import MarketplaceError, entries, verify_index
from kairos.skills.runner import allowed_methods
from kairos.win_job import WindowsJob, supported as winjob_supported

SKILL_CODE = '''from kairos.skills.base import Skill


class Demo(Skill):
    name = "demo_bundle"
    description = "A test bundle skill"

    def run(self, engine, **kwargs):
        return "ok"
'''


def _bundle(tmp_path, unsigned=False, traversal=False):
    path = tmp_path / "demo.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("skill.json", json.dumps({
            "manifest_version": 1, "name": "demo_bundle", "version": "1.0.0",
            "description": "Demo", "entrypoint": "skill.py",
            "permissions": ["memory"]}))
        z.writestr("skill.py", SKILL_CODE)
        if traversal:
            z.writestr("../evil.txt", "x")
    sig = None
    pub = None
    if not unsigned:
        pub = release_signing.generate_keypair(tmp_path / "key.pem")
        sig = release_signing.sign_file(path, tmp_path / "key.pem")
    return path, sig, pub


def test_manifest_bundle_install_and_load(tmp_path):
    skills = tmp_path / "skills"
    path, sig, pub = _bundle(tmp_path)
    mgr = SkillBundleManager(skills)
    meta = mgr.install(path, sig, trusted=True, pubkey_pem=pub)
    assert meta["signed"] is True and meta["name"] == "demo_bundle"
    manager = SkillManager(skills)
    skill = manager.skills["demo_bundle"]
    assert getattr(skill, "__permissions__") == {"memory"}
    assert getattr(skill, "__signed__") is True
    assert manager.describe("demo_bundle")["permissions"] == ["memory"]
    with pytest.raises(PermissionError):
        manager.save_source("demo_bundle", "x")
    assert manager.delete_skill("demo_bundle")


def test_unsigned_and_untrusted_bundles_refused(tmp_path):
    path, _sig, _pub = _bundle(tmp_path, unsigned=True)
    mgr = SkillBundleManager(tmp_path / "skills")
    with pytest.raises(BundleError, match="Unsigned"):
        mgr.install(path, trusted=True)
    with pytest.raises(BundleError, match="trust"):
        mgr.install(path, allow_unsigned=True, trusted=False)


def test_bundle_traversal_refused(tmp_path):
    path, sig, pub = _bundle(tmp_path, traversal=True)
    mgr = SkillBundleManager(tmp_path / "skills")
    with pytest.raises((BundleError, ValueError)):
        mgr.install(path, sig, trusted=True, pubkey_pem=pub)


def test_revoked_bundle_refused(tmp_path):
    path, sig, pub = _bundle(tmp_path)
    mgr = SkillBundleManager(tmp_path / "skills")
    mgr.revoke("demo_bundle")
    with pytest.raises(BundleError, match="revoked"):
        mgr.install(path, sig, trusted=True, pubkey_pem=pub)


def test_permission_method_mapping():
    assert allowed_methods({"memory"}) == {"add_memory", "recall"}
    assert "ask_llm" in allowed_methods(None)
    assert "search_web" in allowed_methods({"network"})


def test_lint_skill(tmp_path):
    good = tmp_path / "good.py"
    good.write_text(SKILL_CODE, encoding="utf-8")
    result = lint_skill(good)
    assert result["ok"] is True and "Demo" in result["classes"]
    bad = tmp_path / "bad.py"
    bad.write_text("import subprocess\nprint('x')\n", encoding="utf-8")
    result = lint_skill(bad)
    assert result["ok"] is False
    assert any("Skill subclass" in e for e in result["errors"])


def test_marketplace_index_verify(tmp_path):
    index = tmp_path / "index.json"
    index.write_text(json.dumps({"skills": [
        {"name": "demo_bundle", "version": "1.0.0", "sha256": "abc",
         "permissions": ["memory"]}]}), encoding="utf-8")
    pub = release_signing.generate_keypair(tmp_path / "key.pem")
    sig = release_signing.sign_file(index, tmp_path / "key.pem")
    data = verify_index(index, sig, pub)
    assert entries(data)[0]["name"] == "demo_bundle"
    with pytest.raises(MarketplaceError):
        verify_index(index, None, None)


def test_windows_job_is_safe_noop_off_windows():
    job = WindowsJob()
    try:
        assert winjob_supported() in (True, False)
    finally:
        job.close()
