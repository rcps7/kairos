"""Offline lint/test harness for skill files and packages."""

import ast
import json
import py_compile
import subprocess
import sys
from pathlib import Path

DANGEROUS_IMPORTS = {"subprocess", "ctypes", "socket", "shutil", "requests",
                     "urllib", "http", "paramiko", "ftplib"}


def lint_skill(path) -> dict:
    path = Path(path)
    errors, warnings = [], []
    if not path.is_file():
        return {"ok": False, "errors": ["file not found"], "warnings": []}
    try:
        source = path.read_text(encoding="utf-8")
    except Exception as e:
        return {"ok": False, "errors": [f"read failed: {e}"], "warnings": []}
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as e:
        return {"ok": False, "errors": [f"syntax error: {e}"], "warnings": []}
    try:
        py_compile.compile(str(path), doraise=True)
    except Exception as e:
        errors.append(f"compile failed: {e}")

    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    skill_classes = []
    for cls in classes:
        bases = [getattr(b, "id", getattr(b, "attr", "")) for b in cls.bases]
        if "Skill" in bases:
            attrs = {n.targets[0].id for n in cls.body
                     if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)}
            methods = {n.name for n in cls.body if isinstance(n, (ast.FunctionDef,
                                                                 ast.AsyncFunctionDef))}
            if "name" not in attrs:
                errors.append(f"{cls.name}: missing name")
            if "description" not in attrs:
                errors.append(f"{cls.name}: missing description")
            if "run" not in methods:
                errors.append(f"{cls.name}: missing run()")
            skill_classes.append(cls.name)
    if not skill_classes:
        errors.append("no Skill subclass found")

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in DANGEROUS_IMPORTS:
                    warnings.append(f"imports '{alias.name}' (run in sandbox)")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] in DANGEROUS_IMPORTS:
                warnings.append(f"imports '{node.module}' (run in sandbox)")
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "classes": skill_classes}


def run_tests(path, timeout: int = 120) -> dict:
    path = Path(path)
    lint = lint_skill(path)
    if not lint["ok"]:
        return {"ok": False, "lint": lint, "output": ""}
    tests = path.parent / "tests"
    if not tests.is_dir():
        return {"ok": True, "lint": lint, "output": "no tests directory"}
    try:
        import os
        import tempfile
        env = {
            "SystemRoot": os.environ.get("SystemRoot", ""),
            "PATH": os.environ.get("PATH", ""),
            "TEMP": tempfile.gettempdir(),
            "TMP": tempfile.gettempdir(),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        for key in ("USERPROFILE", "HOME", "HOMEDRIVE", "HOMEPATH",
                    "APPDATA", "LOCALAPPDATA"):
            if os.environ.get(key):
                env[key] = os.environ[key]
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", str(tests)],
                           capture_output=True, text=True, timeout=timeout,
                           cwd=str(path.parent), env=env)
        return {"ok": r.returncode == 0, "lint": lint,
                "output": (r.stdout + r.stderr)[-4000:]}
    except Exception as e:
        return {"ok": False, "lint": lint, "output": str(e)}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("usage: python -m kairos.skills.lint <skill.py|package_dir>")
        return 2
    target = Path(argv[0])
    if target.is_dir():
        target = target / "skill.py"
    result = lint_skill(target)
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
