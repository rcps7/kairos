# KAIROS for Android

Native Android (Kotlin + Jetpack Compose) port of [KAIROS](../README.md), the self-evolving AI agent.
**Developed by RC.** Licensed under the **GNU General Public License v3.0** — see [`../LICENSE`](../LICENSE) and [`../NOTICE`](../NOTICE).

- Minimum Android version: **Android 10 (API 29)**
- Fully FOSS dependencies, **no Google Play Services**, no ads, no trackers
- Feature mapping from desktop v0.16.5: [`FEASIBILITY.md`](FEASIBILITY.md)
- Desktop code audit: [`AUDIT_v0.16.5.md`](AUDIT_v0.16.5.md)
- Changelog: [`CHANGELOG.md`](CHANGELOG.md)

## Interface

The app uses the **KAIROS Cockpit** design: the desktop KAIROS dark palette (near-black panels,
1 px borders, fluorescent-green monospace headers) with a matching light palette. Switch
appearance under **More → Appearance** (System / Dark / Light); the choice is remembered.

The five primary tabs are **Chat, Providers, Character, Library, Plans**. The **More** menu
groups the remaining screens under Workspace, Connections, Agent and App, and secondary screens
have a back arrow in the top bar. Bordered panels, vector icons and wrapping action rows keep
every screen usable on 320 dp phones: chat message panels are width-capped, the composer has
dedicated dictation/send buttons, and citation chips scroll horizontally.

## Distributions (product flavours)

| Flavour | Media download (yt-dlp) | Where to get it |
|---|---|---|
| `fdroid` (default) | ✗ | Mainline F-Droid, or build it yourself |
| `full` | ✓ (yt-dlp + ffmpeg) | IzzyOnDroid, GitHub Releases |

Everything else is identical. The split exists because the mainline F-Droid repository does
not accept the prebuilt native binaries bundled by `youtubedl-android` (yt-dlp, Python and
ffmpeg). The `fdroid` flavour simply omits on-device media download; you can still download
media on a paired PC through the remote-control feature.

## In-app updates

- **full:** open **More → App Updates** to check GitHub Releases. The app verifies both the
  release `SHA256SUMS.txt` and the APK signing certificate before opening Android's installer.
  Updates install over the existing package with the same signing key, so chats, memories,
  plans, settings and Keystore-backed secrets are kept. Android replaces the previous APK;
  downloaded update packages are cleaned from the app cache automatically.
- **fdroid:** this build never self-updates and has no `REQUEST_INSTALL_PACKAGES` permission.
  F-Droid delivers its updates.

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

- Metadata file: [`fdroid-metadata.yml`](fdroid-metadata.yml) (goes to
  `fdroiddata/metadata/org.kairos.agent.yml`).
- Listing: `fastlane/metadata/android/en-US/` — title, descriptions, changelogs and the
  512x512 icon; phone screenshots in `images/phoneScreenshots/` (captured from the emulator
  by CI, see the **Android** workflow's `kairos-screenshots` artifact).
- Gradle 8.10.2 is pinned in `gradle/wrapper/gradle-wrapper.properties` so F-Droid's
  `gradlew-fdroid` picks a compatible version.
- Reproducible-build settings (no dependency metadata blob, no self-update) are applied in
  `app/build.gradle.kts`.

### Submitting to F-Droid

F-Droid builds the `fdroid` flavour from source; no binaries are uploaded by us.

```sh
python android/scripts/open_fdroid_mr.py --check     # offline compliance check
GITLAB_TOKEN=... python android/scripts/open_fdroid_mr.py --submit   # opens the MR
```

The full walkthrough (manual route, Docker build, review expectations, how to cut the next
release) is in [`fdroid/README.md`](fdroid/README.md); the MR text is
[`fdroid/MR_DESCRIPTION.md`](fdroid/MR_DESCRIPTION.md).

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

Downloads can be saved to a folder you choose in **Media & Voice → Download
Location** (Android's folder picker; no broad storage permission is requested).

## Desktop compatibility

The Android app and the desktop app are released independently. Compatibility is a
property of the **remote protocol**, not of matching UI version numbers:

- The PC-remote client keeps the **v1** envelope and operations, and adds the additive
  **v2** features: `/v1/hello` capability discovery, `job_events`, `cancel`, `plans`,
  `plan`, `plan_submit`, `media_download` and bounded `file_chunk`.
- An old PC without those capabilities still works through the v1 job polling path.
- `RemoteTest` includes an optional real v2 interop test:
  `KAIROS_DESKTOP_V2_REPO=/path/to/desktop KAIROS_PYTHON=python gradle testFullDebugUnitTest --tests org.kairos.agent.RemoteTest`.
- The Android `versionName` uses the desktop base it was branched from
  (`0.23.0-android.6`), so the two version strings are expected to differ.
- The pairing link, HKDF key derivation, AES-256-GCM envelope and test vector are
  shared with the desktop tests. The desktop may be newer or older than the app as
  long as the protocol handshake remains compatible.
- Android-only capabilities (USB OTG serial, system/Vosk speech, SAF export) do not
  exist on the desktop; desktop-only capabilities (Playwright browser, desktop
  skills) remain reachable by running the task on the paired PC.
- Opening a `kairos://pair?...` link on the phone pre-fills the PC screen but never
  saves or tests the pairing automatically; the user must confirm **Save pairing**.
- In Chat, **Device -> Paired PC** delegates the turn to the desktop. Chat returns the
  final answer; Plan/Execute polls the desktop job and shows its progress.
- **Mobile & Remote** lists durable PC plans, imports them locally, and local Plans can be run on the PC.
- Pair a PC by scanning its pairing QR with the in-app camera scanner (CameraX + ZXing, no
  Play Services, no external app) or by pasting the `kairos://pair` link. Scanning saves the
  pairing and tests it immediately. `CAMERA` is requested only when the scanner opens.
- The scanner needs a camera; devices without one can still paste the link.
- **Forget** removes the pairing from this phone; to invalidate the secret everywhere, run
  `python -m kairos.remote_api pair` again on the PC (it issues a new secret).
- **If the PC cannot be reached:** open **Mobile & Remote → Address** and use the PC's LAN IPv4 from
  `ipconfig` (`localhost`/`127.0.0.1` is the phone itself). Keep both devices on the same Wi-Fi
  (turn off VPN/mobile data), start KAIROS with `remote.enabled` true, and allow TCP 8766 in the
  PC firewall. **Test connection** reports reachable/authenticated, latency and a hint for the
  failure; clock differences over two minutes are rejected, so keep automatic date & time on.
- **Media & Voice** can download on the paired PC and copy the verified file to the phone, with
  the optional SAF folder export. This is the media path for the fdroid build.
- **Mobile & Remote** shows job progress and offers best-effort **Cancel job** when the
  desktop advertises cancellation.

## Conversation sessions

- Chats are stored in the Room database `kairos_room.db`.
- The last session is restored on launch.
- **Sessions** lets you switch; **New** creates a session for the active character; **Forget**
  permanently deletes the current session after confirmation.
- **Clear** deletes only the current session's messages, after confirmation. Other sessions,
  memory, plans and the library are kept.
- Existing messages from `kairos.db` are imported once into the first session.
- Older messages are summarized with the configured provider when the context budget is exceeded;
  recent messages stay verbatim and the full transcript remains in Room. Set the limits under
  **Sessions → Context budget…** (message count, character count, recent-message count).
- Telegram keeps a separate session from the phone Chat screen.

## Usage, budgets and sources

- **Sessions → Usage & budgets…** records daily token usage per provider/model and sets a daily
  limit for the active provider, for every model (wildcard) or for one model. At the warning
  percentage (default 80%) Chat reports it once for the day; at 100% further calls stop until
  tomorrow or the limit is raised. Counters roll over at local midnight and are kept 90 days.
- Streaming providers that do not return a `usage` block are estimated at about four characters
  per token, so budgets still apply. **More → Operations** shows today's totals and budget state.
- Each chat turn retrieves relevant retained memories and knowledge-library documents, passes them
  to the model as numbered, untrusted `[S1]…` context, and shows them as source chips under the
  reply. Tap a chip to read the snippet.

## Plans, playbooks and quality

- Execute mode verifies every step with the model. A failed step is marked `error`, its reason is
  kept, and one corrective step from the verifier is appended when replans remain. Configure
  verification and **Max replans** (0–5, default 1) under **Plans → Settings**. If the verifier is
  unavailable or returns non-JSON, the step is accepted rather than blocking the plan.
- **Save** on a durable plan stores it as a local **playbook** (goal plus steps, 30 steps max).
  Playbooks run without replanning and are listed above the plans.
- **Operations → Quality checks** runs a deterministic, offline golden suite: tool parsing, plan
  JSON, capability gating, RAG markers, budget hard stop, PC transfer guard and the plan store. The
  last report is kept locally and shown with PASS/FAIL per check.

## Automations, approvals and briefing

- **More → Automations** lists workflows, pending approvals and run history.
- A workflow is a name plus steps (one per line) and a trigger: **Manual**, **Daily** at HH:MM, or
  **Interval** every 5–1440 minutes. Steps execute as an Execute-mode plan, so step verification
  and replanning apply.
- **Ask before running** gates a workflow: the run is stored as `awaiting_approval` and a local
  notification asks you to approve or deny it. Approval executes immediately; denial is final.
- A 15-minute WorkManager check runs due workflows. Android's scheduler is inexact, so a daily
  08:00 workflow may start a few minutes later if the phone is asleep.
- The **daily briefing** (enable it and set a time) combines today's calendar events, open plans,
  approvals and token usage into a short text. The deterministic version is used when the model is
  unavailable or the budget is exhausted. It is stored in `briefing.json` and posted as a local
  notification. Calendar access is optional and read with `READ_CALENDAR` only when granted.
- Notifications are local (no relay). On Android 13+ the app asks for the notification permission
  when the briefing is enabled; if denied, briefings and approvals remain visible in the app.

## Local models, privacy and fallback

- **More → Model routing** lists active/local providers, privacy switches, local server addresses,
  and the fallback chain.
- Presets: **Ollama** (`…:11434`), **LM Studio** (`…:1234`) and **llama.cpp** (`…:8080`), all
  OpenAI-compatible. On a phone `127.0.0.1` is the phone itself — edit the URL to your PC's LAN
  address, e.g. `http://192.168.1.20:11434/v1/chat/completions`. No API key is sent to local
  endpoints, and a blank key is accepted.
- **Privacy mode** only allows endpoints that are loopback, private IPv4 (10/8, 172.16/12,
  192.168/16, link-local), `.local`, local IPv6, or a preset explicitly marked local.
  **Offline mode** adds the same restriction and disables web search, page learning/scraping and
  media download (they return a clear "offline mode" message). Email, Git and serial still use
  their own configured endpoints and permissions.
- **Order:** *As configured* (active, then fallbacks), *Local first*, or *Fastest* using the
  `/models` latency probe (6 s timeout; unknown providers sort last).
- **Fallback chain:** tried in order after the active provider; token budgets are checked per
  provider, and a provider that already streamed text is not retried.

## Signed skills and trust

- Saving a skill writes `skills/<name>.js` plus `skills/<name>.manifest.json`. The manifest carries
  the source SHA-256, a publisher key id and public key, and an **ECDSA P-256** signature over a
  fixed, line-oriented payload. The device key is generated once and stored encrypted in
  `SecureStore` (Android Keystore); the public key id is its SHA-256.
- The Skills screen shows a badge per skill: *verified* (trusted publisher), *unsigned* (legacy file
  without a manifest), *untrusted*, *revoked*, *tampered* or *invalid*. **Review** opens the
  publisher fingerprint with **Trust publisher**, **Re-sign** (tampered/invalid) and **Revoke key**.
- Execution is refused for tampered, invalid, untrusted or revoked skills, including when called
  from the agent's `run_skill` tool. Unsigned legacy skills still run, but are labelled and warned.
- Revoking a key in **Trusted publisher keys** blocks every skill it signed; **Trust again**
  restores it explicitly. Trust data lives in `files/trust/skill_keys.json`.
- **PC skills:** the PC screen can list and run skills on the paired desktop when its hello advertises
  `skills` and `skill_run`. Desktop 0.23.0 does not implement these ops yet, so the app says so
  instead of failing. The client accepts list items as strings or `{name, description}` and results
  as text or `{result}`.

## Operations and health

- **More → Operations** shows the live local queue, durable job records, durable plans with step
  progress, grouped errors, conversation/plan counts, storage, PC pairing, Telegram status and the
  last health check.
- Queued jobs can be cancelled; a running job is cancelled cooperatively and may finish its
  current LLM/tool call.
- Jobs interrupted by a process restart are marked as interrupted on the next launch.
- A local WorkManager health check runs every 15 minutes. It never sends data anywhere and only
  posts a local recovery notification for a recent unreported crash.
- Crash diagnostics are grouped by a stable fingerprint and written to a rotating, redacted
  `files/logs/crash.log`. No API keys, pairing links or bearer tokens are written.
- A native or Compose rendering crash cannot be safely caught and kept alive on Android; the
  process restarts cleanly and the Operations screen contains the local recovery report.
- **Emergency stop (Kill Switch)** in Mission Control stops Telegram, the job service and the
  process without deleting data. Reopen the app to recover.

## Security notes

- Secrets (API keys, tokens, passwords) are encrypted with the Android Keystore and never
  written in plain text to app storage.
- The PC remote protocol rejects tampered, replayed and stale requests, and only answers
  devices on the local network.
- Agent serial transmits are **off by default**; enable *Allow agent serial writes* in
  **USB Peripherals** to let the agent send data to a connected board.
- The in-app WebView allows cleartext HTTP because users configure their own LAN endpoints
  (local LLM servers, the paired PC). Public providers use HTTPS.
