"""
AutoTextBrowser — a QTextBrowser that grows to fit its content.

The widget disables its own vertical scrollbar and instead expands its
fixed height to match the document height.  The parent scroll area handles
any scrolling.  This gives a "seamless bubble" appearance where each message
occupies exactly the vertical space it needs.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QSizePolicy, QTextBrowser


class AutoTextBrowser(QTextBrowser):
    """QTextBrowser that grows to show all content without an internal scrollbar."""

    _MIN_H = 40

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setOpenExternalLinks(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(self._MIN_H)
        self._recomputing   = False
        self._last_wrap_w   = -1
        self.document().contentsChanged.connect(self._recompute)

    def _recompute(self) -> None:
        """Resize the widget to match document height; guard against re-entrancy."""
        if self._recomputing:
            return
        self._recomputing = True
        try:
            doc    = self.document()
            wrap_w = self.viewport().width()
            if wrap_w <= 2:
                wrap_w = self.width() - 2
            if wrap_w <= 2:
                wrap_w = 480          # pre-layout fallback; corrected on resizeEvent
            doc.setTextWidth(wrap_w)
            h = max(self._MIN_H, int(doc.size().height()) + 8)
            if self.height() != h:
                self.setFixedHeight(h)
        finally:
            self._recomputing = False

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        new_w = self.viewport().width()
        if new_w != self._last_wrap_w and new_w > 2:
            self._last_wrap_w = new_w
            self._recompute()
