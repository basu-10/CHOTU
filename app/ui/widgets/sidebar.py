"""
Sidebar widget — session list, new-chat button, collapse control, and settings access.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem,
    QMenu, QMessageBox, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

import app.core.database as db
from app.ui import theme
from app.ui.widgets.flow_layout import FlowLayout


class Sidebar(QFrame):
    session_selected          = Signal(str)   # session_id
    new_session_requested     = Signal()
    toggle_requested          = Signal()      # collapse/expand
    workspace_settings_requested = Signal()  # open workspace settings popover

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setMinimumWidth(160)
        self._current_workspace_id: str | None = None
        self._tool_buttons: dict[str, QPushButton] = {}
        self._selected_tool_id: str | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        # ── Sidebar collapse button ──────────────────────────────────────────
        collapse_row = QHBoxLayout()
        collapse_row.setContentsMargins(0, 0, 0, 0)
        collapse_row.addStretch()
        self._collapse_btn = QPushButton("◁  Hide")
        self._collapse_btn.setObjectName("flat_btn")
        self._collapse_btn.setFixedHeight(26)
        self._collapse_btn.setToolTip("Collapse the sidebar")
        self._collapse_btn.clicked.connect(self.toggle_requested)
        collapse_row.addWidget(self._collapse_btn)
        layout.addLayout(collapse_row)

        # ── Workspace summary ────────────────────────────────────────
        summary = QFrame()
        summary.setObjectName("workspace_summary_card")
        summary_layout = QVBoxLayout(summary)
        summary_layout.setContentsMargins(12, 12, 12, 12)
        summary_layout.setSpacing(4)

        summary_label = QLabel("ACTIVE WORKSPACE")
        summary_label.setObjectName("section_label")
        summary_layout.addWidget(summary_label)

        ws_name_row = QHBoxLayout()
        ws_name_row.setContentsMargins(0, 0, 0, 0)
        ws_name_row.setSpacing(4)
        self._workspace_name = QLabel("Select a workspace")
        self._workspace_name.setStyleSheet(
            f"color: {theme.TEXT_PRIMARY}; font-size: 15px; font-weight: 700;"
        )
        ws_name_row.addWidget(self._workspace_name, 1)

        self._ws_settings_btn = QPushButton("⚙")
        self._ws_settings_btn.setFixedSize(22, 22)
        self._ws_settings_btn.setObjectName("flat_btn")
        self._ws_settings_btn.setToolTip("Workspace settings (rename, colour, tools, archive…)")
        self._ws_settings_btn.clicked.connect(self.workspace_settings_requested)
        ws_name_row.addWidget(self._ws_settings_btn)
        summary_layout.addLayout(ws_name_row)

        self._workspace_meta = QLabel("Each workspace keeps its own chats and fixed tool set.")
        self._workspace_meta.setWordWrap(True)
        self._workspace_meta.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 11px;"
        )
        summary_layout.addWidget(self._workspace_meta)
        tools_label = QLabel("TOOLS IN THIS WORKSPACE")
        tools_label.setObjectName("section_label")
        summary_layout.addWidget(tools_label)

        self._tools_wrap = QWidget()
        self._tools_wrap.setStyleSheet("background: transparent;")
        self._tools_row = FlowLayout(self._tools_wrap, margin=0, h_spacing=6, v_spacing=6)
        summary_layout.addWidget(self._tools_wrap)

        self._tool_detail_card = QFrame()
        self._tool_detail_card.setObjectName("tool_detail_card")
        self._tool_detail_card.hide()
        tool_detail_layout = QVBoxLayout(self._tool_detail_card)
        tool_detail_layout.setContentsMargins(10, 9, 10, 10)
        tool_detail_layout.setSpacing(4)

        self._tool_detail_name = QLabel("")
        self._tool_detail_name.setObjectName("tool_name")
        tool_detail_layout.addWidget(self._tool_detail_name)

        self._tool_detail_body = QLabel("")
        self._tool_detail_body.setObjectName("tool_desc")
        self._tool_detail_body.setWordWrap(True)
        tool_detail_layout.addWidget(self._tool_detail_body)
        summary_layout.addWidget(self._tool_detail_card)
        layout.addWidget(summary)

        # ── New Chat button ───────────────────────────────────────────
        new_btn = QPushButton("＋  New Chat")
        new_btn.setObjectName("new_chat_btn")
        new_btn.setFixedHeight(40)
        new_btn.setToolTip("Start a new chat in the active workspace")
        new_btn.clicked.connect(self.new_session_requested)
        layout.addWidget(new_btn)

        # ── Section label ─────────────────────────────────────────────
        section = QLabel("CHATS IN THIS WORKSPACE")
        section.setObjectName("section_label")
        layout.addWidget(section)

        # ── Session list ──────────────────────────────────────────────
        self._list = QListWidget()
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._list.setContextMenuPolicy(Qt.CustomContextMenu)
        self._list.setToolTip("Chat history for the active workspace")
        self._list.customContextMenuRequested.connect(self._show_context_menu)
        self._list.currentItemChanged.connect(self._on_item_changed)
        self._list.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        layout.addWidget(self._list, 1)

        _robot_path = Path(__file__).parents[3] / "assets" / "CHOTU_robot_full.png"
        if _robot_path.exists():
            robot_label = QLabel()
            robot_label.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom)
            robot_label.setContentsMargins(0, 6, 0, 0)
            _pm = QPixmap(str(_robot_path)).scaledToWidth(
                100, Qt.TransformationMode.SmoothTransformation
            )
            robot_label.setPixmap(_pm)
            robot_label.setToolTip("CHOTU")
            layout.addWidget(robot_label)

        theme.emitter.theme_changed.connect(lambda _: self._apply_inline_styles())

    def _apply_inline_styles(self) -> None:
        """Re-apply inline styles that can't be driven by QSS alone."""
        self._workspace_name.setStyleSheet(
            f"color: {theme.TEXT_PRIMARY}; font-size: 15px; font-weight: 700;"
        )
        self._workspace_meta.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 11px;"
        )

    # ── Public API ────────────────────────────────────────────────────

    def refresh(self, workspace_id: str | None = None) -> None:
        """Reload session list from the database, preserving current selection."""
        self._current_workspace_id = workspace_id
        self._list.blockSignals(True)
        current_id = self.current_session_id()
        self._list.clear()
        sessions = db.list_sessions(workspace_id) if workspace_id else []
        self._update_workspace_summary(workspace_id, len(sessions))

        # Build a display order that groups forks under their parent when the
        # parent lives in the same workspace.
        session_map = {s["id"]: s for s in sessions}
        children_map: dict[str, list[dict]] = {}
        roots: list[dict] = []
        for s in sessions:
            pid = s.get("parent_session_id")
            if pid and pid in session_map:
                children_map.setdefault(pid, []).append(s)
            else:
                roots.append(s)

        # Orphan forks — parent is in a different workspace; mark but keep in root order
        orphan_fork_ids = {
            s["id"] for s in sessions
            if s.get("parent_session_id") and s["parent_session_id"] not in session_map
        }

        ordered: list[tuple[dict, bool, bool]] = []  # (session, is_fork_indent, is_first_fork)
        for root in roots:
            is_orphan_fork = root["id"] in orphan_fork_ids
            ordered.append((root, is_orphan_fork, False))
            children = sorted(children_map.get(root["id"], []), key=lambda x: x["created_at"])
            for idx, child in enumerate(children):
                ordered.append((child, True, idx == 0))

        _dark = theme.TEXT_MUTED  # colour for fork items

        for s, is_fork, is_first_fork in ordered:
            if is_first_fork:
                # Non-selectable group header for the fork chain
                sep_item = QListWidgetItem("  └─ branches")
                sep_item.setFlags(Qt.ItemFlag.NoItemFlags)
                sep_item.setForeground(QColor(theme.BORDER_COLOR))
                sep_item.setToolTip("Forked sessions from the chat above")
                sep_item.setData(Qt.UserRole, None)
                self._list.addItem(sep_item)
            if is_fork:
                display = f"    ⤶  {s['title']}"
                tooltip = f"⤶ Fork\n{s['title']}\nUpdated {s['updated_at'].replace('T', ' ')[:16]}"
            else:
                display = s["title"]
                tooltip = f"{s['title']}\nUpdated {s['updated_at'].replace('T', ' ')[:16]}"

            item = QListWidgetItem(display)
            item.setData(Qt.UserRole, s["id"])
            item.setToolTip(tooltip)
            if is_fork:
                item.setForeground(QColor(_dark))
            self._list.addItem(item)
            if s["id"] == current_id:
                self._list.setCurrentItem(item)

        self._list.blockSignals(False)
        self._refresh_tools(workspace_id)

    def mark_active_sessions(self, active_ids: set) -> None:
        """
        Visually mark sessions that are queued or running with a « ⟳ » prefix.
        Clears the prefix for sessions no longer active.
        """
        for i in range(self._list.count()):
            item = self._list.item(i)
            sid  = item.data(Qt.UserRole)
            # Strip any previous indicator before re-evaluating
            raw_title = item.data(Qt.UserRole + 1) or item.text()
            if sid in active_ids:
                item.setData(Qt.UserRole + 1, raw_title)   # stash clean title
                item.setText(f"⟳  {raw_title}")
                item.setToolTip(f"{raw_title}\nProcessing…")
            else:
                stashed = item.data(Qt.UserRole + 1)
                if stashed:
                    item.setText(stashed)
                    item.setData(Qt.UserRole + 1, None)

    def select_session(self, session_id: str) -> None:
        """Highlight the item matching *session_id* without emitting a signal."""
        for i in range(self._list.count()):
            item = self._list.item(i)
            if item.data(Qt.UserRole) == session_id:
                self._list.setCurrentItem(item)
                break

    def current_session_id(self) -> str | None:
        item = self._list.currentItem()
        return item.data(Qt.UserRole) if item else None

    # ── Internals ─────────────────────────────────────────────────────

    def _on_item_changed(self, current: QListWidgetItem, _prev) -> None:
        if current:
            self.session_selected.emit(current.data(Qt.UserRole))

    def _show_context_menu(self, pos) -> None:
        item = self._list.itemAt(pos)
        if not item:
            return
        session_id = item.data(Qt.UserRole)
        if not session_id:  # separator / group header
            return
        menu = QMenu(self)
        rename_act  = menu.addAction("Rename")
        menu.addSeparator()
        archive_act = menu.addAction("📂  Archive Session")
        delete_act  = menu.addAction("Delete")
        action = menu.exec(self._list.mapToGlobal(pos))
        if action == rename_act:
            self._rename(session_id, item)
        elif action == archive_act:
            self._archive(session_id)
        elif action == delete_act:
            self._delete(session_id)

    def _rename(self, session_id: str, item: QListWidgetItem) -> None:
        text, ok = QInputDialog.getText(
            self, "Rename Chat", "New name:", text=item.text().strip().lstrip("⤶").strip()
        )
        if ok and text.strip():
            db.rename_session(session_id, text.strip())
            self.refresh(self._current_workspace_id)

    def _archive(self, session_id: str) -> None:
        reply = QMessageBox.question(
            self, "Archive Chat",
            "Archive this chat session? It will be hidden but not deleted.",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            db.archive_session(session_id)
            self.refresh(self._current_workspace_id)

    def _delete(self, session_id: str) -> None:
        reply = QMessageBox.question(
            self, "Delete Chat",
            "Delete this chat session and all its messages?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            db.delete_session(session_id)
            self.refresh(self._current_workspace_id)

    def _refresh_tools(self, workspace_id: str | None) -> None:
        """Repopulate the tools section for the given workspace."""
        from app.agent.tools import TOOL_MAP
        while self._tools_row.count():
            item = self._tools_row.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._tool_buttons.clear()
        self._selected_tool_id = None
        self._tool_detail_card.hide()

        tool_ids: list[str] = []
        if workspace_id:
            ws = db.get_workspace(workspace_id)
            if ws:
                tool_ids = ws.get("tool_ids") or []

        if not tool_ids:
            placeholder = QLabel("No tools enabled")
            placeholder.setStyleSheet(
                f"color: {theme.TEXT_MUTED}; font-style: italic; font-size: 11px;"
            )
            self._tools_row.addWidget(placeholder)
            return

        for name in tool_ids:
            btn = QPushButton(name)
            btn.setObjectName("workspace_tool_btn")
            btn.setProperty("active", False)
            btn.setToolTip(f"Show details for {name}")
            btn.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            btn.clicked.connect(lambda _=False, tid=name: self._toggle_tool_detail(tid))
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            self._tool_buttons[name] = btn
            self._tools_row.addWidget(btn)

    def _update_workspace_summary(self, workspace_id: str | None, session_count: int) -> None:
        if not workspace_id:
            self._workspace_name.setText("No workspace selected")
            self._workspace_meta.setText("Choose a workspace to load its chats and fixed tools.")
            return

        workspace = db.get_workspace(workspace_id)
        if not workspace:
            self._workspace_name.setText("Workspace not found")
            self._workspace_meta.setText("The selected workspace could not be loaded.")
            return

        tool_count = len(workspace.get("tool_ids") or [])
        self._workspace_name.setText(workspace["name"])
        self._workspace_name.setToolTip("The currently active workspace")
        self._workspace_meta.setText(
            f"{session_count} chat{'s' if session_count != 1 else ''} in this workspace"
        )

    def _toggle_tool_detail(self, tool_id: str) -> None:
        if self._selected_tool_id == tool_id and self._tool_detail_card.isVisible():
            self._selected_tool_id = None
            self._tool_detail_card.hide()
            self._update_tool_button_states()
            return
        self._show_tool_detail(tool_id)

    def _show_tool_detail(self, tool_id: str) -> None:
        from app.agent.tools import TOOL_MAP

        tool = TOOL_MAP.get(tool_id)
        if not tool:
            self._tool_detail_card.hide()
            return

        self._selected_tool_id = tool_id
        self._tool_detail_name.setText(tool_id)
        self._tool_detail_body.setText(tool.description)
        self._tool_detail_card.show()
        self._update_tool_button_states()

    def _update_tool_button_states(self) -> None:
        for tool_id, btn in self._tool_buttons.items():
            btn.setProperty("active", tool_id == self._selected_tool_id)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            btn.update()
