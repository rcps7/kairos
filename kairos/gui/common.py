import html
import math
import sys
import time
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
                               QHBoxLayout, QTextEdit, QTextBrowser, QPlainTextEdit,
                               QLineEdit, QPushButton, QListWidget, QSplitter,
                               QMenuBar, QStatusBar, QFileDialog, QCheckBox, QDialog,
                               QFormLayout, QListWidgetItem, QLabel, QDialogButtonBox,
                               QMessageBox, QToolBar, QGroupBox, QFrame, QGridLayout,
                               QComboBox, QTreeWidget, QTreeWidgetItem, QScrollArea,
                               QMenu, QTabWidget, QTableWidget, QProgressBar, QSpinBox,
                               QSlider)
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
# Kairos design tokens - refined graphite surfaces + restrained green accent
# ---------------------------------------------------------------------------
BG_DARK = "#0b0f14"        # application canvas
BG_PANEL = "#111820"       # panels / cards
BG_ELEVATED = "#16202b"    # raised surfaces / headers
BG_INPUT = "#0e151d"       # inputs / editors
BG_BUTTON = "#1b2734"      # secondary buttons
BG_BUTTON_HOVER = "#263646"
GREEN = "#3ddc84"          # brand accent
GREEN_DIM = "#2aa866"
TEXT = "#e6edf3"
TEXT_MUTED = "#8b98a5"
TEXT_GREY = TEXT_MUTED     # legacy alias
BORDER = "#26313d"
BORDER_STRONG = "#344354"
RED = "#f05252"
RED_DIM = "#c53b3b"
BLUE = "#58a6ff"
WARNING = "#e3b341"

# Spacing scale used across the redesigned UI.
SPACE_XS = 4
SPACE_SM = 8
SPACE_MD = 12
SPACE_LG = 16
SPACE_XL = 24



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


def app_stylesheet() -> str:
    """Shared professional dark desktop stylesheet for Kairos."""
    return f"""
        * {{
            font-family: 'Segoe UI', sans-serif;
            outline: none;
        }}
        QMainWindow, QDialog, QWidget#appRoot, QWidget#dialogRoot {{
            background-color: {BG_DARK};
            color: {TEXT};
        }}
        QWidget {{ color: {TEXT}; font-size: 9.5pt; }}
        QLabel {{ color: {TEXT}; background: transparent; }}
        QLabel[role="muted"] {{ color: {TEXT_MUTED}; }}
        QLabel[role="hint"] {{ color: {TEXT_MUTED}; font-size: 8.5pt; }}
        QLabel[role="sectionTitle"] {{
            color: {TEXT};
            font-size: 11pt;
            font-weight: 600;
        }}
        QLabel[role="eyebrow"] {{
            color: {GREEN};
            font-size: 8.5pt;
            font-weight: 700;
            letter-spacing: 2px;
        }}
        QLabel[role="error"] {{ color: {RED}; }}
        QLabel[role="status"] {{ color: {TEXT_MUTED}; }}

        QMenuBar {{
            background-color: {BG_PANEL};
            color: {TEXT};
            border-bottom: 1px solid {BORDER};
            padding: 2px 6px;
        }}
        QMenuBar::item {{
            padding: 6px 12px;
            background: transparent;
            border-radius: 5px;
        }}
        QMenuBar::item:selected {{ background-color: {BG_BUTTON_HOVER}; color: {GREEN}; }}
        QMenu {{
            background-color: {BG_ELEVATED};
            color: {TEXT};
            border: 1px solid {BORDER_STRONG};
            border-radius: 8px;
            padding: 6px;
        }}
        QMenu::item {{
            padding: 7px 24px 7px 12px;
            border-radius: 5px;
        }}
        QMenu::item:selected {{ background-color: {BG_BUTTON_HOVER}; color: {GREEN}; }}
        QMenu::separator {{ height: 1px; background: {BORDER}; margin: 5px 8px; }}

        QToolBar {{
            background-color: {BG_PANEL};
            border-bottom: 1px solid {BORDER};
            spacing: 6px;
            padding: 6px 10px;
        }}
        QToolBar QToolButton {{
            background: transparent;
            color: {TEXT_MUTED};
            border: 1px solid transparent;
            border-radius: 6px;
            padding: 6px 10px;
        }}
        QToolBar QToolButton:hover {{
            background-color: {BG_BUTTON_HOVER};
            color: {TEXT};
        }}
        QToolBar QToolButton:checked {{
            background-color: {GREEN_DIM};
            color: {BG_DARK};
        }}
        QStatusBar {{
            background-color: {BG_PANEL};
            color: {TEXT_MUTED};
            border-top: 1px solid {BORDER};
            padding: 2px 8px;
        }}
        QStatusBar::item {{ border: none; }}

        QLineEdit, QTextEdit, QPlainTextEdit, QTextBrowser, QComboBox,
        QSpinBox, QTableWidget, QTreeWidget, QListWidget {{
            background-color: {BG_INPUT};
            color: {TEXT};
            border: 1px solid {BORDER};
            border-radius: 7px;
            padding: 7px 9px;
            selection-background-color: {GREEN_DIM};
            selection-color: {BG_DARK};
        }}
        QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus,
        QComboBox:focus, QSpinBox:focus, QListWidget:focus, QTreeWidget:focus {{
            border: 1px solid {GREEN};
        }}
        QLineEdit:disabled, QTextEdit:disabled, QPlainTextEdit:disabled,
        QComboBox:disabled, QPushButton:disabled {{
            color: {TEXT_MUTED};
            background-color: {BG_PANEL};
            border-color: {BORDER};
        }}
        QTextEdit, QPlainTextEdit, QTextBrowser {{
            font-family: 'Consolas', 'Cascadia Mono', monospace;
            padding: 8px;
        }}
        QComboBox {{
            padding-right: 26px;
            min-height: 20px;
        }}
        QComboBox::drop-down {{
            border: none;
            width: 24px;
        }}
        QComboBox QAbstractItemView {{
            background-color: {BG_ELEVATED};
            color: {TEXT};
            border: 1px solid {BORDER_STRONG};
            selection-background-color: {BG_BUTTON_HOVER};
            selection-color: {GREEN};
            outline: none;
            padding: 4px;
        }}
        QListWidget, QTreeWidget, QTableWidget {{
            background-color: {BG_PANEL};
            padding: 4px;
            outline: none;
        }}
        QListWidget::item, QTreeWidget::item {{
            padding: 7px 8px;
            border-radius: 5px;
        }}
        QListWidget::item:hover, QTreeWidget::item:hover {{
            background-color: {BG_BUTTON_HOVER};
        }}
        QListWidget::item:selected, QTreeWidget::item:selected {{
            background-color: {GREEN_DIM};
            color: {BG_DARK};
        }}
        QHeaderView::section {{
            background-color: {BG_ELEVATED};
            color: {TEXT_MUTED};
            border: none;
            border-right: 1px solid {BORDER};
            border-bottom: 1px solid {BORDER};
            padding: 6px 8px;
            font-weight: 600;
        }}

        QPushButton, QToolButton {{
            background-color: {BG_BUTTON};
            color: {TEXT};
            border: 1px solid {BORDER};
            border-radius: 7px;
            padding: 7px 14px;
            min-height: 18px;
            font-family: 'Segoe UI', sans-serif;
        }}
        QPushButton:hover, QToolButton:hover {{
            background-color: {BG_BUTTON_HOVER};
            border-color: {BORDER_STRONG};
            color: {TEXT};
        }}
        QPushButton:pressed, QToolButton:pressed {{
            background-color: {GREEN_DIM};
            color: {BG_DARK};
        }}
        QPushButton:focus, QToolButton:focus {{
            border: 1px solid {GREEN};
        }}
        QPushButton:checked, QToolButton:checked {{
            background-color: {GREEN_DIM};
            color: {BG_DARK};
            border-color: {GREEN};
            font-weight: 600;
        }}
        QPushButton[variant="primary"], QToolButton[variant="primary"] {{
            background-color: {GREEN_DIM};
            color: {BG_DARK};
            border: 1px solid {GREEN};
            font-weight: 700;
        }}
        QPushButton[variant="primary"]:hover, QToolButton[variant="primary"]:hover {{
            background-color: {GREEN};
            color: {BG_DARK};
        }}
        QPushButton[variant="danger"] {{
            background-color: {RED_DIM};
            color: white;
            border: 1px solid {RED};
            font-weight: 600;
        }}
        QPushButton[variant="danger"]:hover {{
            background-color: {RED};
            color: white;
        }}
        QPushButton[variant="ghost"], QToolButton[variant="ghost"] {{
            background-color: transparent;
            border: 1px solid transparent;
            color: {TEXT_MUTED};
            padding: 6px 10px;
        }}
        QPushButton[variant="ghost"]:hover, QToolButton[variant="ghost"]:hover {{
            background-color: {BG_BUTTON_HOVER};
            color: {TEXT};
        }}

        QCheckBox, QRadioButton {{
            color: {TEXT};
            spacing: 8px;
            background: transparent;
        }}
        QCheckBox::indicator, QRadioButton::indicator {{
            width: 16px;
            height: 16px;
        }}
        QCheckBox::indicator {{
            border: 1px solid {BORDER_STRONG};
            border-radius: 4px;
            background-color: {BG_INPUT};
        }}
        QCheckBox::indicator:checked {{
            background-color: {GREEN_DIM};
            border-color: {GREEN};
        }}
        QCheckBox::indicator:hover {{ border-color: {GREEN_DIM}; }}

        QGroupBox {{
            background-color: {BG_PANEL};
            border: 1px solid {BORDER};
            border-radius: 9px;
            margin-top: 14px;
            padding: 14px 12px 12px 12px;
            color: {GREEN};
            font-weight: 600;
            font-family: 'Segoe UI', sans-serif;
        }}
        QGroupBox::title {{
            subcontrol-origin: margin;
            subcontrol-position: top left;
            left: 12px;
            padding: 0 5px;
            color: {GREEN};
            background-color: {BG_PANEL};
        }}

        QTabWidget::pane {{
            border: 1px solid {BORDER};
            border-radius: 8px;
            background-color: {BG_PANEL};
            top: -1px;
        }}
        QTabBar::tab {{
            background-color: transparent;
            color: {TEXT_MUTED};
            border: 1px solid transparent;
            border-bottom: none;
            padding: 8px 16px;
            margin-right: 4px;
            border-top-left-radius: 7px;
            border-top-right-radius: 7px;
        }}
        QTabBar::tab:hover {{ color: {TEXT}; background-color: {BG_BUTTON_HOVER}; }}
        QTabBar::tab:selected {{
            background-color: {BG_PANEL};
            color: {GREEN};
            border-color: {BORDER};
            font-weight: 600;
        }}

        QScrollArea {{ background: transparent; border: none; }}
        QScrollBar:vertical, QScrollBar:horizontal {{
            background: transparent;
            width: 10px;
            height: 10px;
            margin: 2px;
        }}
        QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
            background: {BORDER_STRONG};
            border-radius: 4px;
            min-height: 30px;
            min-width: 30px;
        }}
        QScrollBar::handle:hover {{ background: {TEXT_MUTED}; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
        QToolTip {{
            background-color: {BG_ELEVATED};
            color: {TEXT};
            border: 1px solid {BORDER_STRONG};
            padding: 5px 7px;
        }}
        QProgressBar {{
            background-color: {BG_INPUT};
            border: 1px solid {BORDER};
            border-radius: 6px;
            text-align: center;
            color: {TEXT};
        }}
        QProgressBar::chunk {{ background-color: {GREEN_DIM}; border-radius: 5px; }}
    """


def _dialog_style() -> str:
    """Stylesheet applied to secondary dialogs (shared design system)."""
    return app_stylesheet() + f"""
        QDialog {{ background-color: {BG_DARK}; }}
        QPushButton {{ min-width: 72px; }}
    """


def style_button(button, variant: str = "secondary"):
    """Apply a semantic style variant to a button."""
    button.setProperty("variant", variant)
    try:
        button.style().unpolish(button)
        button.style().polish(button)
    except Exception:
        pass
    return button


def make_section_title(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setProperty("role", "sectionTitle")
    return lbl


def make_hint(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setProperty("role", "hint")
    lbl.setWordWrap(True)
    return lbl


def make_divider() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.HLine)
    line.setFixedHeight(1)
    line.setStyleSheet(f"background-color: {BORDER}; border: none;")
    return line


class ChatComposer(QPlainTextEdit):
    """Multiline chat input with Enter-to-send and Shift+Enter newline."""

    returnPressed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setPlaceholderText(
            "Write a message\u2026  (Enter to send, Shift+Enter for a new line)")
        self.setTabChangesFocus(True)
        self.setMinimumHeight(54)
        self.setMaximumHeight(150)
        self.document().contentsChanged.connect(self._adjust_height)
        self._adjust_height()

    def _adjust_height(self):
        try:
            doc_h = self.document().size().height()
            h = int(max(54, min(150, doc_h + 22)))
            if self.height() != h:
                self.setFixedHeight(h)
        except Exception:
            pass

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not (
                event.modifiers() & Qt.ShiftModifier):
            self.returnPressed.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    # QLineEdit-compatible helpers used by the rest of the GUI.
    def text(self) -> str:
        return self.toPlainText()

    def setText(self, value: str):
        self.setPlainText(str(value or ""))
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.setTextCursor(cursor)

    def setCursorPosition(self, _pos: int):
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.setTextCursor(cursor)


