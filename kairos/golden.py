"""Deterministic golden agent tasks (offline, no LLM or network).

These checks protect the agent contract: tool-call parsing, plan JSON handling,
progressive schema disclosure and a realistic search→answer sequence. Run with
``python -m kairos.golden`` or via the evaluation harness.
"""

import json

from kairos import structured, tools, toolkit


def _task_tool_parse():
    clean, calls = tools.parse_tool_calls(
        'I will search.\n<web_search><query>Kairos release</query></web_search>')
    assert calls and calls[0].name == "web_search"
    assert calls[0].query == "Kairos release"
    assert "web_search" not in clean


def _task_generic_tool_json():
    _, calls = tools.parse_tool_calls(
        '<tool name="read_file">{"path":"README.md"}</tool>')
    assert calls and calls[0].name == "read_file"
    assert calls[0].args["path"] == "README.md"


def _task_plan_json():
    data = structured.extract_json('```json\n["search", "summarize"]\n```')
    assert data == ["search", "summarize"]


def _task_progressive_schema():
    names = [t["function"]["name"] for t in toolkit.TOOL_SCHEMAS]
    assert "describe_tool" in names and "describe_skill" in names
    schema = next(t["function"] for t in toolkit.TOOL_SCHEMAS
                  if t["function"]["name"] == "web_search")
    assert json.dumps(schema)


def _task_capability_gate():
    assert toolkit.capability_for("git_commit") == "git_ops"
    assert toolkit.capability_for("browser_js") == "browser_control"


TASKS = [
    ("tool_parse", _task_tool_parse),
    ("generic_tool_json", _task_generic_tool_json),
    ("plan_json", _task_plan_json),
    ("progressive_schema", _task_progressive_schema),
    ("capability_gate", _task_capability_gate),
]


def run():
    results = []
    for name, fn in TASKS:
        try:
            fn()
            results.append({"name": name, "ok": True, "error": None})
        except Exception as exc:
            results.append({"name": name, "ok": False, "error": str(exc)[:300]})
    return {"passed": sum(1 for r in results if r["ok"]),
            "failed": sum(1 for r in results if not r["ok"]),
            "total": len(results), "results": results}


def main():
    r = run()
    print(f"Golden agent tasks: {r['passed']}/{r['total']} passed, {r['failed']} failed")
    for item in r["results"]:
        print(("PASS  " if item["ok"] else "FAIL  ") + item["name"]
              + (f" -- {item['error']}" if item["error"] else ""))
    return 0 if r["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
