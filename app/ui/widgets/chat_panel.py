"""
ChatPanel — scrollable bubble area, typing indicator, and input bar.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QMenu, QPushButton, QScrollArea,
    QStackedWidget, QTextEdit, QVBoxLayout, QLabel, QWidget,
)

from app.ui import theme
from app.ui.widgets.bubble import ErrorRetryBubble, MessageBubble
from app.ui.widgets.prompt_pills import PromptPillsBar


class ChatPanel(QWidget):
    message_sent    = Signal(str)
    fork_requested  = Signal(str)
    retry_requested = Signal(str)
    edit_requested  = Signal(str, str)

    _MAX_CACHE: int = 12  # max rendered sessions kept in memory

    def __init__(self, parent=None):
        super().__init__(parent)
        self._is_busy = False
        self._fork_enabled = False
        self._pills_user_hidden = False
        # Session render cache: keeps QScrollArea widgets alive across switches
        self._session_cache: dict[str, tuple] = {}   # session_id -> (QScrollArea, QVBoxLayout)
        self._cache_order: list[str] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        # Stacked widget — one scroll-page per cached session
        self._chat_stack = QStackedWidget()
        layout.addWidget(self._chat_stack, 1)

        # Initial placeholder page (replaced on first load_session call)
        self._msg_scroll, self._bubble_container, self._bubble_layout = self._make_scroll_page()
        self._chat_stack.addWidget(self._msg_scroll)

        # Typing indicator
        self._typing = QLabel("Agent is thinking...")
        self._typing.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-style: italic; padding: 4px 16px;"
        )
        self._typing.hide()
        layout.addWidget(self._typing)

        # Input frame
        input_frame = QFrame()
        input_frame.setObjectName("composer_frame")
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 10, 12, 10)
        input_layout.setSpacing(6)

        # Prompt pills (hidden when empty or user-toggled off)
        self._pills = PromptPillsBar()
        self._pills.prompt_selected.connect(self._on_pill_selected)
        input_layout.addWidget(self._pills)

        # Text input row: input | kebab | send
        text_row = QHBoxLayout()
        text_row.setSpacing(6)
        self._input = QTextEdit()
        self._input.setObjectName("chat_input")
        self._input.setPlaceholderText("Ask anything... (Ctrl+Enter to send)")
        self._input.setFixedHeight(60)
        self._input.setAcceptRichText(False)
        self._input.setToolTip("Message composer. Press Ctrl+Enter to send.")
        text_row.addWidget(self._input, 1)

        self._kebab_btn = QPushButton("\u22ee")
        self._kebab_btn.setObjectName("kebab_btn")
        self._kebab_btn.setFixedSize(28, 44)
        self._kebab_btn.setToolTip("More options")
        self._kebab_btn.setCursor(Qt.PointingHandCursor)
        self._kebab_btn.clicked.connect(self._show_kebab_menu)
        text_row.addWidget(self._kebab_btn)

        send_btn = QPushButton("\u2191")
        send_btn.setObjectName("send_btn")
        send_btn.setFixedSize(44, 44)
        send_btn.clicked.connect(self._send)
        send_btn.setToolTip("Send (Ctrl+Enter)")
        text_row.addWidget(send_btn)

        input_layout.addLayout(text_row)
        layout.addWidget(input_frame)

        send_shortcut = QShortcut(QKeySequence("Ctrl+Return"), self._input)
        send_shortcut.activated.connect(self._send)

    # Public API

    def _make_scroll_page(self):
        """Create a fresh (scroll_area, bubble_container, bubble_layout) triple."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        container = QWidget()
        container.setObjectName("chat_canvas")
        blay = QVBoxLayout(container)
        blay.setContentsMargins(16, 16, 16, 16)
        blay.setSpacing(8)
        blay.addStretch()
        scroll.setWidget(container)
        return scroll, container, blay

    def load_session(self, messages, session_id=None):
        """Render messages into the chat area, using a cached scroll page if available."""
        if session_id and session_id in self._session_cache:
            scroll, blay = self._session_cache[session_id]
            self._msg_scroll = scroll
            self._bubble_layout = blay
            self._bubble_container = scroll.widget()
            self._chat_stack.setCurrentWidget(scroll)
            self._cache_order.remove(session_id)
            self._cache_order.append(session_id)
            QTimer.singleShot(80, self._scroll_to_last_user)
            return

        scroll, container, blay = self._make_scroll_page()
        self._msg_scroll = scroll
        self._bubble_container = container
        self._bubble_layout = blay

        for msg in messages:
            if msg["role"] in ("user", "assistant"):
                self.append_bubble(
                    msg["role"], msg["content"],
                    msg.get("metadata"), msg.get("id"),
                )

        if session_id:
            if len(self._session_cache) >= self._MAX_CACHE:
                oldest = self._cache_order.pop(0)
                old_scroll, _ = self._session_cache.pop(oldest)
                self._chat_stack.removeWidget(old_scroll)
                old_scroll.deleteLater()
            self._chat_stack.addWidget(scroll)
            self._session_cache[session_id] = (scroll, blay)
            self._cache_order.append(session_id)
        else:
            self._chat_stack.addWidget(scroll)

        self._chat_stack.setCurrentWidget(scroll)
        QTimer.singleShot(80, self._scroll_to_last_user)

    def invalidate_session(self, session_id: str) -> None:
        """Remove a session's cached scroll page so the next load rebuilds from DB."""
        if session_id in self._session_cache:
            scroll, _ = self._session_cache.pop(session_id)
            self._cache_order.remove(session_id)
            self._chat_stack.removeWidget(scroll)
            scroll.deleteLater()

    def load_prompts(self, workspace_id):
        self._pills_user_hidden = False
        self._pills.load(workspace_id)

    def set_workspace_context(self, workspace, session_count):
        return

    def set_session_context(self, session):
        return

    def clear(self):
        while self._bubble_layout.count() > 1:
            item = self._bubble_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def append_bubble(self, role, content, metadata=None, message_id=None):
        bubble = MessageBubble(role, content, metadata, message_id)
        bubble.fork_requested.connect(self.fork_requested)
        bubble.retry_requested.connect(self.retry_requested)
        bubble.edit_requested.connect(self.edit_requested)
        self._bubble_layout.insertWidget(self._bubble_layout.count() - 1, bubble)
        QTimer.singleShot(50, self._scroll_to_bottom)

    def append_error_bubble(self, title, detail, retry_label, retry_callback):
        bubble = ErrorRetryBubble(title, detail, retry_label, retry_callback)
        self._bubble_layout.insertWidget(self._bubble_layout.count() - 1, bubble)
        QTimer.singleShot(50, self._scroll_to_bottom)

    def set_busy(self, busy):
        self._is_busy = busy
        self._typing.setVisible(busy)
        self._input.setReadOnly(busy)

    def show_fork_button(self, visible):
        self._fork_enabled = visible

    # Internals

    def _show_kebab_menu(self):
        menu = QMenu(self)
        add_act = menu.addAction("\u271a  Add quick-prompt...")
        if self._pills.has_prompts():
            lbl = "\u2715  Hide prompt bar" if not self._pills_user_hidden else "\U0001f4cc  Show prompt bar"
            toggle_act = menu.addAction(lbl)
        else:
            toggle_act = None
        fork_act = None
        if self._fork_enabled:
            menu.addSeparator()
            fork_act = menu.addAction("\u2462  Copy to workspace...")
        chosen = menu.exec(self._kebab_btn.mapToGlobal(
            self._kebab_btn.rect().bottomLeft()
        ))
        if chosen == add_act:
            self._pills.open_add_dialog()
        elif toggle_act and chosen == toggle_act:
            self._pills_user_hidden = not self._pills_user_hidden
            if self._pills_user_hidden:
                self._pills.hide()
            else:
                self._pills.setVisible(self._pills.has_prompts())
        elif fork_act and chosen == fork_act:
            self.fork_requested.emit("")

    def _on_pill_selected(self, text):
        current = self._input.toPlainText()
        if current.strip():
            self._input.setPlainText(current.rstrip() + "\n" + text)
        else:
            self._input.setPlainText(text)
        self._input.setFocus()
        cursor = self._input.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self._input.setTextCursor(cursor)

    def _send(self):
        if self._is_busy:
            return
        text = self._input.toPlainText().strip()
        if not text:
            return
        self._input.clear()
        self.message_sent.emit(text)

    def _scroll_to_bottom(self):
        sb = self._msg_scroll.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _scroll_to_last_user(self):
        last_user_widget = None
        for i in range(self._bubble_layout.count()):
            item = self._bubble_layout.itemAt(i)
            widget = item.widget() if item else None
            if widget and getattr(widget, "role", None) == "user":
                last_user_widget = widget
        if last_user_widget is None:
            self._scroll_to_bottom()
            return
        self._bubble_container.updateGeometry()
        pos_y = last_user_widget.mapTo(
            self._bubble_container, last_user_widget.rect().topLeft()
        ).y()
        self._msg_scroll.verticalScrollBar().setValue(max(0, pos_y - 12))
