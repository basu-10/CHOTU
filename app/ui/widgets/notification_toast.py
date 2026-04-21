"""
NotificationToast — a single self-dismissing notification widget.

Features
────────
- INFO (blue accent) and WARNING (amber) severity styles.
- Auto-dismisses after a configurable timeout (8 s for INFO, 12 s for WARNING)
  shown via a shrinking progress bar along the bottom edge.
- Manual dismiss via the × button or clicking anywhere on the toast.
- Emits ``dismissed`` when done so the manager can remove it from the stack.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from app.core.notifications import INFO, WARNING, NotificationEvent
from app.ui import theme

# ── Constants ─────────────────────────────────────────────────────────────────

_ICONS: dict[str, str] = {INFO: "ℹ", WARNING: "⚠"}
_AUTO_DISMISS_MS: dict[str, int] = {INFO: 8_000, WARNING: 12_000}
_TOAST_WIDTH = 370


class NotificationToast(QWidget):
    """Displays one :class:`~app.core.notifications.NotificationEvent`."""

    dismissed = Signal()

    def __init__(
        self,
        event: NotificationEvent,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._event    = event
        self._ticks    = 100
        self._timer    = QTimer(self)

        self._build_ui(event)
        self._start_countdown()

    # ── UI construction ───────────────────────────────────────────────

    def _build_ui(self, event: NotificationEvent) -> None:
        self.setFixedWidth(_TOAST_WIDTH)
        self.setObjectName("notificationToast")

        is_warn      = event.level == WARNING
        accent_color = "#e09030" if is_warn else theme.ACCENT
        border_color = "#c07820" if is_warn else theme.ACCENT

        self.setStyleSheet(
            f"QWidget#notificationToast {{"
            f"  background: {theme.BG_MEDIUM};"
            f"  border: 1px solid {border_color};"
            f"  border-radius: 8px;"
            f"}}"
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ── Header row: icon · title · source label · close ──────────
        header = QWidget()
        header.setStyleSheet("background: transparent;")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(12, 10, 8, 4)
        hl.setSpacing(8)

        icon_lbl = QLabel(_ICONS.get(event.level, "ℹ"))
        icon_lbl.setStyleSheet(
            f"font-size: 15px; color: {accent_color}; background: transparent;"
        )
        hl.addWidget(icon_lbl)

        title_lbl = QLabel(event.title)
        title_lbl.setStyleSheet(
            f"font-size: 13px; font-weight: 600; color: {theme.TEXT_PRIMARY};"
            f" background: transparent;"
        )
        title_lbl.setWordWrap(False)
        hl.addWidget(title_lbl, 1)

        if event.source:
            src_lbl = QLabel(event.source)
            src_lbl.setStyleSheet(
                f"font-size: 10px; color: {theme.TEXT_MUTED};"
                f" background: transparent; padding-top: 2px;"
            )
            hl.addWidget(src_lbl)

        close_btn = QPushButton("×")
        close_btn.setFixedSize(20, 20)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {theme.TEXT_MUTED};"
            f" font-size: 16px; border: none; padding: 0; }}"
            f"QPushButton:hover {{ color: {theme.TEXT_PRIMARY}; }}"
        )
        close_btn.clicked.connect(self._dismiss)
        hl.addWidget(close_btn)

        outer.addWidget(header)

        # ── Detail text ───────────────────────────────────────────────
        if event.detail.strip():
            detail_lbl = QLabel(event.detail)
            detail_lbl.setWordWrap(True)
            detail_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            detail_lbl.setStyleSheet(
                f"font-size: 12px; color: {theme.TEXT_MUTED};"
                f" background: transparent; padding: 2px 12px 6px 35px;"
            )
            outer.addWidget(detail_lbl)

        # ── Timestamp ─────────────────────────────────────────────────
        if event.timestamp:
            ts_lbl = QLabel(event.timestamp)
            ts_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            ts_lbl.setStyleSheet(
                f"font-size: 10px; color: {theme.TEXT_MUTED};"
                f" background: transparent; padding: 0 10px 4px 0;"
            )
            outer.addWidget(ts_lbl)

        # ── Progress bar (auto-dismiss countdown) ─────────────────────
        self._progress = QProgressBar()
        self._progress.setFixedHeight(3)
        self._progress.setRange(0, 100)
        self._progress.setValue(100)
        self._progress.setTextVisible(False)
        self._progress.setStyleSheet(
            f"QProgressBar {{"
            f"  border: none; border-radius: 0 0 8px 8px; background: transparent;"
            f"}}"
            f"QProgressBar::chunk {{"
            f"  background: {accent_color}; border-radius: 0 0 8px 8px;"
            f"}}"
        )
        outer.addWidget(self._progress)

    # ── Auto-dismiss logic ────────────────────────────────────────────

    def _start_countdown(self) -> None:
        total_ms = _AUTO_DISMISS_MS.get(self._event.level, 8_000)
        interval = max(total_ms // 100, 30)        # ~100 ticks over the duration
        self._timer.setInterval(interval)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _tick(self) -> None:
        self._ticks -= 1
        self._progress.setValue(self._ticks)
        if self._ticks <= 0:
            self._dismiss()

    # ── Interaction ───────────────────────────────────────────────────

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Clicking anywhere on the toast dismisses it."""
        self._dismiss()

    def _dismiss(self) -> None:
        self._timer.stop()
        self.dismissed.emit()
        self.deleteLater()
