"""
Shared data types for the agent layer.

AgentStep  — a single observable step (thinking / tool_call / tool_result / answer)
SearchPlan — structured output for the planning LLM call (tool_calls list)
ResearchState — LangGraph graph state (TypedDict)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field as PydanticField


# ── Step ─────────────────────────────────────────────────────────────────────

@dataclass
class AgentStep:
    """One observable step in an agent run."""
    kind: str            # "thinking" | "tool_call" | "tool_result" | "answer"
    label: str           # short display label
    detail: str = ""     # full text / JSON shown on expand
    meta: dict | None = field(default=None)


# ── Structured search plan ────────────────────────────────────────────────────

class ToolCallSpec(BaseModel):
    """A single planned tool invocation."""
    tool_name: str = PydanticField(description="Name of the tool to call")
    args: dict = PydanticField(
        default_factory=dict,
        description="Keyword arguments to pass to the tool",
    )


class SearchPlan(BaseModel):
    """Pydantic model for structured output of the planning LLM call."""
    reasoning: str = PydanticField(
        default="",
        description="Brief reasoning for the chosen tool calls",
    )
    tool_calls: list[ToolCallSpec] = PydanticField(
        default_factory=list,
        description="Ordered list of tool calls to execute in parallel",
    )


# ── LangGraph state ───────────────────────────────────────────────────────────

class ResearchState(TypedDict):
    """State carried through the research graph for one session (thread)."""
    # Full conversation history — add_messages reducer appends new messages
    messages: Annotated[list[BaseMessage], add_messages]
    # Tool IDs available in this session's workspace (set once at session creation)
    available_tools: list[str]
    # Current turn's plan (overwritten each turn — no reducer)
    search_plan: SearchPlan | None
    # Final answer text for the current turn (overwritten each turn)
    final_answer: str | None
    # Ephemeral: token-count breakdown from the most recent LLM call (overwritten each LLM step)
    context_stats: dict | None
    # Ephemeral: name of the model used in the most recent LLM call
    used_model: str


# ── ReAct graph state ─────────────────────────────────────────────────────────

class ReactState(TypedDict):
    """State carried through the ReAct loop graph for one session (thread)."""
    # Full conversation history — add_messages reducer appends new messages
    messages: Annotated[list[BaseMessage], add_messages]
    # Tool IDs available in this session's workspace
    available_tools: list[str]
    # Number of agent_node invocations so far this turn
    step_count: int
    # Hard loop limit (set from settings at run start)
    max_steps: int
    # Final text answer for the current turn (set when agent emits no tool calls)
    final_answer: str | None
    # Name of the model used in the most recent LLM call
    used_model: str
