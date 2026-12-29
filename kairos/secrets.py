"""Single registry for secret-bearing config fields.

The config file may contain non-secret settings only. Every secret is moved to
the OS keyring (service ``kairos``) by :func:`scrub_config`; :func:`hydrate_config`
loads it back into the in-memory config, and :func:`redact_config` produces a
safe deep copy for logs, diagnostics and MCP resources.

Keeping the paths here means a new integration cannot accidentally write a
plaintext token to JSON because it forgot a bespoke branch in ``config.py``.
"""

import copy

# Static keyring keys. Dynamic keys (per provider / per email address) are
# generated in the functions below.
KEYRING_KEYS = (
    "telegram_token",
    "mirofish_zep_api_key",
    "git_token",
    "webhook_secret",
    "webhook_outbound_secret",
    "remote_secret",
    "github_token",
    "notion_token",
    "google_token",
    "image_api_key",
    "video_api_key",
    "discord_token",
)


def _section(cfg: dict, name: str) -> dict:
    value = cfg.get(name)
    if not isinstance(value, dict):
        value = {}
        cfg[name] = value
    return value


def _take(container: dict, field: str, key: str, found: dict):
    if not isinstance(container, dict):
        return
    value = container.get(field)
    container[field] = None
    if value:
        found[key] = str(value)


def scrub_config(cfg: dict) -> dict:
    """Null every secret in ``cfg`` and return ``{keyring_key: value}``.

    The caller stores the returned values in the keyring. The config object is
    mutated in place; pass a deep copy if the original must stay intact.
    """
    found = {}
    _take(cfg, "telegram_token", "telegram_token", found)

    for pid, provider in (cfg.get("llm_providers") or {}).items():
        _take(provider, "api_key", f"llm_api_key_{pid}", found)

    _take(_section(cfg, "mirofish"), "zep_api_key", "mirofish_zep_api_key", found)

    email = _section(cfg, "email")
    addr = str(email.get("email") or "").strip()
    if addr:
        _take(email, "password", f"email_password_{addr}", found)
    else:
        email["password"] = None

    _take(_section(cfg, "webhook"), "secret", "webhook_secret", found)
    _take(_section(_section(cfg, "webhook"), "outbound"), "secret",
          "webhook_outbound_secret", found)
    _take(_section(cfg, "remote"), "secret", "remote_secret", found)
    _take(_section(cfg, "git"), "token", "git_token", found)

    connectors = _section(cfg, "connectors")
    for name, key in (("github", "github_token"), ("notion", "notion_token"),
                      ("google", "google_token")):
        _take(_section(connectors, name), "token", key, found)

    _take(_section(cfg, "discord"), "token", "discord_token", found)
    _take(_section(_section(cfg, "agent"), "image"), "api_key", "image_api_key", found)
    _take(_section(_section(cfg, "agent"), "video"), "api_key", "video_api_key", found)
    for sname, scfg in ((cfg.get("mcp", {}) or {}).get("servers") or {}).items():
        if not isinstance(scfg, dict):
            continue
        env = scfg.get("env")
        if isinstance(env, dict):
            for key in list(env.keys()):
                _take(env, key, f"mcp_env_{sname}_{key}", found)
    return found


def hydrate_config(cfg: dict, getter):
    """Load missing secrets from ``getter(key)`` into the in-memory config."""
    def fill(container, field, key):
        if isinstance(container, dict) and not container.get(field):
            value = getter(key)
            if value:
                container[field] = value

    fill(cfg, "telegram_token", "telegram_token")
    for pid, provider in (cfg.get("llm_providers") or {}).items():
        fill(provider, "api_key", f"llm_api_key_{pid}")

    fill(_section(cfg, "mirofish"), "zep_api_key", "mirofish_zep_api_key")

    email = _section(cfg, "email")
    addr = str(email.get("email") or "").strip()
    if addr:
        fill(email, "password", f"email_password_{addr}")

    fill(_section(cfg, "webhook"), "secret", "webhook_secret")
    fill(_section(_section(cfg, "webhook"), "outbound"), "secret",
         "webhook_outbound_secret")
    fill(_section(cfg, "remote"), "secret", "remote_secret")
    fill(_section(cfg, "git"), "token", "git_token")

    connectors = _section(cfg, "connectors")
    for name, key in (("github", "github_token"), ("notion", "notion_token"),
                      ("google", "google_token")):
        fill(_section(connectors, name), "token", key)

    fill(_section(cfg, "discord"), "token", "discord_token")
    fill(_section(_section(cfg, "agent"), "image"), "api_key", "image_api_key")
    fill(_section(_section(cfg, "agent"), "video"), "api_key", "video_api_key")
    for sname, scfg in ((cfg.get("mcp", {}) or {}).get("servers") or {}).items():
        if not isinstance(scfg, dict):
            continue
        env = scfg.get("env")
        if isinstance(env, dict):
            for key in list(env.keys()):
                fill(env, key, f"mcp_env_{sname}_{key}")


def has_plaintext(cfg: dict) -> bool:
    """True when ``cfg`` currently carries any non-empty secret value."""
    probe = copy.deepcopy(cfg)
    return bool(scrub_config(probe))


def redact_config(cfg: dict) -> dict:
    """Return a deep copy with every secret nulled (safe for display/logging)."""
    safe = copy.deepcopy(cfg)
    scrub_config(safe)
    try:
        from kairos import safety
        for scfg in ((safe.get("mcp", {}) or {}).get("servers") or {}).values():
            if isinstance(scfg, dict) and isinstance(scfg.get("args"), list):
                scfg["args"] = [
                    safety.redact_secrets(a) if isinstance(a, str) else a
                    for a in scfg["args"]
                ]
    except Exception:
        pass
    return safe
