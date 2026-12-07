import html
import math
import sys
import time
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
                               QHBoxLayout, QTextEdit, QTextBrowser, QLineEdit, QPushButton,
                               QListWidget, QSplitter, QMenuBar, QStatusBar,
                               QFileDialog, QCheckBox, QDialog, QFormLayout,
                               QListWidgetItem, QLabel, QDialogButtonBox,
                               QMessageBox, QToolBar, QGroupBox, QFrame,
                               QGridLayout, QComboBox, QTreeWidget, QTreeWidgetItem,
                               QScrollArea, QMenu, QTabWidget)
from PySide6.QtCore import Qt, Signal, QThread, QSize, QTimer, QBuffer, QByteArray, QIODevice, QObject
from PySide6.QtGui import QAction, QFont, QColor, QPalette, QIcon, QTextCursor, QPixmap

try:
    from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QVideoSink
    _MULTIMEDIA = True
except Exception:
    _MULTIMEDIA = False

from kairos.gui.voice_widgets import VoiceWorker, SpeakWorker, VoiceMeter, MoodIndicator
from kairos.characters_presets import ALL_CAPABILITIES, CAPABILITY_LABELS
from kairos import updater

# ---------------------------------------------------------------------------
# Colour palette (dark theme + fluorescent green accents + grey-white buttons)
# ---------------------------------------------------------------------------
BG_DARK = "#0d1117"
BG_PANEL = "#161b22"
BG_INPUT = "#1c2128"
BG_BUTTON = "#2d333b"
BG_BUTTON_HOVER = "#3a4149"
GREEN = "#00ff66"
GREEN_DIM = "#00b84d"
TEXT = "#e6edf3"
TEXT_GREY = "#9aa5b1"
BORDER = "#30363d"
RED = "#ff4d4d"



from .common import *  # noqa
from .common import _merge_save, _dialog_style, _MainThreadInvoker  # noqa

class LLMWorker(QThread):
    finished = Signal(str)
    progress = Signal(str)
    chunk = Signal(str)

    def __init__(self, engine, prompt, task="chat", attachments=None):
        super().__init__()
        self.engine = engine
        self.prompt = prompt
        self.task = task
        self.attachments = attachments or []

    def run(self):
        try:
            if self.task == "reflect":
                reply = self.engine.reflect()
            else:
                cfg = self.engine.config.get("agent", {}) or {}
                if cfg.get("streaming", True) and hasattr(self.engine, "stream_chat"):
                    parts = []
                    for piece in self.engine.stream_chat(
                            self.prompt or "", attachment_paths=self.attachments):
                        parts.append(piece)
                        self.chunk.emit(piece)
                    reply = "".join(parts)
                else:
                    reply = self.engine.chat(
                        self.prompt or "",
                        attachment_paths=self.attachments,
                        progress=lambda t: self.progress.emit(t),
                    )
            self.finished.emit(reply)
        except Exception as e:
            self.finished.emit(f"[Error] {e}")


class SkillGenWorker(QThread):
    finished = Signal(str)

    def __init__(self, engine, name, description):
        super().__init__()
        self.engine = engine
        self.name = name
        self.description = description

    def run(self):
        try:
            code = self.engine.generate_skill(self.name, self.description)
            self.finished.emit(code)
        except Exception as e:
            self.finished.emit(f"[Error] {e}")


class UpdateCheckWorker(QThread):
    result = Signal(dict)

    def run(self):
        self.result.emit(updater.check_for_update())


class UpdateDownloadWorker(QThread):
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, url, digest=None, signature_url=None):
        super().__init__()
        self.url = url
        self.digest = digest
        self.signature_url = signature_url

    def run(self):
        try:
            import tempfile
            tmp = tempfile.mkdtemp(prefix="kairos_update_")
            updater.download_and_extract(self.url, tmp, expected_sha256=self.digest,
                                         signature_url=self.signature_url)
            root = updater.find_update_root(tmp)
            self.done.emit(str(root))
        except Exception as e:
            self.failed.emit(str(e))


class WorkflowWorker(QThread):
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, engine, action, **kwargs):
        super().__init__()
        self.engine = engine
        self.action = action
        self.kwargs = kwargs

    def run(self):
        try:
            if self.action == "run":
                out = self.engine.run_workflow(self.kwargs["workflow_id"],
                                               payload=self.kwargs.get("payload") or {})
            elif self.action == "approve":
                out = self.engine.approve_workflow_run(self.kwargs["run_id"])
            elif self.action == "reject":
                out = self.engine.reject_workflow_run(self.kwargs["run_id"])
            elif self.action == "briefing":
                out = self.engine.ensure_daily_briefing(int(self.kwargs.get("hour", 8)))
            else:
                out = {"ok": False, "error": f"unknown action {self.action}"}
            self.finished.emit(out)
        except Exception as e:
            self.failed.emit(str(e))


class SelfHealWorker(QThread):
    """Run self-heal analysis/apply/reject/rollback off the GUI thread."""

    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, engine, action, proposal_id=None, approved=False, force=False):
        super().__init__()
        self.engine = engine
        self.action = action
        self.proposal_id = proposal_id
        self.approved = approved
        self.force = force

    def run(self):
        try:
            if self.action == "analyze":
                result = self.engine.self_heal_analyze(force=self.force)
            elif self.action == "apply":
                result = self.engine.self_heal_apply(self.proposal_id, approved=self.approved)
            elif self.action == "reject":
                result = self.engine.self_heal_reject(self.proposal_id)
            elif self.action == "defer":
                result = self.engine.self_heal_defer(self.proposal_id)
            elif self.action == "rollback":
                result = self.engine.self_heal_rollback(self.proposal_id)
            else:
                result = {"ok": False, "error": f"unknown action {self.action}"}
            self.finished.emit(result)
        except Exception as e:
            self.failed.emit(str(e))


class RemoteActionWorker(QThread):
    """Run a RemoteManager operation off the GUI thread."""

    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, manager, action, **kwargs):
        super().__init__()
        self.manager = manager
        self.action = action
        self.kwargs = kwargs

    def run(self):
        try:
            fn = getattr(self.manager, self.action)
            self.finished.emit(fn(**self.kwargs))
        except Exception as e:
            self.failed.emit(str(e))


class CouncilWorker(QThread):
    progress = Signal(str)
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, engine, prompt, members, attachments, mode):
        super().__init__()
        self.engine = engine
        self.prompt = prompt
        self.members = members
        self.attachments = attachments
        self.mode = mode

    def run(self):
        try:
            result = self.engine.council(
                self.prompt, members=self.members,
                attachment_paths=self.attachments, mode=self.mode,
                progress=lambda t: self.progress.emit(t),
            )
            self.finished.emit(result)
        except Exception as e:
            self.failed.emit(str(e))


class ConnectWorker(QThread):
    ok = Signal(object)
    failed = Signal(str)

    def __init__(self, engine, call_sign):
        super().__init__()
        self.engine = engine
        self.call_sign = call_sign

    def run(self):
        try:
            sess = self.engine.collab.connect(self.call_sign)
            self.ok.emit(sess)
        except Exception as e:
            self.failed.emit(str(e))


class SendFileWorker(QThread):
    ok = Signal(dict)
    failed = Signal(str)

    def __init__(self, engine, peer_fp, path):
        super().__init__()
        self.engine = engine
        self.peer_fp = peer_fp
        self.path = path

    def run(self):
        try:
            self.ok.emit(self.engine.collab.send_file(self.peer_fp, self.path))
        except Exception as e:
            self.failed.emit(str(e))


class FederatedLlmWorker(QThread):
    ok = Signal(dict)
    failed = Signal(str)

    def __init__(self, engine, peer_fp, prompt, ask_local):
        super().__init__()
        self.engine = engine
        self.peer_fp = peer_fp
        self.prompt = prompt
        self.ask_local = ask_local

    def run(self):
        out = {}
        try:
            if self.ask_local:
                try:
                    out["local"] = self.engine.ask_llm(self.prompt, use_character=False)
                except Exception as e:
                    out["local"] = f"(local error: {e})"
            out["peer"] = self.engine.collab.federated_task(self.peer_fp, self.prompt)
            self.ok.emit(out)
        except Exception as e:
            self.failed.emit(str(e))


class DiscoverWorker(QThread):
    ok = Signal(list)
    failed = Signal(str)

    def __init__(self, engine):
        super().__init__()
        self.engine = engine

    def run(self):
        try:
            self.ok.emit(self.engine.collab.discover_peers(4.0))
        except Exception as e:
            self.failed.emit(str(e))


class PredictWorker(QThread):
    finished = Signal(dict)
    error = Signal(str)

    def __init__(self, engine, question, files, links, text, mode):
        super().__init__()
        self.engine = engine
        self.question = question
        self.files = files
        self.links = links
        self.text = text
        self.mode = mode

    def run(self):
        try:
            result = self.engine.predict(
                self.question, files=self.files, links=self.links,
                text=self.text, mode=self.mode
            )
            self.finished.emit(result)
        except Exception as e:
            self.error.emit(str(e))


class GitWorker(QThread):
    finished = Signal(str)

    def __init__(self, engine, op, **kwargs):
        super().__init__()
        self.engine = engine
        self.op = op
        self.kwargs = kwargs

    def run(self):
        try:
            fn = getattr(self.engine, f"git_{self.op}")
            self.finished.emit(str(fn(**self.kwargs)))
        except Exception as e:
            self.finished.emit(f"[Error] {e}")


class WebhookTestWorker(QThread):
    finished = Signal(str)

    def __init__(self, engine):
        super().__init__()
        self.engine = engine

    def run(self):
        try:
            from kairos.webhook import WebhookManager
            cfg = self.engine.config.get("webhook", {}) or {}
            mgr = WebhookManager(self.engine, cfg)
            mgr.notify("test", {"hello": "world"})
            self.finished.emit("Outbound test event dispatched (if outbound is enabled).")
        except Exception as e:
            self.finished.emit(f"[Error] {e}")


class DesignWorker(QThread):
    progress = Signal(str)
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, engine, goal, url, vision=None):
        super().__init__()
        self.engine = engine
        self.goal = goal
        self.url = url
        self.vision = vision

    def run(self):
        try:
            res = self.engine.design_task(self.goal, url=self.url, vision=self.vision,
                                          progress=lambda t: self.progress.emit(t))
            self.finished.emit(res)
        except Exception as e:
            self.failed.emit(str(e))


class BrowserCallWorker(QThread):
    """Run an arbitrary browser callable off the UI thread."""

    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.finished.emit(self.fn())
        except Exception as e:
            self.failed.emit(str(e))


class BrowserOpenWorker(QThread):
    finished = Signal(str)

    def __init__(self, engine, url):
        super().__init__()
        self.engine = engine
        self.url = url

    def run(self):
        try:
            self.finished.emit(self.engine.browser_session_open(self.url))
        except Exception as e:
            self.finished.emit(f"[Error] {e}")


class GraphRepairWorker(QThread):
    finished = Signal(dict)

    def __init__(self, engine):
        super().__init__()
        self.engine = engine

    def run(self):
        try:
            self.finished.emit(self.engine.rebuild_graph_memory())
        except Exception as e:
            self.finished.emit({"recovered": False, "error": str(e)})


class ModelListWorker(QThread):
    """Fetch the live model list for a provider (network call off the UI thread)."""

    finished = Signal(dict)

    def __init__(self, engine, provider_id):
        super().__init__()
        self.engine = engine
        self.provider_id = provider_id

    def run(self):
        try:
            self.finished.emit(self.engine.refresh_models(self.provider_id))
        except Exception as e:
            self.finished.emit({"ok": False, "provider": self.provider_id,
                                "error": str(e), "models": []})


class ArtifactGenWorker(QThread):
    """Generate SVG from a description via the LLM (off the UI thread)."""

    finished = Signal(str)

    def __init__(self, engine, name, description):
        super().__init__()
        self.engine = engine
        self.name = name
        self.description = description

    def run(self):
        try:
            path = self.engine.draw_from_description(self.name, self.description)
            self.finished.emit(f"Saved: {path}")
        except Exception as e:
            self.finished.emit(f"[Error] {e}")


class PlaywrightInstallWorker(QThread):
    """Install the Playwright Chromium browser (once)."""

    finished = Signal(str)

    def run(self):
        import subprocess
        import sys
        try:
            p = subprocess.run([sys.executable, "-m", "playwright", "install",
                                "chromium"],
                               capture_output=True, text=True, timeout=1800)
            out = ((p.stdout or "") + (p.stderr or ""))[-1500:]
            self.finished.emit("Playwright Chromium install finished.\n" + out)
        except Exception as e:
            self.finished.emit(f"[Error] {e}")


