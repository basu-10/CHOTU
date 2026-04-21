"""
Entry point for the CHOTU desktop application.

Uses qasync to share a single event loop between Qt and asyncio, which lets
the WorkQueue run as a coroutine on the main thread — eliminating all
cross-thread signal delivery and lambda-GC issues.
"""

from __future__ import annotations

import asyncio
import sys

import qasync
from PySide6.QtWidgets import QApplication

from app.core.config import get_theme_mode, seed_env_from_config
from app.ui.theme import apply_theme, current_is_dark, is_system_dark


async def _async_main(app: QApplication) -> None:
    """Create and show the main window inside the running event loop."""
    # Late import so the window is built after the loop is ready
    # (WorkQueue.__init__ calls asyncio.get_event_loop().create_task)
    from app.ui.main_window import MainWindow

    window = MainWindow()
    window.show()

    # Keep this coroutine alive until Qt requests shutdown
    stop: asyncio.Future = asyncio.get_event_loop().create_future()
    app.aboutToQuit.connect(lambda: stop.cancel() if not stop.done() else None)
    try:
        await stop
    except asyncio.CancelledError:
        pass


def main() -> None:
    seed_env_from_config()

    app = QApplication(sys.argv)
    apply_theme(current_is_dark())

    # ── Windows auto-theme polling ────────────────────────────────────
    # When the user has selected "Auto", poll the OS setting every 3 s
    # and switch the theme if the system preference changes.
    _last_sys_dark: list[bool] = [is_system_dark()]

    def _check_system_theme() -> None:
        if get_theme_mode() != "auto":
            return
        now = is_system_dark()
        if now != _last_sys_dark[0]:
            _last_sys_dark[0] = now
            apply_theme(now)

    from PySide6.QtCore import QTimer as _QTimer
    _poll_timer = _QTimer()
    _poll_timer.setInterval(3_000)
    _poll_timer.timeout.connect(_check_system_theme)
    _poll_timer.start()

    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)

    with loop:
        loop.run_until_complete(_async_main(app))


if __name__ == "__main__":
    main()
