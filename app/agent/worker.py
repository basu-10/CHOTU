"""
stream_agent — async generator that drives the LangGraph graph for one query.

Yields tagged tuples as the run progresses:
    ("step",  AgentStep)                       — each intermediate step
    ("done",  reply, steps, run_meta)          — successful completion
    ("error", error_message)                   — unrecoverable failure

LangGraph's synchronous graph.stream() is run inside the default thread-pool
executor so the Qt / asyncio event loop is never blocked.  Results are fed
back to the async world via loop.call_soon_threadsafe → asyncio.Queue.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

import app.core.database as db
from app.agent.graph import get_graph
from app.agent.llm_factory import set_workspace_context
from app.agent.models import AgentStep
from app.agent.tools import set_session_folder
from app.core.config import get_session_folder as _get_session_folder
from app.core.logger import log as _log


async def stream_agent(
    query:        str,
    session_id:   str,
    workspace_id: str,
):
    """
    Async generator.  Drives the LangGraph graph in a thread-pool worker and
    yields each result back to the asyncio event loop as it arrives.
    """
    loop    = asyncio.get_event_loop()
    item_q: asyncio.Queue = asyncio.Queue()

    def _run_sync() -> None:
        """Blocking execution — runs entirely inside the thread executor."""
        try:
            set_workspace_context(workspace_id)
            folder = _get_session_folder(workspace_id, session_id)
            set_session_folder(folder)

            ws = db.get_workspace(workspace_id)
            available_tools: list[str] = ws["tool_ids"] if ws else []

            # Idempotent user-message write (main_window already did this,
            # but the worker re-checks for safety)
            messages = db.get_messages(session_id)
            if not messages or messages[-1]["role"] != "user":
                db.add_message(session_id, "user", query)
            db.update_auto_title(session_id, query)

            graph  = get_graph()
            config = {"configurable": {"thread_id": session_id}}
            input_state = {
                "messages":        [HumanMessage(content=query)],
                "available_tools": available_tools,
            }

            steps:     list[dict] = []
            start_time            = time.time()

            for event in graph.stream(input_state, config, stream_mode="updates"):
                for node_name, node_update in event.items():
                    for step in _node_to_steps(node_name, node_update):
                        steps.append({
                            "kind":   step.kind,
                            "label":  step.label,
                            "detail": step.detail,
                            "meta":   step.meta,
                        })
                        loop.call_soon_threadsafe(item_q.put_nowait, ("step", step))

            # Retrieve final answer + checkpoint
            try:
                final_state   = graph.get_state(config)
                final_answer  = final_state.values.get("final_answer") or ""
                checkpoint_id = (
                    final_state.config.get("configurable", {}).get("checkpoint_id")
                )
            except Exception as exc:
                _log.warning("stream_agent: get_state failed: %s", exc)
                final_answer  = ""
                checkpoint_id = None

            latency  = round(time.time() - start_time, 2)
            run_meta = {"query": query, "latency_s": latency}

            db.add_message(
                session_id, "assistant",
                final_answer or "(no answer)",
                tool_steps=steps,
                metadata=run_meta,
                checkpoint_id=checkpoint_id,
            )

            _log.info(
                "stream_agent: session=%s done in %.1fs, %d steps",
                session_id[:8], latency, len(steps),
            )
            loop.call_soon_threadsafe(
                item_q.put_nowait,
                ("done", final_answer or "(no answer)", steps, run_meta),
            )

        except Exception as exc:
            _log.exception("stream_agent: unhandled exception: %s", exc)
            loop.call_soon_threadsafe(item_q.put_nowait, ("error", str(exc)))
        finally:
            set_workspace_context(None)

    # Launch the blocking work in the thread pool
    thread_future = loop.run_in_executor(None, _run_sync)

    # Yield items as they arrive until "done" or "error"
    while True:
        item = await item_q.get()
        yield item
        if item[0] in ("done", "error"):
            break

    # Wait for the thread to finish (should be instant at this point)
    await thread_future


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _node_to_steps(node_name: str, node_update: dict[str, Any]) -> list[AgentStep]:
    """Convert a LangGraph node update dict to a list of AgentSteps (may be empty)."""
    import json as _json

    # Context stats and model name are now valid ResearchState fields, so LangGraph
    # preserves them in stream updates (underscore-prefixed keys were stripped).
    context_stats = node_update.get("context_stats")
    used_model    = node_update.get("used_model", "")

    if node_name == "planner_node":
        plan       = node_update.get("search_plan")
        reasoning  = ""
        tool_calls_spec: list = []
        if plan is not None:
            reasoning       = getattr(plan, "reasoning", "") or ""
            tool_calls_spec = getattr(plan, "tool_calls", None) or []

        tool_names = [tc.tool_name for tc in tool_calls_spec]
        label = f"Planning: {', '.join(tool_names)}" if tool_names else "Planning (no tools)"
        meta: dict = {}
        if used_model:
            meta["llm_model"] = used_model
        if context_stats:
            meta["context_stats"] = context_stats

        # Build a detail string that is always non-empty so expanding the card
        # is useful even when the model omits its reasoning field.
        detail_parts: list[str] = []
        if reasoning:
            detail_parts.append(reasoning)
        if tool_calls_spec:
            plan_lines = ["Planned tools:"]
            for tc in tool_calls_spec:
                args_text = _json.dumps(tc.args, ensure_ascii=False) if tc.args else "{}"
                plan_lines.append(f"  • {tc.tool_name}  {args_text}")
            detail_parts.append("\n".join(plan_lines))
        detail = "\n\n".join(detail_parts) if detail_parts else "(no plan detail returned by model)"

        steps = [AgentStep(kind="thinking", label=label, detail=detail, meta=meta or None)]

        # Emit one tool_call step per planned tool so the UI shows call inputs
        for tc in tool_calls_spec:
            args_text = _json.dumps(tc.args, indent=2, ensure_ascii=False) if tc.args else "(no args)"
            steps.append(AgentStep(
                kind   = "tool_call",
                label  = f"Calling: {tc.tool_name}",
                detail = args_text,
            ))
        return steps

    if node_name == "tool_executor":
        for msg in (node_update.get("messages") or []):
            if isinstance(msg, ToolMessage):
                content  = msg.content or ""
                is_error = content.startswith("[TOOL ERROR]")
                return [AgentStep(
                    kind   = "tool_result",
                    label  = "Tool error" if is_error else "Tool result",
                    detail = content,
                )]

    if node_name == "synthesizer_node":
        for msg in (node_update.get("messages") or []):
            if isinstance(msg, AIMessage):
                content = msg.content or ""
                if isinstance(content, list):
                    content = " ".join(
                        p.get("text", "") if isinstance(p, dict) else str(p)
                        for p in content
                    )
                meta = {}
                if used_model:
                    meta["llm_model"] = used_model
                if context_stats:
                    meta["context_stats"] = context_stats
                return [AgentStep(kind="answer", label="Answer", detail=content, meta=meta or None)]

    return []
