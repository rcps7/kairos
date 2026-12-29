"""Image generation via an OpenAI-compatible images endpoint (httpx).

Disabled unless enabled in config and an API key is available (keyring or
config). Generated images are saved under <storage_root>/Kairos/Media/.

Works with OpenAI DALL-E style endpoints as well as providers that expose an
OpenAI-compatible ``/images/generations`` route for models such as Seedream
(ByteDance / BytePlus ModelArk / Volcengine Ark, OpenRouter-style gateways,
etc.). Seedream rejects the OpenAI default 1024x1024 size (its minimum is
1280x720), so a model-aware default of ``2K`` is used unless ``agent.image.size``
is configured or an explicit ``size`` is supplied.
"""

import base64
import logging
import uuid
from pathlib import Path

import httpx

from kairos import config

logger = logging.getLogger(__name__)


def _conf():
    return (config.load_config().get("agent", {}) or {}).get("image", {}) or {}


def _key():
    return config._keyring_get("image_api_key") or _conf().get("api_key")


def enabled() -> bool:
    c = _conf()
    return bool(c.get("enabled")) and bool(c.get("api_url")) and bool(_key())


def _endpoint(url: str) -> str:
    """Accept either a full endpoint or a provider base URL."""
    u = (url or "").strip().rstrip("/")
    if not u:
        return u
    low = u.lower()
    if low.endswith("/images/generations") or "/images/generations" in low:
        return u
    if low.endswith(("/v1", "/v3", "/api", "/api/v3", "/openai/v1")):
        return u + "/images/generations"
    return u


def _default_size(c: dict) -> str:
    configured = str(c.get("size") or "").strip()
    if configured:
        return configured
    model = str(c.get("model") or "").lower()
    # Seedream 5.x accepts 1K / 1.5K / 2K presets or >= 1280x720 pixel sizes.
    if "seedream" in model:
        return "2K"
    return "1024x1024"


def _model(c: dict) -> str:
    return str(c.get("model") or "").strip()


def _headers(key: str) -> dict:
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def _extract_item(data):
    if not isinstance(data, dict):
        return None
    for key in ("data", "images", "output", "results"):
        items = data.get(key)
        if isinstance(items, dict):
            items = [items]
        if isinstance(items, list) and items:
            first = items[0]
            if isinstance(first, dict):
                return first
            if isinstance(first, str):
                if first.startswith("http"):
                    return {"url": first}
                return {"b64_json": first}
    if data.get("url") or data.get("b64_json") or data.get("image_base64"):
        return data
    return None


def _decode_b64(value: str) -> bytes:
    if value.startswith("data:"):
        value = value.split(",", 1)[-1]
    return base64.b64decode(value)


def _save_item(item: dict, out_dir: Path, c: dict) -> str:
    out_dir.mkdir(parents=True, exist_ok=True)
    url = item.get("url") or item.get("image_url")
    b64 = (item.get("b64_json") or item.get("base64")
           or item.get("image_base64") or item.get("image"))
    suffix = ".png"
    if url:
        path_part = str(url).split("?", 1)[0].lower()
        for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
            if path_part.endswith(ext):
                suffix = ".jpg" if ext == ".jpeg" else ext
                break
    elif b64 and isinstance(b64, str) and b64.startswith("data:image/"):
        mime = b64.split(";", 1)[0].split("/", 1)[-1].lower()
        mime = mime.split("+")[0]
        if mime in ("jpeg", "jpg"):
            suffix = ".jpg"
        elif mime in ("png", "webp", "gif"):
            suffix = f".{mime}"
    elif str(c.get("output_format") or "").lower() in ("jpeg", "jpg"):
        suffix = ".jpg"
    path = out_dir / f"img_{uuid.uuid4().hex}{suffix}"
    if b64:
        path.write_bytes(_decode_b64(b64) if isinstance(b64, str) else bytes(b64))
    elif url:
        with httpx.stream("GET", url, timeout=180, follow_redirects=True) as s:
            if s.status_code >= 400:
                raise RuntimeError(f"Image download failed: HTTP {s.status_code}")
            with path.open("wb") as f:
                for chunk in s.iter_bytes():
                    f.write(chunk)
    else:
        raise RuntimeError("Image API returned no image data.")
    return str(path)


def _post(url: str, headers: dict, payload: dict):
    try:
        return httpx.post(url, headers=headers, json=payload, timeout=180)
    except TypeError:
        # Some tests/mocks only accept positional headers/json.
        return httpx.post(url, headers=headers, json=payload)


def generate(prompt: str, size: str = None, save_dir: str = None) -> str:
    c = _conf()
    key = _key()
    if not enabled():
        raise PermissionError(
            "Image generation is disabled or not configured. Enable it and set "
            "the API URL, model and API key in Agent Settings.")
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("A prompt is required to generate an image.")
    model = _model(c)
    url = _endpoint(c.get("api_url", ""))
    chosen_size = (size or _default_size(c)).strip()
    payload = {"model": model, "prompt": prompt, "size": chosen_size, "n": 1}
    if str(c.get("response_format") or "").strip():
        payload["response_format"] = str(c.get("response_format")).strip()
    if str(c.get("output_format") or "").strip():
        payload["output_format"] = str(c.get("output_format")).strip()
    if c.get("watermark") is not None:
        payload["watermark"] = bool(c.get("watermark"))
    headers = _headers(key)
    r = _post(url, headers, payload)
    # Some models (e.g. Seedream) reject unsupported pixel sizes with 400/422.
    # Retry once without the size so the provider can use its own default.
    if r.status_code in (400, 422) and "size" in payload:
        retry_payload = dict(payload)
        retry_payload.pop("size", None)
        r2 = _post(url, headers, retry_payload)
        if r2.status_code < 400:
            r = r2
    if r.status_code >= 400:
        raise RuntimeError(f"Image API {r.status_code}: {r.text[:400]}")
    data = r.json()
    item = _extract_item(data)
    if not item:
        raise RuntimeError("Image API returned no image data.")
    out_dir = Path(save_dir) if save_dir else (
        Path(config.load_config().get("storage_root", str(Path.home()))) / "Kairos" / "Media")
    return _save_item(item, out_dir, c)
