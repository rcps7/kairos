import importlib
import importlib.util
import json
import logging
import traceback
from pathlib import Path

from .base import Skill
from .bundles import SkillBundleManager
from kairos import safety

logger = logging.getLogger(__name__)

DEFAULT_SKILL_TEMPLATE = '''"""Generated skill: {doc_name}

Description: {doc_description}
"""

from kairos.skills.base import Skill


class {class_name}(Skill):
    name = {name_repr}
    description = {description_repr}

    def run(self, engine, **kwargs):
        # TODO: implement skill logic here
        return {result_repr}
'''


class SkillManager:
    def __init__(self, skills_dir: str, error_sink=None):
        self.skills_dir = Path(skills_dir)
        self.skills_dir.mkdir(parents=True, exist_ok=True)
        self.skills = {}
        self.packages = {}
        self.bundles = SkillBundleManager(self.skills_dir)
        self.error_sink = error_sink
        self._load_all()

    def _load_all(self):
        self.skills.clear()
        self.packages.clear()
        for py_file in self.skills_dir.glob("*.py"):
            if py_file.name.startswith("_"):
                continue
            self.load_file(py_file)
        for item in self.bundles.list():
            entry = Path(item["path"]) / item["entrypoint"]
            self.load_file(entry, manifest=item["manifest"], bundle=item)

    def load_file(self, py_file: Path, manifest=None, bundle=None):
        module_name = f"kairos_skill_{py_file.stem}"
        loaded = False
        try:
            spec = importlib.util.spec_from_file_location(module_name, py_file)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            for attr in dir(module):
                obj = getattr(module, attr)
                if isinstance(obj, type) and issubclass(obj, Skill) and obj is not Skill:
                    instance = obj()
                    if manifest:
                        if str(instance.name) != str(manifest.get("name")):
                            logger.warning("Skipping bundle skill class %s: name '%s' "
                                           "does not match manifest '%s'.",
                                           obj.__name__, instance.name, manifest.get("name"))
                            continue
                        instance.__manifest__ = manifest
                        instance.__permissions__ = set(manifest.get("permissions") or [])
                        instance.__packaged__ = True
                        instance.__bundle_dir__ = str(py_file.parent)
                        instance.__signed__ = bool((bundle or {}).get("signed"))
                        self.packages[instance.name] = bundle
                    else:
                        instance.__permissions__ = None
                        instance.__packaged__ = False
                    self.skills[instance.name] = instance
                    loaded = True
                    logger.info("Loaded skill: %s", instance.name)
        except Exception as exc:
            logger.error("Failed to load skill %s:\n%s", py_file, traceback.format_exc())
            if self.error_sink:
                try:
                    self.error_sink(f"skill.load:{py_file.stem}", exc)
                except Exception:
                    logger.exception("Skill error sink failed.")
        return loaded

    def list_skills(self) -> list:
        out = []
        for s in self.skills.values():
            manifest = getattr(s, "__manifest__", None) or {}
            out.append({"name": s.name, "description": s.description,
                        "version": manifest.get("version"),
                        "permissions": manifest.get("permissions") or [],
                        "signed": bool(getattr(s, "__signed__", False)),
                        "packaged": bool(getattr(s, "__packaged__", False))})
        return out

    def index(self, limit: int = 30) -> list:
        """Compact one-line skill index for progressive disclosure."""
        out = []
        for s in self.skills.values():
            desc = " ".join(str(s.description or "").split())
            out.append({"name": s.name, "description": desc[:120]})
        return out[:max(1, int(limit))]

    def describe(self, name: str) -> dict:
        s = self.skills.get(name)
        if not s:
            return {"ok": False, "error": f"Skill '{name}' not found."}
        manifest = getattr(s, "__manifest__", None) or {}
        return {"ok": True, "name": s.name, "description": s.description,
                "uses_ui": bool(getattr(s, "uses_ui", False)),
                "version": manifest.get("version"),
                "permissions": manifest.get("permissions") or [],
                "signed": bool(getattr(s, "__signed__", False)),
                "packaged": bool(getattr(s, "__packaged__", False)),
                "invoke": f'<tool name="run_skill">{{"name":"{s.name}"}}</tool>'}

    def list_files(self) -> list:
        """Return a list of skill source files on disk."""
        files = []
        for py_file in sorted(self.skills_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            files.append({"name": py_file.stem, "path": str(py_file)})
        return files

    def read_source(self, name: str) -> str:
        """Return the source code of a skill by its name."""
        try:
            py_file = self.source_path(name)
        except ValueError:
            return ""
        if py_file.exists():
            return py_file.read_text(encoding="utf-8")
        return ""

    def source_path(self, name: str) -> Path:
        bundle = self.packages.get(name)
        if bundle:
            return Path(bundle["path"]) / bundle["entrypoint"]
        return safety.confine_path(self.skills_dir, name)

    def save_source(self, name: str, code: str) -> Path:
        """Write a flat skill's source code to disk and reload it."""
        if name in self.packages:
            raise PermissionError(
                "Packaged skills are read-only. Duplicate the skill to edit a local copy.")
        py_file = safety.confine_path(self.skills_dir, name)
        code = str(code or "")
        compile(code, str(py_file), "exec")  # surface syntax errors before saving
        old = py_file.read_text(encoding="utf-8") if py_file.exists() else None
        py_file.write_text(code, encoding="utf-8")
        self.skills.pop(name, None)
        ok = self.load_file(py_file)
        if not ok:
            # Do not leave a broken skill behind; restore the previous version.
            if old is not None:
                py_file.write_text(old, encoding="utf-8")
                self.skills.pop(name, None)
                self.load_file(py_file)
            else:
                try:
                    py_file.unlink()
                except OSError:
                    pass
            raise RuntimeError(
                "Skill failed to load. Check the imports and class definition above.")
        return py_file

    def delete_skill(self, name: str) -> str:
        """Delete a flat skill or uninstall a packaged skill."""
        bundle = self.packages.pop(name, None)
        if bundle:
            self.bundles.uninstall(bundle["name"], bundle.get("version"))
            self.skills.pop(name, None)
            return bundle.get("path", "")
        py_file = safety.confine_path(self.skills_dir, name)
        if py_file.exists():
            py_file.unlink()
        self.skills.pop(name, None)
        return str(py_file)

    def run_skill(self, name: str, engine, sandbox: bool = True, **kwargs):
        skill = self.skills.get(name)
        if not skill:
            raise RuntimeError(f"Skill '{name}' not found.")
        packaged = bool(getattr(skill, "__packaged__", False))
        uses_ui = bool(getattr(skill, "uses_ui", False))
        # Packaged skills are never allowed to opt out of the sandbox via
        # uses_ui; only local flat skills may request in-process UI execution.
        if packaged and uses_ui:
            raise PermissionError(
                "Packaged skills cannot request in-process UI execution.")
        if sandbox and not uses_ui:
            path = self.source_path(name)
            permissions = getattr(skill, "__permissions__", None)
            mode = ((getattr(engine, "config", {}) or {}).get("agent", {}) or {}).get(
                "skill_sandbox", "subprocess")
            from .runner import run_skill_sandboxed, SandboxUnavailable
            if mode == "docker":
                try:
                    from .docker_runner import run_skill_docker, SandboxUnavailable as _SU
                    try:
                        return run_skill_docker(path, engine, kwargs,
                                                permissions=permissions)
                    except _SU as e:
                        logger.warning("Docker sandbox unavailable (%s); using subprocess.", e)
                except ImportError:
                    pass
            try:
                return run_skill_sandboxed(path, engine, kwargs,
                                           permissions=permissions)
            except SandboxUnavailable as e:
                logger.warning("Skill sandbox unavailable (%s); refusing in-process run.", e)
                raise RuntimeError(f"Skill sandbox unavailable: {e}") from e
        return skill.run(engine, **kwargs)

    def install_bundle(self, bundle_path, signature_path=None,
                       allow_unsigned=False, trusted=False, pubkey_pem=None):
        meta = self.bundles.install(bundle_path, signature_path,
                                    allow_unsigned=allow_unsigned,
                                    trusted=trusted, pubkey_pem=pubkey_pem)
        self._load_all()
        return meta

    def list_bundles(self) -> list:
        return self.bundles.list()

    def revoke_bundle(self, name: str = None, digest: str = None):
        self.bundles.revoke(name, digest)
        self._load_all()

    def lint_skill(self, name: str) -> dict:
        from .lint import lint_skill
        return lint_skill(self.source_path(name))

    def create_skill(self, name: str, description: str, code: str) -> Path:
        py_file = safety.confine_path(self.skills_dir, name)
        code = str(code or "")
        compile(code, str(py_file), "exec")
        py_file.write_text(code, encoding="utf-8")
        self.skills.pop(name, None)
        if not self.load_file(py_file):
            try:
                py_file.unlink()
            except OSError:
                pass
            raise RuntimeError(
                "Skill failed to load. Check the imports and class definition above.")
        return py_file

    def generate_skill_code(self, name: str, description: str) -> str:
        class_name = "".join(part.capitalize() for part in name.split("_") if part)
        if not class_name:
            class_name = "GeneratedSkill"
        doc_name = " ".join(str(name or "").split()).replace('"""', "'''")
        doc_description = " ".join(str(description or "").split()).replace('"""', "'''")
        return DEFAULT_SKILL_TEMPLATE.format(
            doc_name=doc_name, doc_description=doc_description,
            class_name=class_name, name_repr=repr(str(name or "")),
            description_repr=repr(str(description or "")),
            result_repr=repr(f"Skill {name} executed."),
        )
