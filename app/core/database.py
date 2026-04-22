"""
SQLite persistence layer — workspaces, sessions, messages, and connection profiles.

Two database files:
  chat_history.db  — UI read-model (this module)
  checkpoints.db   — LangGraph checkpointer (managed by graph.py)
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

from app.core.config import (
    _PROJECT_ROOT,
    get_default_tool_settings,
    load_legacy_config,
    normalize_save_dir,
)
from app.core.config import get_session_folder, get_workspace_folder

DB_PATH = _PROJECT_ROOT / "chat_history.db"

_APP_PREF_DEFAULTS: dict[str, object] = {
    "theme_mode": "dark",
    "save_location": "~/Documents/tinyAgent",
    "max_batch_searches": 4,
    "tool_settings": get_default_tool_settings(),
    "testspace.last_state": {},
    "react_agent": {"max_steps": 5},
}


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _now() -> str:
    return datetime.utcnow().isoformat()


def _pref_default(key: str):
    value = _APP_PREF_DEFAULTS.get(key)
    return json.loads(json.dumps(value)) if value is not None else None


def _normalize_pref_value(key: str, value):
    if key == "theme_mode":
        return value if value in ("auto", "dark", "light") else _pref_default(key)
    if key == "save_location":
        if not isinstance(value, str) or not value.strip():
            return _pref_default(key)
        return normalize_save_dir(value.strip())
    if key == "max_batch_searches":
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return _pref_default(key)
        return max(0, parsed)
    if key in ("tool_settings", "testspace.last_state"):
        return value if isinstance(value, dict) else _pref_default(key)
    return value


def _seed_preference(conn: sqlite3.Connection, key: str, value) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO app_preferences (key, value_json, updated_at)
        VALUES (?,?,?)
        """,
        (key, json.dumps(value), _now()),
    )


def _migrate_legacy_preferences(conn: sqlite3.Connection) -> None:
    legacy_cfg = load_legacy_config()
    if not legacy_cfg:
        for key, value in _APP_PREF_DEFAULTS.items():
            _seed_preference(conn, key, _normalize_pref_value(key, value))
        return

    legacy_theme_mode = legacy_cfg.get("theme_mode")
    if legacy_theme_mode not in ("auto", "dark", "light"):
        legacy_theme_mode = "dark" if legacy_cfg.get("dark_mode", True) else "light"

    legacy_tool_settings = legacy_cfg.get("tool_settings", _pref_default("tool_settings"))
    migrated = {
        "theme_mode": legacy_theme_mode,
        "save_location": legacy_cfg.get("save_location", _pref_default("save_location")),
        "max_batch_searches": legacy_cfg.get("max_batch_searches", _pref_default("max_batch_searches")),
        "tool_settings": legacy_tool_settings,
        "testspace.last_state": _pref_default("testspace.last_state"),
    }
    for key, value in migrated.items():
        _seed_preference(conn, key, _normalize_pref_value(key, value))


def init_db() -> None:
    with _connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS workspaces (
                id          TEXT PRIMARY KEY,
                name        TEXT NOT NULL,
                color       TEXT NOT NULL DEFAULT '#4A90D9',
                tool_ids    TEXT NOT NULL DEFAULT '[]',
                created_at  TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id           TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
                thread_id    TEXT NOT NULL UNIQUE,
                title        TEXT NOT NULL DEFAULT 'New Session',
                created_at   TEXT NOT NULL,
                updated_at   TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_sessions_workspace
            ON sessions(workspace_id, updated_at)
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id             TEXT PRIMARY KEY,
                session_id     TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                role           TEXT NOT NULL CHECK(role IN ('user','assistant','tool','system')),
                content        TEXT NOT NULL,
                tool_steps     TEXT,
                metadata       TEXT,
                checkpoint_id  TEXT,
                created_at     TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_messages_session
            ON messages(session_id, created_at)
        """)
        # Migration: add parent_session_id column if it doesn't exist yet
        try:
            conn.execute("ALTER TABLE sessions ADD COLUMN parent_session_id TEXT")
            conn.commit()
        except sqlite3.OperationalError:
            pass  # Column already exists
        # ── Test-run tables ───────────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS test_runs (
                id         TEXT PRIMARY KEY,
                name       TEXT NOT NULL,
                config     TEXT NOT NULL DEFAULT '{}',
                status     TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS test_cells (
                id            TEXT PRIMARY KEY,
                run_id        TEXT NOT NULL REFERENCES test_runs(id) ON DELETE CASCADE,
                provider_id   TEXT NOT NULL,
                provider_name TEXT NOT NULL,
                query_idx     INTEGER NOT NULL,
                query_text    TEXT NOT NULL,
                query_kind    TEXT NOT NULL DEFAULT 'standalone',
                status        TEXT NOT NULL DEFAULT 'pending',
                steps         TEXT,
                final_answer  TEXT,
                latency_s     REAL,
                error         TEXT,
                created_at    TEXT NOT NULL
            )
        """)
        conn.commit()
        conn.execute("""
            CREATE TABLE IF NOT EXISTS connection_profiles (
                id          TEXT PRIMARY KEY,
                name        TEXT NOT NULL,
                provider    TEXT NOT NULL,
                is_active   INTEGER NOT NULL DEFAULT 0,
                settings    TEXT NOT NULL DEFAULT '{}',
                created_at  TEXT NOT NULL,
                updated_at  TEXT NOT NULL
            )
        """)
        # Migration: migrate connection_profiles if it still has the old narrow CHECK constraint
        cur = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='connection_profiles'"
        )
        row = cur.fetchone()
        if row and ("CHECK" in (row[0] or "")):
            conn.execute("""
                CREATE TABLE connection_profiles_new (
                    id          TEXT PRIMARY KEY,
                    name        TEXT NOT NULL,
                    provider    TEXT NOT NULL,
                    is_active   INTEGER NOT NULL DEFAULT 0,
                    settings    TEXT NOT NULL DEFAULT '{}',
                    created_at  TEXT NOT NULL,
                    updated_at  TEXT NOT NULL
                )
            """)
            conn.execute(
                "INSERT INTO connection_profiles_new SELECT * FROM connection_profiles"
            )
            conn.execute("DROP TABLE connection_profiles")
            conn.execute(
                "ALTER TABLE connection_profiles_new RENAME TO connection_profiles"
            )
        # Migration: add profile_id column to workspaces if missing
        try:
            conn.execute("ALTER TABLE workspaces ADD COLUMN profile_id TEXT")
        except sqlite3.OperationalError:
            pass  # already exists
        # Prompt templates (per-workspace or global when workspace_id IS NULL)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS prompt_templates (
                id           TEXT PRIMARY KEY,
                workspace_id TEXT,
                text         TEXT NOT NULL,
                sort_order   INTEGER NOT NULL DEFAULT 0,
                created_at   TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_prompt_templates_workspace
            ON prompt_templates(workspace_id, sort_order)
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS app_preferences (
                key        TEXT PRIMARY KEY,
                value_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL
            )
        """)
        _migrate_legacy_preferences(conn)
        conn.commit()
        # Migration: add workspace_type column
        try:
            conn.execute("ALTER TABLE workspaces ADD COLUMN workspace_type TEXT NOT NULL DEFAULT 'standard'")
            conn.commit()
        except sqlite3.OperationalError:
            pass  # already exists
        # Migration: add archived columns
        for migration_sql in (
            "ALTER TABLE workspaces ADD COLUMN archived INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE sessions   ADD COLUMN archived INTEGER NOT NULL DEFAULT 0",
        ):
            try:
                conn.execute(migration_sql)
                conn.commit()
            except sqlite3.OperationalError:
                pass  # already exists


_WORKSPACE_COLORS = [
    "#4A90D9", "#7B68EE", "#3CB371", "#E07B39",
    "#C0557A", "#20B2AA", "#DAA520", "#708090",
]


def _next_workspace_color() -> str:
    count = len(list_workspaces())
    return _WORKSPACE_COLORS[count % len(_WORKSPACE_COLORS)]


def create_workspace(
    name: str,
    tool_ids: list[str],
    color: str | None = None,
    profile_id: str | None = None,
    workspace_type: str = "standard",
) -> str:
    ws_id = str(uuid.uuid4())
    now = _now()
    chosen_color = color or _next_workspace_color()
    ws_type = workspace_type if workspace_type in ("standard", "react") else "standard"
    with _connect() as conn:
        conn.execute(
            "INSERT INTO workspaces (id, name, color, tool_ids, profile_id, workspace_type, created_at) VALUES (?,?,?,?,?,?,?)",
            (ws_id, name, chosen_color, json.dumps(tool_ids), profile_id, ws_type, now),
        )
        conn.commit()
    return ws_id


def list_workspaces(include_archived: bool = False) -> list[dict]:
    clause = "" if include_archived else "WHERE archived=0"
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT id, name, color, tool_ids, profile_id, workspace_type, created_at, archived FROM workspaces {clause} ORDER BY created_at"
        ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["tool_ids"] = json.loads(d["tool_ids"])
        result.append(d)
    return result


def get_workspace(workspace_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT id, name, color, tool_ids, profile_id, workspace_type, created_at, archived FROM workspaces WHERE id=?",
            (workspace_id,),
        ).fetchone()
    if not row:
        return None
    d = dict(row)
    d["tool_ids"] = json.loads(d["tool_ids"])
    return d


def set_workspace_profile(workspace_id: str, profile_id: str | None) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE workspaces SET profile_id=? WHERE id=?",
            (profile_id or None, workspace_id),
        )
        conn.commit()


def get_profile_for_workspace(workspace_id: str) -> dict | None:
    """Return the profile pinned to this workspace, or the global active profile."""
    ws = get_workspace(workspace_id)
    if ws and ws.get("profile_id"):
        with _connect() as conn:
            row = conn.execute(
                "SELECT id, name, provider, is_active, settings FROM connection_profiles WHERE id=?",
                (ws["profile_id"],),
            ).fetchone()
        if row:
            d = dict(row)
            d["settings"]  = json.loads(d["settings"]) if d["settings"] else {}
            d["is_active"] = bool(d["is_active"])
            return d
    return get_active_profile()


def rename_workspace(workspace_id: str, name: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE workspaces SET name=? WHERE id=?", (name, workspace_id))
        conn.commit()


def set_workspace_color(workspace_id: str, color: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE workspaces SET color=? WHERE id=?", (color, workspace_id))
        conn.commit()


def delete_workspace(workspace_id: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM workspaces WHERE id=?", (workspace_id,))
        conn.commit()


def archive_workspace(workspace_id: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE workspaces SET archived=1 WHERE id=?", (workspace_id,))
        conn.commit()


def unarchive_workspace(workspace_id: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE workspaces SET archived=0 WHERE id=?", (workspace_id,))
        conn.commit()


def count_workspace_sessions(workspace_id: str) -> int:
    with _connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE workspace_id=?", (workspace_id,)
        ).fetchone()
    return row[0] if row else 0


def next_workspace_name() -> str:
    n = len(list_workspaces()) + 1
    return f"Workspace {n}"


def create_session(
    workspace_id: str,
    title: str = "New Session",
    parent_session_id: str | None = None,
) -> str:
    session_id = str(uuid.uuid4())
    now = _now()
    with _connect() as conn:
        conn.execute(
            "INSERT INTO sessions (id, workspace_id, thread_id, title, parent_session_id, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            (session_id, workspace_id, session_id, title, parent_session_id, now, now),
        )
        conn.commit()
    return session_id


def rename_session(session_id: str, title: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE sessions SET title=?, updated_at=? WHERE id=?", (title, _now(), session_id))
        conn.commit()


def delete_session(session_id: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM sessions WHERE id=?", (session_id,))
        conn.commit()


def archive_session(session_id: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE sessions SET archived=1, updated_at=? WHERE id=?", (_now(), session_id))
        conn.commit()


def unarchive_session(session_id: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE sessions SET archived=0, updated_at=? WHERE id=?", (_now(), session_id))
        conn.commit()


def list_sessions(workspace_id: str, include_archived: bool = False) -> list[dict]:
    clause = "" if include_archived else " AND archived=0"
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT id, workspace_id, thread_id, title, parent_session_id, created_at, updated_at, archived FROM sessions WHERE workspace_id=?{clause} ORDER BY updated_at DESC",
            (workspace_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_session(session_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT id, workspace_id, thread_id, title, parent_session_id, created_at, updated_at FROM sessions WHERE id=?",
            (session_id,),
        ).fetchone()
    return dict(row) if row else None


def touch_session(session_id: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE sessions SET updated_at=? WHERE id=?", (_now(), session_id))
        conn.commit()


def update_auto_title(session_id: str, first_user_message: str) -> None:
    title = first_user_message.strip().replace("\n", " ")[:60]
    if not title:
        return
    with _connect() as conn:
        conn.execute(
            "UPDATE sessions SET title=?, updated_at=? WHERE id=? AND title='New Session'",
            (title, _now(), session_id),
        )
        conn.commit()


def add_message(
    session_id: str,
    role: str,
    content: str,
    tool_steps: list | None = None,
    metadata: dict | None = None,
    checkpoint_id: str | None = None,
) -> str:
    msg_id = str(uuid.uuid4())
    now = _now()
    steps_json = json.dumps(tool_steps) if tool_steps is not None else None
    meta_json  = json.dumps(metadata)   if metadata  is not None else None
    with _connect() as conn:
        conn.execute(
            "INSERT INTO messages (id, session_id, role, content, tool_steps, metadata, checkpoint_id, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (msg_id, session_id, role, content, steps_json, meta_json, checkpoint_id, now),
        )
        conn.commit()
    touch_session(session_id)
    return msg_id


def get_messages(session_id: str) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, session_id, role, content, tool_steps, metadata, checkpoint_id, created_at FROM messages WHERE session_id=? ORDER BY created_at",
            (session_id,),
        ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["tool_steps"] = json.loads(d["tool_steps"]) if d["tool_steps"] else []
        d["metadata"]   = json.loads(d["metadata"])   if d.get("metadata") else {}
        result.append(d)
    return result


def truncate_messages_from(session_id: str, from_message_id: str) -> None:
    """Delete from_message_id and every message after it in the session."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT created_at FROM messages WHERE id=? AND session_id=?",
            (from_message_id, session_id),
        ).fetchone()
        if not row:
            return
        conn.execute(
            "DELETE FROM messages WHERE session_id=? AND created_at >= ?",
            (session_id, row["created_at"]),
        )
        conn.commit()


def get_last_checkpoint_id(session_id: str) -> str | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT checkpoint_id FROM messages WHERE session_id=? AND role='assistant' AND checkpoint_id IS NOT NULL ORDER BY created_at DESC LIMIT 1",
            (session_id,),
        ).fetchone()
    return row["checkpoint_id"] if row else None


def fork_session(
    source_session_id: str,
    target_workspace_id: str,
    up_to_message_id: str | None = None,
) -> str:
    """Copy a session to *target_workspace_id*.

    If *up_to_message_id* is given only messages up to (and including) that
    message are copied, allowing partial-history forks.
    """
    source = get_session(source_session_id)
    if not source:
        raise ValueError(f"Source session {source_session_id!r} not found")
    new_session_id = create_session(
        target_workspace_id,
        title=f"Fork of {source['title'][:50]}",
        parent_session_id=source_session_id,
    )
    src_messages = get_messages(source_session_id)
    if up_to_message_id:
        cutoff = next(
            (i + 1 for i, m in enumerate(src_messages) if m["id"] == up_to_message_id),
            len(src_messages),
        )
        src_messages = src_messages[:cutoff]
    with _connect() as conn:
        for msg in src_messages:
            conn.execute(
                "INSERT INTO messages (id, session_id, role, content, tool_steps, metadata, checkpoint_id, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (
                    str(uuid.uuid4()), new_session_id, msg["role"], msg["content"],
                    json.dumps(msg["tool_steps"]) if msg["tool_steps"] else None,
                    json.dumps(msg["metadata"])   if msg["metadata"]   else None,
                    None, msg["created_at"],
                ),
            )
        conn.commit()
    touch_session(new_session_id)
    return new_session_id


def copy_session_files(
    source_workspace_id: str, source_session_id: str,
    target_workspace_id: str, target_session_id: str,
) -> None:
    src_folder = get_session_folder(source_workspace_id, source_session_id)
    dst_folder = get_session_folder(target_workspace_id, target_session_id)
    if src_folder.exists():
        shutil.copytree(str(src_folder), str(dst_folder), dirs_exist_ok=True)


def create_profile(name: str, provider: str, settings: dict, make_active: bool = False) -> str:
    profile_id = str(uuid.uuid4())
    now = _now()
    with _connect() as conn:
        if make_active:
            conn.execute("UPDATE connection_profiles SET is_active=0")
        conn.execute(
            "INSERT INTO connection_profiles (id, name, provider, is_active, settings, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            (profile_id, name, provider, 1 if make_active else 0, json.dumps(settings), now, now),
        )
        conn.commit()
    return profile_id


def update_profile(profile_id: str, name: str, provider: str, settings: dict) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE connection_profiles SET name=?, provider=?, settings=?, updated_at=? WHERE id=?",
            (name, provider, json.dumps(settings), _now(), profile_id),
        )
        conn.commit()


def delete_profile(profile_id: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM connection_profiles WHERE id=?", (profile_id,))
        conn.commit()


def list_profiles() -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, name, provider, is_active, settings, created_at, updated_at FROM connection_profiles ORDER BY created_at"
        ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["settings"]  = json.loads(d["settings"]) if d["settings"] else {}
        d["is_active"] = bool(d["is_active"])
        result.append(d)
    return result


def get_active_profile() -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT id, name, provider, is_active, settings FROM connection_profiles WHERE is_active=1 LIMIT 1"
        ).fetchone()
    if row:
        d = dict(row)
        d["settings"]  = json.loads(d["settings"]) if d["settings"] else {}
        d["is_active"] = True
        return d
    return None


def set_active_profile(profile_id: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE connection_profiles SET is_active=0")
        conn.execute(
            "UPDATE connection_profiles SET is_active=1, updated_at=? WHERE id=?",
            (_now(), profile_id),
        )
        conn.commit()


def get_usage_stats() -> dict:
    """
    Scan all assistant messages across every workspace and extract aggregated
    usage statistics from the stored tool_steps JSON.

    Returns
    -------
    {
      "tool_calls":   {tool_name: int},
      "llm_calls":    {model_name: {"planner": int, "synthesizer": int}},
      "url_domains":  {domain: int},
      "per_workspace": {ws_id: {"name": str, "color": str, "runs": int,
                                 "tool_calls": int, "llm_calls": int}},
      "total_runs":    int,
    }
    """
    from urllib.parse import urlparse
    from collections import defaultdict

    tool_calls:    dict[str, int]  = defaultdict(int)
    llm_calls:     dict[str, dict] = defaultdict(lambda: {"planner": 0, "synthesizer": 0})
    url_domains:   dict[str, int]  = defaultdict(int)
    per_workspace: dict[str, dict] = {}
    total_runs = 0

    # Pre-populate workspace entries
    for ws in list_workspaces():
        per_workspace[ws["id"]] = {
            "name": ws["name"], "color": ws["color"],
            "runs": 0, "tool_calls": 0, "llm_calls": 0,
        }

    with _connect() as conn:
        rows = conn.execute("""
            SELECT m.tool_steps, s.workspace_id
            FROM messages m
            JOIN sessions s ON m.session_id = s.id
            WHERE m.role = 'assistant' AND m.tool_steps IS NOT NULL
        """).fetchall()

    for row in rows:
        try:
            steps = json.loads(row["tool_steps"]) or []
        except Exception:
            continue
        if not steps:
            continue

        ws_id = row["workspace_id"]
        ws_entry = per_workspace.setdefault(ws_id, {
            "name": ws_id[:8], "color": "#4A90D9",
            "runs": 0, "tool_calls": 0, "llm_calls": 0,
        })
        total_runs += 1
        ws_entry["runs"] += 1

        for step in steps:
            kind  = step.get("kind", "")
            label = step.get("label", "")
            meta  = step.get("meta") or {}

            if kind == "tool_call":
                # label is "Calling: {tool_name}"
                tool_name = label.removeprefix("Calling:").strip()
                if tool_name:
                    tool_calls[tool_name] += 1
                    ws_entry["tool_calls"] += 1
                    # For visit_url, extract the domain from the detail JSON
                    if tool_name == "visit_url":
                        try:
                            args = json.loads(step.get("detail") or "{}")
                            url  = args.get("url", "")
                            parsed = urlparse(url)
                            domain = parsed.netloc or url[:40]
                            if domain:
                                url_domains[domain] += 1
                        except Exception:
                            pass

            elif kind in ("thinking", "answer"):
                model = (meta.get("llm_model") or "").strip()
                if model:
                    role_key = "planner" if kind == "thinking" else "synthesizer"
                    llm_calls[model][role_key] += 1
                    ws_entry["llm_calls"] += 1

    return {
        "tool_calls":    dict(sorted(tool_calls.items(), key=lambda x: -x[1])),
        "llm_calls":     {k: dict(v) for k, v in sorted(
                             llm_calls.items(),
                             key=lambda x: -(x[1]["planner"] + x[1]["synthesizer"]),
                         )},
        "url_domains":   dict(sorted(url_domains.items(), key=lambda x: -x[1])),
        "per_workspace": per_workspace,
        "total_runs":    total_runs,
    }


def get_testspace_state() -> dict:
    value = get_app_preference("testspace.last_state", _pref_default("testspace.last_state"))
    return value if isinstance(value, dict) else {}


def save_testspace_state(state: dict) -> None:
    set_app_preference("testspace.last_state", state if isinstance(state, dict) else {})


def get_app_preference(key: str, default=None):
    fallback = _pref_default(key) if default is None else default
    with _connect() as conn:
        row = conn.execute(
            "SELECT value_json FROM app_preferences WHERE key=?",
            (key,),
        ).fetchone()
    if not row:
        return json.loads(json.dumps(fallback)) if isinstance(fallback, (dict, list)) else fallback
    try:
        parsed = json.loads(row["value_json"])
    except Exception:
        parsed = fallback
    normalized = _normalize_pref_value(key, parsed)
    return json.loads(json.dumps(normalized)) if isinstance(normalized, (dict, list)) else normalized


def set_app_preference(key: str, value) -> None:
    normalized = _normalize_pref_value(key, value)
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO app_preferences (key, value_json, updated_at)
            VALUES (?,?,?)
            ON CONFLICT(key) DO UPDATE SET
                value_json=excluded.value_json,
                updated_at=excluded.updated_at
            """,
            (key, json.dumps(normalized), _now()),
        )
        conn.commit()


# ── Prompt templates ──────────────────────────────────────────────────────────

def list_prompts(workspace_id: str) -> list[dict]:
    """Return prompts for *workspace_id* plus global (workspace_id IS NULL) prompts."""
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT id, workspace_id, text, sort_order, created_at
            FROM prompt_templates
            WHERE workspace_id=? OR workspace_id IS NULL
            ORDER BY workspace_id NULLS LAST, sort_order, created_at
            """,
            (workspace_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def create_prompt(text: str, workspace_id: str | None = None) -> str:
    """Insert a new prompt template. Pass *workspace_id=None* for a global prompt."""
    prompt_id = str(uuid.uuid4())
    with _connect() as conn:
        max_row = conn.execute(
            "SELECT COALESCE(MAX(sort_order),0) FROM prompt_templates WHERE workspace_id IS ?",
            (workspace_id,),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO prompt_templates (id, workspace_id, text, sort_order, created_at) VALUES (?,?,?,?,?)",
            (prompt_id, workspace_id, text.strip(), max_row + 1, _now()),
        )
        conn.commit()
    return prompt_id


def delete_prompt(prompt_id: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM prompt_templates WHERE id=?", (prompt_id,))
        conn.commit()


def update_prompt(prompt_id: str, text: str) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE prompt_templates SET text=? WHERE id=?",
            (text.strip(), prompt_id),
        )
        conn.commit()


def create_test_run(name: str, config: dict) -> str:
    run_id = str(uuid.uuid4())
    now = _now()
    with _connect() as conn:
        conn.execute(
            "INSERT INTO test_runs (id, name, config, status, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (run_id, name, json.dumps(config), "pending", now, now),
        )
        conn.commit()
    return run_id


def update_test_run_status(run_id: str, status: str) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE test_runs SET status=?, updated_at=? WHERE id=?",
            (status, _now(), run_id),
        )
        conn.commit()


def list_test_runs() -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, name, config, status, created_at, updated_at FROM test_runs ORDER BY created_at DESC"
        ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["config"] = json.loads(d["config"]) if d["config"] else {}
        result.append(d)
    return result


def get_test_run(run_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT id, name, config, status, created_at, updated_at FROM test_runs WHERE id=?",
            (run_id,),
        ).fetchone()
    if not row:
        return None
    d = dict(row)
    d["config"] = json.loads(d["config"]) if d["config"] else {}
    return d


def add_test_cell(
    run_id: str,
    provider_id: str,
    provider_name: str,
    query_idx: int,
    query_text: str,
    query_kind: str,
) -> str:
    cell_id = str(uuid.uuid4())
    with _connect() as conn:
        conn.execute(
            "INSERT INTO test_cells (id, run_id, provider_id, provider_name, query_idx, "
            "query_text, query_kind, status, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (cell_id, run_id, provider_id, provider_name, query_idx,
             query_text, query_kind, "pending", _now()),
        )
        conn.commit()
    return cell_id


def update_test_cell(
    cell_id: str,
    status: str,
    steps: list | None = None,
    final_answer: str | None = None,
    latency_s: float | None = None,
    error: str | None = None,
) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE test_cells SET status=?, steps=?, final_answer=?, latency_s=?, error=? WHERE id=?",
            (
                status,
                json.dumps(steps) if steps is not None else None,
                final_answer,
                latency_s,
                error,
                cell_id,
            ),
        )
        conn.commit()


def get_test_cells(run_id: str) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM test_cells WHERE run_id=? ORDER BY provider_id, query_idx",
            (run_id,),
        ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["steps"] = json.loads(d["steps"]) if d["steps"] else []
        result.append(d)
    return result


def delete_test_run(run_id: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM test_runs WHERE id=?", (run_id,))
        conn.commit()


def export_session_log(session_id: str, folder: Path) -> None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    session  = get_session(session_id)
    messages = get_messages(session_id)
    _SEP = chr(9472) * 70
    lines: list[str] = []
    if session:
        lines += [
            f"Session : {session['title']}",
            f"ID      : {session['id']}",
            f"Created : {session['created_at'][:19].replace('T', ' ')}",
            f"Updated : {session['updated_at'][:19].replace('T', ' ')}",
            "=" * 70, "",
        ]
    for msg in messages:
        ts = msg["created_at"][:19].replace("T", " ")
        lines.append(f"[{ts}] {msg['role'].upper()}")
        lines.append(msg["content"])
        for step in (msg.get("tool_steps") or []):
            kind   = step.get("kind", "step").upper()
            label  = step.get("label", "")
            detail = (step.get("detail") or "").strip()
            lines.append(f"  [{kind}] {label}")
            if detail:
                lines.append(f"  {detail[:500]}")
        lines += [_SEP, ""]
    (folder / "session_log.txt").write_text("\n".join(lines), encoding="utf-8")
