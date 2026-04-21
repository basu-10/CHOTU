"""
LangGraph research graph — 3-phase: Plan → Parallel Execute → Synthesize.

Graph topology
--------------
START
  └─ planner_node          (LLM structured output → SearchPlan + AIMessage with tool_calls)
       └─ route_after_plan  (conditional: Send × N to tool_executor, or direct to synthesizer)
            └─ tool_executor_node  (runs one tool; returns ToolMessage; errors caught)
  └─ synthesizer_node      (LLM reads all messages; produces final answer)
       └─ END

Multi-turn: graph is resumed with the new HumanMessage only; checkpointer
restores full history automatically via thread_id.

Checkpointer: SqliteSaver backed by checkpoints.db (separate from chat_history.db).
"""

from __future__ import annotations

import re
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from app.agent.llm_factory import build_llm, build_planner_llms, build_summary_llms
from app.agent.models import ResearchState, SearchPlan, ToolCallSpec
from app.agent.prompts import PLAN_PROMPT, SYSTEM_PROMPT
from app.agent.tools import TOOL_MAP
from app.core.config import _PROJECT_ROOT
from app.core.logger import log as _log

CHECKPOINT_DB_PATH = _PROJECT_ROOT / "checkpoints.db"

_MD_FENCE_RE = re.compile(r'^```(?:json)?\s*\n?(.*?)\n?```\s*$', re.DOTALL)


def _strip_md_fences(text: str) -> str:
    """Strip ```json ... ``` or ``` ... ``` fences that some models wrap their output in."""
    m = _MD_FENCE_RE.match(text.strip())
    return m.group(1).strip() if m else text.strip()


# ── Context-token estimation helpers ─────────────────────────────────────────

def _estimate_tokens(text: str) -> int:
    """Rough 1-token-per-4-chars estimate (no tokeniser dependency)."""
    return max(1, len(text) // 4)


def _msg_text(m: Any) -> str:
    """Extract plain text from any LangChain message."""
    c = getattr(m, "content", "")
    if isinstance(c, list):
        return " ".join(
            p.get("text", "") if isinstance(p, dict) else str(p) for p in c
        )
    return str(c)

# ── Singleton graph instance ──────────────────────────────────────────────────

_graph = None
_checkpointer = None


def get_graph():
    """Return (and lazily build) the compiled research graph."""
    global _graph, _checkpointer
    if _graph is None:
        conn = sqlite3.connect(str(CHECKPOINT_DB_PATH), check_same_thread=False)
        _checkpointer = SqliteSaver(conn)
        _graph = _build_graph(_checkpointer)
        _log.info("Research graph compiled and checkpointer initialised")
    return _graph


def _build_graph(checkpointer: SqliteSaver):
    builder = StateGraph(ResearchState)
    builder.add_node("planner_node", planner_node)
    builder.add_node("tool_executor", tool_executor_node)
    builder.add_node("synthesizer_node", synthesizer_node)

    builder.add_edge(START, "planner_node")
    builder.add_conditional_edges(
        "planner_node",
        route_after_plan,
        ["tool_executor", "synthesizer_node"],
    )
    builder.add_edge("tool_executor", "synthesizer_node")
    builder.add_edge("synthesizer_node", END)

    return builder.compile(checkpointer=checkpointer)


# ── Planner node ──────────────────────────────────────────────────────────────

def planner_node(state: ResearchState) -> dict:
    """
    Phase 1: call LLM with structured output to produce a SearchPlan.
    Creates an AIMessage with tool_calls (one per planned tool invocation).
    """
    available = state.get("available_tools") or []
    messages  = state.get("messages") or []

    # Build the planning prompt including which tools are available
    tool_descriptions = "\n".join(
        f"  • {name}: {TOOL_MAP[name].description}"
        for name in available
        if name in TOOL_MAP
    )
    plan_sys = (
        PLAN_PROMPT
        + f"\n\nAvailable tools:\n{tool_descriptions}"
        + "\nReturn a structured SearchPlan with the list of tool_calls to run."
    )

    # ── Context token estimate ────────────────────────────────────────────────
    history_msgs   = [m for m in messages if isinstance(m, (HumanMessage, AIMessage))]
    plan_prompt_tk = _estimate_tokens(plan_sys)
    conv_history_tk = sum(_estimate_tokens(_msg_text(m)) for m in history_msgs)
    context_stats  = {
        "plan_prompt":  plan_prompt_tk,
        "conv_history": conv_history_tk,
        "total":        plan_prompt_tk + conv_history_tk,
    }
    _log.info(
        "planner_node: context ~%d tokens  (plan_prompt=%d, conv_history=%d)",
        context_stats["total"], plan_prompt_tk, conv_history_tk,
    )
    _log.info("planner_node: calling planning LLM, available_tools=%s", available)

    # Try each model in the planning fallback chain (agent model first, then
    # summariser fallbacks).  Raise on total failure — AgentWorker will surface
    # the error to the user rather than silently returning an empty plan.
    plan:      SearchPlan | None = None
    last_exc:  Exception | None  = None
    used_model: str = ""

    invoke_msgs = (
        [HumanMessage(content=plan_sys)]
        + [m for m in messages if isinstance(m, (HumanMessage, AIMessage))]
    )

    for llm, model_name in build_planner_llms():
        try:
            _log.info("planner_node: trying model '%s'", model_name)
            # include_raw=True so we can recover from models that wrap JSON in
            # markdown fences (e.g. Gemma) without making a second API call.
            result = llm.with_structured_output(SearchPlan, include_raw=True).invoke(invoke_msgs)
            if result.get("parsed") is not None:
                plan = result["parsed"]
            elif result.get("raw") is not None:
                # Model returned fenced/raw text — strip fences and parse manually
                raw_text = getattr(result["raw"], "content", "") or ""
                clean    = _strip_md_fences(raw_text)
                _log.warning(
                    "planner_node: model '%s' returned unparsed output, "
                    "trying fence-strip fallback", model_name,
                )
                plan = SearchPlan.model_validate_json(clean)
            else:
                raise ValueError("with_structured_output returned neither parsed nor raw")
            used_model = model_name
            _log.info("planner_node: plan obtained from model '%s'", model_name)
            break
        except Exception as exc:
            _log.error("planner_node: model '%s' failed: %s", model_name, exc)
            last_exc = exc

    if plan is None:
        # Every model in the chain failed — propagate so the user sees the error
        raise RuntimeError(
            f"Planning LLM failed on all configured models. "
            f"Last error: {last_exc}"
        )

    # Filter out tool calls for tools not in available_tools
    valid_calls = [
        tc for tc in plan.tool_calls
        if tc.tool_name in available and tc.tool_name in TOOL_MAP
    ]
    plan = SearchPlan(reasoning=plan.reasoning, tool_calls=valid_calls)

    _log.info(
        "planner_node: plan has %d tool calls: %s",
        len(valid_calls),
        [tc.tool_name for tc in valid_calls],
    )

    # ── Safety net: if the planner returned 0 tool calls but its own reasoning
    # implies the user wanted slides or a file save, inject the right call.
    #
    # KEY DESIGN CHOICE: we scan the planner's *reasoning* text, NOT the raw
    # user message.  Reasons:
    #   • The planner has already normalised the user's language through an LLM
    #     pass — misspellings ("imagees"), synonyms ("flashcards", "deck",
    #     "infographic", "poster") are resolved before the reasoning is written.
    #   • Implied intent ("make me client-ready visuals for tomorrow's meeting")
    #     is captured: the planner will write "presentation" in its reasoning
    #     even though the user never said "slide".
    #   • False-positive risk drops sharply: a planner reasoning about a
    #     slippery physical deck will NOT write "presentation" or "pptx".
    if not valid_calls:
        reasoning_lower = plan.reasoning.lower()

        # Signals the planner writes when it understood a presentation was wanted
        _SLIDE_SIGNALS = (
            "slide", "presentation", "ppt", "pptx", "powerpoint",
            "flashcard", "flashcards", "poster", "infographic", "visual aid",
            "deck",  # safe here because planner uses "deck" only for presentations
        )
        # Signals for image-format vs ppt
        _IMAGE_SIGNALS = ("image", "img", "photo", "picture", "png", "jpg", "jpeg", "visual")

        # Signals the planner writes when it understood a file-save was wanted
        _SAVE_SIGNALS = (
            "save", "export", "write to file", "save to file",
            "save notes", "save research", "save text",
        )

        wants_slides = any(sig in reasoning_lower for sig in _SLIDE_SIGNALS) and "create_slides" in available
        wants_save   = any(sig in reasoning_lower for sig in _SAVE_SIGNALS)   and "save_text"     in available

        if wants_slides:
            wants_images = any(sig in reasoning_lower for sig in _IMAGE_SIGNALS)
            _log.warning(
                "planner_node: planner returned 0 tool calls but reasoning implies slides — "
                "force-injecting create_slides (format=%s)",
                "images" if wants_images else "ppt",
            )
            valid_calls = [ToolCallSpec(
                tool_name="create_slides",
                args={"data": "__conversation__", "format": "images" if wants_images else "ppt"},
            )]
            plan = SearchPlan(
                reasoning=plan.reasoning + " [create_slides injected by safety net]",
                tool_calls=valid_calls,
            )
        elif wants_save:
            _log.warning(
                "planner_node: planner returned 0 tool calls but reasoning implies save — "
                "force-injecting save_text"
            )
            valid_calls = [ToolCallSpec(
                tool_name="save_text",
                args={"data": "__conversation__"},
            )]
            plan = SearchPlan(
                reasoning=plan.reasoning + " [save_text injected by safety net]",
                tool_calls=valid_calls,
            )

    if not valid_calls:
        return {"search_plan": plan, "final_answer": None, "context_stats": context_stats, "used_model": used_model}

    # Build AIMessage with tool_calls so ToolMessages can reference them
    lc_tool_calls = [
        {
            "name": tc.tool_name,
            "args": tc.args,
            "id":   str(uuid.uuid4()),
            "type": "tool_call",
        }
        for tc in valid_calls
    ]
    ai_msg = AIMessage(content="", tool_calls=lc_tool_calls)
    return {"messages": [ai_msg], "search_plan": plan, "final_answer": None, "context_stats": context_stats, "used_model": used_model}


_SLIDE_DATA_CHAR_LIMIT = 40_000   # ~10k tokens — safe for cheap/small models


def _extract_conversation_text(messages: list, max_chars: int = 0) -> str:
    """
    Build the authoritative source text for slide/text-dump generation from
    LangGraph state.

    Ordering (most-to-least concise — cheaper models are served first):
      1. Assistant (AIMessage) synthesized responses — human-readable summaries.
      2. Raw tool results (ToolMessage) — verbose but richest source of detail.

    When *max_chars* > 0 the output is capped:
      • Assistant summaries are included in full first (they're the most concise
        and are exactly what the user saw, so they make the best slide source).
      • Raw tool dumps fill the remaining budget, oldest results dropped first
        when the cap is hit.  A truncation notice is appended so the structuring
        model knows the content may be incomplete.
    """
    tool_parts: list[str] = []
    assistant_parts: list[str] = []

    for m in messages:
        if isinstance(m, ToolMessage) and m.content:
            if not m.content.startswith("[TOOL ERROR]"):
                tool_parts.append(str(m.content).strip())
        elif isinstance(m, AIMessage) and m.content and not m.tool_calls:
            assistant_parts.append(str(m.content).strip())

    # Build sections — assistant summaries first so they survive any truncation
    summary_section = (
        "=== CONVERSATION SUMMARIES — use for organisation and framing ===\n\n"
        + "\n\n---\n\n".join(assistant_parts)
    ) if assistant_parts else ""

    tool_section = (
        "=== RAW RESEARCH DATA — preserve EVERY fact, figure, and finding ===\n\n"
        + "\n\n---\n\n".join(tool_parts)
    ) if tool_parts else ""

    if not max_chars:
        # No cap — return everything (original behaviour for large-context models)
        sections = [s for s in [summary_section, tool_section] if s]
        return "\n\n".join(sections)

    # Apply cap: always keep summaries; fill remaining budget with tool data
    parts: list[str] = []
    budget = max_chars

    if summary_section:
        parts.append(summary_section)
        budget -= len(summary_section)

    if tool_section and budget > 200:
        if len(tool_section) <= budget:
            parts.append(tool_section)
        else:
            # Truncate tool section from the end, keeping newest results intact
            truncated = tool_section[:budget - 120].rsplit("\n", 1)[0]
            parts.append(
                truncated
                + "\n\n[... raw research data truncated to fit model context limit ...]"
            )
            _log.warning(
                "_extract_conversation_text: tool data truncated from %d to ~%d chars",
                len(tool_section), budget,
            )

    return "\n\n".join(parts)


def route_after_plan(state: ResearchState) -> list:
    """
    Route: if the planner produced tool calls, fan-out via Send.
    Otherwise go directly to synthesizer.
    """
    plan = state.get("search_plan")
    if not plan or not plan.tool_calls:
        return ["synthesizer_node"]

    # Find the last AIMessage with tool_calls to get the IDs
    last_ai: AIMessage | None = None
    for m in reversed(state.get("messages") or []):
        if isinstance(m, AIMessage) and m.tool_calls:
            last_ai = m
            break

    if not last_ai:
        return ["synthesizer_node"]

    all_messages = state.get("messages") or []

    sends = []
    for tc in last_ai.tool_calls:
        args = dict(tc["args"])
        # For create_slides and save_text: ALWAYS replace data with the real
        # conversation history.  Never trust the planner LLM to supply data —
        # it may summarise or omit content.  The conversation state is the
        # single source of truth.
        if tc["name"] in ("create_slides", "save_text"):
            context_text = _extract_conversation_text(all_messages, max_chars=_SLIDE_DATA_CHAR_LIMIT)
            if context_text:
                args["data"] = context_text
                _log.info(
                    "route_after_plan: injected conversation history into %s data (%d chars)",
                    tc["name"], len(context_text),
                )
            else:
                _log.warning(
                    "route_after_plan: %s requested but conversation history is empty",
                    tc["name"],
                )
        sends.append(Send("tool_executor", {
            "tool_call_id":    tc["id"],
            "tool_name":       tc["name"],
            "tool_args":       args,
            "available_tools": state.get("available_tools") or [],
        }))
    return sends


# ── Tool executor node ────────────────────────────────────────────────────────

def tool_executor_node(state: dict) -> dict:
    """
    Phase 2 (parallel): execute one tool call, return a ToolMessage.
    Failures are caught and stored as error ToolMessages (not raised).
    """
    tool_call_id = state["tool_call_id"]
    tool_name    = state["tool_name"]
    tool_args    = state.get("tool_args") or {}

    # Strip any keys that are not in the tool's declared schema.
    # LLMs sometimes hallucinate extra fields like "tool_name" inside args.
    try:
        tool_fn_pre = TOOL_MAP.get(tool_name)
        if tool_fn_pre is not None:
            known_keys = set(tool_fn_pre.args.keys())
            tool_args  = {k: v for k, v in tool_args.items() if k in known_keys}
    except Exception:
        pass  # keep original args on any inspection failure

    _log.info("tool_executor: running %s with args=%s", tool_name, tool_args)

    try:
        tool_fn = TOOL_MAP.get(tool_name)
        if tool_fn is None:
            raise ValueError(f"Tool '{tool_name}' not found in TOOL_MAP")
        result = tool_fn.invoke(tool_args)
        content = str(result)
        _log.info("tool_executor: %s returned %d chars", tool_name, len(content))
    except Exception as exc:
        content = f"[TOOL ERROR] {tool_name}: {exc}"
        _log.warning("tool_executor: %s failed: %s", tool_name, exc)

    return {
        "messages": [
            ToolMessage(content=content, tool_call_id=tool_call_id)
        ]
    }


# ── Synthesizer node ──────────────────────────────────────────────────────────

def synthesizer_node(state: ResearchState) -> dict:
    """
    Phase 3: call synthesis LLM with full context (history + tool results).
    Uses build_summary_llms() fallback chain.
    """
    messages = state.get("messages") or []
    plan     = state.get("search_plan")

    # Collect ToolMessages from this turn (since last HumanMessage)
    last_human_idx = max(
        (i for i, m in enumerate(messages) if isinstance(m, HumanMessage)),
        default=-1,
    )
    current_turn_messages = messages[last_human_idx:] if last_human_idx >= 0 else messages
    tool_results = [m for m in current_turn_messages if isinstance(m, ToolMessage)]

    if tool_results:
        # If every tool result is an error, skip the LLM and surface the errors directly.
        # This prevents the UI from hanging while a slow/free model processes useless error context.
        all_errors = all(m.content.startswith("[TOOL ERROR]") for m in tool_results)
        if all_errors:
            error_lines = "\n".join(
                f"• {m.content[len('[TOOL ERROR] '):]}" for m in tool_results
            )
            err_answer = f"The following tool(s) failed and could not complete your request:\n\n{error_lines}"
            _log.warning("synthesizer_node: all tool results are errors — skipping LLM")
            return {
                "messages":     [AIMessage(content=err_answer)],
                "final_answer": err_answer,
            }

        results_text = "\n\n".join(
            f"[{i+1}] Tool result:\n{m.content}"
            for i, m in enumerate(tool_results)
        )
        # Label error results clearly
        results_text = results_text.replace("[TOOL ERROR]", "⚠ TOOL ERROR:")

        # Artifact-only turns (create_slides / save_text): use a minimal prompt
        # so cheap models don't re-synthesise the research instead of confirming.
        _ARTIFACT_TOOLS = {"create_slides", "save_text"}
        plan_tool_names = {tc.tool_name for tc in plan.tool_calls} if plan else set()
        only_artifacts  = bool(plan_tool_names) and plan_tool_names.issubset(_ARTIFACT_TOOLS)

        if only_artifacts:
            synthesis_user_content = (
                "The following file-creation tool(s) just ran. "
                "Write a single short sentence (max 2 sentences) confirming what was saved "
                "and where. Do NOT summarise or repeat the research content.\n\n"
                f"Tool results:\n{results_text}"
            )
        else:
            synthesis_user_content = (
                f"Based on the following research results, please answer the question thoroughly.\n\n"
                f"Research results:\n{results_text}"
            )
    else:
        # No tools ran — answer directly
        synthesis_user_content = None
        only_artifacts         = False

    # Build messages for synthesis LLM: history (human+assistant only) + synthesis request
    history_for_synth = [
        m for m in messages
        if isinstance(m, (HumanMessage, AIMessage)) and not (
            isinstance(m, AIMessage) and m.tool_calls
        )
    ]

    # Artifact-only turns: do NOT include prior conversation history.
    # Cheap models will reference old slide/save runs from prior turns if given
    # history context, even with an explicit instruction not to.  The confirmation
    # sentence needs nothing more than the tool result itself.
    if synthesis_user_content and only_artifacts:
        lc_messages = [
            HumanMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=synthesis_user_content),
        ]
    elif synthesis_user_content:
        lc_messages = [HumanMessage(content=SYSTEM_PROMPT)] + history_for_synth + [
            HumanMessage(content=synthesis_user_content)
        ]
    else:
        lc_messages = [HumanMessage(content=SYSTEM_PROMPT)] + history_for_synth

    # ── Context token estimate ────────────────────────────────────────────────
    sys_prompt_tk   = _estimate_tokens(SYSTEM_PROMPT)
    conv_history_tk = sum(_estimate_tokens(_msg_text(m)) for m in history_for_synth)
    tool_results_tk = _estimate_tokens(synthesis_user_content) if synthesis_user_content else 0
    context_stats   = {
        "system_prompt":  sys_prompt_tk,
        "conv_history":   conv_history_tk,
        "tool_results":   tool_results_tk,
        "total":          sys_prompt_tk + conv_history_tk + tool_results_tk,
    }
    _log.info(
        "synthesizer_node: context ~%d tokens  "
        "(system_prompt=%d, conv_history=%d, tool_results=%d)",
        context_stats["total"], sys_prompt_tk, conv_history_tk, tool_results_tk,
    )
    _log.info(
        "synthesizer_node: calling synthesis LLM, %d tool results",
        len(tool_results),
    )

    # Try summary LLMs in priority order
    summary_llms = build_summary_llms()
    last_exc: Exception | None = None
    for llm, model_name in summary_llms:
        try:
            response = llm.invoke(lc_messages)
            answer = response.content if hasattr(response, "content") else str(response)
            if isinstance(answer, list):
                answer = " ".join(
                    p.get("text", "") if isinstance(p, dict) else str(p)
                    for p in answer
                )
            answer = answer.strip()
            _log.info("synthesizer_node: got answer (%d chars) from %s", len(answer), model_name)
            return {
                "messages":     [AIMessage(content=answer)],
                "final_answer": answer,
                "context_stats": context_stats,
                "used_model":    model_name,
            }
        except Exception as exc:
            _log.warning("synthesizer_node: model %s failed: %s", model_name, exc)
            last_exc = exc

    # All models failed
    err_msg = f"All synthesis models failed. Last error: {last_exc}"
    _log.error("synthesizer_node: %s", err_msg)
    return {
        "messages":     [AIMessage(content=err_msg)],
        "final_answer": err_msg,
        "context_stats": context_stats,
    }


# ── Fork helpers ──────────────────────────────────────────────────────────────

def reset_thread_history(
    thread_id: str,
    prior_messages: list,
    available_tools: list[str],
) -> None:
    """
    Rewind a LangGraph thread to contain only *prior_messages*.

    Deletes all existing checkpoint records for the thread from the SQLite
    checkpoint store, then re-seeds the thread via inject_forked_history.
    Used by the edit-and-resend feature to discard messages after a rewound
    user turn without the LLM knowing a rewind occurred.
    """
    conn = sqlite3.connect(str(CHECKPOINT_DB_PATH), check_same_thread=False)
    try:
        with conn:
            conn.execute("DELETE FROM checkpoints WHERE thread_id=?", (thread_id,))
            conn.execute("DELETE FROM writes WHERE thread_id=?", (thread_id,))
    finally:
        conn.close()
    _log.info("reset_thread_history: cleared thread %s", thread_id)
    if prior_messages:
        inject_forked_history(thread_id, prior_messages, available_tools)


def inject_forked_history(
    thread_id: str,
    messages: list,
    available_tools: list[str],
) -> None:
    """
    Seed a new LangGraph thread with copied messages from a forked session.

    messages should be langchain BaseMessage objects with fresh IDs
    (use rekey_messages() to prepare them).
    available_tools is the new workspace's tool list.
    """
    graph = get_graph()
    config = {"configurable": {"thread_id": thread_id}}
    graph.update_state(
        config,
        {
            "messages":       messages,
            "available_tools": available_tools,
            "search_plan":    None,
            "final_answer":   None,
        },
    )
    _log.info("inject_forked_history: seeded thread %s with %d messages", thread_id, len(messages))


def rekey_messages(messages: list) -> list:
    """
    Return a copy of messages with fresh tool_call IDs (Option B fork strategy).

    For each AIMessage with tool_calls, generate new IDs.
    For each ToolMessage, update tool_call_id to match the new AIMessage IDs.
    Plain HumanMessage / AIMessage (no tool_calls) are returned as-is.
    """
    result = []
    id_remap: dict[str, str] = {}

    for msg in messages:
        if isinstance(msg, AIMessage) and msg.tool_calls:
            new_tool_calls = []
            for tc in msg.tool_calls:
                new_id = str(uuid.uuid4())
                id_remap[tc["id"]] = new_id
                new_tool_calls.append({**tc, "id": new_id})
            result.append(AIMessage(content=msg.content, tool_calls=new_tool_calls))
        elif isinstance(msg, ToolMessage):
            new_id = id_remap.get(msg.tool_call_id, msg.tool_call_id)
            result.append(ToolMessage(content=msg.content, tool_call_id=new_id))
        else:
            result.append(msg)

    return result
