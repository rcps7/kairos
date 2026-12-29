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



def _merge_save(mutate):
    """Apply a change to the on-disk config without clobbering other settings.

    Always reloads the current config first so changes made elsewhere (e.g. a
    provider added by LLMClient) are not lost.
    """
    from kairos.config import load_config, save_config
    cfg = load_config()
    mutate(cfg)
    save_config(cfg)
    return load_config()


class _MainThreadInvoker(QObject):
    """Run a callable on the Qt main thread and return its result (blocking)."""

    _call = Signal(object)

    def __init__(self):
        super().__init__()
        self._call.connect(self._handle, Qt.BlockingQueuedConnection)

    def _handle(self, box):
        fn, holder = box
        try:
            holder["result"] = fn()
        except Exception as e:
            holder["error"] = e

    def __call__(self, fn):
        holder = {}
        self._call.emit((fn, holder))
        if "error" in holder:
            raise holder["error"]
        return holder.get("result")


def fit_window_to_screen(window, preferred=None, min_size=None, margin: int = 24):
    """Clamp a window to the available screen area and centre it.

    Uses the screen of the window/parent when known, otherwise the primary
    screen. Never larger than the available geometry minus a small margin so
    title-bar buttons and the taskbar remain reachable on small monitors.
    """
    try:
        app = QApplication.instance()
        if app is None:
            return
        screen = None
        try:
            screen = window.screen()
        except Exception:
            screen = None
        if screen is None:
            parent = window.parentWidget()
            if parent is not None:
                try:
                    screen = parent.screen()
                except Exception:
                    screen = None
        if screen is None:
            try:
                screen = app.screenAt(window.frameGeometry().center())
            except Exception:
                screen = None
        if screen is None:
            screen = app.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        max_w = max(320, avail.width() - 2 * margin)
        max_h = max(240, avail.height() - 2 * margin)

        cur_min = window.minimumSize()
        mw, mh = min_size if min_size else (cur_min.width(), cur_min.height())
        mw = min(max(0, mw), max_w)
        mh = min(max(0, mh), max_h)
        if cur_min.width() > max_w or cur_min.height() > max_h:
            window.setMinimumSize(mw, mh)

        fraction = getattr(window, "_fit_fraction", None)
        max_pref = getattr(window, "_preferred_max", None)
        if fraction:
            pw = int(avail.width() * float(fraction))
            ph = int(avail.height() * float(fraction))
            if max_pref:
                pw = min(pw, int(max_pref[0]))
                ph = min(ph, int(max_pref[1]))
        elif preferred:
            pw, ph = preferred
        else:
            cur = window.size()
            pw, ph = cur.width(), cur.height()
            if pw <= 0 or ph <= 0:
                hint = window.sizeHint()
                pw, ph = hint.width(), hint.height()
        w = max(mw, min(int(pw), max_w))
        h = max(mh, min(int(ph), max_h))

        parent = window.parentWidget()
        if parent is not None and parent.isVisible():
            pg = parent.window().frameGeometry()
            x = pg.x() + (pg.width() - w) // 2
            y = pg.y() + (pg.height() - h) // 2
        else:
            x = avail.x() + (avail.width() - w) // 2
            y = avail.y() + (avail.height() - h) // 2
        x = max(avail.x(), min(x, avail.x() + avail.width() - w))
        y = max(avail.y(), min(y, avail.y() + avail.height() - h))
        window.resize(w, h)
        window.move(x, y)
    except Exception:
        pass


class KairosDialog(QDialog):
    """Base class for Kairos secondary windows.

    Adds native minimise/maximise/close title-bar buttons, a resize grip, and
    automatically fits/centres the window within the available screen area on
    first show (so large editors never overflow small monitors).
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._auto_fit_done = False
        self._apply_window_controls()

    def _apply_window_controls(self):
        try:
            flags = self.windowFlags()
            base = int(getattr(flags, "value", flags))
            base |= int(Qt.WindowMinMaxButtonsHint.value)
            base |= int(Qt.WindowCloseButtonHint.value)
            base |= int(Qt.WindowSystemMenuHint.value)
            base &= ~int(Qt.WindowContextHelpButtonHint.value)
            self.setWindowFlags(Qt.WindowFlags(base))
            self.setSizeGripEnabled(True)
        except Exception:
            pass

    def showEvent(self, event):
        if not self._auto_fit_done:
            self._auto_fit_done = True
            fit_window_to_screen(self)
        super().showEvent(event)


def _dialog_style() -> str:
    return f"""
        QDialog {{ background-color: {BG_DARK}; }}
        QLabel {{ color: {TEXT}; font-family: 'Segoe UI', sans-serif; }}
        QLineEdit, QTextEdit, QListWidget, QComboBox {{
            background-color: {BG_INPUT};
            color: {TEXT};
            border: 1px solid {BORDER};
            border-radius: 4px;
            padding: 6px;
            font-family: 'Consolas', monospace;
        }}
        QLineEdit:focus {{ border: 1px solid {GREEN}; }}
        QListWidget::item:selected {{ background-color: {GREEN_DIM}; color: {BG_DARK}; }}
        QPushButton {{
            background-color: {BG_BUTTON};
            color: {TEXT};
            border: 1px solid {BORDER};
            border-radius: 4px;
            padding: 6px 14px;
            font-family: 'Segoe UI', sans-serif;
        }}
        QPushButton:hover {{ background-color: {BG_BUTTON_HOVER}; }}
        QPushButton:pressed {{ background-color: {GREEN_DIM}; color: {BG_DARK}; }}
    """


