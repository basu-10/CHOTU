"""
MainWindow — top-level window that wires together WorkspaceTabBar, Sidebar,
ChatPanel, and StepsPanel.
"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Slot
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QMainWindow, QPushButton, QSplitter, QStackedWidget, QVBoxLayout, QWidget,
)

import app.core.database as db
from app.agent.graph import inject_forked_history, reset_thread_history, rekey_messages
from app.agent.models import AgentStep
from app.agent.queue import get_work_queue
from app.core.config import get_session_folder
from app.core.logger import attach_session_file_handler, log, log_sep
from app.core.notifications import get_notification_service
from app.ui import theme
from app.ui.widgets.chat_panel import ChatPanel
from app.ui.widgets.dashboard import DashboardPage
from app.ui.widgets.home_page import HomePage
from app.ui.widgets.test_page import TestPage
from app.ui.widgets.notification_manager import NotificationManager
from app.ui.widgets.sidebar import Sidebar
from app.ui.widgets.steps_panel import StepsPanel
from app.ui.widgets.workspace_tab_bar import WorkspaceTabBar


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        db.init_db()

        self.setWindowTitle(theme.APP_NAME)
        self.resize(1280, 780)
        self.setMinimumSize(800, 500)

        _logo = Path(__file__).parents[2] / "assets" / "CHOTU_robot_face.png"
        if _logo.exists():
            self.setWindowIcon(QIcon(str(_logo)))

        self._current_workspace_id: str | None = None
        self._current_session_id:   str | None = None

        self._build_ui()
        self._wire_signals()
        self._load_or_create_initial_workspace()

        self._heartbeat_timer = QTimer(self)
        self._heartbeat_timer.setInterval(2000)
        self._heartbeat_timer.timeout.connect(self._heartbeat)
        self._heartbeat_timer.start()
        log_sep("MainWindow.__init__ complete")

    # -- UI construction --------------------------------------------------

    def _build_ui(self) -> None:
        self._central = QWidget()
        self.setCentralWidget(self._central)
        root = QVBoxLayout(self._central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Workspace tab bar (full width, above the splitter)
        self._ws_tab_bar = WorkspaceTabBar()
        root.addWidget(self._ws_tab_bar)

        self._content_stack = QStackedWidget()
        root.addWidget(self._content_stack, 1)

        self._home_page = HomePage()
        self._content_stack.addWidget(self._home_page)

        self._dashboard_page = DashboardPage()
        self._content_stack.addWidget(self._dashboard_page)

        self._test_page = TestPage()
        self._content_stack.addWidget(self._test_page)

        # Main horizontal splitter: sidebar | chat | steps
        self._main_splitter = QSplitter(Qt.Horizontal)
        self._main_splitter.setHandleWidth(2)

        self._sidebar     = Sidebar()
        self._chat_panel  = ChatPanel()
        self._steps_panel = StepsPanel()

        self._main_splitter.addWidget(self._sidebar)
        self._main_splitter.addWidget(self._chat_panel)
        self._main_splitter.addWidget(self._steps_panel)

        self._main_splitter.setStretchFactor(0, 0)
        self._main_splitter.setStretchFactor(1, 3)
        self._main_splitter.setStretchFactor(2, 1)
        self._main_splitter.setSizes([230, 860, 340])
        self._main_splitter.setCollapsible(0, True)
        self._main_splitter.setCollapsible(2, True)

        self._sidebar_width = 230
        self._steps_width   = 340

        self._content_stack.addWidget(self._main_splitter)
        self._content_stack.setCurrentWidget(self._main_splitter)

        # Floating expand buttons — parented to the splitter so they stay inside it
        self._sidebar_expand_btn = QPushButton("▶", self._main_splitter)
        self._sidebar_expand_btn.setObjectName("panel_expand_btn")
        self._sidebar_expand_btn.setFixedSize(18, 52)
        self._sidebar_expand_btn.setToolTip("Show sidebar")
        self._sidebar_expand_btn.clicked.connect(self._toggle_sidebar)
        self._sidebar_expand_btn.hide()

        self._steps_expand_btn = QPushButton("◀", self._main_splitter)
        self._steps_expand_btn.setObjectName("panel_expand_btn")
        self._steps_expand_btn.setFixedSize(18, 52)
        self._steps_expand_btn.setToolTip("Show run details panel")
        self._steps_expand_btn.clicked.connect(self._toggle_steps_panel)
        self._steps_expand_btn.hide()

        # Notification overlay
        self._notif_manager = NotificationManager(self._central)

    def _wire_signals(self) -> None:
        self._ws_tab_bar.workspace_switched.connect(self._on_workspace_switched)
        self._ws_tab_bar.workspace_created.connect(self._on_workspace_created)
        self._ws_tab_bar.app_settings_requested.connect(self._open_settings)
        self._ws_tab_bar.workspace_view_requested.connect(self._on_workspace_view_requested)
        self._ws_tab_bar.home_requested.connect(self._show_home_page)
        self._ws_tab_bar.dashboard_requested.connect(self._show_dashboard_page)
        self._ws_tab_bar.testspace_requested.connect(self._show_test_page)

        self._sidebar.session_selected.connect(self._on_session_selected)
        self._sidebar.new_session_requested.connect(self._on_new_session)
        self._sidebar.toggle_requested.connect(self._toggle_sidebar)
        self._sidebar.workspace_settings_requested.connect(self._on_sidebar_workspace_settings)

        self._ws_tab_bar.workspace_archived.connect(self._on_workspace_archived_or_deleted)
        self._ws_tab_bar.workspace_deleted.connect(self._on_workspace_archived_or_deleted)

        self._steps_panel.toggle_requested.connect(self._toggle_steps_panel)
        self._main_splitter.splitterMoved.connect(self._on_splitter_moved)

        self._chat_panel.message_sent.connect(self._on_message_sent)
        self._chat_panel.fork_requested.connect(self._on_fork_requested)
        self._chat_panel.retry_requested.connect(self._on_retry_requested)
        self._chat_panel.edit_requested.connect(self._on_edit_requested)

        get_notification_service().notification_received.connect(
            self._notif_manager.show_notification
        )

        q = get_work_queue()
        q.session_queued.connect(self._on_queue_session_queued)
        q.session_started.connect(self._on_queue_session_started)
        q.session_step.connect(self._on_queue_step)
        q.session_finished.connect(self._on_queue_finished)
        q.session_error.connect(self._on_queue_error)

    # -- Sidebar / steps panel helpers ------------------------------------

    def _toggle_sidebar(self) -> None:
        sizes = self._main_splitter.sizes()
        if sizes[0] > 0:
            self._sidebar_width = sizes[0]
            self._main_splitter.setSizes([0, sizes[1] + sizes[0], sizes[2]])
        else:
            w = self._sidebar_width or 230
            total = sizes[1]
            self._main_splitter.setSizes([w, max(200, total - w), sizes[2]])

    def _toggle_steps_panel(self) -> None:
        sizes = self._main_splitter.sizes()
        if sizes[2] > 0:
            self._steps_width = sizes[2]
            self._main_splitter.setSizes([sizes[0], sizes[1] + sizes[2], 0])
        else:
            w = self._steps_width or 340
            total = sizes[1]
            self._main_splitter.setSizes([sizes[0], max(200, total - w), w])

    def _on_splitter_moved(self, _pos: int, _index: int) -> None:
        self._update_expand_btns()

    def _update_expand_btns(self) -> None:
        """Reposition and show/hide the floating expand buttons."""
        # Only relevant when the main splitter is visible
        if self._content_stack.currentWidget() is not self._main_splitter:
            self._sidebar_expand_btn.hide()
            self._steps_expand_btn.hide()
            return
        sizes = self._main_splitter.sizes()
        sp_h  = self._main_splitter.height()
        mid_y = max(0, sp_h // 2 - 26)

        if sizes[0] == 0:
            self._sidebar_expand_btn.move(2, mid_y)
            self._sidebar_expand_btn.show()
            self._sidebar_expand_btn.raise_()
        else:
            self._sidebar_expand_btn.hide()

        if sizes[2] == 0:
            self._steps_expand_btn.move(self._main_splitter.width() - 20, mid_y)
            self._steps_expand_btn.show()
            self._steps_expand_btn.raise_()
        else:
            self._steps_expand_btn.hide()

    def _open_settings(self) -> None:
        from app.ui.widgets.dialogs import ConnectionProfilesDialog

        dlg = ConnectionProfilesDialog(self)
        dlg.exec()

    def _on_sidebar_workspace_settings(self) -> None:
        """Open the workspace settings popover for the currently active workspace."""
        ws_id = self._current_workspace_id
        if ws_id:
            self._ws_tab_bar._open_settings(ws_id)

    def _on_workspace_archived_or_deleted(self, workspace_id: str) -> None:
        """After a workspace is archived or deleted, refresh sidebar and switch context."""
        remaining = db.list_workspaces()
        if remaining:
            new_id = remaining[0]["id"]
            if new_id != self._current_workspace_id:
                self._switch_to_workspace(new_id)
            else:
                self._sidebar.refresh(self._current_workspace_id)
        else:
            self._current_workspace_id = None
            self._current_session_id = None
            self._sidebar.refresh(None)
            self._show_home_page()

    def _show_home_page(self) -> None:
        self._content_stack.setCurrentWidget(self._home_page)
        self._ws_tab_bar.set_view_mode("home")

    def _show_dashboard_page(self) -> None:
        self._dashboard_page.refresh()
        self._content_stack.setCurrentWidget(self._dashboard_page)
        self._ws_tab_bar.set_view_mode("dashboard")

    def _show_test_page(self) -> None:
        self._test_page._config.reload_providers()
        self._content_stack.setCurrentWidget(self._test_page)
        self._ws_tab_bar.set_view_mode("testspace")

    def _on_workspace_view_requested(self) -> None:
        """Pill clicked — return to the active workspace."""
        ws_id = self._ws_tab_bar.current_workspace_id()
        if ws_id:
            self._switch_to_workspace(ws_id)

    # -- Utilities ---------------------------------------------------------

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_expand_btns()

    def _heartbeat(self) -> None:
        log.debug("HEARTBEAT  main-thread alive")

    def _get_profile_info(self) -> dict:
        profile = db.get_profile_for_workspace(self._current_workspace_id) if self._current_workspace_id else db.get_active_profile()
        if profile:
            s    = profile["settings"]
            info = {"provider": profile["provider"], "profile_name": profile["name"]}
            if profile["provider"] == "advanced":
                # Flatten per-role model names so the display layer doesn't need to know the structure
                for attr, role_key in [
                    ("agent_model",                   "agent"),
                    ("agent_fallback_model",          "agent_fallback"),
                    ("code_model",                    "code"),
                    ("code_fallback_model",           "code_fallback"),
                    ("summarization_model",           "summarization"),
                    ("summarization_fallback_model",  "summarization_fallback"),
                ]:
                    info[attr] = (s.get(role_key) or {}).get("model", "")
            elif profile["provider"] == "openrouter":
                info["agent_model"]                  = s.get("agent_model") or s.get("default_model") or ""
                info["code_model"]                   = s.get("code_model", "")
                info["summarization_model"]          = s.get("summarization_model", "")
                info["summarization_model_fallback"] = s.get("summarization_model_fallback", "")
                info["chat_model"]                   = s.get("chat_model", "")
            else:
                info["api_base"]             = s.get("api_base", "http://localhost:1234/v1")
                info["agent_model"]          = s.get("model") or os.getenv("LM_STUDIO_MODEL", "")
                info["code_model"]           = s.get("code_model", "")
                info["summarization_model"]  = s.get("summarization_model", "")
            return info
        return {
            "provider":     "env",
            "profile_name": "Environment Variables",
            "agent_model":  os.getenv("LM_STUDIO_MODEL", "unknown"),
            "api_base":     os.getenv("LM_STUDIO_API_BASE", "http://localhost:1234/v1"),
        }

    def _get_model_names(self) -> tuple[str, str]:
        profile = db.get_profile_for_workspace(self._current_workspace_id) if self._current_workspace_id else db.get_active_profile()
        if profile:
            s = profile["settings"]
            if profile["provider"] == "advanced":
                agent = (s.get("agent") or {}).get("model", "") or "unknown"
                summ  = (s.get("summarization") or {}).get("model", "") or agent
                return agent, summ
            if profile["provider"] == "openrouter":
                agent = s.get("agent_model") or s.get("default_model") or "openrouter/unknown"
                summ  = s.get("summarization_model") or agent
                return agent, summ
            base  = s.get("api_base", "localhost:1234")
            model = s.get("model") or os.getenv("LM_STUDIO_MODEL", "unknown")
            name  = f"{model}  [{base}]"
            summ_model = s.get("summarization_model", "").strip()
            summ  = f"{summ_model}  [{base}]" if summ_model else name
            return name, summ
        model = os.getenv("LM_STUDIO_MODEL", "unknown")
        base  = os.getenv("LM_STUDIO_API_BASE", "http://localhost:1234/v1")
        name  = f"{model}  [{base}]"
        return name, name

    # -- Workspace management ---------------------------------------------

    def _load_or_create_initial_workspace(self) -> None:
        workspaces = db.list_workspaces()
        if not workspaces:
            # Bootstrap: create a default workspace with all tools enabled
            from app.agent.tools import TOOL_MAP
            ws_id = db.create_workspace("Workspace 1", list(TOOL_MAP.keys()))
            workspaces = [db.get_workspace(ws_id)]

        self._ws_tab_bar.load_workspaces(active_id=workspaces[0]["id"])
        # workspace_switched will be emitted by load_workspaces -> _set_active -> emit
        # But since load_workspaces calls _set_active(emit=False), we trigger manually:
        self._switch_to_workspace(workspaces[0]["id"])

    def _on_workspace_switched(self, workspace_id: str) -> None:
        self._switch_to_workspace(workspace_id)

    def _on_workspace_created(self) -> None:
        # Tab bar already switched to the new workspace; reload sidebar + session
        ws_id = self._ws_tab_bar.current_workspace_id()
        if ws_id:
            self._switch_to_workspace(ws_id)

    def _switch_to_workspace(self, workspace_id: str) -> None:
        self._current_workspace_id = workspace_id
        self._content_stack.setCurrentWidget(self._main_splitter)
        self._ws_tab_bar.set_view_mode("workspace")
        self._sidebar.refresh(workspace_id)
        self._chat_panel.load_prompts(workspace_id)
        sessions = db.list_sessions(workspace_id)
        self._chat_panel.set_workspace_context(db.get_workspace(workspace_id), len(sessions))
        if sessions:
            self._activate_session(sessions[0]["id"])
        else:
            self._on_new_session()

    # -- Session management -----------------------------------------------

    def _on_new_session(self) -> None:
        if not self._current_workspace_id:
            return
        session_id = db.create_session(self._current_workspace_id, "New Session")
        self._sidebar.refresh(self._current_workspace_id)
        self._chat_panel.set_workspace_context(
            db.get_workspace(self._current_workspace_id),
            len(db.list_sessions(self._current_workspace_id)),
        )
        self._sidebar.select_session(session_id)
        self._activate_session(session_id)

    def _on_session_selected(self, session_id: str) -> None:
        if session_id == self._current_session_id:
            return
        self._activate_session(session_id)

    def _activate_session(self, session_id: str) -> None:
        self._current_session_id = session_id
        self._chat_panel.set_session_context(db.get_session(session_id))

        try:
            runtime_log = get_session_folder(
                self._current_workspace_id, session_id
            ) / "runtime.log"
            attach_session_file_handler(runtime_log)
        except Exception as exc:
            log.warning("Could not attach session file handler: %s", exc)

        self._steps_panel.set_session_folder(
            get_session_folder(self._current_workspace_id, session_id)
        )
        messages = db.get_messages(session_id)
        self._chat_panel.load_session(messages, session_id)
        self._chat_panel.show_fork_button(len(messages) > 0)
        self._steps_panel.clear_steps()

        queue = get_work_queue()
        buf   = queue.get_buffer(session_id)

        if buf and buf.status in ("queued", "running"):
            # Session is in-flight — restore live buffer state
            h = buf.run_header
            if h:
                self._steps_panel.set_run_header(
                    h.get("agent_model", ""),
                    h.get("query", ""),
                    sum_model=h.get("sum_model", ""),
                    profile_info=h.get("profile_info"),
                )
            for step in buf.steps:
                self._steps_panel.add_step(step)
            if buf.status == "queued":
                pos = queue.queue_position(session_id)
                self._steps_panel.set_queued(pos)
            else:
                self._steps_panel.set_thinking(buf.is_thinking or not buf.steps)
            self._chat_panel.set_busy(True)
        else:
            # Session is idle — replay persisted steps from DB
            for msg in messages:
                if msg["role"] == "assistant" and msg.get("tool_steps"):
                    for raw in msg["tool_steps"]:
                        self._steps_panel.add_step(
                            AgentStep(
                                kind=raw.get("kind", "answer"),
                                label=raw.get("label", ""),
                                detail=raw.get("detail", ""),
                                meta=raw.get("meta"),
                            )
                        )
                    self._steps_panel.restore_run_to_log(
                        msg["tool_steps"], msg.get("metadata") or {}
                    )
            self._chat_panel.set_busy(False)

    # -- Fork (copy conversation to another workspace) --------------------

    def _on_fork_requested(self, message_id: str) -> None:
        if not self._current_session_id:
            return
        from app.ui.widgets.dialogs import ForkDialog, NewWorkspaceDialog
        dlg = ForkDialog(self._current_session_id, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        if dlg.wants_new_workspace():
            # Ask the user to create a new workspace first
            new_dlg = NewWorkspaceDialog(parent=self)
            if new_dlg.exec() != QDialog.DialogCode.Accepted:
                return
            data = new_dlg.result_data()
            target_ws_id = db.create_workspace(data["name"], data["tool_ids"])
            ws = db.get_workspace(target_ws_id)
            self._ws_tab_bar._add_tab(ws)
        else:
            target_ws_id = dlg.target_workspace_id()
            if not target_ws_id:
                return

        # message_id="" means fork the whole session (from the bottom panel button)
        self._do_fork(self._current_session_id, target_ws_id, message_id or None)

    def _do_fork(
        self,
        source_session_id: str,
        target_workspace_id: str,
        up_to_message_id: str | None = None,
    ) -> None:
        """Copy the session to the target workspace (DB + LangGraph checkpoint)."""
        # 1. Copy DB messages (up to cutoff if given)
        new_session_id = db.fork_session(source_session_id, target_workspace_id, up_to_message_id)

        # 2. Copy file-system artifacts
        source_ws_id = (db.get_session(source_session_id) or {}).get("workspace_id", "")
        if source_ws_id:
            db.copy_session_files(source_ws_id, source_session_id, target_workspace_id, new_session_id)

        # 3. Inject history into a new LangGraph thread with rekeyed IDs
        target_ws = db.get_workspace(target_workspace_id)
        target_tool_ids = target_ws["tool_ids"] if target_ws else []
        from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
        raw_msgs = db.get_messages(new_session_id)  # already sliced by fork_session
        lc_messages = []
        for m in raw_msgs:
            if m["role"] == "user":
                lc_messages.append(HumanMessage(content=m["content"]))
            elif m["role"] == "assistant":
                lc_messages.append(AIMessage(content=m["content"]))
        rekeyed = rekey_messages(lc_messages)
        try:
            inject_forked_history(new_session_id, rekeyed, target_tool_ids)
        except Exception as exc:
            log.warning("inject_forked_history failed (non-fatal): %s", exc)

        # 4. Switch to the target workspace and new session
        self._ws_tab_bar._set_active(target_workspace_id)
        self._sidebar.refresh(target_workspace_id)
        self._chat_panel.set_workspace_context(
            db.get_workspace(target_workspace_id),
            len(db.list_sessions(target_workspace_id)),
        )
        self._sidebar.select_session(new_session_id)
        self._activate_session(new_session_id)

    # -- Message handling -------------------------------------------------

    def _on_message_sent(self, text: str) -> None:
        log.info("_on_message_sent  len=%d  session=%s", len(text), self._current_session_id)
        if not self._current_session_id or not self._current_workspace_id:
            return

        get_notification_service().reset_debounce()

        # Write the user message to DB now so it's visible on re-navigation
        messages = db.get_messages(self._current_session_id)
        if not messages or messages[-1]["role"] != "user":
            user_msg_id = db.add_message(self._current_session_id, "user", text)
        else:
            user_msg_id = messages[-1]["id"]
        db.update_auto_title(self._current_session_id, text)

        self._chat_panel.append_bubble("user", text, message_id=user_msg_id)
        self._chat_panel.set_busy(True)
        self._steps_panel.clear_steps()

        _agent_m, _sum_m = self._get_model_names()
        profile_info     = self._get_profile_info()
        run_header = {
            "agent_model":  _agent_m,
            "sum_model":    _sum_m,
            "query":        text,
            "profile_info": profile_info,
        }
        self._steps_panel.set_run_header(
            _agent_m, text, sum_model=_sum_m, profile_info=profile_info
        )

        get_work_queue().submit(
            text,
            self._current_session_id,
            self._current_workspace_id,
            run_header,
        )

    # -- Retry ---------------------------------------------------------

    def _on_retry_requested(self, text: str) -> None:
        """Re-send a user message (triggered from the retry button on a user bubble)."""
        if self._is_busy():
            return
        self._on_message_sent(text)

    # -- Edit and resend -----------------------------------------------

    def _on_edit_requested(self, message_id: str, new_text: str) -> None:
        """Rewind the session to just before message_id, then resend as new_text."""
        if self._is_busy():
            return
        if not self._current_session_id or not self._current_workspace_id:
            return

        # Collect messages that precede the edited one
        all_messages = db.get_messages(self._current_session_id)
        prior_messages = []
        for m in all_messages:
            if m["id"] == message_id:
                break
            prior_messages.append(m)

        # Truncate DB: remove edited message and everything after it
        db.truncate_messages_from(self._current_session_id, message_id)

        # Reset LangGraph thread to only the prior history
        workspace = db.get_workspace(self._current_workspace_id)
        tool_ids  = workspace["tool_ids"] if workspace else []
        from langchain_core.messages import AIMessage, HumanMessage
        lc_messages = []
        for m in prior_messages:
            if m["role"] == "user":
                lc_messages.append(HumanMessage(content=m["content"]))
            elif m["role"] == "assistant":
                lc_messages.append(AIMessage(content=m["content"]))
        rekeyed = rekey_messages(lc_messages)
        try:
            reset_thread_history(self._current_session_id, rekeyed, tool_ids)
        except Exception as exc:
            log.warning("edit rewind: reset_thread_history failed: %s", exc)

        # Reload chat panel from the now-truncated DB history
        self._chat_panel.invalidate_session(self._current_session_id)
        messages = db.get_messages(self._current_session_id)
        self._chat_panel.load_session(messages, self._current_session_id)
        self._steps_panel.clear_steps()
        self._chat_panel.show_fork_button(len(messages) > 0)

        # Submit the edited message as a fresh turn
        self._on_message_sent(new_text)

    def _is_busy(self) -> bool:
        return self._chat_panel._is_busy

    # -- WorkQueue signal handlers ----------------------------------------

    @Slot(str)
    def _on_queue_session_queued(self, session_id: str) -> None:
        """Session entered the queue (not yet running)."""
        self._update_active_session_indicators()
        if session_id == self._current_session_id:
            pos = get_work_queue().queue_position(session_id)
            self._steps_panel.set_queued(pos)

    @Slot(str)
    def _on_queue_session_started(self, session_id: str) -> None:
        """Session's worker just launched — transition from queued → thinking."""
        self._update_active_session_indicators()
        if session_id == self._current_session_id:
            self._steps_panel.set_thinking(True)

    @Slot(str, object)
    def _on_queue_step(self, session_id: str, step: AgentStep) -> None:
        if session_id == self._current_session_id:
            self._steps_panel.set_thinking(False)
            self._steps_panel.add_step(step)

    @Slot(str, str, list, dict)
    def _on_queue_finished(
        self, session_id: str, reply: str, steps: list, run_meta: dict
    ) -> None:
        log.info("_on_queue_finished  session=%s  reply_len=%d", session_id[:8], len(reply))
        self._update_active_session_indicators()
        self._export_session_log(session_id)

        if session_id == self._current_session_id:
            self._chat_panel.set_busy(False)
            self._steps_panel.set_thinking(False)
            if reply.strip():
                meta = dict(run_meta)
                meta["profile_info"] = self._get_profile_info()
                # Fetch the persisted assistant message ID for correct fork cutoff
                asst_msgs = [
                    m for m in db.get_messages(session_id)
                    if m["role"] == "assistant"
                ]
                asst_msg_id = asst_msgs[-1]["id"] if asst_msgs else None
                self._chat_panel.append_bubble("assistant", reply, meta, message_id=asst_msg_id)
                self._chat_panel.show_fork_button(True)
                self._sidebar.refresh(self._current_workspace_id)
        else:
            # Background completion — notify and refresh sidebar indicators
            session = db.get_session(session_id)
            title = session["title"] if session else "A background session"
            get_notification_service().notify(f"\u2713 '{title}' finished processing.")
            # Refresh sidebar if the finished session belongs to the active workspace
            if session and session.get("workspace_id") == self._current_workspace_id:
                self._sidebar.refresh(self._current_workspace_id)

    @Slot(str, str)
    def _on_queue_error(self, session_id: str, error_msg: str) -> None:
        log.error("_on_queue_error  session=%s  msg=%s", session_id[:8], error_msg[:200])
        self._update_active_session_indicators()
        self._export_session_log(session_id)

        if session_id == self._current_session_id:
            self._chat_panel.set_busy(False)
            self._steps_panel.set_thinking(False)
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "Agent Error", error_msg[:400])
        else:
            session = db.get_session(session_id)
            title = session["title"] if session else "A background session"
            get_notification_service().notify(
                f"\u26a0 Error in '{title}': {error_msg[:120]}"
            )

    # -- Helpers ----------------------------------------------------------

    def _export_session_log(self, session_id: str) -> None:
        session = db.get_session(session_id)
        if not session:
            return
        workspace_id = session.get("workspace_id", "")
        if not workspace_id:
            return
        try:
            folder = get_session_folder(workspace_id, session_id)
            db.export_session_log(session_id, folder)
        except Exception as exc:
            log.warning("Failed to export session log: %s", exc)

    def _update_active_session_indicators(self) -> None:
        """Push current queue active-set to the sidebar for visual indicators."""
        active_ids = get_work_queue().active_session_ids()
        self._sidebar.mark_active_sessions(active_ids)
