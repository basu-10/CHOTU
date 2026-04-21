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

from app.core.config import is_dark_mode, seed_env_from_config
from app.ui.theme import apply_theme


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
    apply_theme(is_dark_mode())

    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)

    with loop:
        loop.run_until_complete(_async_main(app))


if __name__ == "__main__":
    main()
