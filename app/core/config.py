"""
Application configuration: load/save config.yaml, seed environment variables.

The config file lives at the project root (one level above the app/ package).
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml

# Root of 1_with_gui_modular/
_PROJECT_ROOT = Path(__file__).parent.parent.parent
CONFIG_PATH = _PROJECT_ROOT / "config.yaml"


def load_config() -> dict:
    """Load and return the YAML config, or an empty dict if the file is absent."""
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}
    return {}


def save_config(data: dict) -> None:
    """Persist *data* back to config.yaml."""
    with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
        yaml.dump(data, fh, default_flow_style=False)


def is_dark_mode() -> bool:
    """Return True when dark mode is enabled (default: True)."""
    return load_config().get("dark_mode", True)


def get_save_dir() -> Path:
    """Return the root tinyAgent save directory (always named tinyAgent)."""
    try:
        cfg = load_config()
        loc = cfg.get("save_location", "~/Documents/tinyAgent")
    except Exception:
        loc = "~/Documents/tinyAgent"
    base = Path(loc).expanduser()
    # Ensure the leaf folder is always called tinyAgent
    if base.name != "tinyAgent":
        base = base / "tinyAgent"
    return base


def get_workspace_folder(workspace_id: str) -> Path:
    """Return (and create) the per-workspace output folder."""
    folder = get_save_dir() / "workspaces" / workspace_id[:8]
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def get_session_folder(workspace_id: str, session_id: str) -> Path:
    """Return (and create) the per-session output folder inside the workspace folder."""
    folder = get_workspace_folder(workspace_id) / "sessions" / session_id[:8]
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def seed_env_from_config() -> None:
    """Seed os.environ from config.yaml at application startup."""
    cfg = load_config()
    lm_cfg = cfg.get("lm_studio", {})
    os.environ.setdefault(
        "LM_STUDIO_API_BASE",
        lm_cfg.get("api_base", "http://localhost:1234/v1"),
    )
    os.environ.setdefault("LM_STUDIO_MODEL", lm_cfg.get("model", ""))
