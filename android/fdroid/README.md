# Submitting KAIROS to F-Droid

The metadata is [`../fdroid-metadata.yml`](../fdroid-metadata.yml). It builds the
`fdroid` product flavour from source — no binaries are uploaded by us.

## One command

```sh
# 1. Validate the metadata, listing, screenshots and Gradle hint (offline)
python android/scripts/open_fdroid_mr.py --check

# 2. Open the merge request (forks fdroiddata, commits, opens the MR)
GITLAB_TOKEN=<token with api scope> python android/scripts/open_fdroid_mr.py --submit
```

Create the token at <https://gitlab.com/-/user_settings/personal_access_tokens>.
The script prints the MR URL. Set `GITLAB_URL` for a self-hosted GitLab.

If a fork already exists it is reused, so keep it roughly in sync with
`fdroiddata:master` (GitLab's fork page has a "Update fork" button). The branch is
named `org.kairos.agent` and can be reused for later updates.

## Manual route

1. Fork <https://gitlab.com/fdroid/fdroiddata> and clone it.
2. Branch from `master`, e.g. `git checkout -b org.kairos.agent`.
3. Copy the metadata:
   ```sh
   cp android/fdroid-metadata.yml /path/to/fdroiddata/metadata/org.kairos.agent.yml
   ```
4. Validate and build with the official tooling (Docker):
   ```sh
   git clone --depth=1 https://gitlab.com/fdroid/fdroidserver ~/fdroidserver
   docker run --pull=always --rm -itu vagrant --entrypoint /bin/bash \
     -v ~/fdroiddata:/build:z -v ~/fdroidserver:/home/vagrant/fdroidserver:Z \
     registry.gitlab.com/fdroid/fdroidserver:buildserver
   # inside the container:
   . /etc/profile
   export PATH="$fdroidserver:$PATH" PYTHONPATH="$fdroidserver"
   cd /build
   fdroid readmeta
   fdroid rewritemeta org.kairos.agent
   fdroid lint org.kairos.agent
   fdroid build org.kairos.agent
   ```
5. Commit as `New App: org.kairos.agent`, push the branch and open the merge
   request against `fdroiddata:master` with the text from
   [`MR_DESCRIPTION.md`](MR_DESCRIPTION.md).

## What reviewers check

- **Licence** — GPL-3.0-or-later (`LICENSE`, `NOTICE` in the repo root).
- **No proprietary dependencies** — no Google Play Services, Firebase, trackers
  or ads. The `fdroid` flavour excludes `youtubedl-android` entirely.
- **Prebuilt native code** — Vosk (Apache-2.0) ships `libvosk.so` and pulls JNA;
  if this is flagged, the usual fixes are declarative `srclibs` or making voice
  optional (the app already falls back to the system recogniser).
- **Anti-features** — the app talks to user-configured AI endpoints (local
  servers are supported) and Telegram is optional, so `NonFreeNet` is not a
  hard dependency. Reviewers may still add it to the listing.
- **Reproducibility** — we publish signed APKs (`AllowedAPKSigningKeys` pins our
  certificate). If F-Droid's build matches, users can switch between the two
  signatures without reinstalling. We are happy to iterate on this.

## Cutting a new release

1. Bump `versionCode` and `versionName` in `android/app/build.gradle.kts`.
2. Add `android/fastlane/metadata/android/en-US/changelogs/<versionCode>.txt`.
3. Tag `v<versionName>` (e.g. `v0.16.6-android.1`) and push the tag.
4. In `fdroid-metadata.yml`, add a `Builds` entry with the tag's full commit SHA
   and update `CurrentVersion` / `CurrentVersionCode`.
5. Run `python android/scripts/open_fdroid_mr.py --check` and push the change.

`AutoUpdateMode: Version` + `UpdateCheckMode: Tags ^v[0-9.]+-android\.[0-9]+$`
let F-Droid bump the metadata automatically after the first release.
