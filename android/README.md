# KAIROS for Android

Native Android (Kotlin + Jetpack Compose) port of [KAIROS](../README.md), the self-evolving AI agent.
**Developed by RC.** Licensed under the **GNU General Public License v3.0** — see [`../LICENSE`](../LICENSE) and [`../NOTICE`](../NOTICE).

- Minimum Android version: **Android 10 (API 29)**
- Fully FOSS dependencies, **no Google Play Services**, no ads, no trackers
- Feature mapping from desktop v0.16.5: [`FEASIBILITY.md`](FEASIBILITY.md)
- Desktop code audit: [`AUDIT_v0.16.5.md`](AUDIT_v0.16.5.md)
- Changelog: [`CHANGELOG.md`](CHANGELOG.md)

## Distributions (product flavours)

| Flavour | Media download (yt-dlp) | Where to get it |
|---|---|---|
| `fdroid` (default) | ✗ | Mainline F-Droid, or build it yourself |
| `full` | ✓ (yt-dlp + ffmpeg) | IzzyOnDroid, GitHub Releases |

Everything else is identical. The split exists because the mainline F-Droid repository does
not accept the prebuilt native binaries bundled by `youtubedl-android` (yt-dlp, Python and
ffmpeg). The `fdroid` flavour simply omits on-device media download; you can still download
media on a paired PC through the remote-control feature.

## Build

```sh
cd android
# Unit tests for both flavours
gradle testFdroidDebugUnitTest testFullDebugUnitTest      # Gradle 8.10+, JDK 17
# Debug APKs
gradle assembleFdroidDebug assembleFullDebug
# Instrumented tests (emulator/device, Android 10+); 'full' so the media test runs
gradle connectedFullDebugAndroidTest
```

Release signing reads `KAIROS_KEYSTORE`, `KAIROS_KEYSTORE_PASSWORD`, `KAIROS_KEY_ALIAS` and
`KAIROS_KEY_PASSWORD` from the environment; no keys are ever committed. Without them the
release build falls back to the debug key so the APKs are still installable (F-Droid signs
`fdroid` builds itself).

## Signed releases

1. Create a keystore once (no JDK needed):

   ```sh
   python android/scripts/make_keystore.py kairos-release.p12
   ```

   Keep `kairos-release.p12` and `CREDENTIALS.txt` **secret** (never commit them).

2. Store the four secrets on the repository (the script prints the exact values):

   | Secret | Value |
   |---|---|
   | `KAIROS_KEYSTORE_BASE64` | base64 of the `.p12` file |
   | `KAIROS_KEYSTORE_PASSWORD` | store password |
   | `KAIROS_KEY_ALIAS` | `kairos` |
   | `KAIROS_KEY_PASSWORD` | key password |

3. The **Android release** workflow decodes the keystore, builds the signed APKs, verifies
   them with `apksigner --print-certs`, and attaches them (plus `SHA256SUMS.txt`) to the
   GitHub Release.

> Keep the keystore and passwords safe. Losing them means you cannot update an app already
> installed from it; leaking them means someone else can. To rotate, replace the secrets, bump
> `versionCode`, and re-publish.


## F-Droid

- Metadata file: [`fdroid-metadata.yml`](fdroid-metadata.yml) — copy it into `fdroiddata` as
  `metadata/org.kairos.agent.yml`.
- Listing text and changelogs: `fastlane/metadata/android/en-US/` (F-Droid imports Fastlane
  metadata and changelogs automatically).
- Phone screenshots: `fastlane/metadata/android/en-US/images/phoneScreenshots/` (captured from
  the emulator by CI, see the **Android** workflow's `kairos-screenshots` artifact).
- Reproducible-build settings (no dependency metadata blob, no self-update) are already applied
  in `app/build.gradle.kts`.

### Submitting to F-Droid

F-Droid builds the `fdroid` flavour from source; no binaries are uploaded by us. First-time
submission:

1. Fork <https://gitlab.com/fdroid/fdroiddata> and create a branch.
2. Copy `android/fdroid-metadata.yml` to `metadata/org.kairos.agent.yml`.
3. Check the build entry:
   - `commit` must be a **full 40-character SHA** of a pushed commit F-Droid can clone.
   - `versionCode` / `versionName` must match `android/app/build.gradle.kts`.
   - `AllowedAPKSigningKeys` is the SHA-256 of the GitHub-release signing certificate
     (`apksigner verify --print-certs app-fdroid-release.apk`). F-Droid re-signs the APK it
     builds with its own key; this entry just lets a device move between the two.
4. Validate and build locally with the F-Droid tooling:
   ```sh
   pip install fdroidserver
   fdroid lint org.kairos.agent
   cd fdroiddata && fdroid build -v -l org.kairos.agent
   ```
   `fdroid lint` must report no errors. Warnings about the network are normal in a sandbox.
5. Commit, push to your fork and open a **merge request** against `fdroiddata:master` with
   "New app: KAIROS" in the title.
6. A reviewer will confirm reproducibility (they rebuild the APK and compare it). Expect
   follow-up questions in the MR; respond there. Once merged, the app appears in the next
   index update (usually within a week).

Notes specific to this project:

- The `fdroid` flavour has **no yt-dlp/ffmpeg/Python** binaries; media download is only in the
  `full` build. Do not add the `full` flavour to mainline F-Droid.
- Vosk (offline speech) ships prebuilt `.so` files and JNA is a prebuilt jar. If the reviewer
  flags them, the usual fix is to declare `srclibs` / rebuild them, or make voice optional.
  The app still works without Vosk (it falls back to the system speech recogniser).
- No proprietary dependencies, no Google Play Services, no trackers, no ads.

## Status

| Area | State |
|---|---|
| Chat with streaming, multi-provider LLM | ✅ |
| Model selector with live `GET /models` + curated fallbacks | ✅ |
| Agent Characters (all desktop presets, per-character capabilities) | ✅ |
| Retained memory, knowledge library, durable plans | ✅ |
| Git (JGit), Email (IMAP/SMTP), Telegram bot + allowlist, kill switch | ✅ |
| Skills (sandboxed JavaScript, Rhino) | ✅ |
| PC remote control (paired, AES-256-GCM over LAN) | ✅ |
| Browser Agent (in-app WebView, human-in-the-loop CAPTCHA) | ✅ |
| USB OTG serial (CDC-ACM, CP210x, CH34x, FTDI) | ✅ |
| Voice (system STT / offline Vosk, TTS) | ✅ |
| Media download (MP3/MP4) | `full` flavour only |

## Security notes

- Secrets (API keys, tokens, passwords) are encrypted with the Android Keystore and never
  written in plain text to app storage.
- The PC remote protocol rejects tampered, replayed and stale requests, and only answers
  devices on the local network.
- Agent serial transmits are **off by default**; enable *Allow agent serial writes* in the
  Serial screen to let the agent send data to a connected board.
- The in-app WebView allows cleartext HTTP because users configure their own LAN endpoints
  (local LLM servers, the paired PC). Public providers use HTTPS.
