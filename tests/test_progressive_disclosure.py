"""Progressive skill/tool disclosure and planner/executor model routing."""

import json
import types

from kairos import toolkit
from kairos.main import KairosEngine
from kairos.skills.base import Skill
from kairos.skills import SkillManager


class _Demo(Skill):
    name = "demo"
    description = "A demo skill for progressive disclosure."

    def run(self, engine, **kwargs):
        return "ok"


class _Chars:
    def active(self):
        return {"system_prompt": "base prompt"}

    def capabilities(self):
        return []


def test_skill_index_and_describe(tmp_path):
    mgr = SkillManager(tmp_path)
    mgr.skills["demo"] = _Demo()
    index = mgr.index(10)
    assert index == [{"name": "demo",
                      "description": "A demo skill for progressive disclosure."}]
    desc = mgr.describe("demo")
    assert desc["ok"] and desc["name"] == "demo"
    assert "run_skill" in desc["invoke"]


def test_system_prompt_contains_compact_skill_index():
    eng = types.SimpleNamespace(
        characters=_Chars(),
        skill_index=lambda: [{"name": "demo", "description": "Short purpose."}],
    )
    text = KairosEngine.current_system_prompt(eng, with_tools=True)
    assert "SKILL INDEX" in text
    assert "demo: Short purpose." in text
    assert "describe_skill" in text


def test_agent_protocol_is_compact_and_offers_describe():
    class Eng(_Chars):
        def can(self, cap):
            return True
    eng = Eng()
    eng.characters = _Chars()
    eng.skill_index = lambda: []
    text = KairosEngine._agent_tool_protocol(eng)
    assert "describe_tool" in text
    assert "parameters" in text or "schema" in text
    assert "web_search: " in text


def test_describe_tools_execute():
    class Eng(_Chars):
        def can(self, cap):
            return True
        def describe_skill(self, name):
            return {"ok": True, "name": name, "description": "x"}
        def run_skill(self, name, **kwargs):
            return f"ran:{name}"
    out = json.loads(toolkit.execute(Eng(), "describe_tool", {"name": "web_search"}))
    assert out["name"] == "web_search" and "parameters" in out
    skill = json.loads(toolkit.execute(Eng(), "describe_skill", {"name": "demo"}))
    assert skill["name"] == "demo"
    assert toolkit.execute(Eng(), "run_skill", {"name": "demo"}) == "ran:demo"


def test_planner_executor_route_is_used():
    captured = {}

    def ask(prompt, **kwargs):
        captured["planner"] = kwargs
        return '["step one"]'

    eng = types.SimpleNamespace()
    eng.config = {"agent": {"routing": {
        "enabled": True,
        "planner": {"provider": "p1", "model": "m1"},
        "executor": {"provider": "p2", "model": "m2"},
    }}}
    eng.role_route = lambda role: KairosEngine.role_route(eng, role)
    eng.ask_llm = ask
    eng.record_error = lambda *a, **k: None
    eng._begin_activity = lambda: None
    eng._end_activity = lambda: None
    assert KairosEngine._decompose(eng, "goal") == ["step one"]
    assert captured["planner"]["provider_id"] == "p1"
    assert captured["planner"]["model"] == "m1"

    calls = {}
    eng._tool_loop = lambda conv, **kw: calls.update(kw) or "done"
    assert KairosEngine._execute_step(eng, "goal", "step", [], "") == "done"
    assert calls["provider_id"] == "p2" and calls["model"] == "m2"
