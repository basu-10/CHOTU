"""
LLM factory — builds ChatOpenAI instances from the active connection profile
(or environment-variable fallbacks).

Supported providers: lm_studio, ollama, openrouter.
Profile mode:        basic (one provider, all roles share it) or
                     advanced (each role picks its own provider independently).

Public API
----------
set_workspace_context(workspace_id)  — call from the worker thread before running graph
build_llm()           → primary agent ChatOpenAI (convenience shortcut)
build_agent_llms()    → [(llm, name), ...] agent chain: primary → fallback
build_code_llms()     → [(llm, name), ...] code-gen chain: code_model → fallback → agent
build_summary_llms()  → [(llm, name), ...] synthesis chain: summarization_model → fallback → code → agent
build_planner_llms()  → agent chain first, then code chain as fallbacks
"""

from __future__ import annotations

import os
import threading

from langchain_openai import ChatOpenAI

import app.core.database as db
from app.core.notifications import WARNING, notify

_SRC = "LLM Factory"

# Thread-local workspace context — set by the worker before each graph run
_thread_local = threading.local()


def set_workspace_context(workspace_id: str | None) -> None:
    """Pin a workspace ID on the current thread so the factory resolves the right profile."""
    _thread_local.workspace_id = workspace_id


def _resolve_profile() -> dict | None:
    """Return the profile for the current workspace context (or global active)."""
    wid = getattr(_thread_local, "workspace_id", None)
    if wid:
        return db.get_profile_for_workspace(wid)
    return db.get_active_profile()


# ── Low-level LLM constructors ────────────────────────────────────────────────

def _openrouter_llm(api_key: str, model: str, temperature: float = 0.7) -> ChatOpenAI:
    return ChatOpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=api_key or "not-needed",
        model=model,
        temperature=temperature,
        default_headers={"HTTP-Referer": "http://localhost", "X-Title": "CHOTU"},
    )


def _local_llm(api_base: str, model: str, temperature: float = 0.7) -> ChatOpenAI:
    """Shared factory for LM Studio and Ollama (both OpenAI-compatible endpoints)."""
    return ChatOpenAI(
        base_url=api_base,
        api_key="not-needed",
        model=model,
        temperature=temperature,
    )


def _build_llm_from_role_cfg(cfg: dict, shared_or_key: str = "") -> ChatOpenAI | None:
    """Build one LLM from a per-role config dict (used by advanced mode)."""
    provider = cfg.get("provider", "lm_studio")
    model    = (cfg.get("model") or "").strip()
    if not model:
        return None
    if provider == "openrouter":
        api_key = (cfg.get("api_key") or shared_or_key or "").strip()
        return _openrouter_llm(api_key, model)
    default_base = (
        "http://localhost:11434/v1" if provider == "ollama" else "http://localhost:1234/v1"
    )
    api_base = (cfg.get("api_base") or default_base).strip()
    return _local_llm(api_base, model)


# ── Agent LLM chain ───────────────────────────────────────────────────────────

def build_agent_llms() -> list[tuple[ChatOpenAI, str]]:
    """Return (llm, model_name) pairs for the agent in priority order."""
    profile = _resolve_profile()
    entries: list[tuple[ChatOpenAI, str]] = []

    # ── Advanced mode ──────────────────────────────────────────────────────────
    if profile and profile["provider"] == "advanced":
        s             = profile["settings"]
        shared_or_key = s.get("or_api_key", "")
        seen: set[str] = set()
        for role_key in ("agent", "agent_fallback"):
            cfg = s.get(role_key) or {}
            llm = _build_llm_from_role_cfg(cfg, shared_or_key)
            if llm:
                name = cfg.get("model", role_key)
                if name not in seen:
                    entries.append((llm, name))
                    seen.add(name)
        return entries or [(_local_llm("http://localhost:1234/v1", "lfm2.5-1.2b"), "lfm2.5-1.2b")]

    # ── OpenRouter (basic) ─────────────────────────────────────────────────────
    if profile and profile["provider"] == "openrouter":
        s        = profile["settings"]
        pname    = profile["name"]
        api_key  = s.get("api_key") or os.getenv("OPENROUTER_API_KEY", "")
        primary  = (s.get("agent_model") or "").strip()
        fallback = (s.get("agent_model_fallback") or "").strip()
        if not primary:
            notify(
                "Agent Model Not Set",
                f"Profile \"{pname}\": 'agent_model' is not configured.\n"
                f"Using hardcoded fallback: openai/gpt-4o-mini",
                level=WARNING, source=_SRC,
            )
            primary = "openai/gpt-4o-mini"
        entries.append((_openrouter_llm(api_key, primary), primary))
        if fallback and fallback != primary:
            entries.append((_openrouter_llm(api_key, fallback), fallback))
        return entries

    # ── LM Studio / Ollama (basic) ─────────────────────────────────────────────
    if profile and profile["provider"] in ("lm_studio", "ollama"):
        s = profile["settings"]
        api_base = (
            (s.get("api_base") or "http://localhost:11434/v1")
            if profile["provider"] == "ollama"
            else (s.get("api_base") or "http://localhost:1234/v1")
        ).strip()
        primary  = (s.get("model") or ("llama3.2" if profile["provider"] == "ollama" else "lfm2.5-1.2b")).strip()
        fallback = (s.get("model_fallback") or "").strip()
        entries.append((_local_llm(api_base, primary), primary))
        if fallback and fallback != primary:
            entries.append((_local_llm(api_base, fallback), fallback))
        return entries

    # ── No active profile — env-var fallback ───────────────────────────────────
    api_base   = os.getenv("LM_STUDIO_API_BASE", "http://localhost:1234/v1")
    model_name = os.getenv("LM_STUDIO_MODEL", "lfm2.5-1.2b")
    notify(
        "No Active Profile — Using Defaults",
        f"No connection profile is active.\n"
        f"Provider: LM Studio (environment variable fallback)\n"
        f"API Base: {api_base}\n"
        f"Model:    {model_name}",
        level=WARNING, source=_SRC,
    )
    return [(_local_llm(api_base, model_name), model_name)]


def build_llm() -> ChatOpenAI:
    """Return the primary agent LLM. Use build_agent_llms() for the full fallback chain."""
    return build_agent_llms()[0][0]


# ── Code-gen LLM chain ────────────────────────────────────────────────────────

def build_code_llms() -> list[tuple[ChatOpenAI, str]]:
    """Return (llm, model_name) pairs for code generation in priority order."""
    profile = _resolve_profile()
    entries: list[tuple[ChatOpenAI, str]] = []
    seen: set[str] = set()

    def _add(llm: ChatOpenAI, name: str) -> None:
        if name not in seen:
            entries.append((llm, name))
            seen.add(name)

    # ── Advanced mode ──────────────────────────────────────────────────────────
    if profile and profile["provider"] == "advanced":
        s             = profile["settings"]
        shared_or_key = s.get("or_api_key", "")
        for role_key in ("code", "code_fallback"):
            cfg = s.get(role_key) or {}
            llm = _build_llm_from_role_cfg(cfg, shared_or_key)
            if llm:
                _add(llm, cfg.get("model", role_key))
        for llm, name in build_agent_llms():
            _add(llm, name)
        return entries or build_agent_llms()

    # ── OpenRouter (basic) ─────────────────────────────────────────────────────
    if profile and profile["provider"] == "openrouter":
        s       = profile["settings"]
        api_key = s.get("api_key") or os.getenv("OPENROUTER_API_KEY", "")
        for key in ("code_model", "code_model_fallback"):
            m = (s.get(key) or "").strip()
            if m:
                _add(_openrouter_llm(api_key, m), m)
        for llm, name in build_agent_llms():
            _add(llm, name)
        return entries

    # ── LM Studio / Ollama (basic) ─────────────────────────────────────────────
    if profile and profile["provider"] in ("lm_studio", "ollama"):
        s = profile["settings"]
        api_base = (
            (s.get("api_base") or "http://localhost:11434/v1")
            if profile["provider"] == "ollama"
            else (s.get("api_base") or "http://localhost:1234/v1")
        ).strip()
        for key in ("code_model", "code_model_fallback"):
            m = (s.get(key) or "").strip()
            if m:
                _add(_local_llm(api_base, m), m)
        for llm, name in build_agent_llms():
            _add(llm, name)
        return entries

    return build_agent_llms()


def build_code_llm() -> tuple[ChatOpenAI, str]:
    """Return the primary code-gen LLM (first entry from build_code_llms)."""
    return build_code_llms()[0]


# ── Summarization LLM chain ───────────────────────────────────────────────────

def build_summary_llms() -> list[tuple[ChatOpenAI, str]]:
    """
    Return (llm, model_name) pairs for the synthesizer (Phase 3) in priority order.

    Reads dedicated summarization_model / summarization_model_fallback fields.
    Falls back to the code-gen chain, then the agent chain if nothing is configured.
    This keeps summarization intentionally separate from both planning (agent) and
    code-gen so operators can point a larger/cheaper model at the synthesis phase.
    """
    profile = _resolve_profile()
    entries: list[tuple[ChatOpenAI, str]] = []
    seen: set[str] = set()

    def _add(llm: ChatOpenAI, name: str) -> None:
        if name not in seen:
            entries.append((llm, name))
            seen.add(name)

    # ── Advanced mode ──────────────────────────────────────────────────────────
    if profile and profile["provider"] == "advanced":
        s             = profile["settings"]
        shared_or_key = s.get("or_api_key", "")
        for role_key in ("summarization", "summarization_fallback"):
            cfg = s.get(role_key) or {}
            llm = _build_llm_from_role_cfg(cfg, shared_or_key)
            if llm:
                _add(llm, cfg.get("model", role_key))
        # Fall back to code-gen, then agent
        for llm, name in build_code_llms():
            _add(llm, name)
        return entries or build_agent_llms()

    # ── OpenRouter (basic) ─────────────────────────────────────────────────────
    if profile and profile["provider"] == "openrouter":
        s       = profile["settings"]
        api_key = s.get("api_key") or os.getenv("OPENROUTER_API_KEY", "")
        for key in ("summarization_model", "summarization_model_fallback"):
            m = (s.get(key) or "").strip()
            if m:
                _add(_openrouter_llm(api_key, m), m)
        for llm, name in build_code_llms():
            _add(llm, name)
        return entries

    # ── LM Studio / Ollama (basic) ─────────────────────────────────────────────
    if profile and profile["provider"] in ("lm_studio", "ollama"):
        s = profile["settings"]
        api_base = (
            (s.get("api_base") or "http://localhost:11434/v1")
            if profile["provider"] == "ollama"
            else (s.get("api_base") or "http://localhost:1234/v1")
        ).strip()
        for key in ("summarization_model", "summarization_model_fallback"):
            m = (s.get(key) or "").strip()
            if m:
                _add(_local_llm(api_base, m), m)
        for llm, name in build_code_llms():
            _add(llm, name)
        return entries

    return build_agent_llms()


# ── Planner LLM chain ─────────────────────────────────────────────────────────

def build_planner_llms() -> list[tuple[ChatOpenAI, str]]:
    """Return LLMs for the planning phase in priority order (agent first, code as fallbacks)."""
    chain: list[tuple[ChatOpenAI, str]] = []
    seen:  set[str] = set()

    for llm, name in build_agent_llms():
        if name not in seen:
            chain.append((llm, name))
            seen.add(name)

    for llm, name in build_code_llms():
        if name not in seen:
            chain.append((llm, name))
            seen.add(name)

    return chain or build_agent_llms()

