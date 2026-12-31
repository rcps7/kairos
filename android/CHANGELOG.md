# KAIROS for Android — Changelog

## 0.23.0-android.7 (versionCode 12)

- Chat always jumps to the newest turn, including the assistant reply, and closes the keyboard
  after sending. Mode / Device / Speak chips now wrap instead of scrolling off-screen, so every
  control stays reachable on narrow phones.
- Setting rows (Git switches, agent serial writes) are tappable across the whole row and expose
  proper switch semantics.
- Stabilized instrumented tests: the compaction fixture now matches the 20-message minimum
  threshold, and the email-save check invokes the button semantics directly. The Android 10
  emulator suite (smoke, 320 dp, device and screenshot tests) passes.
- README and screenshot instructions updated for the Cockpit UI. No data or core behavior
  changes since 0.23.0-android.6.

## 0.23.0-android.6 (versionCode 11)

- Full **KAIROS Cockpit** mobile redesign aligned with the desktop app: desktop dark palette
  (#0D1117 background, #161B22 panels, 1 px borders, fluorescent-green accents) plus a matching
  light palette, tighter corners, bordered panels with green uppercase monospace headers, vector
  icons and wrapping action rows that stay usable on 320 dp phones.
- Shell: top bar with the KAIROS wordmark, active character and provider, plus a back arrow on
  secondary screens; grouped **More** menu (Workspace, Connections, Agent, App); bottom tabs
  **Chat, Providers, Character, Library, Plans**.
- New **Appearance** setting (More → Appearance): System / Dark / Light, remembered on the device.
- Screen names and captions now match the desktop: LLM Providers, Agent Character, Memory &
  Retention, Knowledge Library, Plans & Tasks, Email & Telegram (the single emergency stop now
  lives in Mission Control), Skills, Git & Version Control, Media & Voice, Mobile & Remote,
  Browser Agent, USB Peripherals, Mission Control, Workflows & Proactivity, Model Routing and
  App Updates.
- Chat: bordered sender panels, a labelled SESSION picker with New / Forget, a rounded composer
  with dedicated dictation and send buttons, and Mode / Device chips above it.
- Safer destructive actions: playbooks, plans and skills ask for confirmation before deletion.
  The clear dialog now says **Clear conversation?**; plan actions say **Save as Playbook** and
  **Execution settings**.
- Caption fixes: consistent KAIROS naming and US spelling, no markdown backticks in subtitles,
  friendly golden-check labels, emergency-kill wording for the PC, and clear Download MP3/MP4
  labels. No core functionality or stored data changes.

## 0.23.0-android.5 (versionCode 10)

- Pair with the PC by scanning its pairing QR **inside the app** (CameraX + ZXing, Apache-2.0,
  no Play Services, no external scanner app). The scanner accepts the plain `kairos://pair`
  link (even when surrounded by other text) and JSON host/port/key payloads, saves the pairing
  and immediately tests the connection.
- `CAMERA` is requested only when opening the scanner, and the camera feature is optional.

## 0.23.0-android.4 (versionCode 9)

- Moonshot/Kimi and reasoning models now send temperature **1.0** (their APIs reject other
  values); other providers keep 0.7.
- PC remote connection failures are explained instead of surfacing raw exceptions: refused,
  timeout, DNS, TLS and clock-skew cases now include the address and a concrete hint.
- **Test** on the PC screen returns a structured report (reachable / authenticated, latency,
  protocol, features, error and hint). The probe distinguishes "PC unreachable" from "pairing
  rejected".
- Pairing links accept a URL-style host, a `secret` alias and a port embedded in the host, and
  reject `0.0.0.0` with a clear message. **Address** lets you fix the host/port without
  re-pairing (the key is preserved).
- Requests identify the client (`client_name`), so the desktop can show the phone name.

## 0.23.0-android.3 (versionCode 8)

- Refreshed Material 3 interface: vector tab icons, a branded top bar, layered surface colours,
  bordered cards with accent headers, metric tiles in Operations, and consistent screen headers.
- Chat: assistant avatar and better-contrasted bubbles, wider tap targets, citation chips, and a
  rounded composer with dedicated dictation and send buttons; run-on/mode chips sit above it.
- Plans: **Save as playbook** and **Run on PC** are balanced actions; Skills uses
  **Save & sign** and a full-width **Run skill**.
- Hardening: skill manifests are capped at 64 KiB and skill sources at 512 KiB; JSON state files
  (usage, workflows, playbooks, trust, briefing) ignore files over 4 MiB; notification tab routing
  is clamped to known screens; malformed state continues to fall back safely.
- Signed skill manifests: saving a skill on the device writes `<name>.manifest.json` with the
  source SHA-256, publisher key id and an ECDSA P-256 signature over a canonical payload. The
  device signing key lives in the Android Keystore (via SecureStore).
- Publisher trust store with fingerprints: unknown publishers are shown as **untrusted** and must
  be confirmed before the skill can run. Revoking a key blocks every skill it signed even when the
  signature is valid; revoked keys can be trusted again explicitly.
- A skill whose source no longer matches its manifest is **tampered** and refused; re-signing
  accepts the current code as this device's. Unsigned legacy skills still run with a warning.
- Skills screen shows trust badges, source/publisher details, trust/re-sign/revoke actions and the
  trusted-key list.
- PC skill bridge: the PC screen can list and run skills on the paired desktop when it advertises
  `skills` and `skill_run` (the 0.23.0 desktop does not yet, so the check is feature-gated).
- Local/LAN providers: Ollama, LM Studio and llama.cpp presets. Local endpoints do not need an
  API key, and their URL/model are editable for a PC on the LAN.
- Privacy mode keeps every prompt on local/LAN endpoints; offline mode additionally disables web
  search, page learning/scraping and media download.
- Routing order: as configured, local-first, or fastest (measured `/models` latency probe with a
  short timeout). The active route and last answered provider/model appear in Routing and
  Operations.
- Fallback chain: the active provider is tried first, then each fallback in order, skipping
  providers whose daily token budget is exhausted. A provider that fails after streaming has
  already emitted text is not retried, so output never duplicates.
- Automations: durable workflows with manual, daily (HH:MM) or interval triggers. Steps run
  through the FIFO queue as an Execute-mode plan (verification and replanning apply).
- Optional approval gate: a workflow can record the run as `awaiting_approval`, post a local
  notification, and wait for **Approve** or **Deny** in Automations.
- Run history keeps status, trigger, duration, error and a bounded output excerpt (200 runs).
- A 15-minute WorkManager check runs due workflows and the daily briefing (Android schedules it
  inexactly, so times can drift by a few minutes).
- Daily briefing: today's calendar events (optional `READ_CALENDAR`), open plans, pending
  approvals and token usage are composed deterministically; the active model may rewrite it.
  The result is stored locally and delivered as a notification.
- New **Automations** screen; notification taps open it directly.
- Execute mode verifies each step with the model. A failed step is marked `error`, the reason is
  recorded, and one corrective step is appended while replans remain (**Plans → Settings**,
  0–5, default 1). Unavailable or non-JSON verification fails open instead of blocking the plan.
- Playbooks: **Save** a durable plan to reuse its goal and steps locally, then run it without
  replanning. Stored in `playbooks.json`, newest first, with delete.
- Golden checks: a deterministic offline suite (tool parsing, plan JSON, capability-gated tool
  disclosure, RAG markers, budget hard stop, PC transfer guard, plan store) runs from Operations
  and its last report is kept locally.
- Usage rollups: every completion records prompt/completion tokens per provider, model and day
  (estimated from characters when a streaming server omits `usage`). Operations shows today's
  totals and budget state.
- Per-provider/model daily token budgets with a configurable warning threshold and a hard stop,
  under **Sessions → Usage & budgets**. A wildcard rule covers all models of a provider; an exact
  model rule wins. Counters roll over at local midnight and are retained for 90 days.
- RAG citations: relevant retained memories and knowledge-library documents are numbered `[S1]`…
  in the system prompt as untrusted context and shown as source chips under the reply; tapping a
  chip shows the snippet.

## 0.23.0-android.2 (versionCode 7)

- PC remote closes the plan and media gaps. The desktop `plans` op returns rows without steps, so
  the app lists plans, fetches `plan` details for step progress, and imports a PC plan into the
  local durable store.
- Local Plans can be handed to the paired PC (`plan_submit`) with 1–20 step validation and a
  bounded poll that reports progress and the terminal result.
- The Media screen can download on the paired PC and copy the file to the phone: size bounds,
  256 KiB chunks, no over-read, SHA-256 verification, unique names and optional SAF export. This
  is the media path for the fdroid build.
- Pairing supports scanning the `kairos://pair` QR code through an installed Barcode Scanner app
  (no camera library or camera permission is bundled), as well as pasting the link.
- Operations lists durable plans with status and step progress.
- Added `PcTransfer` unit tests for the transfer rules; the real desktop v2 interop test now also
  covers the plan list row shape and `plan` details.

## 0.23.0-android.1 (versionCode 6)

- Remote v2 client: `/v1/hello` capability negotiation, v1 fallback, job events cursor,
  cooperative cancel, durable PC plans, plan submission and bounded media transfer chunks.
- PC job/plan records now retain plan id, steps, output tail and timestamps; v1 job polling remains
  the fallback when the PC does not advertise `job_events`.
- Remote Chat and the PC screen display live v2 progress events.
- Conversations are now persistent Room sessions instead of one global message log. The last
  session is restored on launch; existing pre-Room messages are imported into the first session.
- New Session, Forget Session and Clear are explicit. Clear affects only the current session and
  still requires confirmation; Forget permanently deletes the current session.
- Older turns are compacted into an LLM-generated continuity summary once the configured
  message/character budget is exceeded; recent turns remain verbatim. Full messages stay in Room.
  The limits are configurable from **Sessions → Context budget…**.
- Telegram uses its own session and never shares the phone Chat transcript.
- Added Mission Control (**Operations**): live queue, durable job records, grouped errors, local
  health, PC/Telegram/pairing status, storage and a local stop-all-work action.
- Added crash containment: uncaught-thread and coroutine handlers write a rotating, redacted local
  crash log and grouped error memory; the next launch shows recovery state.
- A local crash notice appears in Operations after restart. Compose rendering failures that cannot
  be safely caught are handled by the process crash handler; the UI restarts cleanly.
- Durable job records mark queued/running jobs as interrupted after a process restart.
- Added a 15-minute WorkManager local health check; it only posts a local notification when a
  recent crash has not already been reported.

## 0.16.7-android.3 (versionCode 5)

- **full build only:** More → App update checks GitHub Releases, verifies the release SHA-256
  and the APK signing certificate, then opens the Android installer. The package ID and signing
  key stay the same, so chats, memories, plans, API keys and settings are preserved.
- Downloaded update packages are removed automatically; Android replaces the old APK in place.
- The `fdroid` build remains policy-compliant: it never self-updates and has no
  `REQUEST_INSTALL_PACKAGES` permission. F-Droid delivers its updates.

## 0.16.7-android.2 (versionCode 4)

- Chat is now safe to clear while a reply is streaming; stale callbacks cannot overwrite a new
  conversation, and Clear is disabled while a turn is running.
- Plan and Execute turns are saved in chat history, so they remain visible after a restart.
- Chat can now run on **this phone** or on the **paired PC**. Remote Plan/Execute jobs show
  their progress in the chat status line; a missing pairing is reported clearly.
- PC remote shows progress on job cards, reports the negotiated protocol in the connection test,
  and can request cancellation of a running job (the desktop may finish the current step first).
- The composer, provider actions, email actions, Telegram switch, Git pull/push and SAF folder
  controls now disable or validate until their inputs are usable.
- Persisted Storage Access Framework grants are released when the user switches back to app
  storage or picks a different folder.
- The release workflow now fails on missing APKs, unsigned APKs, a tag/version mismatch, or
  media-engine payloads in the `fdroid` build.
- The screenshot test now requires all eight F-Droid screenshots.

## 0.16.7-android.1 (versionCode 3)

- Choose where downloaded media is saved: **Media & Voice -> Download location ->
  Choose folder**. Android's folder picker grants Kairos access to that folder only
  (no broad storage permission), and the grant survives restarts.
- Every new audio/video download is also copied to the chosen folder, so the Files
  app, Gallery and other apps can find it. The library shows the folder, and
  Open / Share / Delete handle both copies.
- Existing downloads stay in the app's storage.

## 0.16.6-android.1 (versionCode 2)

Polished GUI and interaction pass.

- Five-tab navigation (Chat, LLM, Agents, Docs, Plans) plus a scrollable More menu
  with icons for Memory, Email & Telegram, Skills, Git, Media & Voice, PC remote,
  Browser agent and USB serial.
- Chat: empty state with suggestions, asymmetric bubbles with selectable text and
  role labels, a scroll-to-latest button, a Clear action with confirmation, and
  IME send.
- Providers: selectable cards, a searchable model picker (scrollable, current
  model marked), and a refresh spinner that always clears.
- Characters, Memory, Library, Plans: avatars, capability pills, empty states,
  plan progress and status chips, and feedback when remembering facts.
- Connect, Skills, Git, Media, PC: consistent cards and section labels, monospace
  output, busy states that disable double taps, and actions disabled until their
  inputs are valid.
- Browser and serial: card toolbars, device cards and safer empty states.

## 0.16.5-android.1 (versionCode 1)

First Android release.

- Chat with streaming and multi-provider LLM support (Moonshot/Kimi, DeepSeek, OpenAI,
  OpenRouter, Groq, Custom) with a live model list.
- Agent Characters (all desktop presets) with per-character tool permissions.
- Retained memory, knowledge library and durable plans (Plan / Execute modes).
- Git workflows with JGit (init, clone, commit, log, branches, remotes, pull, push).
- Email (IMAP/SMTP) and a Telegram bot with an allowlist and a kill switch.
- Sandboxed JavaScript skills (Mozilla Rhino).
- PC remote control: pair by pasting a `kairos://pair` link, encrypted (AES-256-GCM) chat and
  jobs on a desktop Kairos.
- Browser Agent (in-app WebView): browse, read, fill forms, click, JavaScript and a
  human-in-the-loop CAPTCHA hand-off. No automated CAPTCHA solving.
- USB OTG serial (CDC-ACM, CP210x, CH34x, FTDI) for ESP32, Arduino and Pico boards.
- Voice: system speech recognition with an offline Vosk option, and spoken replies.
- Media download (audio/video) is available in the separate **full** build (yt-dlp);
  the **fdroid** build omits it.

### UI
- Material 3 redesign: chat bubbles with selectable text and an empty state, provider
  cards, character avatars with capability pills, plan progress bars and status chips.
- Five-tab bottom bar (Chat, LLM, Agents, Docs, Plans) plus a "More" menu for the rest;
  every screen scrolls cleanly on small phones.
- Polished browser toolbar, USB serial device cards and terminal, and consistent
  cards, spacing and status lines across the app.

### Security
- Secrets are stored with the Android Keystore (AES-256-GCM); nothing is kept in plain text.
- The PC remote protocol rejects tampered, replayed and stale requests.
- Agent serial transmits are off by default; enable "Allow agent serial writes" to permit them.
