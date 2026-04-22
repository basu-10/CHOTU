"""
WorkQueue — serialises agent runs across all sessions.

Uses asyncio.Queue so only one AgentWorker runs at a time.  Additional
queries from any session wait in the queue and start automatically when
the current run completes.

Because qasync merges the asyncio event loop with the Qt main thread, all
Qt signal emissions in this module happen on the main thread — no
cross-thread delivery, no lambda garbage-collection issues.

Per-session SessionBuffers let the UI recover live state when the user
navigates back to an in-progress or queued session.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal

from app.agent.models import AgentStep
from app.core.logger import log as _log


# ---------------------------------------------------------------------------
# Per-session live buffer
# ---------------------------------------------------------------------------

@dataclass
class SessionBuffer:
    """Accumulated live state for a session that is queued or running."""
    session_id:  str
    query:       str
    status:      str  = "queued"         # queued | running | done | error
    steps:       list = field(default_factory=list)   # list[AgentStep]
    run_header:  dict = field(default_factory=dict)
    is_thinking: bool = False
    reply:       str  = ""
    run_meta:    dict = field(default_factory=dict)
    error:       str  = ""


# ---------------------------------------------------------------------------
# WorkQueue
# ---------------------------------------------------------------------------

class WorkQueue(QObject):
    """
    FIFO queue for agent runs backed by asyncio.Queue.

    The background processing loop (_worker_loop) is a coroutine scheduled
    via asyncio.get_event_loop().create_task().  It must be created after
    the qasync event loop is running — WorkQueue is always instantiated
    inside _async_main() in main.py, which satisfies that requirement.
    """

    # (session_id)
    session_queued   = Signal(str)
    # (session_id)
    session_started  = Signal(str)
    # (session_id, AgentStep)
    session_step     = Signal(str, object)
    # (session_id, reply:str, steps:list, meta:dict)
    session_finished = Signal(str, str, list, dict)
    # (session_id, error_msg:str)
    session_error    = Signal(str, str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._queue: asyncio.Queue  = asyncio.Queue()
        self._buffers: dict[str, SessionBuffer] = {}
        # create_task works because __init__ is called from inside async_main
        asyncio.get_event_loop().create_task(self._worker_loop())

    # ── Public API ──────────────────────────────────────────────────────────

    def submit(
        self,
        query:        str,
        session_id:   str,
        workspace_id: str,
        run_header:   dict,
    ) -> None:
        """Enqueue a query.  Starts immediately if the queue is empty."""
        buf = SessionBuffer(
            session_id=session_id,
            query=query,
            run_header=run_header,
        )
        self._buffers[session_id] = buf
        self._queue.put_nowait((query, session_id, workspace_id, run_header))
        _log.info(
            "WorkQueue.submit: session=%s  queue_depth=%d",
            session_id[:8], self._queue.qsize(),
        )
        self.session_queued.emit(session_id)

    def get_buffer(self, session_id: str) -> SessionBuffer | None:
        return self._buffers.get(session_id)

    def is_active(self, session_id: str) -> bool:
        buf = self._buffers.get(session_id)
        return buf is not None and buf.status in ("queued", "running")

    def active_session_ids(self) -> set[str]:
        return {
            sid for sid, buf in self._buffers.items()
            if buf.status in ("queued", "running")
        }

    def queue_position(self, session_id: str) -> int:
        """1-based queue slot (pending only); 0 if running or not queued."""
        pending = list(self._queue._queue)  # type: ignore[attr-defined]
        for i, (_, sid, _, _) in enumerate(pending):
            if sid == session_id:
                return i + 1
        return 0

    # ── Coroutine worker loop ────────────────────────────────────────────────

    async def _worker_loop(self) -> None:
        """Consume the queue forever, one item at a time."""
        while True:
            query, session_id, workspace_id, run_header = await self._queue.get()
            await self._run(query, session_id, workspace_id, run_header)

    async def _run(
        self,
        query:        str,
        session_id:   str,
        workspace_id: str,
        run_header:   dict,
    ) -> None:
        buf = self._buffers.get(session_id)
        if buf:
            buf.status      = "running"
            buf.is_thinking = True

        _log.info("WorkQueue: starting run for session=%s", session_id[:8])
        self.session_started.emit(session_id)

        # Late import avoids a circular-import at module load time.
        # Dispatch to the correct stream function based on workspace type.
        import app.core.database as _db
        ws = _db.get_workspace(workspace_id)
        workspace_type = (ws or {}).get("workspace_type", "standard")

        if workspace_type == "react":
            from app.agent.worker import stream_react_agent as _stream
        else:
            from app.agent.worker import stream_agent as _stream

        try:
            async for item in _stream(query, session_id, workspace_id):
                kind = item[0]

                if kind == "step":
                    step: AgentStep = item[1]
                    if buf:
                        buf.steps.append(step)
                        buf.is_thinking = False
                    self.session_step.emit(session_id, step)

                elif kind == "done":
                    _, reply, steps, meta = item
                    if buf:
                        buf.status      = "done"
                        buf.reply       = reply
                        buf.run_meta    = meta
                        buf.is_thinking = False
                    self.session_finished.emit(session_id, reply, steps, meta)

                elif kind == "error":
                    error_msg: str = item[1]
                    if buf:
                        buf.status      = "error"
                        buf.error       = error_msg
                        buf.is_thinking = False
                    self.session_error.emit(session_id, error_msg)

        except Exception as exc:
            _log.exception("WorkQueue._run: unexpected exception: %s", exc)
            msg = str(exc)
            if buf:
                buf.status      = "error"
                buf.error       = msg
                buf.is_thinking = False
            self.session_error.emit(session_id, msg)


# ---------------------------------------------------------------------------
# Singleton accessor
# ---------------------------------------------------------------------------

_work_queue: WorkQueue | None = None


def get_work_queue() -> WorkQueue:
    global _work_queue
    if _work_queue is None:
        _work_queue = WorkQueue()
    return _work_queue
