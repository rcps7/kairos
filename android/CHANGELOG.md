# KAIROS for Android — Changelog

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
- PC remote control: pair by QR, encrypted (AES-256-GCM) chat and jobs on a desktop Kairos.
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
