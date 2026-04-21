"""
NotificationManager — transparent overlay that stacks toast notifications
in the top-right corner of its parent widget.

Usage (in MainWindow)
─────────────────────
    self._notif_manager = NotificationManager(self.centralWidget())
    get_notification_service().notification_received.connect(
        self._notif_manager.show_notification
    )

The manager installs an event-filter on its parent so it automatically
resizes and repositions toasts whenever the parent is resized.  No manual
``resizeEvent`` override is needed in the parent class.

Expansion points
────────────────
This module intentionally keeps only the display/dismissal logic.
For a future "Notification Centre" (stored history, unread badge, etc.)
subclass or compose with this manager and connect to ``notification_shown``.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRect, Qt, Signal
from PySide6.QtWidgets import QWidget

from app.core.notifications import NotificationEvent
from app.ui.widgets.notification_toast import NotificationToast, _TOAST_WIDTH

# ── Layout constants ──────────────────────────────────────────────────────────

_MARGIN_TOP   = 12   # px gap from the top edge of the parent
_MARGIN_RIGHT = 16   # px gap from the right edge of the parent
_SPACING      = 8    # px vertical gap between stacked toasts
_MAX_VISIBLE  = 4    # oldest toast is force-dismissed when limit is reached


class NotificationManager(QWidget):
    """Invisible overlay container for :class:`NotificationToast` widgets.

    Must be created *after* ``parent`` has been shown (or at least added to a
    layout) so the parent already has a valid size.
    """

    #: Emitted every time a new toast is shown — useful for a future
    #: notification-history panel to record events.
    notification_shown = Signal(object)   # payload: NotificationEvent

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        # The overlay itself must be transparent to mouse events so that clicks
        # on empty areas (no toast at that position) pass through to the
        # underlying chat panel, splitter, etc.
        # Child NotificationToast widgets are NOT affected by this flag — Qt
        # dispatches clicks directly to the child widget at the click position,
        # so toasts remain fully interactive.
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setStyleSheet("background: transparent;")

        self._toasts: list[NotificationToast] = []

        # Listen for parent resize so we can reposition the toast stack.
        parent.installEventFilter(self)

        self._sync_geometry()
        self.raise_()   # ensure we are always painted on top

    # ── Public API ────────────────────────────────────────────────────

    def show_notification(self, event: NotificationEvent) -> None:
        """Create and display a toast for *event*.

        If the stack is already at :data:`_MAX_VISIBLE` the oldest toast is
        dismissed immediately to make room.
        """
        # Drop the oldest if we're at capacity
        if len(self._toasts) >= _MAX_VISIBLE:
            oldest = self._toasts[0]
            oldest.dismissed.disconnect()
            oldest.deleteLater()
            self._toasts.pop(0)

        toast = NotificationToast(event, parent=self)
        toast.dismissed.connect(lambda t=toast: self._on_toast_dismissed(t))
        toast.adjustSize()
        self._toasts.append(toast)
        self._relayout()
        toast.show()
        self.raise_()

        self.notification_shown.emit(event)

    # ── Internals ─────────────────────────────────────────────────────

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Reposition overlay whenever the parent widget is resized."""
        if watched is self.parent() and event.type() == QEvent.Type.Resize:
            self._sync_geometry()
        return False   # never consume events

    def _sync_geometry(self) -> None:
        """Resize the overlay to exactly cover the parent widget."""
        p = self.parent()
        if p:
            self.setGeometry(0, 0, p.width(), p.height())
        self._relayout()

    def _on_toast_dismissed(self, toast: NotificationToast) -> None:
        if toast in self._toasts:
            self._toasts.remove(toast)
        self._relayout()

    def _relayout(self) -> None:
        """Recompute geometry for every visible toast (stack from top-right)."""
        p = self.parent()
        if not p:
            return
        pw = p.width()
        y  = _MARGIN_TOP
        for toast in self._toasts:
            toast.adjustSize()
            w = _TOAST_WIDTH
            x = pw - w - _MARGIN_RIGHT
            toast.setGeometry(QRect(x, y, w, toast.height()))
            y += toast.height() + _SPACING
