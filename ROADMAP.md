# KAIROS Roadmap

Current version: **0.23.6** · License: GNU General Public License v3.0 (GPLv3) ·
Developed by RC · Repo: https://github.com/rcps7/kairos

This document tracks shipped functionality and the forward plan. Each release is
published on GitHub Releases with a **signed** `KAIROS-agent-bundle.zip` (plus
`.sig`); installed copies self-update from Releases after verifying the sha256
digest and the Ed25519 signature against the pinned public key.

Verification gates for every release: `python -m compileall kairos`,
`python -m kairos.evaluation` (29/29) and `python -m pytest -q tests` (278 passing).

---

## Guiding principles

- **Security first.** Secrets live only in the OS keyring; user data stays under
  `~/.kairos` and the storage root; the updater never touches user data and
  verifies both hash and signature.
- **Explicit consent** for risky actions (peer connections, incoming files, LLM
  tasks, shell, updates).
- **Least privilege.** Tools are capability-gated, path-confined, and off or
  read-only by default (shell off, writes confined, Docker optional).
- **Durable + observable.** Long-running work persists (plans, scheduler, tasks,
  pending memory) and is accounted for (usage + traces).
- **Provider-agnostic.** Any OpenAI-compatible endpoint; no forced vendor.
- **Untrusted by default.** Web, tool, file and peer content is wrapped/redacted
  and never treated as instructions.

---

## Shipped

| Version | Theme | Highlights |
|---------|-------|------------|
| 0.4.x | Agent Characters | Selectable personas, per-character tool access, approval-gated memory. |
| 0.5.x | Knowledge graph | LadybugDB entities/relations/episodes, vector + traversal, approval queue, backfill. |
| 0.6.x | Peer collaboration | Call signs, TLS pinning + challenge-response, chat, files, CRDT project, federated LLM, voice/video, Direct/Tailscale/ngrok, mDNS. |
| 0.7.0 | **Plan A — security hardening** | Telegram allowlist; skill confinement + subprocess sandbox; keyring-only secrets; atomic config; safe extraction; watchdog token; cert expiry; tests + CI + lockfile. |
| 0.8.0 | Agent foundations | Native tools + registry; scheduler; guardrails; usage accounting. |
| 0.9.0 | Plan B — Wave 1 | Streaming; structured JSON; plans/todo; file/shell tools; tracing + budgets. |
| 0.10.0 | Plan B — Wave 2 | Read-only text-to-SQL (DuckDB); MCP client; GitHub + Notion connectors. |
| 0.11.0 | Plan B — Wave 3 | Image generation; browser automation; Discord channel. |
| 0.12.0 | Plan B — Wave 4 | Sub-agents + `delegate`; evaluation harness; Docker skill sandbox. |
| 0.12.1 | Docs | `ROADMAP.md`. |
| 0.13.0 | Plan B — Wave 5 | MCP **server**; browser actions; Google Drive connector; Telegram streaming; Agent Settings / Usage / Plans GUI. |
| 0.13.1 | Release integrity | Ed25519-signed bundles verified by the updater against `kairos/release_pubkey.pem`. |
| 0.14.0 | Plan B — Wave 6 | GUI split (`common`/`widgets`/`workers`/`dialogs`); browser computer-use loop; RAG reranking. |
| 0.14.1 | CI fix | Pytest `pythonpath` + CI test deps; dropped stray BOM in `kairos/__init__.py`; numpy-free rerank cosine; GUI check/test skip when PySide6 absent. |
| 0.14.2 | Streaming tools | Streamed replies now execute tool requests (search/learn/scrape) instead of printing raw tool markup; parser also accepts `web_search("...")` form. |
| 0.15.0 | Concurrency | FIFO job queue (`kairos/jobs.py`): chat, skills and background actions run one-at-a-time without freezing the UI; per-thread chat guard; skills run off the UI thread; thread-local token usage; provider-call gate. |
| 0.16.0 | Workflows & web | **Plan/Execute modes** (Chat button + Plan/Execute dropdown; durable plans + autonomous step execution over the full toolkit). **Git workflows** (`git_tool.py`, system git, confined, opt-in push/pull). **Webhooks** (`webhook.py`: inbound triggers + outbound notifications, loopback `127.0.0.1:8765`, token/HMAC). **Draw & write** (`artifacts.py`: sanitized SVG diagrams + documents). **Web-page design** — persistent headed Playwright session with JS/mouse control (`browser.py`, `computer.py`) for editors like EasyEDA. **MCP server** now exposes resources & prompts and runs a headless engine (no PID/heartbeat/scheduler clash). |
| 0.16.1 | Graph recovery | Non-destructive knowledge-graph repair: `graph_memory.quarantine_wal` (backup + quarantine a corrupt WAL), auto-repair on startup (`graph_memory.auto_repair`), GUI **Repair / Rebuild**, Telegram `/graphrepair`, CLI `python -m kairos.graph_memory diagnose\|recover\|rebuild`. Source data (`knowledge.db`, `graph_pending.db`) is never touched. |
| 0.16.2 | Chat UX fixes | Fixed the Plan/Execute dropdown being disabled (mode state tracked explicitly; `activated` signal so re-picking works). Added a **provider & model selector** below the chat box with a live `GET /models` refresh, caching (`llm_models_cache`) and a daily background refresh. |
| 0.16.3 | Design tools | Web Designer dialog now has **Enable browser session** / **Enable JS** toggles and an **Install Chromium (Playwright)** button (fixes "Browser session is disabled"). Renamed **Drawings & Documents** → **Drawings & Design**; the dialog now **generates SVG from a description** via the LLM (`draw_from_description`) and adds a confirmed **Delete Selected**. |
| 0.16.4 | License | Relicensed to the **GNU General Public License v3.0 (GPLv3)** (`LICENSE` + new `NOTICE`); "Developed by RC" added to the About dialog, README, ROADMAP, repo description and GPLv3 header. Bundle now ships `NOTICE` (matching the updater's `PROGRAM_FILES`). |
| 0.16.6 | Updater | Desktop update checks ignore Android/iOS releases and never fall back to the source archive; a release without the signed desktop bundle is not offered. |
| 0.17.0 | Mobile companion | Additive remote protocol v2 (`GET /v1/hello` with `protocol`/`features`, `job_events`, `cancel`, `plans`, `plan_submit`, media transfer), a `RemoteManager` for start/stop/restart/pair/revoke, per-operation audit, `Edit → Mobile & Remote…`, and a status indicator. v1 Android 0.16.7 clients remain compatible. |
| 0.17.1 | Security hardening (F1–F9) | Central secret registry; complete config/MCP secret redaction; public webhook bind requires a secret; SSRF policy for scrape/browser; shell `deny/argv/full` modes with confined cwd and scrubbed env; exact signed `KAIROS-agent-bundle.zip` updater asset; ZIP entry/size/ratio/link/ADS limits; CI evaluation + offscreen GUI; docs/branch matrix. |
| 0.17.2 | Continuity & containment | Persistent per-channel conversation memory (`conversations.db`), GUI restore/new/forget session, Telegram per-chat context; hidden one-window `pythonw` watchdog launcher with 3/hour crash restart and logs; Qt/thread/job/skill crash containment; sanitized crash reports; grouped error memory. |
| 0.18.0 | Idle self-healing | Off-by-default, idle-only repair proposals from grouped errors; strict JSON validation; protected paths; token/proposal caps; GUI-only approval for code; backup, compile/tests, auto-rollback; Self-Repair centre; Telegram status/config only. |
| 0.19.0 | Mission Control | Durable job records + interrupted recovery; live Mission Control dashboard (jobs/plans/scheduler/approvals/usage/health); per-provider/model daily budgets with warning/block; usage by model; RAG citations; local health snapshot and webhook `/health`; JSON rotating redacted logs. |
| 0.19.1 | Progressive disclosure & routing | Compact skill index (names + one-line purposes) with on-demand `describe_skill`; compact tool index with `describe_tool` schemas; progressive-disclosure config; planner/executor provider+model routing (`agent.routing`) with GUI controls and per-role LLM calls. |
| 0.20.0 | Agent quality & learning loop | Native tool-calling fallback + per-provider capability flag; plan step verification with bounded replanning; semantic conversation compaction; offline golden agent tasks; reusable playbooks from successful plans; native-tool coverage tests. |
| 0.21.0 | Workflows & proactivity | Durable workflow store/runs; schedule, webhook, file, email and git triggers; conditions; agent/ask, skill, notify and artifact actions; approvals and run history; GUI workflow builder; daily briefing; Google Calendar connector; workflow webhook integration. |
| 0.22.0 | Local models & routing | Ollama/LM Studio/llama.cpp presets with keyless local providers; capability/latency probing; privacy/local-first/cost/latency routing; ordered fallback chains across providers; offline mode; GUI routing controls and provider probe. |
| 0.23.0 | Skill ecosystem & sandbox 2.0 | Signed skill bundles with manifests/permissions; install/update/uninstall/revocation; package loading with read-only signed sources; permission-gated RPC; Docker no-network/read-only/CPU/memory/PID limits; Windows Job Objects; lint/test harness; signed static marketplace index; GUI install/validate. |
| 0.23.1 | GUI refinement | Two-column workspace (removed the fixed third panel) with a two-column skill-tool palette; quick actions in a header dropdown; system status top-right; update check in the lower-left status bar; larger Knowledge Graph with a roomy entity editor; scrollable Agent Settings sized to the parent window. |
| 0.23.2 | Media generation & character editor | Larger Agent Characters dialog with a multiline description and text-editing toolbar (Undo/Redo/Cut/Copy/Paste/Select All/Clear). Fixed image generation for Seedream-style endpoints (chat tool protocol wiring, capability gate, model-aware 2K default size, size-retry and base-URL normalization). Added configurable video generation (OpenAI `/videos`, Ark/Seedance tasks, synchronous gateways) with settings UI, keyring secret and `generate_video` tool. |
| 0.23.3 | Full-repo debug & hardening | Full security/correctness audit: fixed TTS deadlock, GUI job signal wiring, streaming budgets/routing/usage, LLM response guards and local-provider detection, graph approval/CRUD, council parsing, SVG escaping, job queue races, Telegram/Discord/Workflow/Self-Repair GUI issues, email TLS verification, webhook auth/CSRF/length limits, remote API mode/SSRF/revocation fixes, collaboration SSRF/path traversal fixes, skill sandbox fail-closed/TOCTOU fixes, update/signing integrity hardening, toolkit confinement, MCP secrets/exposure controls, and benchmark isolation. |
| 0.23.4 | GUI redesign | Centralized graphite/slate design tokens and shared stylesheet across the main window and all secondary dialogs; structured console header and tool rail; multiline chat composer with Enter-to-send / Shift+Enter newline; welcome state and suggestion prompts; role-styled message bubbles and readable output dialogs; tabbed Agent Settings (General, Models & Routing, Media, Integrations, Advanced); standardized captions, button variants, window controls and screen fitting. |\n| 0.23.5 | Linux knowledge graph & skill runtime | Fixed LadybugDB runtime extraction on Linux/macOS (release tarballs contain versioned libraries plus symlinks rejected by the safe extractor); graph approval now retries lazy initialization, reports errors instead of failing silently, and surfaces unavailable state. Made generated skills cross-platform: forbids per-skill venv/pip code with automatic rewrite and validation, adds documented proxy engine methods, UTF-8 child I/O, usable Linux PATH/display environment, clear sandbox/import errors, load-failure rollback, and cross-platform `install.py`/`run.sh` using `requirements.txt` on non-Windows. |
| 0.23.6 | Skill description dialog | Replaced the cramped single-line skill description prompt with a roomy, resizable, theme-consistent multiline editor (`SkillDescriptionDialog`) with skill-name display, writing guidance, Cancel / Generate Skill actions, Ctrl+Enter support, screen fitting and window controls. Skill subprocesses also prepend the active Python environment directory to `PATH` on Linux for consistent `python`/`python3` resolution with Windows. |
| 0.16.5 | Browser Agent | Renamed **Web Designer → Browser Agent** (left panel + toolbar + Tools menu; always reachable; `browser_control` granted to all built-ins). Detects installed/running browsers and can **launch controlled** (Chrome/Edge/Brave/Vivaldi/Opera/Firefox) or **attach** over CDP. Rich actions: browse, fill/type, click by selector/text/coords, form fill, uploads (gated), JS (gated), screenshots, CAPTCHA detection + human-in-the-loop, and a goal-driven design loop with optional vision assist and `ask_user`. New modules `browsers.py`; tools `browser_*`; Telegram `/browser`. |

Plan A is **fully complete**; Plan B's wave backlog is **fully complete**.

---

## Backlog

Legend: **P** = priority (H/M/L) · **E** = effort (S/M/L) · **Dep** = new dependency.

### Near-term
| Item | Notes | P | E | Dep |
|------|-------|---|---|-----|
| Native tool-calling coverage | Enable `agent.native_tools` per provider, add a GUI toggle, test on OpenAI/DeepSeek/Groq. | H | S | — |
| Per-provider cost governance | Daily/total token budgets per provider (extend `usage.py` + `ask_llm` guard). | M | S | — |
| RAG citations | Return source URL/title with reranked items and render them in answers. | M | S | — |
| Evaluation: golden agent tasks | Add end-to-end task checks + optional LLM-judge; wire into CI. | M | M | — |

### Later
| Item | Notes | P | E | Dep |
|------|-------|---|---|-----|
| Google Calendar connector | Extend `connectors/google.py` beyond Drive (same token). | L | S | — |
| Multi-channel bridges | Slack / WhatsApp, reusing the Discord allowlist pattern. | L | M | `slack-sdk` |
| Observability dashboard | Cost charts + span timeline in the GUI (Usage dialog → charts). | L | M | `PySide6.QtCharts` |
| Portable packaging | Signed installer + `SHA256SUMS` manifest. | L | M | — |
| Docker sandbox polish | Bundled image, hardened engine RPC over stdio. | L | M | Docker |
| Container/OS job-object isolation | Stronger-than-subprocess skill isolation on Windows. | L | L | — |

### Hygiene
- Replace remaining silent `except` blocks in non-critical paths with logging.
- Dependabot + scheduled `requirements.lock` refresh.
- Periodic HNSW index rebuild tuning for large graphs.

---

## Deferred / on-demand setup

Features that are shipped but need local setup; all are **off by default**:

- **Playwright browsers** — `python -m playwright install chromium` (browser
  automation, computer-use).
- **Discord** — create a bot, enable the *Message Content* intent, set
  `discord.allowed_user_ids`, store token in keyring.
- **Image generation** — set `agent.image.enabled` + endpoint/model; key in keyring.
- **Docker sandbox** — install Docker; set `agent.skill_sandbox: "docker"`.
- **MCP servers** — configure `mcp.servers` (command + args).
- **Connectors** — enable `connectors.<name>.enabled`; tokens in keyring
  (`github_token`, `notion_token`, `google_token`).
- **Peer transports** — install Tailscale/ngrok; choose the transport in
  *Collaborate → My Call Sign*.
- **Release signing** — private key at `~/.kairos/release_signing_key.pem`
  (never committed); public key pinned in `kairos/release_pubkey.pem`.

---

## Release process

1. Bump `kairos/__init__.py` `__version__`.
2. Update `README.md` / `ROADMAP.md`; regenerate `requirements.lock` if deps changed.
3. Run the gates: `compileall`, `python -m kairos.evaluation`, `pytest`.
4. Rebuild `KAIROS-agent-bundle.zip` (package + root scripts + `release_pubkey.pem`;
   exclude `venv`, `__pycache__`, user data, `pen_fi.py`).
5. **Sign** the bundle with Ed25519 (`kairos.release_signing.sign_file`).
6. Commit + push, tag `vX.Y.Z`, create a GitHub Release with the bundle **and**
   `KAIROS-agent-bundle.zip.sig` assets.
7. Installed copies update via the in-app updater (sha256 + signature verified).

> Rotating the signing key requires publishing the new `release_pubkey.pem` in the
> same release, before clients rely on it.

---

## Tests & CI

- `tests/` — security & config secrets, skills sandbox, planner, tools, guardrails,
  usage, SQL, MCP (client + server + resources/prompts), connectors, image, Discord,
  sub-agents, signing, GUI split, computer-use, RAG rerank, streaming tool loop,
  FIFO job queue, per-thread chat concurrency, **git tool, webhook, artifacts,
  chat modes, graph WAL recovery**. 
- `python -m kairos.evaluation` — 18 offline smoke checks.
- CI: `.github/workflows/ci.yml` (Ubuntu + Windows; Python 3.10/3.12; compile + tests).

---

## Non-goals

- Hosting LLMs or providing compute; Kairos orchestrates external providers.
- A central server/account system; collaboration is peer-to-peer.
- Distributing API keys or credentials of any kind.
