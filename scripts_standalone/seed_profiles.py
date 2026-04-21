"""
One-off script: seed connection profiles into chat_history.db.

Run from the project root:
    python seed_profiles.py [--or-key YOUR_OPENROUTER_KEY]

If --or-key is omitted the script tries to borrow the key from any
existing OpenRouter profile already in the database.  You can always
edit the API key later inside the app's Connection Profiles dialog.
"""
from __future__ import annotations

import argparse
import sys
import os

# Make sure the app package is importable from the project root
sys.path.insert(0, os.path.dirname(__file__))

from app.core import database as db

# ── Model shortcuts ───────────────────────────────────────────────────────────
QWEN_CODER   = "qwen/qwen3-coder:free"
HERMES_405B  = "nousresearch/hermes-3-llama-3.1-405b:free"
LLAMA_70B    = "meta-llama/llama-3.3-70b-instruct:free"
GEMMA_27B    = "google/gemma-3-27b-it:free"
MINIMAX      = "minimax/minimax-m2.5:free"


def _role(provider: str, model: str, key: str) -> dict:
    """Build one per-role config for advanced mode."""
    return {"provider": provider, "model": model, "api_key": key}


def _or(model: str, key: str) -> dict:
    return _role("openrouter", model, key)


def build_profiles(key: str) -> list[tuple[str, dict]]:
    """
    Return (profile_name, settings) pairs.
    All profiles use provider='advanced'.
    """
    return [
        # ── General fastest ───────────────────────────────────────────────────
        ("⚡ Fastest", {
            "or_api_key":            key,
            "agent":                 _or(LLAMA_70B,  key),
            "agent_fallback":        _or(GEMMA_27B,  key),
            "code":                  _or(LLAMA_70B,  key),
            "code_fallback":         _or(GEMMA_27B,  key),
            "summarization":         _or(LLAMA_70B,  key),
            "summarization_fallback":_or(GEMMA_27B,  key),
        }),

        # ── Code workflows ────────────────────────────────────────────────────
        ("💻 Code — Best", {
            "or_api_key":            key,
            "agent":                 _or(QWEN_CODER,  key),
            "agent_fallback":        _or(MINIMAX,     key),
            "code":                  _or(MINIMAX,     key),
            "code_fallback":         _or(QWEN_CODER,  key),
            "summarization":         _or(LLAMA_70B,   key),
            "summarization_fallback":_or(GEMMA_27B,   key),
        }),
        ("💻 Code — 2nd Best", {
            "or_api_key":            key,
            "agent":                 _or(MINIMAX,    key),
            "agent_fallback":        _or(QWEN_CODER, key),
            "code":                  _or(QWEN_CODER, key),
            "code_fallback":         _or(LLAMA_70B,  key),
            "summarization":         _or(LLAMA_70B,  key),
            "summarization_fallback":_or(GEMMA_27B,  key),
        }),
        ("💻 Code — Fastest", {
            "or_api_key":            key,
            "agent":                 _or(LLAMA_70B, key),
            "agent_fallback":        _or(GEMMA_27B, key),
            "code":                  _or(LLAMA_70B, key),
            "code_fallback":         _or(GEMMA_27B, key),
            "summarization":         _or(GEMMA_27B, key),
            "summarization_fallback":_or(LLAMA_70B, key),
        }),

        # ── Presentation / writing workflows ──────────────────────────────────
        ("📊 Presentation — Best", {
            "or_api_key":            key,
            "agent":                 _or(HERMES_405B, key),
            "agent_fallback":        _or(LLAMA_70B,   key),
            "code":                  _or(GEMMA_27B,   key),
            "code_fallback":         _or(LLAMA_70B,   key),
            "summarization":         _or(LLAMA_70B,   key),
            "summarization_fallback":_or(GEMMA_27B,   key),
        }),
        ("📊 Presentation — 2nd Best", {
            "or_api_key":            key,
            "agent":                 _or(LLAMA_70B,  key),
            "agent_fallback":        _or(GEMMA_27B,  key),
            "code":                  _or(GEMMA_27B,  key),
            "code_fallback":         _or(LLAMA_70B,  key),
            "summarization":         _or(LLAMA_70B,  key),
            "summarization_fallback":_or(GEMMA_27B,  key),
        }),
        ("📊 Presentation — Fastest", {
            "or_api_key":            key,
            "agent":                 _or(GEMMA_27B, key),
            "agent_fallback":        _or(LLAMA_70B, key),
            "code":                  _or(GEMMA_27B, key),
            "code_fallback":         _or(LLAMA_70B, key),
            "summarization":         _or(GEMMA_27B, key),
            "summarization_fallback":_or(LLAMA_70B, key),
        }),

        # ── Multi-tool-call / agentic workflows ───────────────────────────────
        ("🔧 Multi-Tool — Best", {
            "or_api_key":            key,
            "agent":                 _or(HERMES_405B, key),
            "agent_fallback":        _or(QWEN_CODER,  key),
            "code":                  _or(QWEN_CODER,  key),
            "code_fallback":         _or(MINIMAX,     key),
            "summarization":         _or(LLAMA_70B,   key),
            "summarization_fallback":_or(GEMMA_27B,   key),
        }),
        ("🔧 Multi-Tool — 2nd Best", {
            "or_api_key":            key,
            "agent":                 _or(QWEN_CODER,  key),
            "agent_fallback":        _or(HERMES_405B, key),
            "code":                  _or(MINIMAX,     key),
            "code_fallback":         _or(LLAMA_70B,   key),
            "summarization":         _or(LLAMA_70B,   key),
            "summarization_fallback":_or(GEMMA_27B,   key),
        }),
        ("🔧 Multi-Tool — Fastest", {
            "or_api_key":            key,
            "agent":                 _or(LLAMA_70B, key),
            "agent_fallback":        _or(GEMMA_27B, key),
            "code":                  _or(LLAMA_70B, key),
            "code_fallback":         _or(GEMMA_27B, key),
            "summarization":         _or(GEMMA_27B, key),
            "summarization_fallback":_or(LLAMA_70B, key),
        }),
    ]


def _pick_existing_key() -> str:
    """Try to grab an OpenRouter API key from any existing profile."""
    for p in db.list_profiles():
        s = p.get("settings", {})
        key = s.get("or_api_key") or s.get("api_key") or ""
        if key:
            return key
    return ""


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed CHOTU connection profiles")
    parser.add_argument("--or-key", default="", help="OpenRouter API key")
    args = parser.parse_args()

    db.init_db()

    key = args.or_key.strip() or _pick_existing_key()
    if not key:
        print("⚠  No OpenRouter API key provided — profiles will be created with an empty key.")
        print("   You can edit them in the app's Connection Profiles dialog later.")

    # Delete existing seeded profiles to avoid duplicates on re-run
    existing_names = {p["name"] for p in db.list_profiles()}

    profiles = build_profiles(key)
    created = 0
    skipped = 0
    for name, settings in profiles:
        if name in existing_names:
            print(f"  skip  {name}  (already exists)")
            skipped += 1
            continue
        db.create_profile(name=name, provider="advanced", settings=settings, make_active=False)
        print(f"  ✓  {name}")
        created += 1

    print(f"\nDone — {created} created, {skipped} skipped.")
    if created:
        print("Open the app → Connection Profiles to review and set one as active.")


if __name__ == "__main__":
    main()
