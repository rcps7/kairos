#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Submit KAIROS to F-Droid, or check the metadata before submitting.

    python android/scripts/open_fdroid_mr.py --check
        Offline validation of android/fdroid-metadata.yml, the Fastlane listing,
        the screenshots/icon and the Gradle wrapper hint. No network needed.

    GITLAB_TOKEN=... python android/scripts/open_fdroid_mr.py --submit
        Forks fdroiddata, commits metadata/org.kairos.agent.yml on a branch and
        opens the merge request. Prints the MR URL.

The token needs the `api` scope on gitlab.com (create one at
https://gitlab.com/-/user_settings/personal_access_tokens). Set GITLAB_URL for a
self-hosted instance and --target to submit somewhere else.

Only Python's standard library is used, so it runs anywhere.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ANDROID = ROOT / "android"
META = ANDROID / "fdroid-metadata.yml"
GRADLE = ANDROID / "app" / "build.gradle.kts"
FASTLANE = ANDROID / "fastlane" / "metadata" / "android" / "en-US"
APP_ID = "org.kairos.agent"
METADATA_PATH = f"metadata/{APP_ID}.yml"
MR_TITLE = f"New App: {APP_ID}"

REQUIRED_APP_FIELDS = ["Categories", "License", "SourceCode", "RepoType", "Repo", "Builds"]
REQUIRED_BUILD_FIELDS = ["versionName", "versionCode", "commit", "subdir", "gradle", "output"]


# --------------------------------------------------------------------------- YAML
def load_simple_yaml(path: Path) -> dict:
    """Parse the metadata file."""
    try:
        import yaml  # type: ignore
    except ImportError:
        raise SystemExit("PyYAML is required for --check: pip install pyyaml")
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def gradle_version_info() -> tuple[int, str]:
    text = GRADLE.read_text(encoding="utf-8")
    code = re.search(r"versionCode\s*=\s*(\d+)", text)
    name = re.search(r'versionName\s*=\s*"([^"]+)"', text)
    if not code or not name:
        raise SystemExit("cannot read versionCode/versionName from android/app/build.gradle.kts")
    return int(code.group(1)), name.group(1)


def png_size(path: Path) -> tuple[int, int]:
    import struct

    head = path.read_bytes()[:24]
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path} is not a PNG")
    return struct.unpack(">II", head[16:24])


# --------------------------------------------------------------------------- check
def check() -> int:
    problems: list[str] = []
    warnings: list[str] = []

    if not META.is_file():
        print(f"missing {META}")
        return 1
    meta = load_simple_yaml(META)

    for field in REQUIRED_APP_FIELDS:
        if not meta.get(field):
            problems.append(f"missing top-level field: {field}")

    if not str(meta.get("License", "")).startswith("GPL-3.0"):
        problems.append("License should be GPL-3.0-or-later")
    if meta.get("RepoType") != "git":
        problems.append("RepoType must be git")

    builds = meta.get("Builds") or []
    if not builds:
        problems.append("no Builds entries")
    code, name = gradle_version_info()
    for build in builds:
        for field in REQUIRED_BUILD_FIELDS:
            if not build.get(field):
                problems.append(f"Builds entry missing {field}")
        if int(build.get("versionCode", -1)) != code:
            problems.append(f"Builds versionCode {build.get('versionCode')} != gradle {code}")
        if str(build.get("versionName")) != name:
            problems.append(f"Builds versionName {build.get('versionName')} != gradle {name}")
        commit = str(build.get("commit", ""))
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            problems.append(f"commit is not a full 40-char SHA: {commit!r}")
        else:
            found = subprocess.run(
                ["git", "-C", str(ROOT), "cat-file", "-e",
                 f"{commit}:android/app/build.gradle.kts"],
                capture_output=True,
            ).returncode == 0
            if not found:
                warnings.append(
                    f"commit {commit[:8]} not found in this clone (fetch it before submitting)")
            else:
                # The pinned commit is what F-Droid builds: its version and Gradle
                # hint must match what we validated here.
                blob = subprocess.run(
                    ["git", "-C", str(ROOT), "show", f"{commit}:android/app/build.gradle.kts"],
                    capture_output=True, text=True,
                ).stdout
                pinned_code = re.search(r"versionCode\s*=\s*(\d+)", blob)
                pinned_name = re.search(r'versionName\s*=\s*"([^"]+)"', blob)
                if (not pinned_code or not pinned_name
                        or int(pinned_code.group(1)) != code
                        or pinned_name.group(1) != name):
                    problems.append(
                        f"commit {commit[:8]} has a different versionName/versionCode")
                wrapper_ok = subprocess.run(
                    ["git", "-C", str(ROOT), "cat-file", "-e",
                     f"{commit}:android/gradle/wrapper/gradle-wrapper.properties"],
                    capture_output=True,
                ).returncode == 0
                if not wrapper_ok:
                    problems.append(
                        f"commit {commit[:8]} has no android/gradle/wrapper/gradle-wrapper.properties")
        if build.get("AllowedAPKSigningKeys"):
            problems.append("AllowedAPKSigningKeys belongs at the top level, not under Builds")
        if "fdroid" not in str(build.get("gradle", "")):
            warnings.append("build does not select the fdroid flavour")
        output = str(build.get("output", ""))
        if "fdroid" not in output:
            problems.append("output must point at the fdroid release APK")

    roots = str(meta.get("AllowedAPKSigningKeys", "")).split()
    for key in roots:
        if not re.fullmatch(r"[0-9a-fA-F]{64}", key):
            problems.append(f"AllowedAPKSigningKeys is not a SHA-256: {key!r}")

    if meta.get("CurrentVersion") != name or int(meta.get("CurrentVersionCode", -1)) != code:
        problems.append("CurrentVersion/CurrentVersionCode do not match the gradle version")

    tag_pattern = str(meta.get("UpdateCheckMode", ""))
    if "Tags" not in tag_pattern:
        warnings.append("UpdateCheckMode is not Tags; automatic updates need a matching tag")
    else:
        pattern = re.sub(r"^Tags\s+", "", tag_pattern)
        try:
            regex = re.compile(pattern)
        except re.error as e:
            problems.append(f"UpdateCheckMode regex is invalid: {e}")
        else:
            tag = f"v{name}"
            if not regex.fullmatch(tag):
                problems.append(f"tag {tag} does not match UpdateCheckMode {pattern!r}")

    # Fastlane listing.
    for f in ("title.txt", "short_description.txt", "full_description.txt"):
        if not (FASTLANE / f).is_file():
            problems.append(f"missing fastlane file: {f}")
    short = (FASTLANE / "short_description.txt").read_text(encoding="utf-8").strip()
    if len(short) > 80:
        problems.append(f"short_description is {len(short)} chars (max 80)")
    if short.endswith("."):
        warnings.append("short_description should not end with a full stop")
    full = (FASTLANE / "full_description.txt").read_text(encoding="utf-8").strip()
    if len(full) > 4000:
        problems.append(f"full_description is {len(full)} chars (max 4000)")
    changelog = FASTLANE / "changelogs" / f"{code}.txt"
    if not changelog.is_file():
        problems.append(f"missing changelog: changelogs/{code}.txt")
    elif len(changelog.read_text(encoding="utf-8").strip()) > 500:
        problems.append("changelog is longer than 500 chars")

    # Images.
    icon = FASTLANE / "images" / "icon.png"
    if not icon.is_file():
        warnings.append("no fastlane images/icon.png (F-Droid falls back to the APK icon)")
    else:
        try:
            if png_size(icon) != (512, 512):
                warnings.append(f"icon.png is {png_size(icon)}, recommended 512x512")
        except ValueError as e:
            problems.append(str(e))

    shots = sorted((FASTLANE / "images" / "phoneScreenshots").glob("*.png"))
    if len(shots) < 2:
        problems.append("at least two phone screenshots are required")
    for shot in shots:
        try:
            w, h = png_size(shot)
        except ValueError as e:
            problems.append(str(e))
            continue
        if not (320 <= w <= 3840 and 320 <= h <= 3840):
            problems.append(f"{shot.name}: {w}x{h} outside 320..3840 px")
        if max(w, h) / min(w, h) > 2.0:
            problems.append(f"{shot.name}: aspect ratio {w}x{h} is wider than 2:1")

    # F-Droid's buildserver replaces gradle with gradlew-fdroid, which reads
    # the wrapper properties to pick a version.
    wrapper = ANDROID / "gradle" / "wrapper" / "gradle-wrapper.properties"
    if not wrapper.is_file():
        problems.append("missing android/gradle/wrapper/gradle-wrapper.properties")
    else:
        text = wrapper.read_text(encoding="utf-8")
        if "distributionUrl=" not in text:
            problems.append("gradle-wrapper.properties has no distributionUrl")
        if "distributionSha256Sum=" not in text:
            warnings.append("gradle-wrapper.properties has no distributionSha256Sum")

    print(f"F-Droid compliance check for {APP_ID}")
    for p in problems:
        print(f"  ERROR   {p}")
    for w in warnings:
        print(f"  warning {w}")
    if problems:
        print(f"\n{len(problems)} error(s) - fix them before submitting.")
        return 1
    print(f"\nOK - {len(shots)} screenshots, version {name} ({code}), commit "
          f"{str(builds[0].get('commit'))[:8]}.")
    return 0


# --------------------------------------------------------------------------- API
class GitLab:
    def __init__(self, base: str, token: str):
        self.base = base.rstrip("/")
        self.token = token

    def call(self, method: str, path: str, payload: dict | None = None, form: bool = False):
        url = self.base + "/api/v4" + path
        data = None
        headers = {"PRIVATE-TOKEN": self.token, "Accept": "application/json"}
        if payload is not None:
            if form:
                data = urllib.parse.urlencode(payload).encode()
                headers["Content-Type"] = "application/x-www-form-urlencoded"
            else:
                data = json.dumps(payload).encode()
                headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                body = resp.read()
                return resp.status, (json.loads(body) if body else {})
        except urllib.error.HTTPError as e:
            body = e.read()
            try:
                parsed = json.loads(body)
            except Exception:
                parsed = {"message": body.decode("utf-8", "replace")}
            return e.code, parsed

    def wait(self, path: str, ok, timeout: int, label: str, interval: int = 10):
        deadline = time.time() + timeout
        while time.time() < deadline:
            status, data = self.call("GET", path)
            if status == 200 and ok(data):
                return data
            print(f"  waiting for {label}...")
            time.sleep(interval)
        raise SystemExit(f"timed out waiting for {label}")


def submit(dry_run: bool) -> int:
    token = os.environ.get("GITLAB_TOKEN", "")
    base = os.environ.get("GITLAB_URL", "https://gitlab.com")
    target = os.environ.get("FROIDDATA_PROJECT", "fdroid/fdroiddata")
    content = base64.b64encode(META.read_bytes()).decode()
    branch = APP_ID
    description = (ANDROID / "fdroid" / "MR_DESCRIPTION.md").read_text(encoding="utf-8") \
        if (ANDROID / "fdroid" / "MR_DESCRIPTION.md").is_file() else ""

    if dry_run:
        print(f"Would fork {target} on {base}, push {METADATA_PATH} to branch "
              f"'{branch}' and open an MR titled '{MR_TITLE}'.")
        return 0

    if not token:
        print("GITLAB_TOKEN is not set. Create a token with the `api` scope:")
        print("  https://gitlab.com/-/user_settings/personal_access_tokens")
        return 2

    api = GitLab(base, token)
    status, me = api.call("GET", "/user")
    if status != 200:
        print("cannot read the current user:", me)
        return 2
    user = me["username"]
    print(f"Signed in as {user} on {base}")

    status, project = api.call("GET", "/projects/" + urllib.parse.quote(target, safe=""))
    if status != 200:
        print(f"cannot read {target}:", project)
        return 2
    upstream_id = project["id"]

    fork_path = f"{user}/fdroiddata"
    status, fork = api.call("GET", "/projects/" + urllib.parse.quote(fork_path, safe=""))
    if status == 200:
        print(f"Using existing fork {fork_path}")
    else:
        print(f"Forking {target} ... (this can take a few minutes)")
        status, fork = api.call("POST", f"/projects/{upstream_id}/fork",
                                {"name": "fdroiddata", "path": "fdroiddata"})
        if status not in (200, 201):
            print("fork failed:", fork)
            return 2
    fork_id = fork["id"]

    api.wait(f"/projects/{fork_id}", lambda d: d.get("default_branch"), 1800,
             "the fork to finish importing")
    api.wait(f"/projects/{fork_id}/repository/branches/" + urllib.parse.quote(
        fork.get("default_branch") or "master", safe=""), lambda d: True, 1800,
        "the fork's default branch")

    default_branch = fork.get("default_branch") or "master"
    status, branch_result = api.call("POST", f"/projects/{fork_id}/repository/branches",
                                    {"branch": branch, "ref": default_branch})
    if status not in (201, 400):
        print("cannot create branch:", branch_result)
        return 2

    status, res = api.call(
        "POST",
        f"/projects/{fork_id}/repository/files/{urllib.parse.quote(METADATA_PATH, safe='')}",
        {"branch": branch, "content": content, "encoding": "base64",
         "commit_message": f"New App: {APP_ID}"},
    )
    if status == 400 and "already exists" in json.dumps(res):
        status, res = api.call(
            "PUT",
            f"/projects/{fork_id}/repository/files/{urllib.parse.quote(METADATA_PATH, safe='')}",
            {"branch": branch, "content": content, "encoding": "base64",
             "commit_message": f"Update {APP_ID}"},
        )
    if status not in (200, 201):
        print("cannot commit metadata:", res)
        return 2

    status, mr = api.call("POST", f"/projects/{fork_id}/merge_requests", {
        "source_branch": branch,
        "target_branch": fork.get("default_branch") or "master",
        "title": MR_TITLE,
        "description": description,
        "remove_source_branch": True,
    })
    if status not in (200, 201):
        print("cannot open the merge request:", mr)
        return 2

    print("\nMerge request opened:", mr["web_url"])
    print("Watch the pipeline on your fork; green pipelines speed up the review.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="validate the metadata offline")
    parser.add_argument("--submit", action="store_true", help="open the merge request")
    parser.add_argument("--dry-run", action="store_true", help="with --submit, only print the plan")
    args = parser.parse_args()

    if args.submit:
        code = check()
        if code:
            print("\nFix the metadata errors before submitting.")
            return code
        return submit(args.dry_run)
    return check()


if __name__ == "__main__":
    sys.exit(main())
