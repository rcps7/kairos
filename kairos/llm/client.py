import base64
import json
import mimetypes
import threading
import time

import httpx

from .. import config


class LLMClient:
    def __init__(self):
        cfg = config.load_config()
        self.providers = cfg.get("llm_providers", {})
        self.active_provider = cfg.get("active_llm", "moonshot")
        self.client = httpx.Client(timeout=180.0)
        # Usage is kept per-thread so concurrent calls cannot clobber each
        # other's accounting.
        self._usage_local = threading.local()

    @property
    def last_usage(self):
        return getattr(self._usage_local, "last_usage", None)

    def get_active(self) -> dict:
        return self.providers.get(self.active_provider, {})

    @staticmethod
    def _is_local(provider: dict) -> bool:
        p = provider or {}
        if p.get("local") is True:
            return True
        try:
            from urllib.parse import urlparse
            host = (urlparse(str(p.get("api_url") or "")).hostname or "").lower()
        except Exception:
            host = ""
        if host in ("localhost", "0.0.0.0", "::1", "::"):
            return True
        try:
            import ipaddress
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False

    @staticmethod
    def _first_message(data) -> dict:
        if not isinstance(data, dict):
            raise RuntimeError("LLM returned an invalid response.")
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("LLM returned an empty response (no choices).")
        first = choices[0] if isinstance(choices[0], dict) else {}
        msg = first.get("message")
        return msg if isinstance(msg, dict) else {}

    def _set_usage(self, pid: str, model, data, prompt_text: str,
                   completion_text: str):
        try:
            u = (data or {}).get("usage") or {}
            pt = int(u.get("prompt_tokens") or 0)
            ct = int(u.get("completion_tokens") or 0)
            if not pt:
                pt = max(1, len(prompt_text or "") // 4)
            if not ct:
                ct = max(1, len(completion_text or "") // 4)
            self._usage_local.last_usage = {
                "provider": pid, "model": model,
                "prompt_tokens": pt, "completion_tokens": ct,
            }
        except Exception:
            self._usage_local.last_usage = None

    @staticmethod
    def _headers(provider: dict) -> dict:
        headers = {"Content-Type": "application/json"}
        key = (provider or {}).get("api_key")
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _require_provider(self, pid: str) -> dict:
        p = self.providers.get(pid)
        if not p:
            raise RuntimeError(f"LLM provider '{pid}' not configured.")
        if not p.get("api_key") and not self._is_local(p):
            raise RuntimeError(f"API key missing for provider '{pid}'.")
        return p

    def probe(self, provider_id: str = None, timeout: float = 15.0) -> dict:
        """Probe a provider's models/latency and infer capabilities."""
        pid = provider_id or self.active_provider
        p = self._require_provider(pid)
        started = time.time()
        models = self.list_models(pid, timeout=timeout)
        latency_ms = int((time.time() - started) * 1000)
        name = " ".join(models + [str(p.get("model") or "")]).lower()
        caps = {
            "local": self._is_local(p),
            "supports_tools": bool(p.get("native_tools", True)),
            "vision": bool(p.get("vision", any(k in name for k in
                                               ("vision", "llava", "vl-", "gemma3")))),
            "context": int(p.get("context_tokens", 8192) or 8192),
            "latency_ms": latency_ms,
            "models": models,
            "cost_per_1k": float(p.get("cost_per_1k", 0.0) or 0.0),
        }
        p["capabilities"] = caps
        return caps

    def list_providers(self) -> list:
        return list(self.providers.keys())

    def models_url(self, provider_id: str = None) -> str:
        """Derive the OpenAI-style ``/models`` endpoint from the chat URL."""
        pid = provider_id or self.active_provider
        p = self.providers.get(pid) or {}
        url = (p.get("api_url") or "").strip()
        for suffix in ("/chat/completions", "/completions", "/responses"):
            if url.endswith(suffix):
                url = url[: -len(suffix)]
                break
        url = url.rstrip("/")
        if url.endswith("/models"):
            return url
        return url + "/models"

    def list_models(self, provider_id: str = None, timeout: float = 30.0) -> list:
        """Fetch the available model ids from an OpenAI-compatible provider."""
        pid = provider_id or self.active_provider
        p = self._require_provider(pid)
        r = self.client.get(self.models_url(pid), headers=self._headers(p),
                            timeout=timeout)
        if r.status_code >= 400:
            raise RuntimeError(f"models {r.status_code} ({pid}): {r.text[:200]}")
        data = r.json()
        items = None
        if isinstance(data, dict):
            items = data.get("data")
            if items is None:
                items = data.get("models")
        if isinstance(data, list):
            items = data
        out = []
        for it in (items or []):
            if isinstance(it, dict):
                mid = it.get("id") or it.get("name") or it.get("model")
            else:
                mid = str(it)
            if mid:
                out.append(str(mid))
        return sorted(set(out))

    def is_vision(self, provider_id: str = None) -> bool:
        pid = provider_id or self.active_provider
        return bool(self.providers.get(pid, {}).get("vision", False))

    def supports_native_tools(self, provider_id: str = None) -> bool:
        pid = provider_id or self.active_provider
        return bool(self.providers.get(pid, {}).get("native_tools", True))

    def set_active(self, provider_id: str) -> bool:
        cfg = config.load_config()
        if provider_id not in cfg.get("llm_providers", {}):
            return False
        cfg["active_llm"] = provider_id
        config.save_config(cfg)
        self.active_provider = provider_id
        return True

    def add_provider(self, provider_id: str, api_url: str, api_key: str, model: str,
                     vision: bool = False, native_tools: bool = True,
                     local: bool = False, cost_per_1k: float = 0.0) -> bool:
        cfg = config.load_config()
        providers = cfg.setdefault("llm_providers", {})
        providers[provider_id] = {
            "api_url": api_url,
            "api_key": api_key,
            "model": model,
            "vision": bool(vision),
            "native_tools": bool(native_tools),
            "local": bool(local),
            "cost_per_1k": float(cost_per_1k or 0.0),
        }
        config.save_config(cfg)
        self.providers = providers
        return True

    def remove_provider(self, provider_id: str) -> bool:
        cfg = config.load_config()
        providers = cfg.setdefault("llm_providers", {})
        if provider_id not in providers:
            return False
        del providers[provider_id]
        if cfg.get("active_llm") == provider_id:
            cfg["active_llm"] = next(iter(providers), None)
        config.save_config(cfg)
        self.providers = providers
        self.active_provider = cfg.get("active_llm")
        return True

    def generate(self, user_prompt: str, system_prompt: str = "You are a helpful assistant.", provider_id: str = None, model: str = None) -> str:
        pid = provider_id or self.active_provider
        p = self._require_provider(pid)

        headers = self._headers(p)
        payload = {
            "model": model or p.get("model"),
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ]
        }
        resp = self.client.post(p["api_url"], headers=headers, json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(f"LLM error {resp.status_code} ({pid}): {resp.text[:500]}")
        data = resp.json()
        content = self._first_message(data).get("content", "") or ""
        self._set_usage(pid, model or p.get("model"), data,
                        f"{system_prompt}{user_prompt}", content)
        return content

    def generate_with_images(self, user_prompt: str, image_paths, system_prompt: str = "You are a helpful assistant.", provider_id: str = None, model: str = None) -> str:
        """Send a text prompt plus one or more images (OpenAI-compatible format)."""
        pid = provider_id or self.active_provider
        p = self._require_provider(pid)

        content = [{"type": "text", "text": user_prompt}]
        for img in image_paths:
            try:
                mime = mimetypes.guess_type(str(img))[0] or "image/png"
                b64 = base64.b64encode(open(img, "rb").read()).decode("ascii")
                content.append({
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime};base64,{b64}"}
                })
            except Exception:
                continue

        headers = self._headers(p)
        payload = {
            "model": model or p.get("model"),
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": content},
            ],
        }
        resp = self.client.post(p["api_url"], headers=headers, json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(f"LLM error {resp.status_code} ({pid}): {resp.text[:500]}")
        data = resp.json()
        content = self._first_message(data).get("content", "") or ""
        self._set_usage(pid, model or p.get("model"), data,
                        f"{system_prompt}{user_prompt}", content)
        return content

    def generate_messages(self, messages, tools=None, provider_id=None, model=None):
        """Low-level chat with an explicit message list; supports native tools."""
        pid = provider_id or self.active_provider
        p = self._require_provider(pid)
        headers = self._headers(p)
        payload = {"model": model or p.get("model"), "messages": messages}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        resp = self.client.post(p["api_url"], headers=headers, json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(f"LLM error {resp.status_code} ({pid}): {resp.text[:500]}")
        data = resp.json()
        msg = self._first_message(data)
        content = msg.get("content") or ""
        if not isinstance(content, str):
            content = json.dumps(content)
        self._set_usage(pid, model or p.get("model"), data,
                        json.dumps(messages)[:8000], content)
        return msg

    def stream_text(self, user_prompt: str, system_prompt: str = "You are a helpful assistant.",
                    provider_id: str = None, model: str = None):
        """Yield text deltas from an SSE chat stream (OpenAI-compatible)."""
        pid = provider_id or self.active_provider
        p = self._require_provider(pid)
        headers = self._headers(p)
        payload = {
            "model": model or p.get("model"),
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "stream": True,
        }
        self._usage_local.last_usage = None
        got_usage = False
        out_chars = 0
        try:
            with self.client.stream("POST", p["api_url"], headers=headers, json=payload) as r:
                if r.status_code >= 400:
                    r.read()
                    raise RuntimeError(f"LLM error {r.status_code} ({pid}): {r.text[:300]}")
                for line in r.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except Exception:
                        continue
                    u = obj.get("usage") if isinstance(obj, dict) else None
                    if isinstance(u, dict) and u:
                        got_usage = True
                        self._usage_local.last_usage = {
                            "provider": pid, "model": model or p.get("model"),
                            "prompt_tokens": int(u.get("prompt_tokens") or 0) or 1,
                            "completion_tokens": int(u.get("completion_tokens") or 0) or 1,
                        }
                    choices = obj.get("choices") if isinstance(obj, dict) else None
                    if not choices:
                        continue
                    first = choices[0] if isinstance(choices[0], dict) else {}
                    ch = (first.get("delta") or {}).get("content") if isinstance(first.get("delta"), dict) else None
                    if ch:
                        out_chars += len(ch)
                        yield ch
        finally:
            if not got_usage:
                self._set_usage(pid, model or p.get("model"), {},
                                f"{system_prompt}{user_prompt}", "x" * out_chars)

    def close(self):
        self.client.close()
