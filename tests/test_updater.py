"""Desktop updater: mobile releases must never be offered as desktop updates."""

import pytest

from kairos import updater


class _Resp:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def _fake_get(latest, releases):
    def get(url, **_kwargs):
        if "/releases/latest" in url:
            return _Resp(200, latest) if latest is not None else _Resp(404, {})
        if "/releases?" in url:
            return _Resp(200, releases)
        raise AssertionError(f"unexpected URL {url}")

    return get


def _asset(name, digest=None):
    asset = {"name": name, "browser_download_url": f"https://example.test/{name}"}
    if digest:
        asset["digest"] = digest
    return asset


def _release(tag, assets, *, prerelease=False, draft=False):
    return {
        "tag_name": tag,
        "name": tag,
        "draft": draft,
        "prerelease": prerelease,
        "assets": assets,
        "body": "release notes",
        "published_at": "2026-11-30T00:00:00Z",
        "html_url": f"https://github.com/rcps7/kairos/releases/tag/{tag}",
        "zipball_url": f"https://api.github.com/repos/rcps7/kairos/zipball/{tag}",
    }


def _desktop(tag, *, prerelease=False):
    return _release(
        tag,
        [_asset("KAIROS-agent-bundle.zip", "sha256:" + "a" * 64),
         _asset("KAIROS-agent-bundle.zip.sig")],
        prerelease=prerelease,
    )


def _mobile(tag):
    return _release(tag, [_asset("app-fdroid-release.apk"), _asset("app-full-release.apk")])


def test_mobile_release_is_not_a_desktop_update(monkeypatch):
    monkeypatch.setattr(updater, "local_version", lambda: "0.16.5")
    monkeypatch.setattr(
        updater.httpx,
        "get",
        _fake_get(_mobile("v0.16.6-android.1"), [_mobile("v0.16.6-android.1"), _desktop("v0.16.5")]),
    )

    info = updater.check_for_update()

    assert info["error"] is None
    assert info["update_available"] is False
    assert info["latest_version"] == "v0.16.5"
    assert info["download_url"].endswith("KAIROS-agent-bundle.zip")
    assert info["signature_url"].endswith(".sig")


def test_newer_desktop_release_is_found_behind_mobile_releases(monkeypatch):
    monkeypatch.setattr(updater, "local_version", lambda: "0.16.3")
    monkeypatch.setattr(
        updater.httpx,
        "get",
        _fake_get(
            _mobile("v0.16.6-android.1"),
            [_mobile("v0.16.6-android.1"), _mobile("v0.16.5-android.1"), _desktop("v0.16.5")],
        ),
    )

    info = updater.check_for_update()

    assert info["update_available"] is True
    assert info["latest_version"] == "v0.16.5"
    assert info["asset_name"] == "KAIROS-agent-bundle.zip"
    assert info["asset_digest"] == "a" * 64


def test_only_mobile_releases_means_no_update(monkeypatch):
    monkeypatch.setattr(updater, "local_version", lambda: "0.16.5")
    monkeypatch.setattr(
        updater.httpx,
        "get",
        _fake_get(_mobile("v0.16.6-android.1"), [_mobile("v0.16.6-android.1")]),
    )

    info = updater.check_for_update()

    assert info["error"] is None
    assert info["update_available"] is False
    assert info["download_url"] is None


def test_missing_bundle_never_falls_back_to_the_source_archive(monkeypatch):
    monkeypatch.setattr(updater, "local_version", lambda: "0.16.3")
    # A desktop-looking tag with no ZIP asset and no signature.
    broken = _release("v0.16.9", [_asset("KAIROS-agent-bundle.zip.sig")])
    monkeypatch.setattr(
        updater.httpx, "get", _fake_get(broken, [broken, _desktop("v0.16.5")])
    )

    info = updater.check_for_update()

    assert info["update_available"] is True
    assert info["latest_version"] == "v0.16.5"
    assert info["download_url"].endswith("KAIROS-agent-bundle.zip")
    assert "zipball" not in (info["download_url"] or "")


def test_only_the_exact_signed_bundle_is_accepted(monkeypatch):
    monkeypatch.setattr(updater, "local_version", lambda: "0.16.3")
    bad = _release("v0.16.9", [_asset("something-else.zip")])
    monkeypatch.setattr(
        updater.httpx, "get", _fake_get(bad, [bad, _desktop("v0.16.5")])
    )
    info = updater.check_for_update()
    assert info["latest_version"] == "v0.16.5"
    assert info["asset_name"] == "KAIROS-agent-bundle.zip"


def test_source_zipball_is_never_used(monkeypatch):
    monkeypatch.setattr(updater, "local_version", lambda: "0.16.3")
    release = _release("v0.16.9", [])
    release["zipball_url"] = "https://api.github.com/repos/rcps7/kairos/zipball/v0.16.9"
    monkeypatch.setattr(
        updater.httpx, "get", _fake_get(release, [release, _desktop("v0.16.5")])
    )
    info = updater.check_for_update()
    assert info["latest_version"] == "v0.16.5"
    assert "zipball" not in (info["download_url"] or "")


def test_latest_404_falls_back_to_the_release_list(monkeypatch):
    monkeypatch.setattr(updater, "local_version", lambda: "0.16.4")
    monkeypatch.setattr(
        updater.httpx, "get", _fake_get(None, [_desktop("v0.16.5")])
    )

    info = updater.check_for_update()

    assert info["update_available"] is True
    assert info["latest_version"] == "v0.16.5"


def test_prereleases_and_drafts_are_skipped(monkeypatch):
    monkeypatch.setattr(updater, "local_version", lambda: "0.16.3")
    monkeypatch.setattr(
        updater.httpx,
        "get",
        _fake_get(
            None,
            [
                _desktop("v0.17.0", prerelease=True),
                _release("v0.16.9", [_asset("KAIROS-agent-bundle.zip")], draft=True),
                _desktop("v0.16.5"),
            ],
        ),
    )

    info = updater.check_for_update()

    assert info["latest_version"] == "v0.16.5"


@pytest.mark.parametrize(
    "tag, mobile",
    [
        ("v0.16.6-android.1", True),
        ("0.16.6-android.2", True),
        ("v1.0-ANDROID.1", True),
        ("v1.0-ios.2", True),
        ("v1.0-android", True),
        ("v0.16.5", False),
        ("v1.0-androidx", False),
        ("v1.0", False),
    ],
)
def test_is_mobile_tag(tag, mobile):
    assert updater.is_mobile_tag(tag) is mobile
