"""
Centralised logging for the Research Agent.

Log file: <project-root>/agent_debug.log  (appended on each run)
Per-session runtime log: <session-folder>/runtime.log  (managed by main_window)

Every record carries:
  • ISO timestamp with milliseconds
  • OS thread name + id
  • Severity
  • Message (large payloads are truncated to MAX_PAYLOAD_CHARS)

Import pattern in other modules:
    from app.core.logger import log
"""

from __future__ import annotations

import logging
from pathlib import Path

from app.core.config import _PROJECT_ROOT

_LOG_FILE = _PROJECT_ROOT / "agent_debug.log"
MAX_PAYLOAD_CHARS = 500

# Holds the currently active per-session FileHandler so it can be swapped out.
_session_handler: logging.FileHandler | None = None


def _build_logger() -> logging.Logger:
    logger = logging.getLogger("research_agent")
    if logger.handlers:          # already configured (hot-reload guard)
        return logger
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    fh = logging.FileHandler(_LOG_FILE, encoding="utf-8", mode="a")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter(
        fmt=(
            "%(asctime)s.%(msecs)03d  [%(threadName)s/%(thread)d]  "
            "%(levelname)-7s  %(message)s"
        ),
        datefmt="%Y-%m-%d %H:%M:%S",
    ))
    logger.addHandler(fh)

    ch = logging.StreamHandler()
    ch.setLevel(logging.DEBUG)
    ch.setFormatter(logging.Formatter(
        fmt="[%(threadName)s]  %(levelname)-7s  %(message)s",
    ))
    logger.addHandler(ch)

    return logger


log = _build_logger()


def attach_session_file_handler(log_path: Path) -> None:
    """Attach a per-session FileHandler that writes to *log_path*/runtime.log.

    Any previously attached session handler is closed and removed first.
    The format mirrors the console output so the file is easy to read.
    """
    global _session_handler
    detach_session_file_handler()

    log_path.parent.mkdir(parents=True, exist_ok=True)
    fh = logging.FileHandler(str(log_path), encoding="utf-8", mode="a")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter(
        fmt=(
            "%(asctime)s.%(msecs)03d  [%(threadName)s]  "
            "%(levelname)-7s  %(message)s"
        ),
        datefmt="%Y-%m-%d %H:%M:%S",
    ))
    log.addHandler(fh)
    _session_handler = fh


def detach_session_file_handler() -> None:
    """Remove and close the active per-session FileHandler (if any)."""
    global _session_handler
    if _session_handler is not None:
        log.removeHandler(_session_handler)
        try:
            _session_handler.close()
        except Exception:
            pass
        _session_handler = None


def trunc(text: str, limit: int = MAX_PAYLOAD_CHARS) -> str:
    """Truncate *text* for log output."""
    s = str(text)
    if len(s) <= limit:
        return s
    return s[:limit] + f"… ({len(s):,} chars total)"


def log_sep(label: str = "") -> None:
    """Write a visible separator line to delimit runs in the log file."""
    bar = "─" * 72
    log.info(bar)
    if label:
        log.info("  %s", label)
        log.info(bar)
