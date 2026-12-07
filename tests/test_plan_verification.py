"""Plan verification/replan and native-tool fallback."""

from kairos.main import KairosEngine


def test_verify_step_parses_json():
    eng = type("E", (), {})()
    eng.config = {"agent": {"verify_steps": True}}
    eng.role_route = lambda role: {"provider": "p", "model": "m"}
    eng.record_error = lambda *a, **k: None
    eng.ask_llm = lambda *a, **k: '{"ok": false, "issue": "incomplete", "correction": "retry"}'
    out = KairosEngine._verify_step(eng, "goal", "step", "partial", [])
    assert out == {"ok": False, "issue": "incomplete", "correction": "retry"}


def test_execute_plan_steps_replans_once():
    class Eng:
        config = {"agent": {"max_replans": 1, "verify_steps": True}}
        def __init__(self):
            self.steps = []
            self.replans = []
            self.status = None
            self.verdicts = [
                {"ok": False, "issue": "missing", "correction": "fix it"},
                {"ok": True, "issue": "", "correction": ""},
            ]
        def plan_update_step(self, sid, status, result=""):
            self.steps.append((sid, status))
        def plan_add_step(self, plan_id, title):
            self.replans.append(title)
            return "s2"
        def plan_set_status(self, plan_id, status):
            self.status = status
        def _execute_step(self, *a, **k):
            return "result"
        def _verify_step(self, *a, **k):
            return self.verdicts.pop(0)

    eng = Eng()
    result = KairosEngine._execute_plan_steps(
        eng, "p1", "goal", [{"id": "s1", "title": "first"}], context="", progress=None)
    assert eng.replans == ["fix it"]
    assert eng.status == "done"
    assert len(result["steps"]) == 2
    assert "verify failed" in result["text"]


def test_native_tool_failure_falls_back(monkeypatch):
    class LLM:
        active_provider = "p"
        providers = {"p": {"model": "m"}}
        def supports_native_tools(self):
            return True
        def generate_messages(self, *a, **k):
            raise RuntimeError("tools unsupported")

    eng = type("E", (), {})()
    eng.llm = LLM()
    eng.config = {"agent": {"native_tools_fallback": True}}
    eng.can = lambda cap: True
    eng.current_system_prompt = lambda: "sys"
    eng.budget_status = lambda *a, **k: {"blocked": False}
    eng._record_usage = lambda *a, **k: None
    eng.record_error = lambda *a, **k: None
    eng._tool_loop = lambda *a, **k: "text fallback"
    monkeypatch.setattr("kairos.toolkit.available_tools", lambda engine: [])
    assert KairosEngine._chat_native(eng, "hello") == "text fallback"
