"""
StepWidget — collapsible widget that displays one agent step.

Click the widget header to expand / collapse the detail text.
"""

from __future__ import annotations

import weakref

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from app.agent.models import AgentStep
from app.ui import theme
from app.ui.widgets.auto_text_browser import AutoTextBrowser


class StepWidget(QFrame):
    """Collapsible card showing one agent step (thinking / tool_call / result / answer)."""

    def __init__(self, step: AgentStep, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("step_frame")
        self._expanded  = False
        self._step_kind = step.kind
        self.setToolTip("Click to expand or collapse this run detail")
        self._build(step)
        weak_self = weakref.ref(self)

        def _on_theme_changed(_):
            obj = weak_self()
            if obj is not None:
                obj.refresh_theme()

        self._theme_slot = _on_theme_changed
        theme.emitter.theme_changed.connect(self._theme_slot)
        self.destroyed.connect(lambda: theme.emitter.theme_changed.disconnect(self._theme_slot))

    def refresh_theme(self) -> None:
        """Re-apply inline styles after a theme switch."""
        color       = theme.STEP_COLORS.get(self._step_kind, theme.BG_LIGHT)
        border      = theme.STEP_BORDER_COLORS.get(self._step_kind, theme.BORDER_COLOR)
        label_color = theme.STEP_LABEL_COLORS.get(self._step_kind, theme.TEXT_PRIMARY)
        self.setStyleSheet(
            f"QFrame#step_frame {{ background: {color}; "
            f"border-top-right-radius: 10px; border-bottom-right-radius: 10px; "
            f"border-top-left-radius: 4px; border-bottom-left-radius: 4px; "
            f"border: 1px solid {border}; border-left: 3px solid {label_color}; }}"
            f"QFrame#step_frame:hover {{ border: 1px solid {border}; "
            f"border-left: 3px solid {label_color}; background: {color}; }}"
        )
        self._title_label.setStyleSheet(
            f"color: {label_color}; font-weight: bold; "
            f"font-size: 12px; background: transparent;"
        )
        self._arrow_lbl.setStyleSheet(
            f"color: {label_color}; font-size: 10px; background: transparent;"
        )
        self._detail_label.setStyleSheet(
            f"QTextBrowser {{ color: {theme.TEXT_MUTED}; font-size: 11px; "
            f"font-family: 'Courier New', monospace; background: transparent; border: none; padding: 0; }}"
        )

    def _build(self, step: AgentStep) -> None:

        color       = theme.STEP_COLORS.get(step.kind, theme.BG_LIGHT)
        border      = theme.STEP_BORDER_COLORS.get(step.kind, theme.BORDER_COLOR)
        label_color = theme.STEP_LABEL_COLORS.get(step.kind, theme.TEXT_PRIMARY)

        self.setStyleSheet(
            f"QFrame#step_frame {{ background: {color}; "
            f"border-top-right-radius: 10px; border-bottom-right-radius: 10px; "
            f"border-top-left-radius: 4px; border-bottom-left-radius: 4px; "
            f"border: 1px solid {border}; border-left: 3px solid {label_color}; }}"
            f"QFrame#step_frame:hover {{ border: 1px solid {border}; "
            f"border-left: 3px solid {label_color}; background: {color}; }}"
        )
        self.setContentsMargins(0, 0, 0, 0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(4)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)
        icon   = {
            "thinking":    "◎",
            "tool_call":   "⚡",
            "tool_result": "▤",
            "answer":      "✦",
        }.get(step.kind, "•")

        self._title_label = QLabel(f"{icon}  {step.label}")
        self._title_label.setWordWrap(True)
        self._title_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        self._title_label.setStyleSheet(
            f"color: {label_color}; font-weight: bold; "
            f"font-size: 12px; background: transparent;"
        )
        header.addWidget(self._title_label, 1)

        # Token count badge (shown when context_stats is available)
        ctx = (step.meta or {}).get("context_stats")
        if ctx:
            total = ctx.get("total", 0)
            parts = []
            for key, short in [
                ("plan_prompt",   "plan"),
                ("system_prompt", "sys"),
                ("conv_history",  "hist"),
                ("tool_results",  "tools"),
            ]:
                val = ctx.get(key)
                if val:
                    parts.append(f"{short}:{val:,}")
            tip = "  |  ".join(parts)
            badge = QLabel(f"~{total:,} tok")
            badge.setToolTip(f"Estimated context tokens (chars÷4):\n{tip}")
            badge.setStyleSheet(
                f"QLabel {{ color: {theme.ACCENT}; font-size: 9px; "
                f"background: transparent; font-weight: 600; }}"
            )
            header.addWidget(badge)

        header.addStretch()

        def _make_btn(icon_text: str, tooltip: str) -> QPushButton:
            btn = QPushButton(icon_text)
            btn.setToolTip(tooltip)
            btn.setFixedSize(22, 18)
            btn.setStyleSheet(
                f"QPushButton {{ background: transparent; color: {theme.TEXT_MUTED}; "
                f"border: none; border-radius: 3px; font-size: 10px; padding: 0; }}"
                f"QPushButton:hover {{ color: {label_color}; background: {color}; }}"
            )
            return btn

        copy_btn = _make_btn("⎘", "Copy detail to clipboard")
        copy_btn.clicked.connect(
            lambda: QApplication.clipboard().setText(step.detail)
        )
        header.addWidget(copy_btn)

        if step.meta:
            from app.ui.widgets.dialogs import MetadataDialog
            info_btn = _make_btn("ⓘ", "Show metadata")
            info_btn.clicked.connect(
                lambda: MetadataDialog(step.meta or {}, "Step Details", self).exec()
            )
            header.addWidget(info_btn)

        self._arrow_lbl = QLabel("▸")
        self._arrow_lbl.setStyleSheet(
            f"color: {label_color}; font-size: 10px; background: transparent;"
        )
        header.addWidget(self._arrow_lbl)
        layout.addLayout(header)

        self._detail_label = AutoTextBrowser()
        self._detail_label.setPlainText(step.detail)
        self._detail_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        self._detail_label.setStyleSheet(
            f"QTextBrowser {{ color: {theme.TEXT_MUTED}; font-size: 11px; "
            f"font-family: 'Courier New', monospace; background: transparent; border: none; padding: 0; }}"
        )
        self._detail_label.hide()
        layout.addWidget(self._detail_label)

    def mousePressEvent(self, event) -> None:
        self._expanded = not self._expanded
        self._detail_label.setVisible(self._expanded)
        self._arrow_lbl.setText("▾" if self._expanded else "▸")
        super().mousePressEvent(event)
