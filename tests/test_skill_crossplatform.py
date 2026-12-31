"""Cross-platform skill generation and sandbox tests (Windows + Linux)."""

import importlib.util
from pathlib import Path

import pytest

from kairos.main import KairosEngine
from kairos.skills import SkillManager
from kairos.skills.runner import (_child_env, allowed_methods, run_skill_sandboxed)

ROOT = Path(__file__).resolve().parents[1]


def _load_install_module():
    spec = importlib.util.spec_from_file_location("kairos_install", ROOT / "install.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_venv_python_path_is_platform_specific():
    mod = _load_install_module()
    assert mod._venv_python(Path("v"), "win32") == Path("v") / "Scripts" / "python.exe"
    assert mod._venv_python(Path("v"), "linux") == Path("v") / "bin" / "python"
    assert mod._venv_python(Path("v"), "darwin") == Path("v") / "bin" / "python"


def test_child_env_has_usable_path_on_linux_and_windows(monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("DISPLAY", ":0")
    linux_env = _child_env("linux")
    assert linux_env["PATH"]
    assert str(Path(__import__("sys").executable).parent) in linux_env["PATH"]
    assert linux_env["DISPLAY"] == ":0"
    assert "SystemRoot" not in linux_env
    assert linux_env["HOME"]
    assert linux_env["PYTHONIOENCODING"] == "utf-8"
    assert linux_env["PYTHONUTF8"] == "1"

    win_env = _child_env("win32")
    assert win_env["PATH"]
    assert "System32" in win_env["PATH"]
    assert win_env["TEMP"] and win_env["TMP"]
    assert win_env["PYTHONIOENCODING"] == "utf-8"


def test_proxy_engine_supports_documented_methods(tmp_path):
    code = '''from kairos.skills.base import Skill


class PortDemo(Skill):
    name = "port_demo"
    description = "exercise serial proxy methods"

    def run(self, engine, **kwargs):
        engine.write_port("ttyUSB0", "hello")
        n = engine.read_port("ttyUSB0", size=4)
        ports = engine.list_ports()
        return f"{n}|{ports}"
'''
    (tmp_path / "port_demo.py").write_text(code, encoding="utf-8")
    mgr = SkillManager(str(tmp_path))

    class _Engine:
        def __init__(self):
            self.written = None

        def write_port(self, device, text):
            self.written = (device, text)
            return len(text)

        def read_port(self, device, size=1024):
            return "line"

        def list_ports(self):
            return ["ttyUSB0", "ttyACM0"]

    eng = _Engine()
    out = mgr.run_skill("port_demo", eng)
    assert eng.written == ("ttyUSB0", "hello")
    assert out == "line|['ttyUSB0', 'ttyACM0']"


def test_sandbox_reports_skill_syntax_error_clearly(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text("def broken(:\n", encoding="utf-8")

    class _Engine:
        pass

    with pytest.raises(RuntimeError) as exc:
        run_skill_sandboxed(bad, _Engine())
    assert "invalid syntax" in str(exc.value).lower()


def test_save_source_rolls_back_broken_skill(tmp_path):
    mgr = SkillManager(str(tmp_path))
    good = '''from kairos.skills.base import Skill


class Good(Skill):
    name = "good"
    description = "good skill"

    def run(self, engine, **kwargs):
        return "ok"
'''
    mgr.save_source("good", good)
    assert "good" in mgr.skills

    with pytest.raises(RuntimeError):
        mgr.save_source("good", good + "\nimport definitely_missing_kairos_xyz\n")
    assert (tmp_path / "good.py").read_text(encoding="utf-8") == good
    assert "good" in mgr.skills


def test_generated_stub_handles_quotes_and_newlines(tmp_path):
    mgr = SkillManager(str(tmp_path))
    code = mgr.generate_skill_code("quote_skill", 'Say "hello"\nwith a newline')
    path = mgr.create_skill("quote_skill", 'Say "hello"', code)
    assert path.exists()
    assert "quote_skill" in mgr.skills
    assert mgr.skills["quote_skill"].description == 'Say "hello"\nwith a newline'


def test_skill_generation_rejects_venv_code_and_rewrites(monkeypatch):
    monkeypatch.setattr("kairos.main.load_config", lambda: {})
    eng = KairosEngine.__new__(KairosEngine)
    eng.config = {"graph_memory": {"enabled": False}}
    eng.graph = None
    assert eng._skill_code_uses_venv("import venv\nvenv.create(d, with_pip=True)")
    assert eng._skill_code_uses_venv("subprocess.run([sys.executable, '-m', 'pip', 'install', 'x'])")
    assert not eng._skill_code_uses_venv(
        'from kairos.skills.base import Skill\nclass A(Skill):\n'
        '    name="a"\n    description="a"\n    def run(self, engine, **kw): return "ok"')

    venv_code = '''from kairos.skills.base import Skill
import venv
class A(Skill):
    name = "a"
    description = "a"
    def run(self, engine, **kw):
        venv.create("x", with_pip=True)
        return "Venv not created for skill"
'''
    fixed_code = '''from kairos.skills.base import Skill
class A(Skill):
    name = "a"
    description = "a"
    def run(self, engine, **kw):
        return "works on Windows and Linux"
'''
    replies = [venv_code, fixed_code]
    prompts = []

    def fake_ask(prompt, **kwargs):
        prompts.append(prompt)
        return replies.pop(0)

    eng.ask_llm = fake_ask
    out = eng._llm_generate_skill("a", "demo")
    assert out == fixed_code.strip()
    assert len(prompts) == 2
    assert "virtual environment" in prompts[1].lower()


def test_allowed_methods_have_serial_and_network_permissions():
    assert "serial" in allowed_methods({"serial"}) or "list_ports" in allowed_methods({"serial"})
    assert "list_ports" in allowed_methods({"serial"})
    assert "read_port" in allowed_methods({"serial"})
    assert "download_media" in allowed_methods({"network"})
    assert "download_media" in allowed_methods(None)
