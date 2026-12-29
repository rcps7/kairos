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
                               QScrollArea, QMenu, QTabWidget, QToolButton, QListView)
from PySide6.QtCore import Qt, Signal, QThread, QSize, QTimer, QBuffer, QByteArray, QIODevice, QObject
from PySide6.QtGui import QAction, QFont, QColor, QPalette, QIcon, QTextCursor, QPixmap

try:
    from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QVideoSink
    _MULTIMEDIA = True
except Exception:
    _MULTIMEDIA = False

from kairos.gui.voice_widgets import VoiceWorker, SpeakWorker, VoiceMeter, MoodIndicator
from kairos.characters_presets import ALL_CAPABILITIES, CAPABILITY_LABELS
from kairos.jobs import Job, JobQueue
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
from .widgets import *  # noqa
from .widgets import _format_response  # noqa
from .workers import *  # noqa
from .dialogs import *  # noqa

class KairosGUI(QMainWindow):
    sig_collab_incoming = Signal(object)
    sig_collab_connected = Signal(object)
    sig_collab_chat = Signal(object, str)
    sig_collab_event = Signal(str)
    sig_collab_file_offer = Signal(object, object)
    sig_collab_file_done = Signal(object, object)
    sig_collab_llm_task = Signal(object, object)
    sig_collab_video = Signal(bytes)

    # FIFO job-queue events (emitted from worker threads, delivered on the GUI thread)
    sig_job_start = Signal(str)
    sig_job_chunk = Signal(str, str)
    sig_job_progress = Signal(str, str)
    sig_job_done = Signal(str, object)
    sig_job_error = Signal(str, str)
    sig_job_cancel = Signal(str)

    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        self._deep_timer = None
        self._thinking_elapsed = 0
        self.collab_windows = {}
        self.jobs = JobQueue(getattr(engine, "job_store", None))
        try:
            engine.ui_jobs = self.jobs
        except Exception:
            pass
        self._job_meta = {}
        self._job_seq = 0
        try:
            self._invoker = _MainThreadInvoker()
            engine.main_thread_caller = self._invoker
        except Exception:
            self._invoker = None
        self.sig_collab_incoming.connect(self._on_collab_incoming)
        self.sig_collab_connected.connect(self._on_collab_connected)
        self.sig_collab_chat.connect(self._on_collab_chat)
        self.sig_collab_event.connect(lambda t: self.statusBar().showMessage(t, 5000))
        self.setWindowTitle("KAIROS  -  Self-Evolving AI Agent")
        self.resize(1280, 800)
        self.setMinimumSize(960, 600)
        self.apply_stylesheet()
        self.init_ui()
        self._wire_collaboration()
        self._restore_conversation()
        try:
            fit_window_to_screen(self, preferred=(1280, 800))
        except Exception:
            pass

    def _wire_collaboration(self):
        # Job-queue signals must be connected regardless of collaboration.
        self.sig_job_start.connect(self._on_job_start)
        self.sig_job_chunk.connect(self._on_job_chunk)
        self.sig_job_progress.connect(self._on_job_progress)
        self.sig_job_done.connect(self._on_job_done)
        self.sig_job_error.connect(self._on_job_error)
        self.sig_job_cancel.connect(self._on_job_cancel)
        collab = getattr(self.engine, "collab", None)
        if not collab:
            return
        self.engine.on_collab_incoming = lambda req: self.sig_collab_incoming.emit(req)
        self.engine.on_collab_connected = lambda s: self.sig_collab_connected.emit(s)
        self.engine.on_collab_chat = lambda s, t: self.sig_collab_chat.emit(s, t)
        self.engine.on_collab_event = lambda t: self.sig_collab_event.emit(t)
        self.engine.on_collab_file_offer = lambda s, o: self.sig_collab_file_offer.emit(s, o)
        self.engine.on_collab_file_done = lambda s, i: self.sig_collab_file_done.emit(s, i)
        self.sig_collab_file_offer.connect(self._on_collab_file_offer)
        self.sig_collab_file_done.connect(self._on_collab_file_done)
        self.engine.on_collab_llm_task = lambda s, t: self.sig_collab_llm_task.emit(s, t)
        self.engine.on_collab_video = lambda s, d: self.sig_collab_video.emit(d)
        self.sig_collab_llm_task.connect(self._on_collab_llm_task)
        self.sig_collab_video.connect(self._on_collab_video)

    def _on_collab_incoming(self, req):
        dlg = IncomingRequestDialog(req, self)
        dlg.exec()
        self.engine.collab.resolve_incoming(req.id, dlg.accepted)

    def _on_collab_connected(self, sess):
        self._append_bubble(
            "Collaboration",
            f"Connected to {sess.remote_label or sess.remote_fp[:12]} "
            f"(FP {sess.remote_fp[:16]}…).",
            "system", GREEN,
        )
        win = CollaborationWindow(self.engine, sess, self)
        self.collab_windows[sess.remote_fp] = win
        win.show()

    def _on_collab_chat(self, sess, text):
        win = self.collab_windows.get(sess.remote_fp)
        if not win:
            win = CollaborationWindow(self.engine, sess, self)
            self.collab_windows[sess.remote_fp] = win
            win.show()
        win.append_peer(text)

    def _on_collab_file_offer(self, sess, offer):
        size = offer.get("size", 0)
        resp = QMessageBox.question(
            self, "Incoming File",
            f"{html.escape(offer.get('name', 'file'))} ({size} bytes) from "
            f"{sess.remote_label or sess.remote_fp[:12]}.\n\n"
            "Accept and save it to the quarantine folder?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        try:
            self.engine.collab.resolve_file(offer["transfer_id"], resp == QMessageBox.Yes)
        except Exception:
            pass

    def _on_collab_file_done(self, sess, info):
        ok = info.get("ok")
        if ok:
            msg = f"File received: {info.get('name')} saved to {info.get('path')}"
        else:
            msg = f"File transfer failed verification: {info.get('name')}"
        self._append_bubble("Collaboration", msg, "system", GREEN if ok else RED)

    def open_send_file_dialog(self):
        collab = getattr(self.engine, "collab", None)
        if not collab:
            QMessageBox.information(self, "Kairos", "Collaboration is not enabled.")
            return
        sessions = collab.sessions()
        if not sessions:
            QMessageBox.information(self, "Kairos", "Not connected to any peer.")
            return
        SendFileDialog(self.engine, sessions, self).exec()

    def _on_collab_llm_task(self, sess, task):
        resp = QMessageBox.question(
            self, "Remote LLM Request",
            f"{sess.remote_label or sess.remote_fp[:12]} asks your Kairos to answer:\n\n"
            f"{html.escape((task.get('prompt') or '')[:800])}\n\n"
            "Allow? This uses your own LLM provider.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        try:
            self.engine.collab.resolve_llm(task["task_id"], resp == QMessageBox.Yes)
        except Exception:
            pass

    def _on_collab_video(self, data):
        for w in self.collab_windows.values():
            try:
                w.sig_remote_video.emit(data)
            except Exception:
                pass

    def open_federated_dialog(self):
        collab = getattr(self.engine, "collab", None)
        if not collab:
            QMessageBox.information(self, "Kairos", "Collaboration is not enabled.")
            return
        sessions = collab.sessions()
        if not sessions:
            QMessageBox.information(self, "Kairos", "Not connected to any peer.")
            return
        FederatedDialog(self.engine, sessions, self).exec()

    def open_discover_dialog(self):
        if not getattr(self.engine, "collab", None):
            QMessageBox.information(self, "Kairos", "Collaboration is not enabled.")
            return
        DiscoverDialog(self.engine, self).exec()

    def open_agent_settings(self):
        AgentSettingsDialog(self.engine, self).exec()
        from kairos.config import load_config
        self.engine.config = load_config()
        self.refresh_status_bar()

    def open_usage_dialog(self):
        UsageTracesDialog(self.engine, self).exec()

    def open_mission_control(self):
        try:
            MissionControlDialog(self.engine, jobs=self.jobs, parent=self).exec()
        except Exception as e:
            QMessageBox.warning(self, "Mission Control", str(e))

    def open_workflow_dialog(self):
        try:
            WorkflowDialog(self.engine, self).exec()
        except Exception as e:
            QMessageBox.warning(self, "Workflows", str(e))

    def open_plans_dialog(self):
        PlansDialog(self.engine, self).exec()

    def open_my_callsign_dialog(self):
        if not getattr(self.engine, "collab", None):
            QMessageBox.information(self, "Kairos", "Collaboration is not enabled.")
            return
        MyCallSignDialog(self.engine, self).exec()

    def open_connect_dialog(self):
        if not getattr(self.engine, "collab", None):
            QMessageBox.information(self, "Kairos", "Collaboration is not enabled.")
            return
        ConnectDialog(self.engine, self).exec()

    # ------------------------------------------------------------------
    # Stylesheet
    # ------------------------------------------------------------------
    def apply_stylesheet(self):
        self.setStyleSheet(f"""
            QMainWindow {{ background-color: {BG_DARK}; }}
            QWidget {{ background-color: {BG_DARK}; color: {TEXT}; }}
            QMenuBar {{
                background-color: {BG_PANEL};
                color: {TEXT};
                border-bottom: 1px solid {BORDER};
                font-family: 'Segoe UI', sans-serif;
            }}
            QMenuBar::item {{ padding: 6px 14px; background: transparent; }}
            QMenuBar::item:selected {{ background-color: {BG_BUTTON_HOVER}; color: {GREEN}; }}
            QMenu {{
                background-color: {BG_PANEL};
                color: {TEXT};
                border: 1px solid {BORDER};
            }}
            QMenu::item {{ padding: 6px 24px; }}
            QMenu::item:selected {{ background-color: {BG_BUTTON_HOVER}; color: {GREEN}; }}
            QToolBar {{
                background-color: {BG_PANEL};
                border-bottom: 1px solid {BORDER};
                spacing: 6px;
                padding: 4px;
            }}
            QStatusBar {{ background-color: {BG_PANEL}; color: {TEXT_GREY}; border-top: 1px solid {BORDER}; }}
            QSplitter::handle {{ background-color: {BORDER}; width: 1px; }}
            QTextEdit, QListWidget {{
                background-color: {BG_PANEL};
                border: 1px solid {BORDER};
                border-radius: 6px;
                color: {TEXT};
                font-family: 'Consolas', monospace;
            }}
            QTextEdit:focus, QListWidget:focus {{ border: 1px solid {GREEN}; }}
            QLineEdit {{
                background-color: {BG_INPUT};
                color: {GREEN};
                border: 1px solid {BORDER};
                border-radius: 6px;
                padding: 8px 10px;
                font-family: 'Consolas', monospace;
            }}
            QLineEdit:focus {{ border: 1px solid {GREEN}; }}
            QPushButton {{
                background-color: {BG_BUTTON};
                color: {TEXT};
                border: 1px solid {BORDER};
                border-radius: 5px;
                padding: 7px 16px;
                font-family: 'Segoe UI', sans-serif;
            }}
            QPushButton:hover {{ background-color: {BG_BUTTON_HOVER}; color: {GREEN}; }}
            QPushButton:pressed {{ background-color: {GREEN_DIM}; color: {BG_DARK}; }}
            QListWidget::item {{ padding: 8px; border-radius: 4px; }}
            QListWidget::item:hover {{ background-color: {BG_BUTTON_HOVER}; }}
            QListWidget::item:selected {{
                background-color: {GREEN_DIM};
                color: {BG_DARK};
            }}
            QGroupBox {{
                border: 1px solid {BORDER};
                border-radius: 6px;
                margin-top: 10px;
                color: {GREEN};
                font-weight: bold;
                font-family: 'Segoe UI', sans-serif;
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 4px;
            }}
        """)

    # ------------------------------------------------------------------
    # Main UI
    # ------------------------------------------------------------------
    def init_ui(self):
        self._build_menu_bar()
        self._build_toolbar()
        self._build_status_bar()

        splitter = QSplitter(Qt.Horizontal)

        # A single compact tool rail + a wide console. Quick actions and system
        # status live in the console header, so the old third column is gone.
        splitter.addWidget(self._build_left_panel())
        splitter.addWidget(self._build_chat_panel())

        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([250, 1030])

        self.setCentralWidget(splitter)

        self._apply_character_capabilities()
        self.refresh_status_bar()

        # Notify when proposed knowledge awaits approval.
        self._last_pending = 0
        self.pending_timer = QTimer(self)
        self.pending_timer.timeout.connect(self._check_pending_knowledge)
        self.pending_timer.start(6000)
        QTimer.singleShot(2500, self._check_pending_knowledge)

        self.mobile_timer = QTimer(self)
        self.mobile_timer.timeout.connect(self.refresh_mobile_status)
        self.mobile_timer.start(5000)
        QTimer.singleShot(1200, self.refresh_mobile_status)

        self.selfheal_timer = QTimer(self)
        self.selfheal_timer.timeout.connect(self._maybe_self_heal)
        self.selfheal_timer.start(60000)

        # Check for updates (at most once per day).
        QTimer.singleShot(1500, self.maybe_auto_check_updates)
        # Refresh the provider's model list in the background (best effort).
        QTimer.singleShot(3500, self.auto_refresh_models)

    # ------------------------------------------------------------------
    # Menu bar
    # ------------------------------------------------------------------
    def _build_menu_bar(self):
        menubar = self.menuBar()

        file_menu = menubar.addMenu("&File")
        file_menu.addAction("New Session", self.new_session, "Ctrl+N")
        file_menu.addAction("Forget This Session\u2026", self.forget_session)
        file_menu.addSeparator()
        file_menu.addAction("Exit", self.close, "Alt+F4")
        kill_action = QAction("Kill Switch (Emergency)", self)
        kill_action.triggered.connect(self.emergency_kill)
        file_menu.addSeparator()
        file_menu.addAction(kill_action)

        edit_menu = menubar.addMenu("&Edit")
        edit_menu.addAction("LLM Providers", self.open_provider_dialog)
        edit_menu.addAction("Storage Settings", self.open_storage_dialog)
        edit_menu.addAction("Email Settings", self.open_email_dialog)
        edit_menu.addAction("Telegram Settings\u2026", self.open_telegram_dialog)
        edit_menu.addAction("MiroFish Settings", self.open_mirofish_dialog)
        edit_menu.addSeparator()
        edit_menu.addAction("Peripheral Control", self.open_peripheral_dialog)
        self._peripheral_action = edit_menu.actions()[-1]
        edit_menu.addAction("Retention (Delete Expired)", self.open_retention_dialog)
        edit_menu.addSeparator()
        self._skills_action = edit_menu.addAction("Skills", self.open_skill_dialog)
        edit_menu.addAction("Agent Character\u2026", self.open_character_dialog)
        edit_menu.addAction("Knowledge Graph\u2026", self.open_graph_dialog)
        edit_menu.addAction("Pending Knowledge\u2026", self.open_pending_dialog)
        edit_menu.addSeparator()
        self._git_action = edit_menu.addAction("Git & Version Control\u2026", self.open_git_dialog)
        self._webhook_action = edit_menu.addAction("Webhook\u2026", self.open_webhook_dialog)
        self._mobile_action = edit_menu.addAction("Mobile & Remote\u2026",
                                                  self.open_mobile_remote_dialog)

        tools_menu = menubar.addMenu("&Tools")
        tools_menu.addAction("Predictive Engine", self.open_predict_dialog)
        self._designer_action = tools_menu.addAction("Browser Agent\u2026",
                                                     self.open_designer_dialog)
        tools_menu.addAction("Drawings & Design\u2026", self.open_artifacts_dialog)

        collab_menu = menubar.addMenu("&Collaborate")
        collab_menu.addAction("My Call Sign\u2026", self.open_my_callsign_dialog)
        collab_menu.addAction("Connect to Peer\u2026", self.open_connect_dialog)
        collab_menu.addAction("Send File to Peer\u2026", self.open_send_file_dialog)
        collab_menu.addAction("Ask Peer's LLM\u2026", self.open_federated_dialog)
        collab_menu.addAction("Discover Peers\u2026", self.open_discover_dialog)

        agent_menu = menubar.addMenu("&Agent")
        agent_menu.addAction("Settings\u2026", self.open_agent_settings)
        agent_menu.addAction("Usage & Traces\u2026", self.open_usage_dialog)
        agent_menu.addAction("Plans & Tasks\u2026", self.open_plans_dialog)
        agent_menu.addAction("Mission Control\u2026", self.open_mission_control)
        agent_menu.addAction("Workflows & Proactivity\u2026", self.open_workflow_dialog)

        view_menu = menubar.addMenu("&View")
        view_menu.addAction("Self-Repair\u2026", self.open_self_heal_dialog)
        view_menu.addAction("Self-Reflect", self.run_reflection)
        view_menu.addAction("Show Lessons", self.show_lessons)
        view_menu.addSeparator()
        view_menu.addAction("Refresh Status", self.refresh_status_bar)

        window_menu = menubar.addMenu("&Window")
        window_menu.addAction("Minimize", self.showMinimized)
        window_menu.addAction("Maximize", self._toggle_maximize)

        help_menu = menubar.addMenu("&Help")
        help_menu.addAction("About Kairos", self.show_about)

        # --- Top-right update button ---
        self.update_btn = QPushButton("Check for updates")
        self.update_btn.setCursor(Qt.PointingHandCursor)
        self.update_btn.setStyleSheet(
            f"QPushButton {{ background-color: {BG_BUTTON}; color: {TEXT}; "
            f"border: 1px solid {BORDER}; border-radius: 4px; padding: 3px 10px; margin-right: 6px; }}"
            f"QPushButton:hover {{ background-color: {BG_BUTTON_HOVER}; color: {GREEN}; }}"
        )
        self.update_btn.clicked.connect(self.on_update_button)
        self._update_info = None

    # ------------------------------------------------------------------
    # Update checker
    # ------------------------------------------------------------------
    def maybe_auto_check_updates(self):
        """Check for updates at most once per day."""
        try:
            last = float(self.engine.config.get("update", {}).get("last_check", 0))
        except Exception:
            last = 0
        if time.time() - last >= 86400:
            self._check_updates(silent=True)

    def on_update_button(self):
        info = self._update_info
        if info and info.get("update_available"):
            self._confirm_and_install(info)
        else:
            self._check_updates(silent=False)

    def _check_updates(self, silent=True):
        self._update_silent = silent
        self.update_btn.setText("Checking...")
        self.update_btn.setEnabled(False)
        self._update_worker = UpdateCheckWorker()
        self._update_worker.result.connect(self._on_update_result)
        self._update_worker.start()

    def _on_update_result(self, info: dict):
        self.update_btn.setEnabled(True)
        self._update_info = info

        # Record the check time (merge-safe: never clobber providers/settings)
        try:
            self.engine.config = _merge_save(
                lambda c: c.setdefault("update", {}).__setitem__("last_check", time.time())
            )
        except Exception:
            pass

        if info.get("error"):
            self.update_btn.setText("Check for updates")
            if not self._update_silent:
                QMessageBox.information(self, "Updates", f"Could not check for updates:\n{info['error']}")
            return

        if info.get("update_available"):
            self.update_btn.setText("⬆ Update available")
            self.update_btn.setStyleSheet(
                f"QPushButton {{ background-color: {GREEN_DIM}; color: {BG_DARK}; font-weight: bold; "
                f"border: 1px solid {GREEN}; border-radius: 4px; padding: 3px 10px; margin-right: 6px; }}"
            )
        else:
            self.update_btn.setText("✓ Up to date")
            self.update_btn.setStyleSheet(
                f"QPushButton {{ background-color: {BG_BUTTON}; color: {TEXT_GREY}; "
                f"border: 1px solid {BORDER}; border-radius: 4px; padding: 3px 10px; margin-right: 6px; }}"
            )

    def _confirm_and_install(self, info):
        msg = (
            f"A new version of Kairos is available.\n\n"
            f"Installed: {info.get('local_version')}\n"
            f"New: {info.get('latest_version')}\n\n"
        )
        if info.get("notes"):
            msg += f"Release notes:\n{info['notes'][:800]}\n\n"
        msg += "Install now? Kairos will close, update itself, and restart."
        if QMessageBox.question(self, "Install Update", msg,
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
            return
        self._install_update(info)

    def _install_update(self, info):
        url = info.get("download_url")
        if not url:
            QMessageBox.warning(self, "Update", "No download is available for this release.")
            return
        self.update_btn.setText("Downloading...")
        self.update_btn.setEnabled(False)
        self._dl_worker = UpdateDownloadWorker(url, info.get("asset_digest"),
                                               info.get("signature_url"))
        self._dl_worker.done.connect(self._on_update_downloaded)
        self._dl_worker.failed.connect(self._on_update_failed)
        self._dl_worker.start()

    def _on_update_downloaded(self, update_root):
        try:
            bat = updater.create_updater_batch(update_root)
            updater.launch_updater(bat)
        except Exception as e:
            QMessageBox.warning(self, "Update", f"Failed to start the updater:\n{e}")
            self.update_btn.setEnabled(True)
            self.update_btn.setText("⬆ Update available")
            return
        # Hand over to the updater batch and exit.
        from PySide6.QtWidgets import QApplication as _QApp
        _QApp.quit()

    def _on_update_failed(self, msg):
        QMessageBox.warning(self, "Update", f"Download failed:\n{msg}")
        self.update_btn.setEnabled(True)
        self.update_btn.setText("⬆ Update available")

    # ------------------------------------------------------------------
    # Toolbar
    # ------------------------------------------------------------------
    def _build_toolbar(self):
        toolbar = QToolBar("Main")
        toolbar.setIconSize(QSize(18, 18))
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        actions = [
            ("Search", "web_search", self._tool_search),
            ("Learn URL", "learn_web", self._tool_learn),
            ("Download", "download_media", self._tool_download),
            ("Predict", "predict", self.open_predict_dialog),
            ("Skills", "skills_manage", self.open_skill_dialog),
            ("Providers", None, self.open_provider_dialog),
            ("Peripherals", "peripherals", self.open_peripheral_dialog),
            ("Character", None, self.open_character_dialog),
            ("Graph", None, self.open_graph_dialog),
            ("Browser Agent", None, self.open_designer_dialog),
            ("Self-Reflect", None, self.run_reflection),
        ]
        self._toolbar_buttons = {}
        for label, capability, handler in actions:
            btn = QPushButton(label)
            btn.clicked.connect(handler)
            toolbar.addWidget(btn)
            self._toolbar_buttons[label] = (btn, capability)

    # ------------------------------------------------------------------
    # Panels
    # ------------------------------------------------------------------
    def _build_left_panel(self):
        panel = QWidget()
        panel.setFixedWidth(250)
        panel.setStyleSheet(
            f"QWidget {{ background-color: {BG_PANEL}; }}"
            f"QLabel#panelTitle {{ color: {GREEN}; font-family: 'Segoe UI', sans-serif; "
            f"font-size: 10pt; font-weight: 600; letter-spacing: 2px; }}"
            f"QLabel#panelHint {{ color: {TEXT_GREY}; font-family: 'Segoe UI', sans-serif; "
            f"font-size: 8.5pt; }}"
            f"QListWidget {{ background: transparent; border: none; outline: none; }}"
            f"QListWidget::item {{ background-color: {BG_BUTTON}; color: {TEXT}; "
            f"border: 1px solid {BORDER}; border-radius: 7px; padding: 6px 3px; "
            f"font-family: 'Segoe UI', sans-serif; font-size: 8.5pt; }}"
            f"QListWidget::item:hover {{ background-color: {BG_BUTTON_HOVER}; "
            f"border-color: {GREEN_DIM}; color: {GREEN}; }}"
            f"QListWidget::item:selected {{ background-color: {GREEN_DIM}; "
            f"color: {BG_DARK}; border-color: {GREEN}; }}")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        title = QLabel("SKILL TOOLS")
        title.setObjectName("panelTitle")
        layout.addWidget(title)
        subtitle = QLabel("Choose a tool or skill")
        subtitle.setObjectName("panelHint")
        layout.addWidget(subtitle)

        self.skills_list = QListWidget()
        self.skills_list.setViewMode(QListView.IconMode)
        self.skills_list.setFlow(QListView.LeftToRight)
        self.skills_list.setWrapping(True)
        self.skills_list.setResizeMode(QListView.Adjust)
        self.skills_list.setMovement(QListView.Static)
        self.skills_list.setSpacing(3)
        self.skills_list.setUniformItemSizes(True)
        self.skills_list.setGridSize(QSize(100, 44))
        self.skills_list.setMinimumHeight(236)
        self.skills_list.setMaximumHeight(268)
        self.skills_list.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.skills_list.addItems([
            "Web Search",
            "Learn From Page",
            "Email",
            "Downloads",
            "Peripheral Control",
            "Predictive Engine",
            "Browser Agent",
            "Self-Reflect",
            "Create / View Skills",
        ])
        for i in range(self.skills_list.count()):
            item = self.skills_list.item(i)
            item.setSizeHint(QSize(100, 40))
            item.setTextAlignment(Qt.AlignCenter)
        self.skills_list.itemClicked.connect(self._on_skill_clicked)
        self.skills_list.setToolTip("Tools available to the active character")
        layout.addWidget(self.skills_list)
        self._left_cap_map = {
            "Web Search": "web_search",
            "Learn From Page": "learn_web",
            "Email": "email_read",
            "Downloads": "download_media",
            "Peripheral Control": "peripherals",
            "Predictive Engine": "predict",
            "Browser Agent": None,
            "Self-Reflect": None,
            "Create / View Skills": "skills_manage",
        }

        # --- Custom skills as clickable buttons ---
        custom_title = QLabel("MY SKILLS")
        custom_title.setObjectName("panelTitle")
        layout.addWidget(custom_title)

        self.custom_skills_container = QWidget()
        self.custom_skills_layout = QVBoxLayout(self.custom_skills_container)
        self.custom_skills_layout.setContentsMargins(0, 0, 0, 0)
        self.custom_skills_layout.setSpacing(4)

        self.custom_skills_scroll = QScrollArea()
        self.custom_skills_scroll.setWidgetResizable(True)
        self.custom_skills_scroll.setWidget(self.custom_skills_container)
        self.custom_skills_scroll.setFrameShape(QFrame.NoFrame)
        layout.addWidget(self.custom_skills_scroll, 1)

        layout.addStretch()
        self.refresh_skill_buttons()
        return panel

    def refresh_skill_buttons(self):
        """Rebuild the clickable buttons for user-created skills."""
        while self.custom_skills_layout.count():
            item = self.custom_skills_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        skills = self.engine.list_skills()
        if not skills:
            lbl = QLabel("No custom skills yet.\nUse 'Create / View Skills'.")
            lbl.setStyleSheet(f"color: {TEXT_GREY}; font-family: 'Segoe UI', sans-serif;")
            lbl.setWordWrap(True)
            self.custom_skills_layout.addWidget(lbl)
            return

        for skill in skills:
            name = skill["name"]
            try:
                ok = self.engine.can("skills_run") and self.engine.characters.allows_skill(name)
            except Exception:
                ok = True
            btn = QPushButton(name)
            btn.setToolTip(skill.get("description", name) if ok else "Not available for the active character")
            btn.setEnabled(ok)
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {BG_BUTTON}; color: {TEXT}; "
                f"border: 1px solid {BORDER}; border-radius: 4px; padding: 6px 8px; "
                f"text-align: left; font-family: 'Segoe UI', sans-serif; }}"
                f"QPushButton:hover {{ background-color: {BG_BUTTON_HOVER}; color: {GREEN}; }}"
                f"QPushButton:pressed {{ background-color: {GREEN_DIM}; color: {BG_DARK}; }}"
                f"QPushButton:disabled {{ color: {TEXT_GREY}; }}"
            )
            btn.clicked.connect(lambda checked=False, n=name: self._run_skill_button(n))
            btn.setContextMenuPolicy(Qt.CustomContextMenu)
            btn.customContextMenuRequested.connect(
                lambda pos, n=name: self._skill_button_menu(n, pos)
            )
            self.custom_skills_layout.addWidget(btn)

    def _skill_button_menu(self, name, pos):
        menu = QMenu(self)
        run_action = menu.addAction("Run")
        edit_action = menu.addAction("Edit Code")
        delete_action = menu.addAction("Delete")
        action = menu.exec(self.custom_skills_container.mapToGlobal(pos))
        if action == run_action:
            self._run_skill_button(name)
        elif action == edit_action:
            self.open_skill_dialog()
        elif action == delete_action:
            self._delete_skill_by_name(name)

    def _delete_skill_by_name(self, name):
        confirm = QMessageBox.question(
            self, "Delete Skill",
            f"Delete skill '{name}' permanently?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if confirm != QMessageBox.Yes:
            return
        try:
            self.engine.delete_skill(name)
            self.refresh_skill_buttons()
            self.refresh_status_bar()
        except Exception as e:
            QMessageBox.warning(self, "Kairos", f"Delete failed: {e}")

    def _run_skill_button(self, name):
        # Runs on a worker thread through the FIFO queue so the UI stays live;
        # skills that need Qt dialogs are marshalled to the main thread by
        # engine.run_skill (the `uses_ui` contract).
        def run(emit_chunk, emit_progress):
            emit_progress(f"Running skill: {name}")
            return self.engine.run_skill(name)

        self._submit_job(
            run, f"Skill {name}",
            on_done=lambda j, r: self._append_bubble(f"Skill {name}", str(r), "kairos", GREEN),
            on_error=lambda j, e: self._append_bubble(f"Skill {name} error", e, "system", RED),
            kind="skill")

    def _build_chat_panel(self):
        self._mode = "chat"
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)

        header = QHBoxLayout()
        title = QLabel("CONSOLE")
        title.setStyleSheet(
            f"color: {GREEN}; font-weight: 600; font-size: 10pt; "
            f"letter-spacing: 3px; font-family: 'Segoe UI', sans-serif;")
        self.pending_label = QLabel("")
        self.pending_label.setStyleSheet(
            f"color: {GREEN_DIM}; font-weight: 600; font-family: 'Segoe UI', sans-serif;")
        self.queue_label = QLabel("")
        self.queue_label.setStyleSheet(
            f"color: {TEXT_GREY}; font-family: 'Segoe UI', sans-serif;")
        self.system_status = QLabel("System: -")
        self.system_status.setStyleSheet(
            f"color: {TEXT_GREY}; font-family: 'Segoe UI', sans-serif; font-size: 9pt;")
        self.system_status.setToolTip("Active character, provider and storage")
        self.quick_actions_btn = QToolButton()
        self.quick_actions_btn.setText("Quick Actions")
        self.quick_actions_btn.setPopupMode(QToolButton.InstantPopup)
        self.quick_actions_btn.setCursor(Qt.PointingHandCursor)
        self.quick_actions_btn.setStyleSheet(
            f"QToolButton {{ background-color: {BG_BUTTON}; color: {TEXT}; "
            f"border: 1px solid {BORDER}; border-radius: 6px; padding: 4px 10px; "
            f"font-family: 'Segoe UI', sans-serif; font-size: 9pt; }}"
            f"QToolButton:hover {{ color: {GREEN}; border-color: {GREEN_DIM}; }}"
            f"QToolButton::menu-indicator {{ image: none; width: 0; }}")
        self._build_quick_actions_menu()
        self.mood = MoodIndicator()
        header.addWidget(title)
        header.addStretch()
        header.addWidget(self.queue_label)
        header.addSpacing(12)
        header.addWidget(self.pending_label)
        header.addSpacing(16)
        header.addWidget(self.system_status)
        header.addSpacing(10)
        header.addWidget(self.quick_actions_btn)
        header.addSpacing(12)
        header.addWidget(self.mood)
        layout.addLayout(header)

        self.chat_scroll = QScrollArea()
        self.chat_scroll.setWidgetResizable(True)
        self.chat_scroll.setFrameShape(QFrame.NoFrame)
        self.chat_container = QWidget()
        self.chat_layout = QVBoxLayout(self.chat_container)
        self.chat_layout.setContentsMargins(0, 0, 6, 0)
        self.chat_layout.setSpacing(6)
        self.chat_layout.addStretch(1)
        self.chat_scroll.setWidget(self.chat_container)
        layout.addWidget(self.chat_scroll, 1)

        self.voice_meter = VoiceMeter()
        self.voice_meter.setVisible(False)
        layout.addWidget(self.voice_meter)

        # --- Council controls ---
        self.attachments = []
        council_row = QHBoxLayout()
        self.council_check = QCheckBox("Council (multi-LLM)")
        self.council_check.setToolTip("Use three LLMs that discuss, divide, and verify the task")
        self.council_check.setStyleSheet(f"color: {TEXT}; font-family: 'Segoe UI', sans-serif;")
        council_row.addWidget(self.council_check)
        self.member_combos = []
        for i in range(3):
            combo = QComboBox()
            combo.setEnabled(False)
            council_row.addWidget(combo)
            self.member_combos.append(combo)
        self.refresh_council_members()
        self.council_check.toggled.connect(self._toggle_council_controls)

        self.attachments_label = QLabel("")
        self.attachments_label.setStyleSheet(f"color: {TEXT_GREY}; font-family: 'Segoe UI', sans-serif;")
        council_row.addStretch()
        council_row.addWidget(self.attachments_label)
        layout.addLayout(council_row)

        # --- Mode controls: Chat (independent button) + Plan/Execute dropdown ---
        mode_row = QHBoxLayout()
        mode_lbl = QLabel("Mode:")
        mode_lbl.setStyleSheet(f"color: {TEXT_GREY}; font-family: 'Segoe UI', sans-serif;")
        mode_row.addWidget(mode_lbl)
        self.chat_mode_btn = QPushButton("Chat")
        self.chat_mode_btn.setCheckable(True)
        self.chat_mode_btn.setChecked(True)
        self.chat_mode_btn.setToolTip("Normal chat (default)")
        self.chat_mode_btn.clicked.connect(self._select_chat_mode)
        mode_row.addWidget(self.chat_mode_btn)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Plan", "plan")
        self.mode_combo.addItem("Execute", "execute")
        self.mode_combo.setToolTip("Plan: produce a durable plan only. "
                                   "Execute: plan, then autonomously run the steps.")
        self.mode_combo.activated.connect(self._on_mode_activated)
        mode_row.addWidget(self.mode_combo)
        self.mode_hint = QLabel("")
        self.mode_hint.setStyleSheet(f"color: {GREEN_DIM}; font-family: 'Segoe UI', sans-serif;")
        mode_row.addWidget(self.mode_hint)
        mode_row.addStretch()
        layout.addLayout(mode_row)
        self._sync_mode_from_config()

        input_row = QHBoxLayout()
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("Type your instruction here...")
        self.chat_input.returnPressed.connect(self.send_message)
        self.attach_btn = QPushButton("📎 Attach")
        self.attach_btn.setToolTip("Attach files or a folder (PDF, DOCX, TXT, CSV, XLSX, images)")
        self.attach_btn.clicked.connect(self._show_attach_menu)
        self.talk_btn = QPushButton("Talk")
        self.talk_btn.setCheckable(True)
        self.talk_btn.clicked.connect(self.toggle_talk)
        self.send_btn = QPushButton("Send")
        self.send_btn.setStyleSheet(
            f"background-color: {GREEN_DIM}; color: {BG_DARK}; font-weight: bold;"
        )
        self.send_btn.clicked.connect(self.send_message)
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(self.clear_chat)
        input_row.addWidget(self.chat_input, 1)
        input_row.addWidget(self.attach_btn)
        input_row.addWidget(self.talk_btn)
        input_row.addWidget(self.send_btn)
        input_row.addWidget(self.clear_btn)
        layout.addLayout(input_row)

        # --- Provider & model selector (below the chat box) ---
        model_row = QHBoxLayout()
        m_lbl = QLabel("Model:")
        m_lbl.setStyleSheet(f"color: {TEXT_GREY}; font-family: 'Segoe UI', sans-serif;")
        model_row.addWidget(m_lbl)
        self.provider_combo = QComboBox()
        self.provider_combo.setToolTip("Active LLM provider")
        self.provider_combo.currentIndexChanged.connect(self._on_provider_selected)
        model_row.addWidget(self.provider_combo)
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setMinimumWidth(240)
        self.model_combo.setToolTip("Model for the active provider (editable)")
        self.model_combo.activated.connect(self._on_model_activated)
        if self.model_combo.lineEdit():
            self.model_combo.lineEdit().editingFinished.connect(self._on_model_edited)
        model_row.addWidget(self.model_combo, 1)
        self.refresh_models_btn = QPushButton("Refresh models")
        self.refresh_models_btn.setToolTip("Fetch the latest model list from the provider")
        self.refresh_models_btn.clicked.connect(self.refresh_models_clicked)
        model_row.addWidget(self.refresh_models_btn)
        model_row.addStretch()
        layout.addLayout(model_row)
        self.reload_provider_model_controls()

        return panel

    def _toggle_council_controls(self, checked):
        self.refresh_council_members()
        for combo in self.member_combos:
            combo.setEnabled(checked)

    # --- Mode selection (Chat button + Plan/Execute dropdown) ---
    def _apply_mode(self, mode, persist=True):
        mode = mode if mode in ("chat", "plan", "execute") else "chat"
        self._mode = mode
        self.chat_mode_btn.setChecked(mode == "chat")
        if mode in ("plan", "execute"):
            idx = self.mode_combo.findData(mode)
            if idx >= 0:
                self.mode_combo.blockSignals(True)
                self.mode_combo.setCurrentIndex(idx)
                self.mode_combo.blockSignals(False)
        # The dropdown is always selectable; the Chat button only reflects state.
        self.mode_combo.setEnabled(True)
        self._set_mode_hint(mode)
        if persist:
            try:
                self.engine.set_mode(mode)
            except Exception:
                pass

    def _sync_mode_from_config(self):
        try:
            mode = self.engine.get_mode()
        except Exception:
            mode = "chat"
        self._apply_mode(mode, persist=False)

    def _set_mode_hint(self, mode):
        labels = {"chat": "Chat", "plan": "Plan mode", "execute": "Execute mode"}
        try:
            self.mode_hint.setText(labels.get(mode, ""))
        except Exception:
            pass

    def _select_chat_mode(self, _checked=False):
        self._apply_mode("chat")

    def _on_mode_activated(self, index):
        self._apply_mode(self.mode_combo.itemData(index) or "plan")

    def _current_mode(self):
        return getattr(self, "_mode", "chat")

    # --- Provider / model selection ---
    def reload_provider_model_controls(self):
        try:
            providers = self.engine.list_providers()
        except Exception:
            providers = []
        try:
            active = self.engine.llm.active_provider
        except Exception:
            active = None
        self.provider_combo.blockSignals(True)
        self.provider_combo.clear()
        for pid in providers:
            self.provider_combo.addItem(pid, pid)
        if active in providers:
            self.provider_combo.setCurrentIndex(providers.index(active))
        self.provider_combo.blockSignals(False)
        self._load_models_for(active or (providers[0] if providers else None))

    def _load_models_for(self, pid):
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        if pid:
            try:
                models = self.engine.cached_models(pid)
            except Exception:
                models = []
            cur = (self.engine.llm.providers.get(pid) or {}).get("model")
            if cur and cur not in models:
                models = [cur] + list(models)
            for m in models:
                self.model_combo.addItem(m, m)
            if cur:
                idx = self.model_combo.findData(cur)
                if idx >= 0:
                    self.model_combo.setCurrentIndex(idx)
        self.model_combo.blockSignals(False)

    def _on_provider_selected(self, _idx):
        pid = self.provider_combo.currentData()
        if not pid:
            return
        try:
            self.engine.set_provider(pid)
        except Exception:
            pass
        self._load_models_for(pid)
        self.refresh_status_bar()

    def _on_model_activated(self, _idx):
        self._apply_selected_model()

    def _on_model_edited(self):
        self._apply_selected_model()

    def _apply_selected_model(self):
        pid = self.provider_combo.currentData()
        model = (self.model_combo.currentText() or "").strip()
        if not pid or not model:
            return
        cur = (self.engine.llm.providers.get(pid) or {}).get("model")
        if model == cur:
            return
        try:
            self.engine.set_provider_model(pid, model)
            self.refresh_status_bar()
            self.statusBar().showMessage(f"Model set: {pid} \u2192 {model}", 5000)
        except Exception as e:
            self.statusBar().showMessage(f"Could not set model: {e}", 6000)

    def refresh_models_clicked(self):
        pid = self.provider_combo.currentData()
        if not pid:
            return
        self.refresh_models_btn.setEnabled(False)
        self.refresh_models_btn.setText("Loading\u2026")
        self._models_worker = ModelListWorker(self.engine, pid)
        self._models_worker.finished.connect(self._on_models_fetched)
        self._models_worker.start()

    def _on_models_fetched(self, res):
        self.refresh_models_btn.setEnabled(True)
        self.refresh_models_btn.setText("Refresh models")
        if res.get("ok"):
            self._load_models_for(self.provider_combo.currentData())
            n = len(res.get("models") or [])
            self.statusBar().showMessage(
                f"Loaded {n} model(s) for {res.get('provider')}.", 5000)
        else:
            self.statusBar().showMessage(
                f"Model list unavailable: {res.get('error')}", 6000)

    def auto_refresh_models(self):
        """Best-effort background refresh of the active provider's model list."""
        try:
            pid = self.engine.llm.active_provider
            if pid not in self.engine.list_providers():
                return
            cache = (self.engine.config.get("llm_models_cache") or {}).get(pid) or {}
            fetched = float(cache.get("fetched_at", 0) or 0)
            if time.time() - fetched > 86400:
                self.refresh_models_clicked()
        except Exception:
            pass

    def refresh_council_members(self):
        """Repopulate the council member dropdowns from configured providers."""
        try:
            providers = self.engine.list_providers()
        except Exception:
            providers = []
        saved = self.engine.config.get("council", {}).get("members", [])
        for i, combo in enumerate(self.member_combos):
            current = combo.currentData() or combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            for pid in providers:
                combo.addItem(pid, pid)
            target = None
            if i < len(saved) and saved[i] in providers:
                target = saved[i]
            elif current in providers:
                target = current
            elif i < len(providers):
                target = providers[i]
            if target:
                combo.setCurrentText(target)
            combo.blockSignals(False)

    def _show_attach_menu(self):
        menu = QMenu(self)
        files_action = menu.addAction("Attach Files…")
        folder_action = menu.addAction("Attach Folder…")
        clear_action = menu.addAction("Clear Attachments")
        action = menu.exec(self.attach_btn.mapToGlobal(self.attach_btn.rect().bottomLeft()))
        if action == files_action:
            self._attach_files()
        elif action == folder_action:
            self._attach_folder()
        elif action == clear_action:
            self.attachments = []
            self._update_attachment_label()

    def _attach_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Attach files", "",
            "Documents (*.pdf *.docx *.txt *.md *.csv *.xlsx *.xls *.py *.json *.log);;"
            "Images (*.png *.jpg *.jpeg *.bmp *.gif *.webp);;All files (*)"
        )
        if paths:
            self.attachments.extend(paths)
            self._update_attachment_label()

    def _attach_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Attach folder")
        if folder:
            self.attachments.append(folder)
            self._update_attachment_label()

    def _update_attachment_label(self):
        n = len(self.attachments)
        self.attachments_label.setText(f"{n} attachment(s) attached" if n else "")

    def _build_quick_actions_menu(self):
        """Populate the compact Quick Actions dropdown in the console header."""
        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu {{ background-color: {BG_PANEL}; color: {TEXT}; "
            f"border: 1px solid {BORDER}; padding: 4px; }}"
            f"QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 5px; "
            f"font-family: 'Segoe UI', sans-serif; }}"
            f"QMenu::item:selected {{ background-color: {BG_BUTTON_HOVER}; "
            f"color: {GREEN}; }}"
            f"QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 6px; }}")
        quick = [
            ("Self-Reflect", self.run_reflection),
            ("Show Lessons", self.show_lessons),
            ("LLM Providers", self.open_provider_dialog),
            ("Storage", self.open_storage_dialog),
            ("Email", self.open_email_dialog),
            ("Telegram", self.open_telegram_dialog),
            ("Peripherals", self.open_peripheral_dialog),
            ("Retention", self.open_retention_dialog),
        ]
        for label, handler in quick:
            action = menu.addAction(label)
            action.triggered.connect(handler)
        menu.addSeparator()
        kill = menu.addAction("KILL SWITCH")
        kill.triggered.connect(self.emergency_kill)
        self.quick_actions_btn.setMenu(menu)

    # ------------------------------------------------------------------
    # Status bar
    # ------------------------------------------------------------------
    def _build_status_bar(self):
        self.statusBar().showMessage("Ready")
        try:
            self.update_btn.setStyleSheet(
                f"QPushButton {{ background-color: transparent; color: {TEXT_GREY}; "
                f"border: 1px solid {BORDER}; border-radius: 4px; padding: 2px 8px; "
                f"font-family: 'Segoe UI', sans-serif; font-size: 9pt; }}"
                f"QPushButton:hover {{ color: {GREEN}; border-color: {GREEN_DIM}; }}")
            self.statusBar().addWidget(self.update_btn)
        except Exception:
            pass
        self.mobile_btn = QPushButton("Mobile: off")
        self.mobile_btn.setFlat(True)
        self.mobile_btn.setCursor(Qt.PointingHandCursor)
        self.mobile_btn.setStyleSheet(
            f"QPushButton {{ color: {TEXT_GREY}; border: none; padding: 0 8px; }}"
            f"QPushButton:hover {{ color: {GREEN}; }}")
        self.mobile_btn.clicked.connect(self.open_mobile_remote_dialog)
        self.statusBar().addPermanentWidget(self.mobile_btn)
        self.refresh_status_bar()
        self.refresh_mobile_status()

    def refresh_status_bar(self):
        try:
            active = self.engine.llm.active_provider
            skills = len(self.engine.list_skills())
            storage = self.engine.config.get("storage_root", "-")
            prof = self.engine.characters.active()
            char_name = prof.get("name", "General")
            try:
                self.system_status.setText(
                    f"{char_name}  ·  {active}  ·  {skills} skills")
                self.system_status.setToolTip(
                    f"Character: {char_name}\nProvider: {active}\n"
                    f"Skills: {skills}\nStorage: {storage}")
            except Exception:
                pass
        except Exception:
            pass

    def refresh_mobile_status(self):
        """Update the Mobile status indicator without exposing the secret."""
        try:
            mgr = getattr(self.engine, "remote_manager", None)
            if mgr is None:
                text, colour = "Mobile: off", TEXT_GREY
                tip = "Remote manager unavailable"
            else:
                st = mgr.status()
                if st.get("running") and st.get("secret_configured"):
                    text, colour = "Mobile: paired", GREEN
                elif st.get("error"):
                    text, colour = "Mobile: error", RED
                else:
                    text, colour = "Mobile: off", TEXT_GREY
                tip = (f"{st.get('reachable_host')}:{st.get('port')}"
                       f" · key {st.get('kid') or '-'}"
                       f" · queue {st.get('queue_depth', 0)}")
                if st.get("error"):
                    tip += f"\n{st['error']}"
            self.mobile_btn.setText(text)
            self.mobile_btn.setStyleSheet(
                f"QPushButton {{ color: {colour}; border: none; padding: 0 8px; }}"
                f"QPushButton:hover {{ color: {GREEN}; }}")
            self.mobile_btn.setToolTip(tip)
        except Exception:
            pass

    def open_mobile_remote_dialog(self):
        try:
            dlg = MobileRemoteDialog(self.engine, self)
            dlg.exec()
        except Exception as e:
            QMessageBox.warning(self, "Mobile & Remote", str(e))
        self.refresh_mobile_status()

    def _apply_character_capabilities(self):
        """Enable/disable available tools to match the active character."""
        try:
            caps = self.engine.character_capabilities()
        except Exception:
            caps = None

        def allowed(cap):
            return cap is None or caps is None or cap in caps

        # Toolbar
        for label, (btn, cap) in getattr(self, "_toolbar_buttons", {}).items():
            ok = allowed(cap)
            btn.setEnabled(ok)
            btn.setToolTip("" if ok else "Not available for the active character")

        # Left panel tool list
        for i in range(self.skills_list.count()):
            item = self.skills_list.item(i)
            cap = self._left_cap_map.get(item.text())
            ok = allowed(cap)
            if ok:
                item.setFlags(item.flags() | Qt.ItemIsEnabled)
            else:
                item.setFlags(item.flags() & ~Qt.ItemIsEnabled)

        # Council checkbox
        try:
            self.council_check.setEnabled(allowed("council"))
        except Exception:
            pass

        # Menu actions
        try:
            self._skills_action.setEnabled(allowed("skills_manage"))
        except Exception:
            pass
        try:
            self._peripheral_action.setEnabled(allowed("peripherals"))
        except Exception:
            pass
        try:
            self._git_action.setEnabled(allowed("git_ops"))
        except Exception:
            pass
        try:
            self._webhook_action.setEnabled(allowed("webhook"))
        except Exception:
            pass
        # Browser Agent is intentionally always reachable (the dialog offers to
        # grant the capability to a custom character if needed).
        try:
            self._designer_action.setEnabled(True)
        except Exception:
            pass

        # Custom skill buttons
        self.refresh_skill_buttons()

    # ------------------------------------------------------------------
    # Toolbar / skill handlers
    # ------------------------------------------------------------------
    def _on_skill_clicked(self, item):
        mapping = {
            "Web Search": self._tool_search,
            "Learn From Page": self._tool_learn,
            "Email": self.open_email_dialog,
            "Downloads": self._tool_download,
            "Peripheral Control": self.open_peripheral_dialog,
            "Predictive Engine": self.open_predict_dialog,
            "Browser Agent": self.open_designer_dialog,
            "Self-Reflect": self.run_reflection,
            "Create / View Skills": self.open_skill_dialog,
        }
        handler = mapping.get(item.text())
        if handler:
            handler()

    def _tool_search(self):
        query, ok = self._prompt("Web Search", "Enter search query:")
        if ok and query:
            self._append_bubble("Searching", query, "system", GREEN)
            self._run_bg(lambda: self._fmt_search(self.engine.search_web(query, max_results=10)), "Search", raw_html=True)

    def _tool_learn(self):
        url, ok = self._prompt("Learn From Page", "Enter URL to scrape and summarize:")
        if ok and url:
            self._append_bubble("Learning", url, "system", GREEN)
            self._run_bg(lambda: self._safe_learn(url), "Learn")

    def _safe_learn(self, url):
        try:
            return self._fmt_learn(self.engine.learn_from_page(url))
        except Exception as e:
            return f"Could not learn from this link: {e}"

    def _tool_download(self):
        url, ok = self._prompt("Download", "Enter media URL:")
        if ok and url:
            fmt, ok2 = self._prompt("Download", "Format (mp3 / mp4):", default="mp4")
            if ok2:
                self._append_bubble("Downloading", f"{url} ({fmt})", "system", GREEN)
                self._run_bg(
                    lambda: str(self.engine.download_media(url, fmt)), "Download"
                )

    def _fmt_search(self, results):
        if not results:
            return "No results found."
        items = []
        for i, r in enumerate(results[:10], 1):
            title = html.escape(r.get("title") or "Untitled")
            url = r.get("url") or ""
            desc = html.escape(r.get("description") or "").strip()
            items.append(
                f"<b>{i}. {title}</b><br>"
                f"<a href=\"{url}\" style=\"color:#58a6ff;\">{url}</a><br>"
                + (f"<span style=\"color:{TEXT_GREY};\">{desc}</span>" if desc else "")
            )
        return "<br>".join(items)

    def _fmt_learn(self, result):
        return f"Learned: {result['title']}\n\n{result['summary']}"

    def _prompt(self, title, label, default=""):
        from PySide6.QtWidgets import QInputDialog
        return QInputDialog.getText(self, title, label, text=default)

    # ------------------------------------------------------------------
    # Background task runner
    # ------------------------------------------------------------------
    def _run_bg(self, fn, task_name, raw_html=False):
        self._submit_job(
            lambda c, p: str(fn()), task_name,
            on_done=lambda j, r: self._append_result(task_name, r, raw_html),
            on_error=lambda j, e: self._append_result(task_name, f"[Error] {e}", raw_html),
            kind="task")

    def _append_result(self, task_name, result, raw_html=False):
        self._append_bubble(f"{task_name}", result, "system", GREEN, raw_html=raw_html)

    # ------------------------------------------------------------------
    # Chat
    # ------------------------------------------------------------------
    def _append_bubble(self, sender, text, role, color, raw_html=False):
        bubble = MessageBubble(self, sender, text, role, color, raw_html=raw_html)
        # insert before the trailing stretch item
        self.chat_layout.insertWidget(self.chat_layout.count() - 1, bubble)
        self._scroll_chat_bottom()
        return bubble

    def _scroll_chat_bottom(self):
        QTimer.singleShot(0, lambda: self.chat_scroll.verticalScrollBar().setValue(
            self.chat_scroll.verticalScrollBar().maximum()
        ))

    def _clear_bubbles(self):
        while self.chat_layout.count() > 1:
            item = self.chat_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

    def edit_user_message(self, text):
        self.chat_input.setText(text)
        self.chat_input.setFocus()

    # ------------------------------------------------------------------
    # FIFO job queue helpers
    # ------------------------------------------------------------------
    def _next_job_id(self):
        self._job_seq += 1
        return f"ui-{self._job_seq}"

    def _job_callbacks(self):
        return dict(
            on_start=lambda jid: self.sig_job_start.emit(jid),
            on_chunk=lambda jid, t: self.sig_job_chunk.emit(jid, t),
            on_progress=lambda jid, t: self.sig_job_progress.emit(jid, t),
            on_done=lambda jid, r: self.sig_job_done.emit(jid, r),
            on_error=lambda jid, e: self.sig_job_error.emit(jid, str(e)),
            on_cancel=lambda jid: self.sig_job_cancel.emit(jid),
        )

    def _submit_job(self, runner, label, pending=None, on_done=None, on_error=None,
                    kind="task", **meta):
        """Queue a job; returns its id. Jobs run strictly one at a time (FIFO)."""
        jid = self._next_job_id()
        bubble = None
        if pending:
            is_chat = kind == "chat"
            bubble = self._append_bubble(label, pending,
                                         "kairos" if is_chat else "system",
                                         GREEN if is_chat else TEXT_GREY)
        entry = {"bubble": bubble, "buf": "", "on_done": on_done, "on_error": on_error,
                 "label": label, "kind": kind}
        entry.update(meta)
        self._job_meta[jid] = entry
        self.jobs.submit(Job(run=runner, label=label, id=jid, **self._job_callbacks()))
        self._update_queue_label()
        return jid

    def _update_queue_label(self):
        try:
            n = self.jobs.pending()
        except Exception:
            n = 0
        label = getattr(self, "queue_label", None)
        if label is not None:
            label.setText(f"Queue: {n}" if n > 1 else "")

    def _on_job_start(self, jid):
        self._set_mood("thinking")
        self._start_deep_thinking_timer()
        self._update_queue_label()

    def _on_job_chunk(self, jid, text):
        entry = self._job_meta.get(jid)
        if not entry:
            return
        entry["buf"] += text
        if entry["bubble"]:
            entry["bubble"].set_text(entry["buf"])

    def _on_job_progress(self, jid, text):
        self._append_bubble("Kairos", text, "system", TEXT_GREY)

    def _on_job_done(self, jid, result):
        entry = self._job_meta.pop(jid, None)
        if entry and entry.get("on_done"):
            entry["on_done"](jid, result)
        elif entry and entry["bubble"]:
            entry["bubble"].set_text(str(result))
        else:
            self._append_bubble("Kairos", str(result), "kairos", GREEN)
        if entry and entry.get("kind") == "chat" and entry.get("voice"):
            self._voice_reply = False
            self.speak_reply(str(result))
        self._job_finished(jid)

    def _on_job_cancel(self, jid):
        entry = self._job_meta.pop(jid, None)
        if entry and entry["bubble"]:
            entry["bubble"].set_text("Cancelled.")
        elif entry:
            self._append_bubble("Kairos", "Cancelled.", "system", TEXT_GREY)
        self._job_finished(jid)

    def _on_job_error(self, jid, err):
        entry = self._job_meta.pop(jid, None)
        msg = err if err.startswith("[Error]") else f"[Error] {err}"
        if entry and entry.get("on_error"):
            entry["on_error"](jid, msg)
        elif entry and entry["bubble"]:
            entry["bubble"].set_text(msg)
        else:
            self._append_bubble("Kairos", msg, "system", RED)
        self._job_finished(jid)

    def _job_finished(self, jid):
        self._update_queue_label()
        try:
            busy = self.jobs.is_busy()
        except Exception:
            busy = False
        if not busy:
            self._stop_deep_thinking_timer()
            self._set_mood("success")
            QTimer.singleShot(2500, self._reset_mood)

    def _chat_runner(self, text, attachments):
        """Build the worker callable for a chat turn (runs off the GUI thread)."""
        def run(emit_chunk, emit_progress):
            cfg = self.engine.config.get("agent", {}) or {}
            if cfg.get("streaming", True) and hasattr(self.engine, "stream_chat"):
                parts = []
                for piece in self.engine.stream_chat(text or "",
                                                     attachment_paths=attachments):
                    parts.append(piece)
                    emit_chunk(piece)
                return "".join(parts)
            return self.engine.chat(text or "", attachment_paths=attachments,
                                    progress=lambda t: emit_progress(t))
        return run

    def _submit_agent_job(self, text, mode, attachments):
        """Queue a Plan or Execute job (runs through the FIFO queue)."""
        label = "Plan" if mode == "plan" else "Execute"

        def run(emit_chunk, emit_progress):
            res = self.engine.run_agent(
                text, mode=mode, attachment_paths=attachments,
                progress=lambda t: emit_progress(t))
            return res.get("text", "")

        # No top "pending" bubble for Plan/Execute: progress/plan bubbles are
        # appended chronologically first, then the final answer appears last.
        self._submit_job(run, label, pending=None, kind="chat",
                         voice=getattr(self, "_voice_reply", False))

    def send_message(self):
        text = self.chat_input.text().strip()
        if not text and not self.attachments:
            return
        if self.council_check.isChecked():
            self._send_council(text)
            return
        mode = self._current_mode()
        attachments = list(self.attachments)
        self._append_bubble("You", text or "(attachments)", "user", "#58a6ff")
        if attachments:
            self._append_bubble("Attachments", "\n".join(str(a) for a in attachments), "system", GREEN)
            self.attachments = []
            self._update_attachment_label()
        self.chat_input.clear()
        if mode == "chat":
            self._submit_job(self._chat_runner(text, attachments), "Kairos",
                             pending="...", kind="chat",
                             voice=getattr(self, "_voice_reply", False))
            return
        self._submit_agent_job(text, mode, attachments)

    def _send_council(self, text):
        members = [c.currentData() or c.currentText() for c in self.member_combos if (c.currentData() or c.currentText())]
        members = [m for m in members if m]
        if len(members) < 2:
            QMessageBox.warning(self, "Council", "Need at least two providers configured for council mode.")
            return
        try:
            self.engine.config = _merge_save(
                lambda c: c.setdefault("council", {}).__setitem__("members", members)
            )
        except Exception:
            pass
        self._append_bubble("You", text, "user", "#58a6ff")
        if self.attachments:
            self._append_bubble("Attachments", "\n".join(str(a) for a in self.attachments), "system", GREEN)
        attachments = list(self.attachments)
        self.attachments = []
        self._update_attachment_label()
        self.chat_input.clear()
        self._append_bubble("Council", f"Members: {', '.join(members)}", "system", GREEN)

        def run(emit_chunk, emit_progress):
            return self.engine.council(text, members=members,
                                       attachment_paths=attachments, mode="standard",
                                       progress=lambda t: emit_progress(t))

        self._submit_job(run, "Council", on_done=self._on_council_done,
                         on_error=self._on_council_failed, kind="council")

    def _on_council_done(self, jid, result):
        result = result or {}
        final = result.get("final", "")
        primary = result.get("primary", "?")
        self._append_bubble("Kairos", f"[Council — primary: {primary}]\n\n{final}", "kairos", GREEN)
        OutputDialog("Kairos Council Result", final, self).exec()

    def _on_council_failed(self, jid, msg):
        self._append_bubble("Council error", msg, "system", RED)

    def _on_llm_chunk(self, text):
        if not text:
            return
        self._stream_buf = getattr(self, "_stream_buf", "") + text
        if getattr(self, "_pending_kairos_bubble", None):
            self._pending_kairos_bubble.set_text(self._stream_buf)

    def on_llm_reply(self, reply: str):
        self._stop_deep_thinking_timer()
        if reply.startswith("[Error]"):
            self._set_mood("error")
        else:
            self._set_mood("success")
        if getattr(self, "_pending_kairos_bubble", None):
            self._pending_kairos_bubble.set_text(reply)
            self._pending_kairos_bubble = None
        else:
            self._append_bubble("Kairos", reply, "kairos", GREEN)
        if getattr(self, "_voice_reply", False):
            self._voice_reply = False
            self.speak_reply(reply)
        QTimer.singleShot(2500, self._reset_mood)

    # ------------------------------------------------------------------
    # Voice (speech-to-text + text-to-speech + meter + mood)
    # ------------------------------------------------------------------
    def toggle_talk(self):
        if self.talk_btn.isChecked():
            self._start_listening()
        else:
            self._stop_listening()

    def _start_listening(self):
        self._stop_speaking()
        self.voice_meter.setVisible(True)
        self._set_mood("listening")
        self.talk_btn.setText("Stop")
        self.voice_worker = VoiceWorker()
        self.voice_worker.level.connect(self.voice_meter.set_level)
        self.voice_worker.result.connect(self._on_voice_result)
        self.voice_worker.error.connect(self._on_voice_error)
        self.voice_worker.start()

    def _stop_listening(self):
        if hasattr(self, "voice_worker") and self.voice_worker is not None:
            self.voice_worker.stop()
            self.voice_worker = None
        self.talk_btn.setChecked(False)
        self.talk_btn.setText("Talk")
        self.voice_meter.setVisible(False)
        self.voice_meter.set_level(0.0)

    def _on_voice_result(self, text):
        self._stop_listening()
        if text and text.strip():
            self.chat_input.setText(text.strip())
            self._voice_reply = True
            self.send_message()

    def _on_voice_error(self, msg):
        self._stop_listening()
        self._set_mood("error")
        self._append_bubble("Voice", msg, "system", RED)
        QTimer.singleShot(2000, self._reset_mood)

    def speak_reply(self, text):
        clean = text.replace("[Error]", "").strip()
        if not clean:
            return
        self._speaking = True
        self.voice_meter.setVisible(True)
        self._set_mood("speaking")
        self.speak_worker = SpeakWorker(clean)
        self.speak_worker.finished_speaking.connect(self._on_speak_finished)
        self.speak_worker.start()
        self._speak_anim_timer = QTimer(self)
        self._speak_anim_timer.timeout.connect(self._speak_pulse)
        self._speak_anim_timer.start(80)

    def _speak_pulse(self):
        if not getattr(self, "_speaking", False):
            return
        v = 0.5 + 0.5 * math.sin(time.time() * 8)
        self.voice_meter.set_level(max(0.1, v))

    def _on_speak_finished(self):
        self._speaking = False
        if hasattr(self, "_speak_anim_timer"):
            self._speak_anim_timer.stop()
        self.voice_meter.set_level(0.0)
        self.voice_meter.setVisible(False)
        if self.mood.mood() == "speaking":
            self._set_mood("success")

    def _stop_speaking(self):
        self._speaking = False
        if hasattr(self, "_speak_anim_timer"):
            self._speak_anim_timer.stop()
        if hasattr(self, "speak_worker") and self.speak_worker is not None:
            try:
                self.speak_worker.requestInterruption()
            except Exception:
                pass

    def _set_mood(self, mood):
        self.mood.set_mood(mood)

    def _reset_mood(self):
        if self.mood.mood() not in ("listening", "speaking"):
            self._set_mood("idle")

    def _start_deep_thinking_timer(self):
        self._stop_deep_thinking_timer()
        self._thinking_elapsed = 0
        self._deep_timer = QTimer(self)
        self._deep_timer.timeout.connect(self._tick_thinking)
        self._deep_timer.start(1000)

    def _tick_thinking(self):
        self._thinking_elapsed += 1
        if self._thinking_elapsed >= 10:
            self._set_mood("deep_thinking")

    def _stop_deep_thinking_timer(self):
        timer = getattr(self, "_deep_timer", None)
        if timer is not None:
            timer.stop()
        self._deep_timer = None

    def _restore_conversation(self):
        """Show the last few turns of the persisted conversation on startup."""
        try:
            messages = self.engine.conversation_messages(limit=20)
        except Exception:
            messages = []
        if not messages:
            return
        self._append_bubble("Kairos", "Restored the previous conversation.",
                            "system", TEXT_GREY)
        for m in messages:
            role = m.get("role")
            text = str(m.get("content") or "")
            if not text:
                continue
            if role == "user":
                self._append_bubble("You", text, "user", "#58a6ff")
            elif role == "assistant":
                self._append_bubble("Kairos", text, "kairos", GREEN)

    def new_session(self):
        try:
            self.engine.new_conversation()
        except Exception:
            pass
        self._clear_bubbles()

    def forget_session(self):
        if QMessageBox.question(
                self, "Forget this session",
                "Delete this conversation from local history and start a new session?",
                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            self.engine.forget_conversation()
        except Exception as e:
            QMessageBox.warning(self, "Kairos", str(e))
            return
        self._clear_bubbles()
        self.statusBar().showMessage("Conversation forgotten.", 5000)

    def clear_chat(self):
        """Clear only the on-screen chat window (no data is deleted)."""
        self._clear_bubbles()

    # ------------------------------------------------------------------
    # Menu actions
    # ------------------------------------------------------------------
    def open_provider_dialog(self):
        ProviderDialog(self.engine, self).exec()
        self.engine.reload_llm()
        from kairos.config import load_config
        self.engine.config = load_config()
        self.refresh_status_bar()
        self.refresh_council_members()
        self.reload_provider_model_controls()

    def open_storage_dialog(self):
        StorageDialog(self.engine, self).exec()
        self.refresh_status_bar()
        self._apply_character_capabilities()

    def open_email_dialog(self):
        EmailDialog(self.engine, self).exec()

    def open_telegram_dialog(self):
        TelegramDialog(self.engine, self).exec()
        self.refresh_status_bar()

    def open_mirofish_dialog(self):
        MiroFishDialog(self.engine, self).exec()

    def open_peripheral_dialog(self):
        PeripheralDialog(self.engine, self).exec()

    def open_retention_dialog(self):
        RetentionDialog(self.engine, self).exec()

    def open_predict_dialog(self):
        PredictDialog(self.engine, self).exec()

    def open_skill_dialog(self):
        SkillDialog(self.engine, self).exec()
        self.refresh_status_bar()
        self.refresh_skill_buttons()

    def open_character_dialog(self):
        before = self.engine.active_character
        CharacterDialog(self.engine, self).exec()
        from kairos.config import load_config
        self.engine.config = load_config()
        self.engine.active_character = self.engine.characters.active_id
        self.refresh_status_bar()
        self._apply_character_capabilities()
        if self.engine.active_character != before:
            prof = self.engine.characters.active()
            msg = f"Now operating as: {prof.get('name', self.engine.active_character)}"
            if prof.get("disclaimer"):
                msg += f"\n\n{prof['disclaimer']}"
            self._append_bubble("Character", msg, "system", GREEN)

    def open_graph_dialog(self):
        GraphDialog(self.engine, self).exec()
        self._check_pending_knowledge()

    def open_pending_dialog(self):
        before = self.engine.graph_pending_count()
        PendingDialog(self.engine, self).exec()
        self._last_pending = self.engine.graph_pending_count()
        self._check_pending_knowledge()

    def open_git_dialog(self):
        GitDialog(self.engine, self).exec()

    def open_webhook_dialog(self):
        WebhookDialog(self.engine, self).exec()
        from kairos.config import load_config
        self.engine.config = load_config()

    def open_designer_dialog(self):
        DesignerDialog(self.engine, self).exec()

    def open_artifacts_dialog(self):
        ArtifactsDialog(self.engine, self).exec()

    def _check_pending_knowledge(self):
        try:
            n = self.engine.graph_pending_count()
        except Exception:
            n = 0
        if n > 0:
            self.pending_label.setText(f"\u25CF Pending knowledge: {n}")
            self.pending_label.setToolTip("New knowledge awaiting your approval. Click Edit \u2192 Pending Knowledge.")
        else:
            self.pending_label.setText("")
            self.pending_label.setToolTip("")
        if n > getattr(self, "_last_pending", 0):
            self._append_bubble(
                "Knowledge",
                f"{n} new item(s) await your approval. Open Edit \u2192 Pending Knowledge to review.",
                "system", GREEN,
            )
        self._last_pending = n

    def open_self_heal_dialog(self):
        try:
            SelfHealDialog(self.engine, self).exec()
        except Exception as e:
            QMessageBox.warning(self, "Self-Repair", str(e))

    def _maybe_self_heal(self):
        """Run an idle proposal only when no GUI/engine work is active."""
        try:
            if self.jobs.is_busy():
                return
            sh = getattr(self.engine, "self_heal", None)
            if sh is None or not sh.enabled():
                return
            if not self.engine.is_idle(int(sh.cfg().get("idle_minutes", 10) or 10)):
                return
        except Exception:
            return

        def run(emit_chunk, emit_progress):
            result = self.engine.self_heal_analyze()
            if result.get("ok"):
                p = result.get("proposal") or {}
                return f"Self-repair proposal ready ({p.get('fix_type')}): " \
                       f"{p.get('diagnosis', '')[:500]}\nOpen View → Self-Repair… to review."
            return ""

        self._submit_job(run, "Self-Repair", pending="Analysing an idle error ...",
                         kind="system")

    def run_reflection(self):
        self._submit_job(lambda c, p: self.engine.reflect(), "Kairos",
                         pending="Reflecting on recent errors ...", kind="chat")

    def show_lessons(self):
        lessons = self.engine.recent_lessons(5)
        if not lessons:
            self._append_bubble("Kairos", "No lessons learned yet.", "kairos", GREEN)
            return
        self._append_bubble("Kairos", "Recent lessons:", "kairos", GREEN)
        for l in lessons:
            self._append_bubble("Kairos", l, "kairos", GREEN)

    def _toggle_maximize(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def show_about(self):
        QMessageBox.information(
            self, "About Kairos",
            "KAIROS - Self-Evolving AI Agent\n\n"
            "A lightweight, self-improving agent with web search,\n"
            "knowledge library, media download, email, peripheral control,\n"
            "and a watchdog kill switch.\n\n"
            "Developed by RC\n\n"
            "GNU General Public License v3.0 (GPLv3)\n"
            "This program is free software: you can redistribute it and/or\n"
            "modify it under the terms of the GPLv3. There is NO WARRANTY.\n"
            "See <https://www.gnu.org/licenses/gpl-3.0.html>.",
        )

    def emergency_kill(self):
        confirm = QMessageBox.question(
            self, "Kairos Kill Switch",
            "Shut down Kairos immediately?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if confirm == QMessageBox.Yes:
            self.engine.emergency_kill()
