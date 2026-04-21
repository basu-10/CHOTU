"""
Notification service — a lightweight signal bus for in-app notifications.

Any module (including non-UI code running in worker threads) can call
``notify(...)`` to dispatch a notification.  The UI layer connects to
``get_notification_service().notification_received`` to display toasts.

Thread safety
─────────────
Qt auto-queues cross-thread signal emissions when the receiver lives in a
different thread, so calling ``notify()`` from a worker thread is safe as
long as the QApplication (and thus the service singleton) already exists —
which is guaranteed once MainWindow has been constructed.

Debouncing
──────────
Each call accepts a ``debounce_key`` (defaults to ``"{source}:{title}"``).
If the same key fires again within ``debounce_secs`` (default 60 s) the
duplicate is silently dropped so workers can't spam the user.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime

from PySide6.QtCore import QObject, Signal

# ── Severity constants ────────────────────────────────────────────────────────

INFO    = "info"
WARNING = "warning"


# ── Event model ───────────────────────────────────────────────────────────────

@dataclass
class NotificationEvent:
    """Immutable description of a single notification."""
    title:     str
    detail:    str
    level:     str = INFO
    source:    str = ""
    timestamp: str = field(
        default_factory=lambda: datetime.now().strftime("%H:%M:%S")
    )


# ── Service ───────────────────────────────────────────────────────────────────

class _NotificationService(QObject):
    """Qt signal bus for notification events.

    Do NOT instantiate directly — use :func:`get_notification_service`.
    """

    notification_received = Signal(object)   # payload: NotificationEvent

    def __init__(self) -> None:
        super().__init__()
        self._recent: dict[str, float] = {}  # debounce key → last emit (monotonic)

    def notify(
        self,
        title:         str,
        detail:        str,
        level:         str   = INFO,
        source:        str   = "",
        debounce_key:  str | None = None,
        debounce_secs: float = 60.0,
    ) -> None:
        """Emit *event* unless the same key fired within *debounce_secs*."""
        key = debounce_key or f"{source}:{title}"
        now = time.monotonic()
        if key in self._recent and (now - self._recent[key]) < debounce_secs:
            return
        self._recent[key] = now
        event = NotificationEvent(
            title=title, detail=detail, level=level, source=source
        )
        self.notification_received.emit(event)

    def reset_debounce(self) -> None:
        """Clear debounce history — call this at the start of each agent run
        so that fallback warnings are shown fresh for every query."""
        self._recent.clear()


# ── Lazy singleton + convenience wrappers ────────────────────────────────────

_service: _NotificationService | None = None


def get_notification_service() -> _NotificationService:
    """Return (and lazily create) the global notification service.

    The first call must happen after QApplication exists.
    MainWindow's constructor calls it, so any subsequent call from a
    worker thread is always safe.
    """
    global _service
    if _service is None:
        _service = _NotificationService()
    return _service


def notify(
    title:         str,
    detail:        str,
    level:         str   = INFO,
    source:        str   = "",
    debounce_key:  str | None = None,
    debounce_secs: float = 60.0,
) -> None:
    """Module-level convenience wrapper — emit a notification from anywhere."""
    get_notification_service().notify(
        title=title,
        detail=detail,
        level=level,
        source=source,
        debounce_key=debounce_key,
        debounce_secs=debounce_secs,
    )
