"""
TestResultCard — a collapsible card showing one (provider × query) test cell.

Header:  provider badge | query preview | status dot | latency
Body:    list of StepWidgets + final answer text box
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from app.agent.models import AgentStep
from app.ui import theme
from app.ui.widgets.auto_text_browser import AutoTextBrowser
from app.ui.widgets.step_widget import StepWidget


_STATUS_COLORS = {
    "pending": "#64748b",
    "running": "#f59e0b",
    "done":    "#10b981",
    "error":   "#ef4444",
    "stopped": "#8b5cf6",
}

_QUERY_KIND_LABELS = {
    "standalone": "standalone",
    "followup":   "follow-up",
}


class TestResultCard(QFrame):
    """Collapsible card for one (provider × query) test cell result."""

    def __init__(
        self,
        cell_id: str,
        provider_name: str,
        query_text: str,
        query_kind: str,
        query_idx: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("home_card")
        self._cell_id      = cell_id
        self._expanded     = False
        self._step_widgets: list[StepWidget] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ── Header (always visible, click to expand) ───────────────────
        self._header = QFrame()
        self._header.setObjectName("home_card")
        self._header.setCursor(Qt.CursorShape.PointingHandCursor)
        self._header.setToolTip("Click to expand / collapse")
        header_layout = QHBoxLayout(self._header)
        header_layout.setContentsMargins(14, 10, 14, 10)
        header_layout.setSpacing(10)

        # Provider badge
        self._provider_lbl = QLabel(provider_name)
        self._provider_lbl.setStyleSheet(
            f"color: {theme.ACCENT_HOVER}; font-weight: 700; font-size: 12px;"
            f" background: {theme.BG_DARK}; border: 1px solid {theme.BORDER_COLOR};"
            f" border-radius: 4px; padding: 1px 6px;"
        )
        header_layout.addWidget(self._provider_lbl)

        # Query kind pill
        kind_lbl = QLabel(_QUERY_KIND_LABELS.get(query_kind, query_kind))
        kind_lbl.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 10px; letter-spacing: 0.5px;"
            f" background: {theme.BG_MEDIUM}; border-radius: 3px; padding: 1px 5px;"
        )
        header_layout.addWidget(kind_lbl)

        # Query index
        idx_lbl = QLabel(f"#{query_idx + 1}")
        idx_lbl.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        header_layout.addWidget(idx_lbl)

        # Query preview
        preview = (query_text[:80] + "…") if len(query_text) > 80 else query_text
        self._query_lbl = QLabel(preview)
        self._query_lbl.setStyleSheet(
            f"color: {theme.TEXT_PRIMARY}; font-size: 12px;"
        )
        self._query_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        header_layout.addWidget(self._query_lbl, 1)

        # Status dot
        self._status_lbl = QLabel("●  pending")
        self._status_lbl.setStyleSheet(
            f"color: {_STATUS_COLORS['pending']}; font-size: 11px; font-weight: 600;"
        )
        header_layout.addWidget(self._status_lbl)

        # Latency
        self._latency_lbl = QLabel("")
        self._latency_lbl.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        header_layout.addWidget(self._latency_lbl)

        # Expand arrow
        self._arrow = QLabel("▸")
        self._arrow.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 12px; min-width: 14px;"
        )
        header_layout.addWidget(self._arrow)
        outer.addWidget(self._header)

        # ── Body (hidden until expanded) ───────────────────────────────
        self._body = QWidget()
        self._body.hide()
        body_layout = QVBoxLayout(self._body)
        body_layout.setContentsMargins(14, 4, 14, 12)
        body_layout.setSpacing(4)

        # Full query text (in case it was truncated in header)
        if len(query_text) > 80:
            full_q = QLabel(f'Query: "{query_text}"')
            full_q.setWordWrap(True)
            full_q.setStyleSheet(
                f"color: {theme.TEXT_MUTED}; font-size: 11px; font-style: italic;"
            )
            body_layout.addWidget(full_q)

        self._steps_container = QVBoxLayout()
        self._steps_container.setSpacing(3)
        body_layout.addLayout(self._steps_container)

        self._answer_label = QLabel("ANSWER")
        self._answer_label.setObjectName("section_label")
        self._answer_label.hide()
        body_layout.addWidget(self._answer_label)

        self._answer_box = AutoTextBrowser()
        self._answer_box.hide()
        body_layout.addWidget(self._answer_box)

        self._error_lbl = QLabel("")
        self._error_lbl.setWordWrap(True)
        self._error_lbl.setStyleSheet(
            f"color: #ef4444; font-size: 11px; font-family: 'Courier New', monospace;"
        )
        self._error_lbl.hide()
        body_layout.addWidget(self._error_lbl)

        outer.addWidget(self._body)

        # Click on header toggles body
        self._header.mousePressEvent = lambda _: self._toggle()

    # ── Public update API ─────────────────────────────────────────────

    def add_step(self, step: AgentStep) -> None:
        sw = StepWidget(step)
        self._steps_container.addWidget(sw)
        self._step_widgets.append(sw)
        self.set_status("running")

    def set_done(self, answer: str, latency_s: float) -> None:
        import re
        self.set_status("done")
        self._latency_lbl.setText(f"{latency_s:.1f}s")
        if answer.strip():
            self._answer_label.show()
            normalised = re.sub(r'<br\s*/?>', '\n', answer, flags=re.IGNORECASE)
            self._answer_box.setMarkdown(normalised)
            self._answer_box.show()
        # Auto-expand when done
        if not self._expanded:
            self._toggle()

    def set_error(self, error: str) -> None:
        self.set_status("error")
        self._error_lbl.setText(f"Error: {error}")
        self._error_lbl.show()
        if not self._expanded:
            self._toggle()

    def set_status(self, status: str) -> None:
        color = _STATUS_COLORS.get(status, _STATUS_COLORS["pending"])
        self._status_lbl.setText(f"●  {status}")
        self._status_lbl.setStyleSheet(
            f"color: {color}; font-size: 11px; font-weight: 600;"
        )

    # ── Internal ──────────────────────────────────────────────────────

    def _toggle(self) -> None:
        self._expanded = not self._expanded
        self._body.setVisible(self._expanded)
        self._arrow.setText("▾" if self._expanded else "▸")
