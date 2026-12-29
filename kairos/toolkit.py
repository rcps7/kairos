"""OpenAI-style tool registry for native function-calling.

Exposes a safe subset of engine capabilities as JSON-schema tools. The engine's
native chat loop (when enabled) passes these to the provider and executes the
returned tool calls. All tool output is treated as untrusted data.
"""

import json
import logging
import os
import shlex
import subprocess

from kairos import safety

try:
    from kairos import config as _config
except Exception:
    _config = None

logger = logging.getLogger(__name__)


def _fn(name, description, params, required):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": params,
                "required": required,
            },
        },
    }


TOOL_SCHEMAS = [
    _fn("web_search", "Search the web and return ranked results.",
        {"query": {"type": "string"}, "max_results": {"type": "integer"}}, ["query"]),
    _fn("learn_web", "Fetch a web page and store a summary in the knowledge library.",
        {"url": {"type": "string"}}, ["url"]),
    _fn("scrape_page", "Fetch the readable text of a web page.",
        {"url": {"type": "string"}}, ["url"]),
    _fn("remember", "Save a durable note/fact to retained memory.",
        {"content": {"type": "string"}}, ["content"]),
    _fn("recall", "Search retained memory and the knowledge graph.",
        {"query": {"type": "string"}}, ["query"]),
    _fn("predict", "Run the predictive engine on a question.",
        {"question": {"type": "string"}}, ["question"]),
    _fn("plan_create", "Create a multi-step plan for a goal.",
        {"goal": {"type": "string"},
         "steps": {"type": "array", "items": {"type": "string"}}}, ["goal"]),
    _fn("plan_add_step", "Add a step to an existing plan.",
        {"plan_id": {"type": "string"}, "title": {"type": "string"}},
        ["plan_id", "title"]),
    _fn("plan_update_step", "Update a plan step's status/result.",
        {"step_id": {"type": "string"}, "status": {"type": "string"},
         "result": {"type": "string"}}, ["step_id", "status"]),
    _fn("plan_status", "Show a plan and its steps.",
        {"plan_id": {"type": "string"}}, ["plan_id"]),
    _fn("read_file", "Read a text file inside the allowed root.",
        {"path": {"type": "string"}}, ["path"]),
    _fn("write_file", "Write a text file inside the allowed root.",
        {"path": {"type": "string"}, "content": {"type": "string"}},
        ["path", "content"]),
    _fn("list_dir", "List files in a directory inside the allowed root.",
        {"path": {"type": "string"}}, []),
    _fn("run_command", "Run a shell command (disabled unless explicitly enabled).",
        {"command": {"type": "string"}}, ["command"]),
    _fn("sql_query", "Run a read-only SQL query over registered CSV/Parquet files.",
        {"sql": {"type": "string"}}, ["sql"]),
    _fn("github_search_repos", "Search GitHub repositories.",
        {"query": {"type": "string"}}, ["query"]),
    _fn("github_list_issues", "List issues in a GitHub repo (owner/name).",
        {"repo": {"type": "string"}, "state": {"type": "string"}}, ["repo"]),
    _fn("github_get_issue", "Get a GitHub issue.",
        {"repo": {"type": "string"}, "number": {"type": "integer"}}, ["repo", "number"]),
    _fn("notion_search", "Search Notion pages/databases.",
        {"query": {"type": "string"}}, ["query"]),
    _fn("generate_image", "Generate an image from a text prompt with the configured "
        "image generation model and save it as an image file. Use this (never SVG "
        "or code) whenever the user asks to generate, create or draw a picture/photo.",
        {"prompt": {"type": "string"}, "size": {"type": "string"}}, ["prompt"]),
    _fn("generate_video", "Generate a video from a text prompt with the configured "
        "video generation model and save it as an MP4 file.",
        {"prompt": {"type": "string"}, "size": {"type": "string"},
         "seconds": {"type": "integer"}}, ["prompt"]),
    _fn("browser_fetch", "Render a web page in a headless browser and return its text.",
        {"url": {"type": "string"}}, ["url"]),
    _fn("browser_screenshot", "Screenshot a web page and save it.",
        {"url": {"type": "string"}}, ["url"]),
    _fn("browser_action", "Run browser actions (click/type/wait/text/screenshot) on a page.",
        {"url": {"type": "string"},
         "actions": {"type": "array", "items": {"type": "object"}}}, ["url"]),
    _fn("computer_task", "Drive a browser toward a goal (plan+act loop).",
        {"goal": {"type": "string"}, "url": {"type": "string"}}, ["goal"]),
    _fn("google_search", "Search Google Drive files by name.",
        {"query": {"type": "string"}}, ["query"]),
    _fn("google_calendar", "List upcoming Google Calendar events.",
        {"limit": {"type": "integer"}, "calendar_id": {"type": "string"}}, []),
    _fn("delegate", "Delegate a task to a named sub-agent (researcher, coder, "
        "analyst, writer, planner).",
        {"agent": {"type": "string"}, "task": {"type": "string"}},
        ["agent", "task"]),
    _fn("git_status", "Show the git working-tree status of the configured repository.",
        {}, []),
    _fn("git_diff", "Show the git diff (unstaged, or staged when staged=true).",
        {"staged": {"type": "boolean"}, "ref": {"type": "string"}}, []),
    _fn("git_log", "Show recent git commits.",
        {"n": {"type": "integer"}}, []),
    _fn("git_commit", "Stage all changes and create a git commit.",
        {"message": {"type": "string"}, "add_all": {"type": "boolean"}}, ["message"]),
    _fn("git_create_branch", "Create (and optionally check out) a git branch.",
        {"name": {"type": "string"}, "checkout": {"type": "boolean"}}, ["name"]),
    _fn("git_checkout", "Check out an existing git branch.",
        {"name": {"type": "string"}}, ["name"]),
    _fn("write_document", "Write a text/markdown/code document to the artifacts folder.",
        {"name": {"type": "string"}, "content": {"type": "string"},
         "fmt": {"type": "string"}}, ["name", "content"]),
    _fn("draw_diagram", "Draw a diagram (svg/bar/line/flowchart) and save it as an artifact.",
        {"kind": {"type": "string"}, "name": {"type": "string"},
         "title": {"type": "string"}, "svg": {"type": "string"},
         "labels": {"type": "array", "items": {"type": "string"}},
         "values": {"type": "array", "items": {"type": "number"}},
         "nodes": {"type": "array", "items": {"type": "string"}},
         "edges": {"type": "array", "items": {"type": "array"}}},
        ["kind", "name"]),
    _fn("browser_open", "Open a persistent browser session (headed) and return page text.",
        {"url": {"type": "string"}}, ["url"]),
    _fn("browser_js", "Evaluate JavaScript in the persistent browser session (gated).",
        {"script": {"type": "string"}, "url": {"type": "string"}}, ["script"]),
    _fn("browser_mouse", "Click/type at coordinates or a selector in the browser session.",
        {"action": {"type": "string"}, "selector": {"type": "string"},
         "x": {"type": "number"}, "y": {"type": "number"},
         "text": {"type": "string"}}, ["action"]),
    _fn("browser_detect", "List installed and running web browsers.",
        {}, []),
    _fn("browser_start", "Start/attach the Browser Agent to a chosen browser.",
        {"choice": {"type": "string"}, "url": {"type": "string"},
         "mode": {"type": "string"}}, []),
    _fn("browser_goto", "Navigate the Browser Agent to a URL.",
        {"url": {"type": "string"}}, ["url"]),
    _fn("browser_fill", "Fill an input (by selector or label) in the Browser Agent.",
        {"selector": {"type": "string"}, "label": {"type": "string"},
         "value": {"type": "string"}}, ["value"]),
    _fn("browser_click", "Click a selector, or an element by visible text.",
        {"selector": {"type": "string"}, "text": {"type": "string"}}, []),
    _fn("browser_read", "Read the text of the current page or a selector.",
        {"selector": {"type": "string"}}, []),
    _fn("browser_form", "Fill multiple form fields (label/name -> value).",
        {"fields": {"type": "object"}}, ["fields"]),
    _fn("browser_design", "Run a goal-driven design task in the Browser Agent.",
        {"goal": {"type": "string"}, "url": {"type": "string"}}, ["goal"]),
    _fn("browser_captcha", "Detect CAPTCHA widgets on the current page.",
        {}, []),
    _fn("describe_tool", "Return the full schema for a toolkit tool by name.",
        {"name": {"type": "string"}}, ["name"]),
    _fn("describe_skill", "Return the description and invocation for a skill.",
        {"name": {"type": "string"}}, ["name"]),
    _fn("run_skill", "Run an installed Kairos skill by name.",
        {"name": {"type": "string"}, "args": {"type": "object"}}, ["name"]),
]

_CAP = {
    "web_search": "web_search",
    "learn_web": "learn_web",
    "scrape_page": "learn_web",
    "remember": "memory",
    "recall": None,
    "predict": "predict",
    "plan_create": None,
    "plan_add_step": None,
    "plan_update_step": None,
    "plan_status": None,
    "read_file": None,
    "write_file": None,
    "list_dir": None,
    "run_command": None,
    "sql_query": None,
    "github_search_repos": None,
    "github_list_issues": None,
    "github_get_issue": None,
    "notion_search": None,
    "generate_image": None,
    "generate_video": None,
    "browser_fetch": "learn_web",
    "browser_screenshot": "learn_web",
    "browser_action": "learn_web",
    "computer_task": "learn_web",
    "google_search": None,
    "google_calendar": None,
    "delegate": None,
    "git_status": "git_ops",
    "git_diff": "git_ops",
    "git_log": "git_ops",
    "git_commit": "git_ops",
    "git_create_branch": "git_ops",
    "git_checkout": "git_ops",
    "write_document": "artifacts",
    "draw_diagram": "artifacts",
    "browser_open": "browser_control",
    "browser_js": "browser_control",
    "browser_mouse": "browser_control",
    "browser_detect": None,
    "browser_start": "browser_control",
    "browser_goto": "browser_control",
    "browser_fill": "browser_control",
    "browser_click": "browser_control",
    "browser_read": "browser_control",
    "browser_form": "browser_control",
    "browser_design": "browser_control",
    "browser_captcha": None,
    "describe_tool": None,
    "describe_skill": None,
    "run_skill": "skills_run",
}


def _agent_cfg():
    try:
        if _config is None:
            return {}
        return (_config.load_config().get("agent", {}) or {})
    except Exception:
        return {}


def _file_root():
    root = _agent_cfg().get("file_root") or str(os.path.expanduser("~"))
    root = os.path.expanduser(os.path.expandvars(str(root)))
    return os.path.abspath(root)


def _confine(path: str) -> str:
    from pathlib import Path as _Path
    root = _Path(_file_root()).resolve()
    raw = str(path or "").strip()
    raw = os.path.expanduser(os.path.expandvars(raw))
    if not raw:
        raw = "."
    if os.name == "nt":
        import re as _re
        rest = raw[2:] if _re.match(r"^[A-Za-z]:", raw) else raw
        if ":" in rest:
            raise PermissionError(f"Invalid Windows path (stream/ADS not allowed): {path}")
        for part in rest.replace("\\", "/").split("/"):
            stem = part.split(".", 1)[0].strip().upper()
            if stem in {"CON", "PRN", "AUX", "NUL",
                        *{f"COM{i}" for i in range(1, 10)},
                        *{f"LPT{i}" for i in range(1, 10)}}:
                raise PermissionError(f"Reserved Windows device name not allowed: {path}")
    try:
        target = (_Path(raw).resolve() if os.path.isabs(raw)
                  else (root / raw).resolve())
    except Exception as exc:
        raise PermissionError(f"Invalid path '{path}': {exc}") from exc
    root_cmp = os.path.normcase(str(root))
    target_cmp = os.path.normcase(str(target))
    inside = (target_cmp == root_cmp or
              target_cmp.startswith(root_cmp + os.sep))
    if not inside:
        raise PermissionError(
            f"Path '{path}' is outside the allowed file root '{root}'. "
            f"Use a path inside that folder (relative paths resolve there).")
    return str(target)


def _arg(args: dict, *names, default=""):
    """Return the first present argument under any of the given aliases."""
    low = {str(k).strip().lower(): v for k, v in (args or {}).items()}
    for name in names:
        if name in low and low[name] is not None:
            return low[name]
    return default


def _child_env() -> dict:
    """Minimal environment for shell commands; never inherit provider secrets."""
    keys = ("PATH", "SystemRoot", "SYSTEMROOT", "TEMP", "TMP", "HOME",
            "USERPROFILE", "LANG", "LC_ALL", "PATHEXT", "COMSPEC")
    env = {k: os.environ[k] for k in keys if k in os.environ}
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def _split_argv(command: str) -> list:
    """Split a command line into argv without retaining surrounding quotes."""
    if os.name != "nt":
        return shlex.split(command, posix=True)
    parts = shlex.split(command, posix=False)
    out = []
    for part in parts:
        if len(part) >= 2 and part[0] == part[-1] and part[0] in ('"', "'"):
            part = part[1:-1]
        out.append(part)
    return out


def _run_command(command: str) -> str:
    """Run a command with an explicit, configurable isolation mode.

    ``agent.shell_mode``:
      * ``deny`` (default) - refuse even when ``allow_shell`` is true;
      * ``argv``          - parse an argv list and run without a shell;
      * ``full``          - run through the platform shell (explicit opt-in).

    The child runs inside ``agent.file_root`` with a scrubbed environment, a
    bounded timeout and bounded output.
    """
    cfg = _agent_cfg()
    if not cfg.get("allow_shell", False):
        raise PermissionError("Shell execution is disabled (agent.allow_shell).")
    mode = str(cfg.get("shell_mode", "deny") or "deny").lower()
    if mode not in ("deny", "argv", "full"):
        mode = "deny"
    if mode == "deny":
        raise PermissionError(
            "Shell execution is blocked by agent.shell_mode='deny'. "
            "Set it to 'argv' or 'full' explicitly if you accept the risk.")
    command = str(command or "").strip()
    if not command:
        raise ValueError("command is required")
    cwd = _file_root()
    if not os.path.isdir(cwd):
        raise PermissionError("agent.file_root does not exist or is not a directory")
    use_shell = mode == "full"
    if use_shell:
        argv = command
    else:
        argv = _split_argv(command)
        if not argv:
            raise ValueError("command is empty after parsing")
    timeout = max(1, min(int(cfg.get("shell_timeout", 30) or 30), 300))
    max_output = max(1000, min(int(cfg.get("shell_max_output", 8000) or 8000), 100000))
    try:
        out = subprocess.run(
            argv, shell=use_shell, capture_output=True, text=True,
            timeout=timeout, cwd=cwd, env=_child_env(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Command timed out after {timeout}s.") from exc
    return ((out.stdout or "") + (out.stderr or ""))[:max_output]


def capability_for(name: str):
    """Return the capability required for a tool (or None if unrestricted)."""
    return _CAP.get(name)


def _media_tool_configured(engine, kind: str) -> bool:
    """True when image/video generation is enabled + has an endpoint and key."""
    try:
        cfg = getattr(engine, "config", None)
        if cfg is None:
            cfg = _config.load_config() if _config is not None else {}
        mcfg = ((cfg.get("agent", {}) or {}).get(kind, {}) or {})
        key = None
        if _config is not None:
            try:
                key = _config._keyring_get(f"{kind}_api_key")
            except Exception:
                key = None
        key = key or mcfg.get("api_key")
        return bool(mcfg.get("enabled")) and bool(mcfg.get("api_url")) and bool(key)
    except Exception:
        return False


def available_tools(engine) -> list:
    out = []
    for t in TOOL_SCHEMAS:
        name = t["function"]["name"]
        cap = _CAP.get(name)
        try:
            if name == "generate_image" and not _media_tool_configured(engine, "image"):
                continue
            if name == "generate_video" and not _media_tool_configured(engine, "video"):
                continue
            if cap is None or engine.can(cap):
                out.append(t)
        except Exception:
            out.append(t)
    try:
        from kairos import mcp_client
        if mcp_client.enabled():
            out.extend(mcp_client.tool_schemas())
    except Exception:
        pass
    return out


def execute(engine, name: str, args: dict) -> str:
    args = args or {}
    if name.startswith("mcp__"):
        from kairos import mcp_client
        if not mcp_client.enabled():
            raise PermissionError("MCP client is disabled (mcp.enabled).")
    cap = _CAP.get(name)
    if cap is not None and hasattr(engine, "can"):
        try:
            ok = engine.can(cap)
        except Exception:
            ok = False
        if not ok:
            raise PermissionError(
                f"Capability '{cap}' is not permitted for the active character.")
    if name == "web_search":
        results = engine.search_web(args.get("query", ""),
                                   max_results=int(args.get("max_results", 8)))
        return "\n".join(f"{i}. {r.get('title','')} — {r.get('url','')}\n   "
                         f"{(r.get('description') or '').strip()}"
                         for i, r in enumerate(results[:8], 1)) or "(no results)"
    if name == "learn_web":
        d = engine.learn_from_page(args.get("url", ""))
        return f"Page: {d.get('title','')}\n{d.get('summary','')}"
    if name == "scrape_page":
        d = engine.scrape_page(args.get("url", ""))
        return f"Page: {d.get('title','')}\n{(d.get('text') or '')[:6000]}"
    if name == "remember":
        engine.add_memory(args.get("content", ""))
        return "Saved to retained memory."
    if name == "recall":
        items = engine.recall(args.get("query", ""), limit=8)
        return "\n".join(f"- {it.get('text','')[:300]}" for it in items) or "(nothing found)"
    if name == "predict":
        res = engine.predict(args.get("question", ""))
        return res.get("report", "")
    if name == "plan_create":
        pid = engine.plan_create(args.get("goal", ""), args.get("steps") or [])
        return f"Plan created: {pid}"
    if name == "plan_add_step":
        sid = engine.plan_add_step(args.get("plan_id", ""), args.get("title", ""))
        return f"Step added: {sid}"
    if name == "plan_update_step":
        engine.plan_update_step(args.get("step_id", ""), args.get("status", ""),
                                args.get("result", ""))
        return "Step updated."
    if name == "plan_status":
        p = engine.plan_get(args.get("plan_id", ""))
        if not p:
            return "Plan not found."
        lines = [f"{p['goal']} [{p['status']}]"]
        for s in p["steps"]:
            lines.append(f"  {s['idx']}. [{s['status']}] {s['title']}")
        return "\n".join(lines)
    if name == "read_file":
        p = _confine(_arg(args, "path", "file_path", "filepath", "filename", "file"))
        if not os.path.isfile(p):
            raise FileNotFoundError(f"File not found: {p}")
        with open(p, "rb") as f:
            return f.read(200000).decode("utf-8", "ignore")
    if name == "write_file":
        if not _agent_cfg().get("allow_file_write", True):
            raise PermissionError("File writes are disabled (agent.allow_file_write).")
        rel = _arg(args, "path", "file_path", "filepath", "filename", "file")
        if not str(rel or "").strip():
            raise ValueError("write_file requires a 'path' argument.")
        p = _confine(rel)
        if os.path.normcase(os.path.abspath(p)) == os.path.normcase(_file_root()):
            raise PermissionError("write_file requires a file path, not the root directory.")
        d = os.path.dirname(p)
        if d:
            os.makedirs(d, exist_ok=True)
        content = _arg(args, "content", "text", "data", "body", default="")
        if not isinstance(content, str):
            try:
                content = json.dumps(content, indent=2, ensure_ascii=False)
            except Exception:
                content = str(content)
        safety.atomic_write_text(p, content)
        return f"Wrote {p}"
    if name == "list_dir":
        p = _confine(_arg(args, "path", "dir", "directory", "folder", default=".") or ".")
        return "\n".join(sorted(os.listdir(p))[:500])
    if name == "run_command":
        return _run_command(args.get("command", ""))
    if name == "sql_query":
        from kairos import sql_tool
        return sql_tool.run_sql(args.get("sql", ""), files=args.get("files"),
                                root=_file_root())
    if name.startswith("github_"):
        from kairos.connectors import github as gh
        if name == "github_search_repos":
            return gh.search_repos(args.get("query", ""))
        if name == "github_list_issues":
            return gh.list_issues(args.get("repo", ""), args.get("state", "open"))
        if name == "github_get_issue":
            return gh.get_issue(args.get("repo", ""), int(args.get("number", 0)))
    if name == "notion_search":
        from kairos.connectors import notion as nt
        return nt.search(args.get("query", ""))
    if name == "google_search":
        from kairos.connectors import google as g
        return g.search_files(args.get("query", ""))
    if name == "google_calendar":
        from kairos.connectors import google as g
        return g.list_events(int(args.get("limit", 10) or 10),
                             calendar_id=args.get("calendar_id") or "primary")
    if name == "browser_action":
        from kairos import browser
        return browser.run_actions(args.get("url", ""), args.get("actions") or [])
    if name == "computer_task":
        from kairos import computer
        res = computer.run(engine, args.get("goal", ""), start_url=args.get("url"))
        return res.get("result") or ("ok" if res.get("ok") else "failed")
    if name == "generate_image":
        from kairos import imagegen
        path = imagegen.generate(args.get("prompt", ""),
                                 size=args.get("size") or None)
        return "Image saved: " + path
    if name == "generate_video":
        from kairos import videogen
        path = videogen.generate(args.get("prompt", ""),
                                 size=args.get("size") or None,
                                 seconds=args.get("seconds") or None)
        return "Video saved: " + path
    if name == "browser_fetch":
        from kairos import browser
        return browser.fetch_text(args.get("url", ""))
    if name == "browser_screenshot":
        from kairos import browser
        return "Screenshot saved: " + browser.screenshot(args.get("url", ""))
    if name == "delegate":
        from kairos import agents
        return agents.run_subagent(engine, args.get("agent", ""), args.get("task", ""))
    if name.startswith("mcp__"):
        from kairos import mcp_client
        return mcp_client.call(name, args)
    if name.startswith("git_"):
        from kairos import git_tool
        if name == "git_status":
            return git_tool.status()
        if name == "git_diff":
            return git_tool.diff(staged=bool(args.get("staged")), ref=args.get("ref"))
        if name == "git_log":
            return git_tool.log(int(args.get("n", 20)))
        if name == "git_commit":
            return git_tool.commit(args.get("message", ""),
                                   add_all=bool(args.get("add_all", True)))
        if name == "git_create_branch":
            return git_tool.create_branch(name=args.get("name", ""),
                                          checkout=bool(args.get("checkout", True)))
        if name == "git_checkout":
            return git_tool.checkout(name=args.get("name", ""))
    if name == "write_document":
        return "Saved: " + engine.write_document(
            args.get("name", "document"), args.get("content", ""), args.get("fmt"))
    if name == "draw_diagram":
        return "Saved: " + engine.draw_diagram(
            args.get("kind", "svg"), args.get("name", "diagram"),
            svg=args.get("svg", ""), title=args.get("title", ""),
            labels=args.get("labels"), values=args.get("values"),
            nodes=args.get("nodes"), edges=args.get("edges"))
    if name == "browser_open":
        from kairos import browser
        return browser.session_open(args.get("url", ""))
    if name == "browser_js":
        from kairos import browser
        return browser.session_eval_js(args.get("script", ""), url=args.get("url"))
    if name == "browser_mouse":
        from kairos import browser
        return browser.session_mouse(action=args.get("action", ""),
                                     selector=args.get("selector", ""),
                                     x=args.get("x"), y=args.get("y"),
                                     text=args.get("text", ""))
    if name == "browser_detect":
        from kairos import browsers
        choices = browsers.list_choices()
        if not choices:
            return "(no browsers detected)"
        return "\n".join(
            f"- {c.get('name')}{' (running)' if c.get('running') else ''} [{c.get('id')}]"
            for c in choices)
    if name == "browser_start":
        return str(engine.browser_start(choice_id=args.get("choice"),
                                        url=args.get("url"), mode=args.get("mode")))
    if name == "browser_goto":
        return engine.browser_goto(args.get("url", ""))
    if name == "browser_fill":
        return engine.browser_fill(selector=args.get("selector", ""),
                                   label=args.get("label"),
                                   value=args.get("value") or args.get("text", ""))
    if name == "browser_click":
        if args.get("text"):
            return engine.browser_click_text(args.get("text"))
        return engine.browser_click(args.get("selector", ""))
    if name == "browser_read":
        from kairos import browser
        return browser.session_do("text", selector=args.get("selector"))
    if name == "browser_form":
        return engine.browser_form(args.get("fields") or {})
    if name == "browser_design":
        res = engine.design_task(args.get("goal", ""), url=args.get("url"))
        return res.get("result", str(res))
    if name == "browser_captcha":
        from kairos import browser
        return str(browser.session_detect_captcha())
    if name == "describe_tool":
        target = str(args.get("name") or "")
        for t in TOOL_SCHEMAS:
            f = t.get("function", {})
            if f.get("name") == target:
                return json.dumps(f, indent=2)
        raise ValueError(f"Unknown tool '{target}'.")
    if name == "describe_skill":
        return json.dumps(engine.describe_skill(str(args.get("name") or "")), indent=2)
    if name == "run_skill":
        return str(engine.run_skill(str(args.get("name") or ""),
                                    **(args.get("args") or {})))
    raise PermissionError(f"Unknown or disallowed tool '{name}'.")