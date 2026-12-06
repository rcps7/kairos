"""Per-provider/model token budgets and usage rollups."""

import types

from kairos.main import KairosEngine
from kairos.usage import UsageStore


def test_usage_summary_by_model_and_tokens_for(tmp_path):
    store = UsageStore(tmp_path / "usage.db")
    try:
        store.add("p", "m1", 10, 5)
        store.add("p", "m1", 2, 1)
        store.add("q", "m2", 4, 2)
        s = store.summary(1)
        assert s["total_tokens"] == 24
        assert any(m["provider"] == "p" and m["model"] == "m1" for m in s["by_model"])
        assert store.tokens_for("p", "m1", 1) == 18
        assert store.tokens_for("q", None, 1) == 6
    finally:
        store.close()


def test_budget_status_warns_and_blocks_per_model(tmp_path):
    store = UsageStore(tmp_path / "usage.db")
    try:
        store.add("p", "m", 9, 0)
        eng = types.SimpleNamespace()
        eng.usage = store
        eng.config = {"agent": {"budgets": {
            "daily_tokens": 100, "warn_at": 0.8,
            "providers": {"p": 50}, "models": {"p/m": 10}}}}
        status = KairosEngine.budget_status(eng, "p", "m")
        assert status["scope"] == "model:p/m"
        assert status["warning"] is True and status["blocked"] is False
        store.add("p", "m", 1, 0)
        status = KairosEngine.budget_status(eng, "p", "m")
        assert status["blocked"] is True
    finally:
        store.close()
