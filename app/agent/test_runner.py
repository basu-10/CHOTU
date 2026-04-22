"""
TestRunner — drives batch test runs across multiple provider profiles.

For each (provider × query) combination a shadow workspace + session is
created, stream_agent is called directly (bypassing the main WorkQueue),
and results are emitted as Qt signals in real time.

Shadow workspaces are cleaned up when the run finishes or is stopped.
Rate limiting is applied between agent runs (not individual LLM calls).
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from PySide6.QtCore import QObject, Signal

import app.core.database as db
from app.agent.models import AgentStep
from app.core.logger import log as _log


class TestRunner(QObject):
    """Async batch runner.  All signals are emitted on the Qt main thread."""

    # run_id
    run_started   = Signal(str)
    # run_id, cell_id, provider_name, query_text, query_kind
    cell_started  = Signal(str, str, str, str, str)
    # run_id, cell_id, AgentStep
    cell_step     = Signal(str, str, object)
    # run_id, cell_id, answer, latency_s
    cell_done     = Signal(str, str, str, float)
    # run_id, cell_id, error_msg
    cell_error    = Signal(str, str, str)
    # run_id
    run_finished  = Signal(str)
    run_stopped   = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._stop_flag  = False
        self._task: asyncio.Task | None = None
        self._shadow_workspace_ids: list[str] = []

    # ── Public API ────────────────────────────────────────────────────────────

    def start(self, config: dict) -> None:
        """
        config keys:
          name        : str
          profile_ids : list[str]   — selected connection profile IDs
          tool_ids    : list[str]   — tools to enable in the shadow workspaces
          queries     : list[{text, kind}]  — kind = 'standalone' | 'followup'
          max_rpm     : int         — max agent runs per minute (0 = unlimited)
        """
        self._stop_flag = False
        loop = asyncio.get_event_loop()
        self._task = loop.create_task(self._run_async(config))

    def stop(self) -> None:
        """Request early termination after the current cell completes."""
        self._stop_flag = True
        if self._task and not self._task.done():
            _log.info("TestRunner: stop requested")

    # ── Internals ─────────────────────────────────────────────────────────────

    async def _run_async(self, config: dict) -> None:
        name        = config.get("name", "Test Run")
        profile_ids = config.get("profile_ids", [])
        tool_ids    = config.get("tool_ids", [])
        queries     = config.get("queries", [])
        max_rpm     = int(config.get("max_rpm", 0))
        min_interval = (60.0 / max_rpm) if max_rpm > 0 else 0.0

        _log.info(
            "TestRunner: starting run '%s' — %d provider(s), %d quer(ies), "
            "%d tool(s), max_rpm=%s",
            name, len(profile_ids), len(queries), len(tool_ids),
            max_rpm or "unlimited",
        )
        _log.debug("TestRunner: profile_ids=%s", profile_ids)
        _log.debug("TestRunner: tool_ids=%s", tool_ids)
        _log.debug("TestRunner: queries=%s", queries)

        run_id = db.create_test_run(name, config)
        _log.info("TestRunner: db run_id=%s", run_id)
        self.run_started.emit(run_id)
        db.update_test_run_status(run_id, "running")

        # Create all cells upfront so the UI can show the full plan
        cells: list[dict] = []
        for profile_id in profile_ids:
            profile = self._get_profile(profile_id)
            if not profile:
                _log.warning("TestRunner: profile %s not found, skipping", profile_id)
                continue
            provider_name = profile["name"]
            for q_idx, query in enumerate(queries):
                cell_id = db.add_test_cell(
                    run_id, profile_id, provider_name,
                    q_idx, query["text"], query.get("kind", "standalone"),
                )
                cells.append({
                    "cell_id":      cell_id,
                    "profile_id":   profile_id,
                    "profile":      profile,
                    "provider_name": provider_name,
                    "query_idx":    q_idx,
                    "query_text":   query["text"],
                    "query_kind":   query.get("kind", "standalone"),
                })

        try:
            last_run_start = 0.0

            # Group cells by provider, keep query order within each provider group
            by_provider: dict[str, list[dict]] = {}
            for cell in cells:
                by_provider.setdefault(cell["profile_id"], []).append(cell)

            for profile_id, provider_cells in by_provider.items():
                if self._stop_flag:
                    break

                profile   = provider_cells[0]["profile"]
                tool_ids_ = tool_ids  # same tools for all providers

                _log.info(
                    "TestRunner: provider '%s' (%s) — %d cell(s) to run",
                    provider_cells[0]["provider_name"], profile_id, len(provider_cells),
                )

                # Create one shadow workspace for this provider
                ws_id = db.create_workspace(
                    name=f"__testrun__{run_id[:8]}",
                    tool_ids=tool_ids_,
                    color="#444444",
                    profile_id=profile_id,
                )
                _log.debug("TestRunner: shadow workspace_id=%s for provider=%s", ws_id, profile_id)
                self._shadow_workspace_ids.append(ws_id)

                # Track session_id for follow-up chains
                followup_session_id: str | None = None

                for cell in provider_cells:
                    if self._stop_flag:
                        break

                    # Rate limiting — wait if needed
                    if min_interval > 0:
                        elapsed = time.time() - last_run_start
                        wait    = min_interval - elapsed
                        if wait > 0:
                            await asyncio.sleep(wait)

                    cell_id    = cell["cell_id"]
                    query_text = cell["query_text"]
                    query_kind = cell["query_kind"]

                    _log.info(
                        "TestRunner: cell %s — provider='%s' kind=%s q_idx=%d query=%r",
                        cell_id, cell["provider_name"], query_kind,
                        cell["query_idx"], query_text[:120],
                    )

                    # Determine session_id
                    if query_kind == "followup" and followup_session_id:
                        session_id = followup_session_id
                        _log.debug("TestRunner: cell %s reusing followup session_id=%s", cell_id, session_id)
                    else:
                        session_id          = db.create_session(ws_id, title=query_text[:60])
                        followup_session_id = session_id
                        _log.debug("TestRunner: cell %s new session_id=%s", cell_id, session_id)

                    db.update_test_cell(cell_id, "running")
                    self.cell_started.emit(
                        run_id, cell_id, cell["provider_name"], query_text, query_kind,
                    )

                    last_run_start = time.time()
                    steps_acc: list[dict] = []

                    try:
                        from app.agent.worker import stream_agent
                        async for item in stream_agent(query_text, session_id, ws_id):
                            kind = item[0]
                            if kind == "step":
                                step: AgentStep = item[1]
                                steps_acc.append({
                                    "kind":   step.kind,
                                    "label":  step.label,
                                    "detail": step.detail,
                                    "meta":   step.meta,
                                })
                                _log.debug(
                                    "TestRunner: cell %s step [%s] %s",
                                    cell_id, step.kind, step.label,
                                )
                                self.cell_step.emit(run_id, cell_id, step)
                            elif kind == "done":
                                _, reply, _, run_meta = item
                                latency = run_meta.get("latency_s", 0.0)
                                _log.info(
                                    "TestRunner: cell %s DONE — latency=%.2fs steps=%d "
                                    "answer_len=%d",
                                    cell_id, latency, len(steps_acc), len(reply),
                                )
                                db.update_test_cell(
                                    cell_id, "done",
                                    steps=steps_acc,
                                    final_answer=reply,
                                    latency_s=latency,
                                )
                                self.cell_done.emit(run_id, cell_id, reply, float(latency))
                            elif kind == "error":
                                err = item[1]
                                _log.error(
                                    "TestRunner: cell %s ERROR (stream) — %s", cell_id, err
                                )
                                db.update_test_cell(cell_id, "error", error=err)
                                self.cell_error.emit(run_id, cell_id, err)
                    except Exception as exc:
                        _log.exception("TestRunner: cell %s EXCEPTION — %s", cell_id, exc)
                        db.update_test_cell(cell_id, "error", error=str(exc))
                        self.cell_error.emit(run_id, cell_id, str(exc))

        finally:
            _log.info("TestRunner: run %s finalising (stop_flag=%s)", run_id, self._stop_flag)
            self._cleanup_shadow_workspaces()
            if self._stop_flag:
                _log.info("TestRunner: run %s STOPPED by user", run_id)
                db.update_test_run_status(run_id, "stopped")
                self.run_stopped.emit(run_id)
            else:
                _log.info("TestRunner: run %s FINISHED", run_id)
                db.update_test_run_status(run_id, "done")
                self.run_finished.emit(run_id)

    def _get_profile(self, profile_id: str) -> dict | None:
        for p in db.list_profiles():
            if p["id"] == profile_id:
                return p
        return None

    def _cleanup_shadow_workspaces(self) -> None:
        for ws_id in self._shadow_workspace_ids:
            try:
                db.delete_workspace(ws_id)
            except Exception as exc:
                _log.warning("TestRunner: cleanup workspace %s failed: %s", ws_id, exc)
        self._shadow_workspace_ids.clear()
