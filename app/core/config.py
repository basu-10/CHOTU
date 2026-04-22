"""
Application defaults: load default_configs.yaml and expose DB-backed preferences.

The defaults file lives at the project root (one level above the app/ package).
User preferences are persisted in SQLite, not in YAML.
"""

from __future__ import annotations

import os
from pathlib import Path
import copy

import yaml

# Root of 1_with_gui_modular/
_PROJECT_ROOT = Path(__file__).parent.parent.parent
DEFAULT_CONFIG_PATH = _PROJECT_ROOT / "default_configs.yaml"
LEGACY_CONFIG_PATH = _PROJECT_ROOT / "config.yaml"


def load_default_config() -> dict:
    """Load and return the YAML defaults, or an empty dict if the file is absent."""
    if DEFAULT_CONFIG_PATH.exists():
        with open(DEFAULT_CONFIG_PATH, "r", encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}
    return {}


def load_legacy_config() -> dict:
    """Load the old config.yaml for one-time preference migration."""
    if LEGACY_CONFIG_PATH.exists():
        with open(LEGACY_CONFIG_PATH, "r", encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}
    return {}


def load_config() -> dict:
    """Backward-compatible alias for loading defaults from default_configs.yaml."""
    return load_default_config()


def is_dark_mode() -> bool:
    """Return True when dark mode is enabled (default: True).

    Kept for backward compatibility. Prefers the DB-backed theme mode.
    """
    return get_theme_mode() != "light"


def get_theme_mode() -> str:
    """Return the current theme mode: 'auto', 'dark', or 'light' (default: 'dark')."""
    import app.core.database as db

    default_cfg = load_default_config()
    default_mode = default_cfg.get("theme_mode")
    if default_mode not in ("auto", "dark", "light"):
        default_mode = "dark"
    mode = db.get_app_preference("theme_mode", default_mode)
    return mode if mode in ("auto", "dark", "light") else default_mode


def set_theme_mode(mode: str) -> None:
    """Persist the theme mode ('auto', 'dark', or 'light') to the database."""
    import app.core.database as db

    db.set_app_preference("theme_mode", mode)


def normalize_save_dir(location: str) -> str:
    """Ensure the configured save path ends with the tinyAgent leaf directory."""
    base = Path(location).expanduser()
    if base.name != "tinyAgent":
        base = base / "tinyAgent"
    return str(base)


def get_save_dir() -> Path:
    """Return the root tinyAgent save directory (always named tinyAgent)."""
    try:
        import app.core.database as db

        cfg = load_default_config()
        loc = db.get_app_preference(
            "save_location",
            cfg.get("save_location", "~/Documents/tinyAgent"),
        )
    except Exception:
        loc = "~/Documents/tinyAgent"
    base = Path(normalize_save_dir(str(loc)))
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
    """Seed os.environ from default_configs.yaml at application startup."""
    cfg = load_default_config()
    lm_cfg = cfg.get("lm_studio", {})
    os.environ.setdefault(
        "LM_STUDIO_API_BASE",
        lm_cfg.get("api_base", "http://localhost:1234/v1"),
    )
    os.environ.setdefault("LM_STUDIO_MODEL", lm_cfg.get("model", ""))


# ── Tool settings ─────────────────────────────────────────────────────────────

TOOL_SETTINGS_DEFAULTS: dict = {
    "slides": {
        "min_slides": 5,
        "max_slides": 10,
        "img_width": 1280,
        "img_height": 720,
        "model_override": "",   # empty = use normal summarization chain
    },
    "web_search": {
        "default_max_results": 4,
        "max_results_limit": 10,
    },
    "news_search": {
        "default_max_results": 8,
        "max_results_limit": 15,
    },
    "arxiv": {
        "default_max_results": 5,
        "max_results_limit": 15,
    },
    "youtube_transcript": {
        "default_max_videos": 3,
        "max_videos_limit": 10,
        "skip_auto_generated": False,
    },
}


def get_default_tool_settings() -> dict:
    """Return a deep copy of the built-in tool settings defaults."""
    return copy.deepcopy(TOOL_SETTINGS_DEFAULTS)


def get_tool_settings() -> dict:
    """Return merged tool settings (DB values layered over default_configs.yaml values)."""
    import app.core.database as db

    cfg = load_default_config()
    saved = db.get_app_preference("tool_settings", {})
    result = get_default_tool_settings()
    file_defaults = cfg.get("tool_settings", {})
    for tool_key, defaults in result.items():
        file_overrides = file_defaults.get(tool_key, {})
        defaults.update({k: v for k, v in file_overrides.items() if k in defaults})
        overrides = saved.get(tool_key, {})
        defaults.update({k: v for k, v in overrides.items() if k in defaults})
    return result


def save_tool_settings(tool_settings: dict) -> None:
    """Persist tool settings to the database."""
    import app.core.database as db

    db.set_app_preference("tool_settings", tool_settings)


def get_max_batch_searches() -> int:
    """Return the DB-backed search cap, with defaults file fallback."""
    import app.core.database as db

    cfg = load_default_config()
    value = db.get_app_preference("max_batch_searches", cfg.get("max_batch_searches", 4))
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 4


def set_max_batch_searches(value: int) -> None:
    """Persist the search cap to the database."""
    import app.core.database as db

    db.set_app_preference("max_batch_searches", value)


def set_save_location(path: str) -> None:
    """Persist the save location to the database."""
    import app.core.database as db

    db.set_app_preference("save_location", normalize_save_dir(path))


# ── ReAct agent settings ──────────────────────────────────────────────────────

def get_react_max_steps() -> int:
    """Return the max reasoning steps for the ReAct agent (DB-backed, YAML default)."""
    import app.core.database as db

    cfg = load_default_config()
    default = int(cfg.get("react_agent", {}).get("max_steps", 5))
    saved = db.get_app_preference("react_agent", {})
    try:
        return max(1, int((saved or {}).get("max_steps", default)))
    except (TypeError, ValueError):
        return default


def set_react_max_steps(value: int) -> None:
    """Persist the ReAct max steps to the database."""
    import app.core.database as db

    saved = db.get_app_preference("react_agent", {}) or {}
    saved["max_steps"] = max(1, int(value))
    db.set_app_preference("react_agent", saved)
