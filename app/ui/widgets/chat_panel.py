"""
ChatPanel — scrollable bubble area, typing indicator, and input bar.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QMenu, QPushButton, QScrollArea,
    QTextEdit, QVBoxLayout, QLabel, QWidget,
)

from app.ui import theme
from app.ui.widgets.bubble import ErrorRetryBubble, MessageBubble
from app.ui.widgets.prompt_pills import PromptPillsBar


class ChatPanel(QWidget):
    message_sent    = Signal(str)          # user message text
    fork_requested  = Signal(str)          # message_id to fork up to ("" = whole session)
    retry_requested = Signal(str)          # original user message content to retry
    edit_requested  = Signal(str, str)     # (message_id, new_content) edit-and-resend

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._is_busy = False
        self._fork_enabled = False   # set by show_fork_button()
        self._pills_user_hidden = False  # user toggled bar off via ⋮ menu
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        # ── Scroll area for bubbles ────────────────────────────────────
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)

        self._bubble_container = QWidget()
        self._bubble_container.setObjectName("chat_canvas")
        self._bubble_layout    = QVBoxLayout(self._bubble_container)
        self._bubble_layout.setContentsMargins(16, 16, 16, 16)
        self._bubble_layout.setSpacing(8)
        self._bubble_layout.addStretch()

        self._scroll.setWidget(self._bubble_container)
        layout.addWidget(self._scroll, 1)

        # ── Prompt pills bar ──────────────────────────────────────────
        self._pills = PromptPillsBar()
        self._pills.prompt_selected.connect(self._on_pill_selected)
        layout.addWidget(self._pills)

        # ── Typing indicator ──────────────────────────────────────────
        self._typing = QLabel("Agent is thinking…")
        self._typing.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-style: italic; padding: 4px 16px;"
        )
        self._typing.hide()
        layout.addWidget(self._typing)

        # ── Input bar ─────────────────────────────────────────────────
        input_frame = QFrame()
        input_frame.setObjectName("composer_frame")
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 10, 12, 10)
        input_layout.setSpacing(6)

        # Text input row — input + send button side by side
        text_row = QHBoxLayout()
        text_row.setSpacing(10)

        self._input = QTextEdit()
        self._input.setObjectName("chat_input")
        self._input.setPlaceholderText("Ask anything… (Ctrl+Enter to send)")
        self._input.setFixedHeight(60)
        self._input.setAcceptRichText(False)
        self._input.setToolTip("Message composer. Press Ctrl+Enter to send.")
        text_row.addWidget(self._input, 1)

        send_btn = QPushButton("↑")
        send_btn.setObjectName("send_btn")
        send_btn.setFixedSize(44, 44)
        send_btn.clicked.connect(self._send)
        send_btn.setToolTip("Send (Ctrl+Enter)")
        text_row.addWidget(send_btn)
        input_layout.addLayout(text_row)

        # ── Bottom row: fork button ────────────────────────────────────────
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)

        self._fork_btn = QPushButton("⑂  Copy to workspace…")
        self._fork_btn.setToolTip("Copy this conversation to another workspace")
        self._fork_btn.setObjectName("flat_btn")
        self._fork_btn.setStyleSheet(
            f"QPushButton {{ color: {theme.TEXT_MUTED}; font-size: 11px;"
            f" background: transparent; border: none; padding: 2px 6px; }}"
            f"QPushButton:hover {{ color: {theme.TEXT_PRIMARY}; }}"
        )
        self._fork_btn.clicked.connect(self._on_fork_clicked)
        self._fork_btn.setVisible(False)  # shown only when a session is active
        bottom_row.addWidget(self._fork_btn)
        bottom_row.addStretch(1)
        input_layout.addLayout(bottom_row)
        layout.addWidget(input_frame)

        # Ctrl+Enter shortcut
        send_shortcut = QShortcut(QKeySequence("Ctrl+Return"), self._input)
        send_shortcut.activated.connect(self._send)

    # ── Public API ────────────────────────────────────────────────────

    def load_session(self, messages: list[dict]) -> None:
        """Clear the bubble area and populate it with stored messages."""
        self.clear()
        for msg in messages:
            if msg["role"] in ("user", "assistant"):
                self.append_bubble(
                    msg["role"], msg["content"],
                    msg.get("metadata"), msg.get("id"),
                )
        QTimer.singleShot(80, self._scroll_to_last_user)

    def load_prompts(self, workspace_id: str) -> None:
        """Reload quick-prompt pills for the given workspace."""
        self._pills_user_hidden = False   # reset per-workspace
        self._pills.load(workspace_id)

    def set_workspace_context(self, workspace: dict | None, session_count: int) -> None:
        return

    def set_session_context(self, session: dict | None) -> None:
        return

    def clear(self) -> None:
        """Remove all message bubbles (index 0 is the spacer stretch)."""
        while self._bubble_layout.count() > 1:
            item = self._bubble_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def append_bubble(
        self,
        role: str,
        content: str,
        metadata: dict | None = None,
        message_id: str | None = None,
    ) -> None:
        bubble = MessageBubble(role, content, metadata, message_id)
        bubble.fork_requested.connect(self.fork_requested)
        bubble.retry_requested.connect(self.retry_requested)
        bubble.edit_requested.connect(self.edit_requested)
        self._bubble_layout.insertWidget(self._bubble_layout.count() - 1, bubble)
        QTimer.singleShot(50, self._scroll_to_bottom)

    def append_error_bubble(
        self,
        title: str,
        detail: str,
        retry_label: str,
        retry_callback,
    ) -> None:
        bubble = ErrorRetryBubble(title, detail, retry_label, retry_callback)
        self._bubble_layout.insertWidget(self._bubble_layout.count() - 1, bubble)
        QTimer.singleShot(50, self._scroll_to_bottom)

    def set_busy(self, busy: bool) -> None:
        self._is_busy = busy
        self._typing.setVisible(busy)
        self._input.setReadOnly(busy)

    def show_fork_button(self, visible: bool) -> None:
        """Track whether the Copy to workspace action should be enabled."""
        self._fork_enabled = visible

    # ── Internals ───────────────────────────────────────────────────

    def _show_kebab_menu(self) -> None:
        menu = QMenu(self)

        # ── Prompt actions ──────────────────────────────────────────
        add_act = menu.addAction("✚  Add quick-prompt…")
        if self._pills.has_prompts():
            if self._pills_user_hidden:
                toggle_act = menu.addAction("📌  Show prompt bar")
            else:
                toggle_act = menu.addAction("✕  Hide prompt bar")
        else:
            toggle_act = None

        # ── Session actions ──────────────────────────────────────────
        if self._fork_enabled:
            menu.addSeparator()
            fork_act = menu.addAction("③  Copy to workspace…")
        else:
            fork_act = None

        chosen = menu.exec(self._kebab_btn.mapToGlobal(
            self._kebab_btn.rect().bottomLeft()
        ))

        if chosen == add_act:
            self._pills.open_add_dialog()
        elif toggle_act and chosen == toggle_act:
            self._pills_user_hidden = not self._pills_user_hidden
            if not self._pills_user_hidden:
                self._pills.setVisible(self._pills.has_prompts())
            else:
                self._pills.hide()
        elif fork_act and chosen == fork_act:
            self.fork_requested.emit("")

    def _on_pill_selected(self, text: str) -> None:
        """Insert pill text into the composer (append if composer already has content)."""
        current = self._input.toPlainText()
        if current.strip():
            self._input.setPlainText(current.rstrip() + "\n" + text)
        else:
            self._input.setPlainText(text)
        self._input.setFocus()
        # Move cursor to end
        cursor = self._input.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self._input.setTextCursor(cursor)

    def _send(self) -> None:
        if self._is_busy:
            return
        text = self._input.toPlainText().strip()
        if not text:
            return
        self._input.clear()
        self.message_sent.emit(text)

    def _scroll_to_bottom(self) -> None:
        sb = self._scroll.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _scroll_to_last_user(self) -> None:
        """Scroll the view so the last user bubble is visible at the top of the viewport."""
        last_user_widget = None
        for i in range(self._bubble_layout.count()):
            item = self._bubble_layout.itemAt(i)
            widget = item.widget() if item else None
            if widget and getattr(widget, "role", None) == "user":
                last_user_widget = widget
        if last_user_widget is None:
            self._scroll_to_bottom()
            return
        # Ensure geometry is finalised before scrolling
        self._bubble_container.updateGeometry()
        pos_y = last_user_widget.mapTo(self._bubble_container, last_user_widget.rect().topLeft()).y()
        self._scroll.verticalScrollBar().setValue(max(0, pos_y - 12))

    # _on_fork_clicked removed — fork is now triggered from _show_kebab_menu