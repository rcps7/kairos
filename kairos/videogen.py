"""Video generation via hosted text-to-video APIs (httpx).

Disabled unless enabled in config and an API key is available (keyring or
config). Generated videos are saved as MP4 under <storage_root>/Kairos/Media/.

Supported flows (auto-detected from the configured API URL / model):
  * OpenAI-compatible video jobs (``POST <base>/videos`` -> poll -> download),
    e.g. Sora-style endpoints and gateways that mirror them.
  * BytePlus ModelArk / Volcengine Ark Seedance tasks
    (``POST <base>/contents/generations/tasks`` -> poll task -> download).
  * Synchronous gateways that return ``{data: [{url|b64_json}]}`` or a direct
    ``video_url`` from the POST response.
"""

import base64
import logging
import time
import uuid
from pathlib import Path

import httpx

from kairos import config

logger = logging.getLogger(__name__)

# Indirection so tests can avoid real waiting.
_sleep = time.sleep


def _conf():
    return (config.load_config().get("agent", {}) or {}).get("video", {}) or {}


def _key():
    return config._keyring_get("video_api_key") or _conf().get("api_key")


def enabled() -> bool:
    c = _conf()
    return bool(c.get("enabled")) and bool(c.get("api_url")) and bool(_key())


def _model(c: dict) -> str:
    return str(c.get("model") or "").strip()


def _default_size(c: dict, model: str) -> str:
    configured = str(c.get("size") or "").strip()
    if configured:
        return configured
    if "seedance" in model.lower():
        return "1280x720"
    return "1280x720"


def _default_seconds(c: dict) -> int:
    try:
        val = int(float(c.get("seconds") or 5))
    except Exception:
        val = 5
    return max(1, val)


def _endpoint(url: str, model: str) -> tuple:
    """Return ``(endpoint, mode)`` where mode is ark / openai / sync."""
    u = (url or "").strip().rstrip("/")
    low = u.lower()
    m = (model or "").lower()
    if "/contents/generations/tasks" in low:
        return u, "ark"
    if low.endswith("/videos/generations"):
        return u, "sync"
    if low.endswith("/videos") or "/video/generations" in low:
        return u, "openai" if low.endswith("/videos") else "sync"
    if low.endswith(("/v1", "/v3", "/api", "/api/v3", "/openai/v1")):
        if "seedance" in m:
            return u + "/contents/generations/tasks", "ark"
        return u + "/videos", "openai"
    if "seedance" in m:
        return u + "/contents/generations/tasks", "ark"
    # Full custom generation URL — assume synchronous JSON response.
    return u, "sync"


def _headers(key: str) -> dict:
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def _status(data: dict) -> str:
    if not isinstance(data, dict):
        return ""
    for key in ("status", "state", "task_status"):
        val = data.get(key)
        if val:
            return str(val).lower()
    if isinstance(data.get("output"), dict) and data["output"].get("task_status"):
        return str(data["output"]["task_status"]).lower()
    return ""


def _error_text(data: dict) -> str:
    if not isinstance(data, dict):
        return str(data)[:300]
    for key in ("error", "message", "fail_reason", "reason"):
        val = data.get(key)
        if val:
            if isinstance(val, dict):
                return str(val.get("message") or val)[:400]
            return str(val)[:400]
    return str(data)[:300]


def _find_url(data) -> str:
    """Recursively look for a video URL/base64 payload in a response."""
    if isinstance(data, str):
        return data if data.startswith(("http://", "https://")) else ""
    if isinstance(data, list):
        for item in data:
            found = _find_url(item)
            if found:
                return found
        return ""
    if not isinstance(data, dict):
        return ""
    for key in ("video_url", "url", "video", "output_url", "result_url"):
        val = data.get(key)
        if isinstance(val, str) and val.startswith(("http://", "https://")):
            return val
    for key in ("content", "output", "data", "result", "results", "videos", "video"):
        if key in data:
            found = _find_url(data.get(key))
            if found:
                return found
        if isinstance(data.get(key), str) and data[key].startswith("http"):
            return data[key]
    return ""


def _find_b64(data) -> str:
    if not isinstance(data, dict):
        return ""
    for key in ("b64_json", "video_base64", "base64", "video"):
        val = data.get(key)
        if not isinstance(val, str) or not val:
            continue
        if key == "b64_json":
            return val
        if val.startswith("data:video/") or (len(val) > 256 and "://" not in val):
            return val
    for key in ("data", "output", "result", "results", "videos"):
        val = data.get(key)
        if isinstance(val, list) and val:
            found = _find_b64(val[0])
            if found:
                return found
        elif isinstance(val, dict):
            found = _find_b64(val)
            if found:
                return found
    return ""


def _download(url: str, out_dir: Path, headers: dict = None) -> str:
    out_dir.mkdir(parents=True, exist_ok=True)
    suffix = ".mp4"
    path_part = str(url).split("?", 1)[0].lower()
    for ext in (".mp4", ".webm", ".mov", ".mkv"):
        if path_part.endswith(ext):
            suffix = ext
            break
    path = out_dir / f"vid_{uuid.uuid4().hex}{suffix}"
    with httpx.stream("GET", url, headers=headers or {}, timeout=300,
                      follow_redirects=True) as s:
        if s.status_code >= 400:
            raise RuntimeError(f"Video download failed: HTTP {s.status_code}")
        with path.open("wb") as f:
            for chunk in s.iter_bytes():
                f.write(chunk)
    return str(path)


def _save_bytes(value: str, out_dir: Path) -> str:
    out_dir.mkdir(parents=True, exist_ok=True)
    if value.startswith("data:"):
        value = value.split(",", 1)[-1]
    path = out_dir / f"vid_{uuid.uuid4().hex}.mp4"
    path.write_bytes(base64.b64decode(value))
    return str(path)


def _save_result(data, out_dir: Path, headers: dict) -> str:
    url = _find_url(data)
    if url:
        return _download(url, out_dir, headers)
    b64 = _find_b64(data)
    if b64:
        return _save_bytes(b64, out_dir)
    raise RuntimeError("Video API returned no video data.")


def _out_dir(save_dir: str = None) -> Path:
    if save_dir:
        return Path(save_dir)
    root = Path(config.load_config().get("storage_root", str(Path.home())))
    return root / "Kairos" / "Media"


def _poll(url: str, headers: dict, c: dict, data=None):
    max_wait = max(5, min(int(c.get("max_wait_seconds", 600) or 600), 3600))
    try:
        interval = max(0.1, min(float(c.get("poll_seconds", 5) or 5), 30.0))
    except Exception:
        interval = 5.0
    deadline = time.monotonic() + max_wait
    data = data or {}
    while True:
        status = _status(data)
        if status in ("succeeded", "success", "completed", "complete", "done"):
            return data
        if status in ("failed", "error", "cancelled", "canceled"):
            raise RuntimeError(f"Video generation failed: {_error_text(data)}")
        if not status and (_find_url(data) or _find_b64(data)):
            return data
        if time.monotonic() >= deadline:
            raise RuntimeError("Video generation timed out waiting for the provider.")
        _sleep(interval)
        try:
            r = httpx.get(url, headers=headers, timeout=120)
        except TypeError:
            r = httpx.get(url, headers=headers)
        if r.status_code >= 400:
            raise RuntimeError(f"Video status API {r.status_code}: {r.text[:400]}")
        data = r.json()


def _post_json(url: str, headers: dict, payload: dict, timeout: int = 180):
    try:
        return httpx.post(url, headers=headers, json=payload, timeout=timeout)
    except TypeError:
        return httpx.post(url, headers=headers, json=payload)


def generate(prompt: str, size: str = None, seconds: int = None,
             save_dir: str = None) -> str:
    c = _conf()
    key = _key()
    if not enabled():
        raise PermissionError(
            "Video generation is disabled or not configured. Enable it and set "
            "the API URL, model and API key in Agent Settings.")
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("A prompt is required to generate a video.")
    model = _model(c)
    url, mode = _endpoint(c.get("api_url", ""), model)
    headers = _headers(key)
    out_dir = _out_dir(save_dir)
    chosen_size = (size or _default_size(c, model)).strip()
    chosen_seconds = int(seconds or _default_seconds(c))

    if mode == "ark":
        payload = {
            "model": model,
            "content": [{"type": "text", "text": prompt}],
            "duration": chosen_seconds,
            "ratio": _ratio(chosen_size),
            "resolution": str(c.get("resolution") or "720p"),
            "watermark": bool(c.get("watermark", False)),
        }
        r = _post_json(url, headers, payload)
        if r.status_code >= 400:
            raise RuntimeError(f"Video API {r.status_code}: {r.text[:400]}")
        data = r.json()
        if _find_url(data) or _find_b64(data):
            return _save_result(data, out_dir, headers)
        task_id = data.get("id") or data.get("task_id") or data.get("request_id")
        if not task_id:
            raise RuntimeError(f"Video API returned no task id: {_error_text(data)}")
        final = _poll(f"{url}/{task_id}", headers, c, data)
        return _save_result(final, out_dir, headers)

    if mode == "openai":
        base_payload = {
            "model": model,
            "prompt": prompt,
            "size": chosen_size,
            "seconds": str(chosen_seconds),
        }
        # OpenAI's /videos endpoint expects multipart/form-data; some gateways
        # accept/require JSON instead, so retry on a request-format error.
        try:
            r = httpx.post(url, headers={"Authorization": f"Bearer {key}"},
                           data=base_payload, files={}, timeout=180)
        except TypeError:
            r = httpx.post(url, headers={"Authorization": f"Bearer {key}"},
                           data=base_payload, timeout=180)
        if r.status_code in (400, 415, 422):
            r = _post_json(url, headers, base_payload)
        if r.status_code >= 400:
            raise RuntimeError(f"Video API {r.status_code}: {r.text[:400]}")
        data = r.json()
        if _find_url(data) or _find_b64(data):
            return _save_result(data, out_dir, headers)
        job_id = data.get("id") or data.get("task_id") or data.get("request_id")
        if not job_id:
            raise RuntimeError(f"Video API returned no job id: {_error_text(data)}")
        final = _poll(f"{url}/{job_id}", headers, c, data)
        if _find_url(final) or _find_b64(final):
            return _save_result(final, out_dir, headers)
        content_headers = {"Authorization": f"Bearer {key}"}
        return _download(f"{url}/{job_id}/content", out_dir, content_headers)

    # Synchronous / generic JSON endpoint.
    payload = {
        "model": model,
        "prompt": prompt,
        "size": chosen_size,
        "seconds": chosen_seconds,
        "duration": chosen_seconds,
    }
    r = _post_json(url, headers, payload, timeout=300)
    if r.status_code >= 400:
        raise RuntimeError(f"Video API {r.status_code}: {r.text[:400]}")
    data = r.json()
    if _find_url(data) or _find_b64(data):
        return _save_result(data, out_dir, headers)
    task_id = data.get("id") or data.get("task_id") or data.get("request_id")
    if task_id:
        poll_url = data.get("poll_url") or f"{url}/{task_id}"
        final = _poll(poll_url, headers, c, data)
        return _save_result(final, out_dir, headers)
    raise RuntimeError(f"Video API returned no video data: {_error_text(data)}")


def _ratio(size: str) -> str:
    s = str(size or "").strip().lower()
    if "x" in s:
        try:
            w, h = (int(x) for x in s.split("x", 1))
            from math import gcd
            g = gcd(w, h) or 1
            return f"{w // g}:{h // g}"
        except Exception:
            pass
    if ":" in s:
        return s
    return "16:9"
