"""Local providers, capability probing and routing/fallback chains."""

import types

from kairos.llm.client import LLMClient
from kairos.main import KairosEngine, LLM_PRESETS


def test_local_presets_exist():
    ids = {p["id"] for p in LLM_PRESETS}
    assert {"ollama", "lmstudio", "llamacpp"} <= ids
    for p in LLM_PRESETS:
        if p["id"] in ("ollama", "lmstudio", "llamacpp"):
            assert p.get("local") is True
            assert p.get("cost_per_1k") == 0.0


def test_local_provider_needs_no_api_key():
    client = LLMClient.__new__(LLMClient)
    client.providers = {"p": {"api_url": "http://127.0.0.1:11434/v1/chat/completions",
                              "model": "llama3.2"}}
    client.active_provider = "p"
    assert client._require_provider("p")
    assert LLMClient._is_local(client.providers["p"])


def test_probe_capabilities(monkeypatch):
    client = LLMClient.__new__(LLMClient)
    client.providers = {"p": {"api_url": "http://127.0.0.1:11434/v1/chat/completions",
                              "model": "llama3.2", "native_tools": True}}
    client.active_provider = "p"
    monkeypatch.setattr(client, "list_models", lambda pid, timeout=15: ["llama3.2"])
    caps = client.probe("p")
    assert caps["local"] is True and caps["supports_tools"] is True
    assert caps["latency_ms"] >= 0


def test_provider_chain_offline_and_privacy():
    eng = types.SimpleNamespace()
    eng.config = {"llm": {"offline_mode": True, "routing": {
        "enabled": True, "privacy_mode": False, "fallback_chain": ["openai", "ollama"],
        "local_providers": ["ollama"]}}}
    eng.role_route = lambda role: {"provider": None, "model": None}
    eng.offline_mode = lambda: True
    eng.llm = types.SimpleNamespace(
        active_provider="openai",
        providers={"openai": {"api_url": "https://api.openai.com/v1/chat/completions"},
                   "ollama": {"api_url": "http://127.0.0.1:11434/v1/chat/completions"}},
        _is_local=LLMClient._is_local)
    chain = KairosEngine.provider_chain(eng, "chat")
    assert chain == ["ollama"]


def test_ask_llm_falls_back_to_next_provider():
    calls = []

    class LLM:
        active_provider = "bad"
        providers = {"bad": {"model": "m1"}, "good": {"model": "m2"}}
        def generate(self, prompt, system_prompt=None, provider_id=None, model=None):
            calls.append((provider_id, model, system_prompt))
            if provider_id == "bad":
                raise RuntimeError("provider down")
            return "ok"
        _is_local = staticmethod(LLMClient._is_local)

    eng = types.SimpleNamespace()
    eng.llm = LLM()
    eng.config = {"llm": {"routing": {"fallback_chain": ["bad", "good"]}},
                  "agent": {"budgets": {}}}
    eng.record_error = lambda *a, **k: None
    eng.usage = types.SimpleNamespace(tokens_for=lambda *a, **k: 0)
    eng._llm_gate = __import__("threading").RLock()
    eng._record_usage = lambda *a, **k: None
    eng.role_route = lambda role: {"provider": None, "model": None}
    eng.current_system_prompt = lambda extra=None, with_tools=False: "sys"
    eng.provider_chain = lambda task: ["bad", "good"]
    eng.budget_status = lambda *a, **k: {"blocked": False, "warning": False}
    assert KairosEngine.ask_llm(eng, "hello", use_character=False) == "ok"
    assert [c[0] for c in calls] == ["bad", "good"]
