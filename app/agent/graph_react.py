"""
ReAct graph — Think → Act (parallel tools) → Observe → Think → … → Answer.

Graph topology
--------------
START
  └─ agent_node         (LLM with tools bound; produces AIMessage ± tool_calls)
       └─ route_react   (conditional)
            ├─ fan-out via Send × N to tool_executor  (parallel, one per tool call)
            │    └─ agent_node  (loop: LLM sees all ToolMessages, reasons again)
            └─ END  (when agent emits no tool calls or max_steps reached)

Key differences from the Plan→Execute→Summarize graph:
  • No separate planner or synthesizer — the agent LLM does everything.
  • Tool calls from a single agent step run in parallel (Send fan-out).
  • The loop continues until the agent stops calling tools or max_steps is hit.
  • final_answer is set directly by agent_node when it emits a terminal response.

Checkpointer: SqliteSaver backed by checkpoints_react.db (isolated from the
standard graph's checkpoints.db so both graphs can coexist cleanly).
"""

from __future__ import annotations

import sqlite3
import uuid

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from app.agent.llm_factory import build_agent_llms
from app.agent.models import ReactState
from app.agent.prompts import REACT_SYSTEM_PROMPT
from app.agent.tools import TOOL_MAP
from app.core.config import _PROJECT_ROOT
from app.core.logger import log as _log

REACT_CHECKPOINT_DB_PATH = _PROJECT_ROOT / "checkpoints_react.db"

# ── Singleton ─────────────────────────────────────────────────────────────────

_react_graph = None
_react_checkpointer = None


def get_react_graph():
    """Return (and lazily build) the compiled ReAct graph."""
    global _react_graph, _react_checkpointer
    if _react_graph is None:
        conn = sqlite3.connect(str(REACT_CHECKPOINT_DB_PATH), check_same_thread=False)
        _react_checkpointer = SqliteSaver(conn)
        _react_graph = _build_react_graph(_react_checkpointer)
        _log.info("ReAct graph compiled and checkpointer initialised")
    return _react_graph


def _build_react_graph(checkpointer: SqliteSaver):
    builder = StateGraph(ReactState)
    builder.add_node("agent_node", react_agent_node)
    builder.add_node("tool_executor", react_tool_executor_node)

    builder.add_edge(START, "agent_node")
    builder.add_conditional_edges(
        "agent_node",
        route_react,
        ["tool_executor", END],
    )
    builder.add_edge("tool_executor", "agent_node")

    return builder.compile(checkpointer=checkpointer)


# ── Agent node ────────────────────────────────────────────────────────────────

def react_agent_node(state: ReactState) -> dict:
    """
    Core ReAct node: call the agent LLM with all tools bound.

    The LLM receives the full conversation history (human messages, prior
    AIMessages, and ToolMessages from previous steps).  It either:
      • emits tool_calls  → route_react fans them out in parallel
      • emits plain text  → route_react sends to END (final answer)
    """
    messages      = state.get("messages") or []
    available     = state.get("available_tools") or []
    step_count    = state.get("step_count", 0)

    tools = [TOOL_MAP[name] for name in available if name in TOOL_MAP]
    max_steps = state.get("max_steps", 5)

    # On the final allowed step, force a text synthesis by not binding tools.
    # This prevents hitting the limit mid-tool-call and getting "(no answer)".
    is_last_step = (step_count + 1) >= max_steps

    # Build the prompt: system + full history (including prior ToolMessages)
    lc_messages: list = [SystemMessage(content=REACT_SYSTEM_PROMPT)] + list(messages)

    _log.info(
        "react_agent_node: step=%d/%d  available_tools=%s%s",
        step_count + 1,
        max_steps,
        available,
        "  [FINAL — tools suppressed for synthesis]" if is_last_step else "",
    )

    last_exc: Exception | None = None
    for llm, model_name in build_agent_llms():
        try:
            bound = llm if (is_last_step or not tools) else llm.bind_tools(tools)
            response: AIMessage = bound.invoke(lc_messages)

            # Determine if this is the terminal response
            has_tool_calls = bool(getattr(response, "tool_calls", None))
            final: str | None = None
            if not has_tool_calls:
                content = response.content
                if isinstance(content, list):
                    content = " ".join(
                        p.get("text", "") if isinstance(p, dict) else str(p)
                        for p in content
                    )
                final = (content or "").strip()

            _log.info(
                "react_agent_node: model=%s  tool_calls=%d  final=%s",
                model_name,
                len(response.tool_calls) if has_tool_calls else 0,
                final is not None,
            )
            return {
                "messages":     [response],
                "step_count":   step_count + 1,
                "used_model":   model_name,
                "final_answer": final,
            }
        except Exception as exc:
            _log.error("react_agent_node: model '%s' failed: %s", model_name, exc)
            last_exc = exc

    raise RuntimeError(
        f"All LLMs failed in react_agent_node. Last error: {last_exc}"
    )


# ── Router ────────────────────────────────────────────────────────────────────

def route_react(state: ReactState):
    """
    After agent_node:
      • If max_steps reached     → END (prevents infinite loops)
      • If AIMessage has tools   → parallel Send to tool_executor per call
      • Otherwise                → END (agent produced its final answer)
    """
    step_count = state.get("step_count", 0)
    max_steps  = state.get("max_steps", 5)

    if step_count >= max_steps:
        _log.warning(
            "route_react: step_count=%d reached max_steps=%d — forcing END",
            step_count, max_steps,
        )
        return END

    messages = state.get("messages") or []
    last_ai: AIMessage | None = None
    for m in reversed(messages):
        if isinstance(m, AIMessage):
            last_ai = m
            break

    if not last_ai or not getattr(last_ai, "tool_calls", None):
        return END

    # Fan out one Send per tool call so they all run in parallel
    sends = []
    for tc in last_ai.tool_calls:
        sends.append(Send("tool_executor", {
            "tool_call_id":    tc["id"],
            "tool_name":       tc["name"],
            "tool_args":       dict(tc.get("args") or {}),
            "available_tools": state.get("available_tools") or [],
        }))
    return sends


# ── Tool executor node ────────────────────────────────────────────────────────

def react_tool_executor_node(state: dict) -> dict:
    """
    Execute one tool call and return a ToolMessage.
    Errors are caught and stored (not raised) so the agent can reason about them.
    """
    tool_call_id = state["tool_call_id"]
    tool_name    = state["tool_name"]
    tool_args    = dict(state.get("tool_args") or {})

    # Strip any keys not in the tool's declared schema (LLMs hallucinate extra fields)
    try:
        tool_fn_pre = TOOL_MAP.get(tool_name)
        if tool_fn_pre is not None:
            known_keys = set(tool_fn_pre.args.keys())
            tool_args  = {k: v for k, v in tool_args.items() if k in known_keys}
    except Exception:
        pass

    _log.info("react_tool_executor: running %s  args=%s", tool_name, tool_args)

    try:
        tool_fn = TOOL_MAP.get(tool_name)
        if tool_fn is None:
            raise ValueError(f"Tool '{tool_name}' not found in TOOL_MAP")
        result  = tool_fn.invoke(tool_args)
        content = str(result)
        _log.info("react_tool_executor: %s returned %d chars", tool_name, len(content))
    except Exception as exc:
        content = f"[TOOL ERROR] {tool_name}: {exc}"
        _log.warning("react_tool_executor: %s failed: %s", tool_name, exc)

    return {
        "messages": [ToolMessage(content=content, tool_call_id=tool_call_id)]
    }
