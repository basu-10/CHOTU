"""
Chat message bubble widgets.

MessageBubble   — renders a single user or assistant message in markdown,
                  with copy / fork / details action buttons.
ErrorRetryBubble — displays a workflow error with Retry and Dismiss actions.
"""

from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMenu,
    QPushButton, QSizePolicy, QTextEdit, QVBoxLayout, QWidget,
)

from app.ui import theme
from app.ui.widgets.auto_text_browser import AutoTextBrowser


# ── ErrorRetryBubble ──────────────────────────────────────────────────────────

class ErrorRetryBubble(QFrame):
    """Displays a workflow error with Retry / Dismiss actions in the chat area."""

    def __init__(
        self,
        title: str,
        detail: str,
        retry_label: str,
        retry_callback,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 2, 0, 2)

        self._bubble_frame = QFrame()
        self._bubble_frame.setObjectName("err_bubble")
        vl = QVBoxLayout(self._bubble_frame)
        vl.setContentsMargins(14, 10, 14, 10)
        vl.setSpacing(6)

        self._err_title_lbl = QLabel(f"\u26a0\u2002 {title}")
        self._err_title_lbl.setStyleSheet(
            "font-weight: bold; font-size: 12px; background: transparent;"
        )
        vl.addWidget(self._err_title_lbl)

        self._err_detail_lbl: QLabel | None = None
        if detail:
            self._err_detail_lbl = QLabel(detail)
            self._err_detail_lbl.setWordWrap(True)
            self._err_detail_lbl.setStyleSheet(
                "font-size: 11px; "
                "font-family: 'Courier New', monospace; background: transparent;"
            )
            self._err_detail_lbl.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            vl.addWidget(self._err_detail_lbl)

        self._apply_err_colors()
        theme.emitter.theme_changed.connect(lambda _: self._apply_err_colors())

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        retry_btn = QPushButton(f"\u21bb\u2002{retry_label}")
        retry_btn.setObjectName("flat_btn")
        retry_btn.setFixedHeight(28)
        retry_btn.clicked.connect(lambda: self._do_retry(retry_callback))
        btn_row.addWidget(retry_btn)
        dismiss_btn = QPushButton("Dismiss")
        dismiss_btn.setObjectName("flat_btn")
        dismiss_btn.setFixedHeight(28)
        dismiss_btn.clicked.connect(self.hide)
        btn_row.addWidget(dismiss_btn)
        btn_row.addStretch()
        vl.addLayout(btn_row)

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        outer.addWidget(self._bubble_frame)
        outer.addWidget(spacer)
        outer.setStretch(0, 3)
        outer.setStretch(1, 1)

    def _apply_err_colors(self) -> None:
        dark        = theme.current_is_dark()
        err_bg      = "#1e1508" if dark else "#fffbeb"
        err_border  = "#4a3510" if dark else "#f59e0b"
        err_title   = "#b09050" if dark else "#92400e"
        err_detail  = "#907868" if dark else "#b45309"
        self._bubble_frame.setStyleSheet(
            f"QFrame#err_bubble {{ background-color: {err_bg}; border-radius: 8px; "
            f"border: 1px solid {err_border}; }}"
        )
        self._err_title_lbl.setStyleSheet(
            f"color: {err_title}; font-weight: bold; font-size: 12px; background: transparent;"
        )
        if self._err_detail_lbl is not None:
            self._err_detail_lbl.setStyleSheet(
                f"color: {err_detail}; font-size: 11px; "
                "font-family: 'Courier New', monospace; background: transparent;"
            )

    def _do_retry(self, callback) -> None:
        self.hide()
        callback()


# ── MessageBubble ─────────────────────────────────────────────────────────────

class MessageBubble(QFrame):
    """A chat message bubble with an action bar (copy / fork / details)."""

    fork_requested  = Signal(str)        # emits message_id (or "" for whole session)
    retry_requested = Signal(str)        # emits original message content (user bubbles only)
    edit_requested  = Signal(str, str)   # emits (message_id, new_content)

    def __init__(
        self,
        role: str,
        content: str,
        metadata: dict | None = None,
        message_id: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.role        = role
        self._content    = content
        self._metadata   = metadata or {}
        self._message_id = message_id or ""
        self._is_user    = role == "user"
        self._setup(role, content)
        theme.emitter.theme_changed.connect(lambda _: self.refresh_theme())

    def refresh_theme(self) -> None:
        """Re-apply all inline styles to match the current theme palette."""
        is_user = self._is_user
        bg     = theme.USER_BUBBLE if is_user else theme.BOT_BUBBLE
        border = theme.ACCENT      if is_user else theme.BORDER_COLOR
        self._bubble_frame.setStyleSheet(
            f"QFrame#bubble {{ background-color: {bg}; border-radius: 8px; "
            f"border: 1px solid {border}; }}"
        )
        role_color = theme.ACCENT if is_user else theme.ACCENT_HOVER
        self._role_label.setStyleSheet(
            f"color: {role_color}; "
            "font-size: 10px; font-weight: 700; letter-spacing: 1.2px; background: transparent;"
        )
        self._text_view.document().setDefaultStyleSheet(self._html_css())
        # re-render markdown so the new CSS takes effect
        normalised = re.sub(r'<br\s*/?>', '\n', self._content, flags=re.IGNORECASE)
        self._text_view.setMarkdown(normalised)
        for btn in self._action_btns:
            btn.setStyleSheet(self._action_btn_css())
        if hasattr(self, "_edit_input"):
            self._edit_input.setStyleSheet(
                f"QTextEdit {{ background: {theme.BG_LIGHT}; color: {theme.TEXT_PRIMARY}; "
                f"border: 1px solid {theme.ACCENT}; border-radius: 6px; "
                f"font-size: 13px; padding: 4px; }}"
            )

    def _html_css(self) -> str:
        return f"""
            body  {{ color: {theme.TEXT_PRIMARY}; font-family: 'Segoe UI', Arial, sans-serif;
                     font-size: 13px; background: transparent; margin: 0; padding: 0; }}
            table {{ border-collapse: collapse; width: auto; min-width: 100%; margin: 6px 0; }}
            th    {{ background: {theme.BG_LIGHT}; color: {theme.ACCENT_HOVER}; padding: 6px 10px;
                     border: 1px solid {theme.BORDER_COLOR}; font-weight: bold; text-align: left; }}
            td    {{ padding: 5px 10px; border: 1px solid {theme.BORDER_COLOR};
                     color: {theme.TEXT_PRIMARY}; vertical-align: top; }}
            tr:nth-child(even) td {{ background: {theme.BG_MEDIUM}; }}
            code  {{ background: {theme.BG_LIGHT}; color: {theme.ACCENT_HOVER}; padding: 1px 4px;
                     border-radius: 3px; font-family: 'Courier New', monospace; font-size: 12px; }}
            pre   {{ background: {theme.BG_LIGHT}; padding: 10px; border-radius: 6px;
                     border: 1px solid {theme.BORDER_COLOR}; overflow-x: auto; }}
            pre code {{ background: transparent; padding: 0; }}
            a     {{ color: {theme.ACCENT_HOVER}; }}
            h1,h2,h3,h4 {{ color: {theme.ACCENT_HOVER}; margin: 8px 0 4px 0; }}
            ul,ol {{ margin: 4px 0; padding-left: 20px; }}
            li    {{ margin: 2px 0; }}
            blockquote {{ border-left: 3px solid {theme.ACCENT}; margin: 4px 0;
                          padding-left: 10px; color: {theme.TEXT_MUTED}; }}
            """

    def _action_btn_css(self) -> str:
        return (
            f"QPushButton {{ background: transparent; color: {theme.TEXT_MUTED}; "
            f"border: 1px solid transparent; border-radius: 6px; font-size: 11px; padding: 0; }}"
            f"QPushButton:hover {{ color: {theme.TEXT_PRIMARY}; "
            f"border-color: {theme.BORDER_COLOR}; background: {theme.BG_LIGHT}; }}"
            f"QPushButton:pressed {{ background: {theme.ACCENT}; color: white; "
            f"border-color: {theme.ACCENT}; }}"
        )

    def _setup(self, role: str, content: str) -> None:
        from app.ui.widgets.dialogs import MetadataDialog

        is_user = self._is_user
        bg      = theme.USER_BUBBLE if is_user else theme.BOT_BUBBLE
        border  = theme.ACCENT if is_user else theme.BORDER_COLOR

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 2, 0, 2)
        outer.setSpacing(0)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        self._bubble_frame = QFrame()
        self._bubble_frame.setObjectName("bubble")
        self._bubble_frame.setToolTip("User message" if is_user else "Assistant message")
        self._bubble_frame.setStyleSheet(
            f"QFrame#bubble {{ background-color: {bg}; border-radius: 8px; "
            f"border: 1px solid {border}; }}"
        )

        vl = QVBoxLayout(self._bubble_frame)
        vl.setContentsMargins(14, 10, 14, 8)
        vl.setSpacing(4)

        self._role_label = QLabel("YOU" if is_user else "ASSISTANT")
        role_lbl_color = theme.ACCENT if is_user else theme.ACCENT_HOVER
        self._role_label.setStyleSheet(
            f"color: {role_lbl_color}; "
            "font-size: 10px; font-weight: 700; letter-spacing: 1.2px; background: transparent;"
        )
        vl.addWidget(self._role_label)

        self._text_view = AutoTextBrowser()
        text_view = self._text_view
        text_view.document().setDefaultStyleSheet(self._html_css())
        normalised = re.sub(r'<br\s*/?>', '\n', content, flags=re.IGNORECASE)
        text_view.setMarkdown(normalised)
        text_view.setStyleSheet("QTextBrowser { background: transparent; border: none; }")
        text_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        text_view.customContextMenuRequested.connect(
            lambda pos: self._show_context_menu(text_view.mapToGlobal(pos))
        )
        vl.addWidget(text_view)

        # ── action bar ────────────────────────────────────────────────
        action_bar = QHBoxLayout()
        action_bar.setContentsMargins(0, 2, 0, 0)
        action_bar.setSpacing(4)
        action_bar.addStretch()

        self._action_btns: list[QPushButton] = []

        def _make_action_btn(icon_text: str, tooltip: str) -> QPushButton:
            btn = QPushButton(icon_text)
            btn.setToolTip(tooltip)
            btn.setFixedSize(26, 22)
            btn.setStyleSheet(self._action_btn_css())
            self._action_btns.append(btn)
            return btn

        copy_btn = _make_action_btn("⎘", "Copy to clipboard")
        copy_btn.clicked.connect(
            lambda: QApplication.clipboard().setText(self._content)
        )
        action_bar.addWidget(copy_btn)

        if is_user:
            edit_btn = _make_action_btn("✎", "Edit and resend")
            edit_btn.clicked.connect(self._on_edit_click)
            action_bar.addWidget(edit_btn)

            retry_btn = _make_action_btn("↺", "Retry this message")
            retry_btn.clicked.connect(
                lambda: self.retry_requested.emit(self._content)
            )
            action_bar.addWidget(retry_btn)

        if not is_user:
            fork_btn = _make_action_btn("⎇", "Fork chat from here")
            fork_btn.clicked.connect(
                lambda: self.fork_requested.emit(self._message_id)
            )
            action_bar.addWidget(fork_btn)

        if not is_user or self._metadata:
            details_btn = _make_action_btn("ⓘ", "Show metadata / details")
            details_btn.clicked.connect(
                lambda: MetadataDialog(self._metadata, parent=self).exec()
            )
            action_bar.addWidget(details_btn)

        vl.addLayout(action_bar)

        # ── inline edit zone (hidden by default, user bubbles only) ──────
        if is_user:
            self._edit_zone = QWidget()
            ez = QVBoxLayout(self._edit_zone)
            ez.setContentsMargins(0, 4, 0, 0)
            ez.setSpacing(4)

            self._edit_input = QTextEdit()
            self._edit_input.setAcceptRichText(False)
            self._edit_input.setMinimumHeight(60)
            self._edit_input.setStyleSheet(
                f"QTextEdit {{ background: {theme.BG_LIGHT}; color: {theme.TEXT_PRIMARY}; "
                f"border: 1px solid {theme.ACCENT}; border-radius: 6px; "
                f"font-size: 13px; padding: 4px; }}"
            )
            ez.addWidget(self._edit_input)

            ez_btns = QHBoxLayout()
            ez_btns.setSpacing(6)
            ez_btns.addStretch()

            _save_btn = QPushButton("✓  Save & resend")
            _save_btn.setObjectName("flat_btn")
            _save_btn.setFixedHeight(26)
            _save_btn.clicked.connect(self._on_edit_save)
            ez_btns.addWidget(_save_btn)

            _cancel_btn = QPushButton("✗  Cancel")
            _cancel_btn.setObjectName("flat_btn")
            _cancel_btn.setFixedHeight(26)
            _cancel_btn.clicked.connect(self._on_edit_cancel)
            ez_btns.addWidget(_cancel_btn)

            ez.addLayout(ez_btns)
            self._edit_zone.hide()
            vl.addWidget(self._edit_zone)

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        if is_user:
            row.addWidget(spacer)
            row.addWidget(self._bubble_frame)
            row.setStretch(0, 1)
            row.setStretch(1, 3)
        else:
            row.addWidget(self._bubble_frame)
            row.addWidget(spacer)
            row.setStretch(0, 3)
            row.setStretch(1, 1)

        outer.addLayout(row)

    # ── Edit helpers (user bubbles only) ──────────────────────────────

    def _on_edit_click(self) -> None:
        self._edit_input.setPlainText(self._content)
        self._text_view.hide()
        self._edit_zone.show()
        self._edit_input.setFocus()
        cursor = self._edit_input.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self._edit_input.setTextCursor(cursor)

    def _on_edit_save(self) -> None:
        new_text = self._edit_input.toPlainText().strip()
        if not new_text:
            return
        self._edit_zone.hide()
        self._text_view.show()
        self.edit_requested.emit(self._message_id, new_text)

    def _on_edit_cancel(self) -> None:
        self._edit_zone.hide()
        self._text_view.show()

    # ── Context menu ─────────────────────────────────────────────────────────

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        self._show_context_menu(event.globalPos())

    def _show_context_menu(self, global_pos) -> None:
        from app.ui.widgets.dialogs import MetadataDialog
        menu = QMenu(self)
        copy_act = menu.addAction("⎘  Copy message")
        if self._is_user:
            menu.addSeparator()
            edit_act  = menu.addAction("✎  Edit and resend")
            retry_act = menu.addAction("↺  Retry this message")
        else:
            menu.addSeparator()
            fork_act = menu.addAction("⎇  Fork chat from here")
        if not self._is_user or self._metadata:
            menu.addSeparator()
            details_act = menu.addAction("ⓘ  Show details")
        action = menu.exec(global_pos)
        if action is None:
            return
        if action == copy_act:
            QApplication.clipboard().setText(self._content)
        elif self._is_user:
            if action == edit_act:
                self._on_edit_click()
            elif action == retry_act:
                self.retry_requested.emit(self._content)
        else:
            if action == fork_act:
                self.fork_requested.emit(self._message_id)
            elif (not self._is_user or self._metadata) and action == details_act:
                MetadataDialog(self._metadata, parent=self).exec()
