import copy
import json
import logging
import threading
from pathlib import Path
import keyring

from kairos import safety
from kairos import secrets as secret_store

logger = logging.getLogger(__name__)

_config_lock = threading.Lock()

CONFIG_DIR = Path.home() / ".kairos"
CONFIG_FILE = CONFIG_DIR / "config.json"

DEFAULT_CONFIG = {
    "storage_root": str(Path.home() / "KairosData"),
    "telegram_token": None,
    "telegram": {
        "allowed_user_ids": []
    },
    "active_llm": "moonshot",
    "llm_providers": {
        "moonshot": {
            "api_url": "https://api.moonshot.ai/v1/chat/completions",
            "api_key": None,
            "model": "kimi-k3"
        }
    },
    "peripherals": {
        "default_baud": 115200
    },
    "email": {
        "email": "",
        "password": None,
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 465
    },
    "watchdog": {
        "auto_start": True,
        "hidden": True,
        "restart_on_crash": True,
        "max_restarts_per_hour": 3,
        "log_path": None
    },
    "retention_days": 30,
    "setup_done": False,
    "mirofish": {
        "enabled": False,
        "base_url": "http://localhost:5001",
        "zep_api_key": None
    },
    "update": {
        "last_check": 0,
        "require_signature": True
    },
    "council": {
        "members": [],
        "mode": "standard"
    },
    "llm_models_cache": {},
    "llm": {
        "offline_mode": False,
        "routing": {
            "enabled": False,
            "mode": "manual",
            "privacy_mode": False,
            "fallback_chain": [],
            "costs": {},
            "local_providers": []
        }
    },
    "active_character": "general",
    "character": {
        "dir_name": "AGENT_CHARACTER"
    },
    "graph_memory": {
        "enabled": True,
        "db_path": None,
        "backfilled": False,
        "auto_repair": True,
        "require_approval": True,
        "auto_approve": False,
        "extract_on_chat": True,
        "use_in_chat": True,
        "use_in_tools": True,
        "use_in_skills": True,
        "use_in_council": True,
        "use_in_predict": True,
        "max_nodes": 12,
        "max_memories": 6,
        "dedup_distance": 0.15
    },
    "collaboration": {
        "enabled": True,
        "display_name": "",
        "transport": "direct",
        "listen_port": 7777,
        "allow_public_bind": False,
        "allow_private_targets": False,
        "allow_remote_llm": False,
        "llm_require_approval": True,
        "max_sessions": 4,
        "max_file_bytes": 536870912,
        "accept_timeout": 60,
        "idle_timeout": 300
    },
    "agent": {
        "native_tools": False,
        "native_tools_fallback": True,
        "streaming": True,
        "mode": "chat",
        "progressive_disclosure": True,
        "skill_index_limit": 30,
        "verify_steps": True,
        "max_replans": 1,
        "playbooks": {
            "auto_save": False
        },
        "file_root": None,
        "allow_file_write": True,
        "allow_shell": False,
        "shell_mode": "deny",
        "shell_timeout": 30,
        "shell_max_output": 8000,
        "context": {
            "enabled": True,
            "persist": True,
            "max_turns": 20,
            "max_chars": 6000,
            "summarize": True,
            "keep_recent_messages": 12,
            "summary_provider": None,
            "summary_model": None,
            "store_path": None
        },
        "self_heal": {
            "enabled": False,
            "mode": "propose",
            "idle_minutes": 10,
            "daily_token_budget": 20000,
            "max_proposals_per_day": 3,
            "triage_model": None,
            "repair_model": None,
            "allow_code_patches": False,
            "require_approval": True,
            "run_tests": True,
            "auto_rollback": True,
            "protected_paths": [
                "kairos/config.py",
                "kairos/safety.py",
                "kairos/watchdog.py",
                "kairos/remote_api.py",
                "kairos/webhook.py",
                "kairos/release_signing.py",
                "kairos/updater.py",
                "kairos/secrets.py"
            ]
        },
        "skill_sandbox": "subprocess",
        "budgets": {
            "daily_tokens": 0,
            "warn_at": 0.8,
            "providers": {},
            "models": {}
        },
        "routing": {
            "enabled": False,
            "planner": {"provider": None, "model": None},
            "executor": {"provider": None, "model": None}
        },
        "image": {
            "enabled": False,
            "api_url": "",
            "api_key": None,
            "model": "",
            "size": ""
        },
        "video": {
            "enabled": False,
            "api_url": "",
            "api_key": None,
            "model": "",
            "size": "",
            "seconds": 5
        }
    },
    "git": {
        "enabled": False,
        "repo_root": None,
        "allow_push": False,
        "allow_pull": False,
        "allow_destructive": False,
        "author_name": "",
        "author_email": "",
        "token": None
    },
    "webhook": {
        "enabled": False,
        "host": "127.0.0.1",
        "port": 8765,
        "allow_public_bind": False,
        "secret": None,
        "require_signature": False,
        "hooks": {},
        "outbound": {
            "enabled": False,
            "urls": [],
            "secret": None
        }
    },
    "remote": {
        "enabled": False,
        "host": "0.0.0.0",
        "port": 8766,
        "allow_chat": True,
        "allow_plan": True,
        "allow_execute": True,
        "allow_kill": True,
        "allow_media_transfer": True,
        "device_name": "",
        "last_seen": None,
        "secret": None
    },
    "browser": {
        "enabled": False,
        "mode": "ask",
        "selected": None,
        "executable": None,
        "channel": None,
        "attach_url": None,
        "headless": False,
        "profile_dir": None,
        "allow_js_eval": False,
        "allow_uploads": False,
        "vision_assist": False,
        "captcha": {"mode": "manual"},
        "viewport": {"width": 1280, "height": 800},
        "slow_mo": 0
    },
    "artifacts": {
        "enabled": True,
        "allow_svg": True,
        "max_bytes": 2000000
    },
    "skills": {
        "allow_unsigned": False,
        "require_signature": True,
        "marketplace_index": None,
        "trusted_pubkey_pem": None
    },
    "scheduler": {
        "enabled": True,
        "poll_seconds": 5
    },
    "workflows": {
        "enabled": True,
        "poll_seconds": 5
    },
    "proactivity": {
        "daily_briefing": {
            "enabled": False,
            "hour": 8
        }
    },
    "web": {
        "allow_private_targets": False
    },
    "rag": {
        "rerank": True,
        "top_k": 6
    },
    "mcp": {
        "enabled": False,
        "servers": {},
        "server": {
            "enabled": False,
            "expose_resources": True,
            "expose_prompts": True,
            "allow_tools": True
        }
    },
    "connectors": {
        "github": {"enabled": False, "token": None},
        "notion": {"enabled": False, "token": None},
        "google": {"enabled": False, "token": None}
    },
    "discord": {
        "enabled": False,
        "allowed_user_ids": [],
        "token": None
    }
}


def _ensure_config_dir():
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_FILE.exists():
        with CONFIG_FILE.open("w", encoding="utf-8") as f:
            json.dump(DEFAULT_CONFIG, f, indent=4)


def _keyring_get(key: str):
    try:
        return keyring.get_password("kairos", key)
    except Exception:
        return None


def _keyring_set(key: str, value: str):
    try:
        keyring.set_password("kairos", key, value)
        return True
    except Exception:
        return False


def _deep_merge(defaults: dict, cfg: dict) -> dict:
    for k, v in defaults.items():
        if k not in cfg:
            cfg[k] = copy.deepcopy(v)
        elif isinstance(v, dict) and isinstance(cfg.get(k), dict):
            _deep_merge(v, cfg[k])
    return cfg


def _write_raw(cfg: dict):
    safety.atomic_write_text(CONFIG_FILE, json.dumps(cfg, indent=4))
    safety.restrict_file(CONFIG_FILE)


def load_config() -> dict:
    _ensure_config_dir()
    with CONFIG_FILE.open("r", encoding="utf-8") as f:
        cfg = json.load(f)

    # Recursively backfill missing defaults (nested dicts included).
    _deep_merge(DEFAULT_CONFIG, cfg)

    # Migrate any legacy plaintext secrets out of the file, then hydrate the
    # in-memory copy from the OS keyring. The file itself never keeps secrets.
    plaintext = secret_store.has_plaintext(cfg)
    secret_store.hydrate_config(cfg, _keyring_get)
    if plaintext:
        try:
            save_config(cfg)
        except Exception:
            logger.exception("Could not migrate plaintext config secrets to the keyring.")
    return cfg


def save_config(cfg: dict):
    _ensure_config_dir()
    with _config_lock:
        cfg = copy.deepcopy(cfg)

        # Secrets are NEVER written to disk: store in the keyring through the
        # central registry, and null them in the file even if keyring fails.
        found = secret_store.scrub_config(cfg)
        for key, value in found.items():
            if not _keyring_set(key, value):
                logger.warning("Keyring unavailable; secret '%s' not written to disk.", key)

        _write_raw(cfg)


def redacted_config(cfg: dict = None) -> dict:
    """Return a display/log/MCP-safe config copy with every secret nulled."""
    return secret_store.redact_config(cfg if cfg is not None else load_config())
