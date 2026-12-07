# Security Policy

Kairos is a self-hosted, single-workstation agent. This document describes the
security model, the hardening measures in place, and how to report issues.

## Trust model

- **Local-first.** All user data (config, keys, databases, skills) lives under
  `~/.kairos` and the configured storage root. The self-updater never touches
  user data.
- **Secrets** (Telegram token, LLM API keys, MiroFish Zep key, email password,
  git token, webhook secrets, remote pairing secret) are stored in the **OS
  keyring**, never in `config.json`. If the keyring is unavailable, secrets are
  *not* written to disk.
- **Skills are untrusted code.** They run in an isolated subprocess with a
  temporary working directory and a stripped environment, and may only call a
  small whitelisted subset of engine capabilities via RPC. This is process
  isolation, not a hardened OS sandbox.
- **Peer collaboration** uses TLS with certificate **fingerprint pinning** plus
  a challenge–response client authentication and a human-verified **SAS**.

## Hardening measures

| Area | Measure |
|------|---------|
| Telegram | **Manual allowlist** of user IDs; every command and button is authorized. |
| Skills | Name validation + path confinement; signed versioned bundles; manifest permission gates; read-only package sources; revoke list; subprocess/Docker sandbox with no network/read-only/caps/CPU/memory/PID limits; Windows Job Object process-tree containment; lint/test harness; signed static marketplace index. |
| Secrets | Central registry; keyring-only; never persisted on keyring failure; config ACL-restricted. |
| Config | Atomic writes (tmp + replace) under a lock; recursive default backfill; every known secret scrubbed before JSON. |
| Web | SSRF policy blocks loopback/RFC1918/link-local/metadata for scrape/learn/browser navigation; redirects revalidated. |
| Shell | Off by default; `deny` mode by default even when enabled; `argv` mode has no shell, confined cwd, scrubbed env, timeout/output caps. |
| Updater | Only the exact signed `KAIROS-agent-bundle.zip`; **sha256** + Ed25519 verification; safe archive extraction with entry/size/ratio/link/ADS limits; explicit install confirmation. |
| Release integrity | Bundles are signed with **Ed25519**; the updater verifies the detached `.sig` against an in-repo pinned public key (`kairos/release_pubkey.pem`) before extracting. |
| Runtime bootstrap | Safe archive extraction; prefers trusted DLL sources. |
| Continuity | Conversation history is local (`conversations.db`), permission-restricted, capped and deletable. Crash reports are secret-redacted. |
| Fault containment | Qt event, thread, job-callback and skill exceptions are contained and recorded; the hidden watchdog restarts after an unexpected exit at most 3/hour, never after an intentional kill. |
| Self-healing | Off by default and idle-only; token/proposal caps; code patches require explicit GUI approval and `allow_code_patches`; protected security files are refused; files are backed up and restored if compile/tests fail; Telegram is status/config only. |
| Observability | JSON logs are secret-redacted and rotated; local health snapshots contain no secrets; durable job records contain labels/status only; Mission Control is read-only except job cancellation. |
| Budgets | Global/provider/model daily token limits are checked before each LLM call; warnings at the configured threshold and hard stop at the limit. |
| Context economy | Progressive skill/tool disclosure keeps prompts compact; `describe_skill`/`describe_tool` expose metadata only, never secrets or user data. Planner/executor routing sends work only to explicitly configured providers/models. |
| Workflows | Durable triggers/actions are user-created; approval gates are enforced before execution; conditions are declarative (no arbitrary code); run history stays local; inbound webhook workflows remain subject to webhook auth and loopback policy. |
| Local models | Keyless local providers are restricted to loopback/localhost endpoints; offline/privacy modes exclude remote providers and disable web/media learning; fallback chains never bypass budgets or capability gates. |
| Collaboration | SSRF host policy (loopback/link-local/metadata blocked); frame caps; strict message schemas; rate limits; cert-expiry check. |
| Mobile & Remote | LAN-only source policy; AES-256-GCM + HKDF pairing; clock-skew/nonce/replay checks; per-IP rate limits; server-side chat/plan/execute/kill permissions; bounded jobs/events/chunks; media-root confinement; secret-redacted audit. |
| Watchdog | Kill socket requires a per-run **token**; PID image verified before terminating. |

## Reporting

Report vulnerabilities privately to the repository owner (`rcps7`) via GitHub
Security Advisories. Please do not open public issues for security problems.
