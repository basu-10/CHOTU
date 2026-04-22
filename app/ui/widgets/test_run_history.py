"""
TestRunHistoryBrowser — browse, inspect, and delete past test runs.

Each run is displayed as a collapsible card showing:
  • Run name, status, date, query/provider counts
  • Expanded: the original config parameters + per-cell results
"""

from __future__ import annotations

import json

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

import app.core.database as db
from app.ui import theme
from app.ui.widgets.auto_text_browser import AutoTextBrowser


_STATUS_COLORS = {
    "pending": "#64748b",
    "running": "#f59e0b",
    "done":    "#10b981",
    "error":   "#ef4444",
    "stopped": "#8b5cf6",
}

_CELL_STATUS_COLORS = {
    "pending": "#64748b",
    "running": "#f59e0b",
    "done":    "#10b981",
    "error":   "#ef4444",
}


# ── helpers ───────────────────────────────────────────────────────────────────

def _section_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("section_label")
    return lbl


def _kv_row(key: str, value: str) -> QLabel:
    lbl = QLabel(f"<span style='color:{theme.TEXT_MUTED}'>{key}:</span>  {value}")
    lbl.setStyleSheet(f"font-size: 11px; color: {theme.TEXT_PRIMARY};")
    lbl.setWordWrap(True)
    return lbl


def _pill(text: str, color: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet(
        f"color: {color}; font-size: 10px; font-weight: 700;"
        f" background: {theme.BG_DARK}; border: 1px solid {color};"
        f" border-radius: 3px; padding: 1px 6px; letter-spacing: 0.4px;"
    )
    return lbl


# ── _CellRow ─────────────────────────────────────────────────────────────────

class _CellRow(QFrame):
    """Compact row for one test cell; expands to show answer."""

    def __init__(self, cell: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._expanded = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ── clickable header ──────────────────────────────────────────
        self._hdr = QFrame()
        self._hdr.setCursor(Qt.CursorShape.PointingHandCursor)
        hdr_row = QHBoxLayout(self._hdr)
        hdr_row.setContentsMargins(6, 4, 6, 4)
        hdr_row.setSpacing(8)

        status = cell.get("status", "pending")
        dot = QLabel("●")
        dot.setStyleSheet(f"color: {_CELL_STATUS_COLORS.get(status, '#64748b')}; font-size: 12px;")
        hdr_row.addWidget(dot)

        kind_lbl = QLabel("follow-up" if cell.get("query_kind") == "followup" else "standalone")
        kind_lbl.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 10px;"
            f" background: {theme.BG_MEDIUM}; border-radius: 3px; padding: 1px 4px;"
        )
        hdr_row.addWidget(kind_lbl)

        provider_lbl = QLabel(cell.get("provider_name", ""))
        provider_lbl.setStyleSheet(
            f"color: {theme.ACCENT_HOVER}; font-weight: 700; font-size: 11px;"
        )
        hdr_row.addWidget(provider_lbl)

        query_preview = cell.get("query_text", "")
        if len(query_preview) > 70:
            query_preview = query_preview[:70] + "…"
        q_lbl = QLabel(query_preview)
        q_lbl.setStyleSheet(f"color: {theme.TEXT_PRIMARY}; font-size: 11px;")
        q_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        hdr_row.addWidget(q_lbl, 1)

        if cell.get("latency_s") is not None:
            lat_lbl = QLabel(f"{cell['latency_s']:.1f}s")
            lat_lbl.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 10px;")
            hdr_row.addWidget(lat_lbl)

        self._arrow = QLabel("▸")
        self._arrow.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        hdr_row.addWidget(self._arrow)

        outer.addWidget(self._hdr)

        # ── expandable body ───────────────────────────────────────────
        self._body = QWidget()
        self._body.hide()
        body_layout = QVBoxLayout(self._body)
        body_layout.setContentsMargins(16, 4, 8, 8)
        body_layout.setSpacing(4)

        answer = cell.get("final_answer") or ""
        error  = cell.get("error") or ""
        if answer.strip():
            ans_box = AutoTextBrowser()
            ans_box.setMaximumHeight(180)
            ans_box.setMarkdown(answer)
            body_layout.addWidget(ans_box)
        if error:
            err_lbl = QLabel(f"Error: {error}")
            err_lbl.setWordWrap(True)
            err_lbl.setStyleSheet("color: #ef4444; font-size: 11px;")
            body_layout.addWidget(err_lbl)
        if not answer.strip() and not error:
            body_layout.addWidget(QLabel("No output recorded."))

        outer.addWidget(self._body)
        self._hdr.mousePressEvent = lambda _: self._toggle()

    def _toggle(self) -> None:
        self._expanded = not self._expanded
        self._body.setVisible(self._expanded)
        self._arrow.setText("▾" if self._expanded else "▸")


# ── _RunCard ──────────────────────────────────────────────────────────────────

class _RunCard(QFrame):
    """Collapsible card for one historical test run."""

    def __init__(self, run: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("home_card")
        self._run = run
        self._expanded = False
        self._cells_loaded = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ── header ────────────────────────────────────────────────────
        self._hdr = QFrame()
        self._hdr.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hdr.setToolTip("Click to expand run details")
        hdr_row = QHBoxLayout(self._hdr)
        hdr_row.setContentsMargins(14, 10, 14, 10)
        hdr_row.setSpacing(10)

        status = run.get("status", "pending")
        status_lbl = _pill(status.upper(), _STATUS_COLORS.get(status, "#64748b"))
        hdr_row.addWidget(status_lbl)

        name_lbl = QLabel(run.get("name", "—"))
        name_lbl.setStyleSheet(
            f"color: {theme.TEXT_PRIMARY}; font-weight: 700; font-size: 12px;"
        )
        name_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        hdr_row.addWidget(name_lbl, 1)

        cfg = run.get("config", {})
        n_providers = len(cfg.get("profile_ids", []))
        n_queries   = len(cfg.get("queries", []))
        meta_lbl = QLabel(
            f"{n_providers} provider{'s' if n_providers != 1 else ''}  ·  "
            f"{n_queries} quer{'ies' if n_queries != 1 else 'y'}"
        )
        meta_lbl.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        hdr_row.addWidget(meta_lbl)

        date_str = run.get("created_at", "")[:16].replace("T", "  ")
        date_lbl = QLabel(date_str)
        date_lbl.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 10px;")
        hdr_row.addWidget(date_lbl)

        del_btn = QPushButton("🗑")
        del_btn.setObjectName("flat_btn")
        del_btn.setFixedSize(24, 24)
        del_btn.setToolTip("Delete this run")
        del_btn.clicked.connect(self._delete)
        hdr_row.addWidget(del_btn)

        self._arrow = QLabel("▸")
        self._arrow.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 12px; min-width: 14px;")
        hdr_row.addWidget(self._arrow)

        outer.addWidget(self._hdr)

        # ── body ──────────────────────────────────────────────────────
        self._body = QWidget()
        self._body.hide()
        self._body_layout = QVBoxLayout(self._body)
        self._body_layout.setContentsMargins(14, 6, 14, 12)
        self._body_layout.setSpacing(8)
        outer.addWidget(self._body)

        self._hdr.mousePressEvent = lambda _: self._toggle()

    def _toggle(self) -> None:
        self._expanded = not self._expanded
        self._body.setVisible(self._expanded)
        self._arrow.setText("▾" if self._expanded else "▸")
        if self._expanded and not self._cells_loaded:
            self._load_body()

    def _load_body(self) -> None:
        self._cells_loaded = True
        run  = self._run
        cfg  = run.get("config", {})

        # ── Parameters section ────────────────────────────────────────
        params_label = _section_label("PARAMETERS")
        self._body_layout.addWidget(params_label)

        params_frame = QFrame()
        params_frame.setStyleSheet(
            f"background: {theme.BG_DARK}; border-radius: 4px;"
            f" border: 1px solid {theme.BORDER_COLOR};"
        )
        pf_layout = QVBoxLayout(params_frame)
        pf_layout.setContentsMargins(10, 8, 10, 8)
        pf_layout.setSpacing(4)

        pf_layout.addWidget(_kv_row("Run name", run.get("name", "—")))
        pf_layout.addWidget(_kv_row("Status", run.get("status", "—")))
        pf_layout.addWidget(_kv_row("Started", run.get("created_at", "—")[:19].replace("T", " ")))

        provider_names = [p for p in cfg.get("profile_names", [])]
        if not provider_names:
            provider_names = [str(p) for p in cfg.get("profile_ids", [])]
        pf_layout.addWidget(_kv_row("Providers", ", ".join(provider_names) or "—"))

        tool_override = cfg.get("tool_override", False)
        if tool_override:
            tools = ", ".join(cfg.get("tool_ids", [])) or "none"
            pf_layout.addWidget(_kv_row("Tools (override)", tools))
        else:
            pf_layout.addWidget(_kv_row("Tools", "workspace defaults (no override)"))

        rpm = cfg.get("max_rpm", 0)
        pf_layout.addWidget(_kv_row(
            "Rate limit",
            f"{rpm} runs/min" if rpm > 0 else "unlimited",
        ))

        queries = cfg.get("queries", [])
        if queries:
            q_lines = [
                f"  [{q.get('kind', 'standalone')}] {q.get('text', '')[:80]}"
                for q in queries
            ]
            pf_layout.addWidget(_kv_row("Queries", "\n" + "\n".join(q_lines)))

        self._body_layout.addWidget(params_frame)

        # ── Results section ───────────────────────────────────────────
        cells = db.get_test_cells(run["id"])
        if cells:
            self._body_layout.addWidget(_section_label(f"RESULTS  ({len(cells)} cells)"))
            for cell in cells:
                self._body_layout.addWidget(_CellRow(cell))
        else:
            self._body_layout.addWidget(QLabel("No result cells recorded."))

    def _delete(self) -> None:
        db.delete_test_run(self._run["id"])
        self.setParent(None)
        self.deleteLater()


# ── TestRunHistoryBrowser ─────────────────────────────────────────────────────

class TestRunHistoryBrowser(QWidget):
    """Browsable list of all past test runs."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ── header bar ────────────────────────────────────────────────
        hdr = QHBoxLayout()
        hdr.setContentsMargins(4, 6, 4, 6)
        title_lbl = QLabel("RUN HISTORY")
        title_lbl.setObjectName("section_label")
        hdr.addWidget(title_lbl)
        hdr.addStretch()

        refresh_btn = QPushButton("↻  Refresh")
        refresh_btn.setObjectName("flat_btn")
        refresh_btn.setFixedHeight(24)
        refresh_btn.clicked.connect(self.load)
        hdr.addWidget(refresh_btn)
        outer.addLayout(hdr)

        # ── separator ─────────────────────────────────────────────────
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        outer.addWidget(sep)

        # ── scroll area ───────────────────────────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll, 1)

        self._container = QWidget()
        self._layout = QVBoxLayout(self._container)
        self._layout.setContentsMargins(4, 4, 4, 4)
        self._layout.setSpacing(8)
        self._layout.addStretch(1)
        scroll.setWidget(self._container)

        self._placeholder = QLabel(
            "No test runs yet.\nStart a test from the configuration panel."
        )
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._placeholder.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 13px;"
        )
        self._layout.insertWidget(0, self._placeholder)

        self.load()

    def load(self) -> None:
        """Reload all run cards from the database."""
        # Remove all items except the trailing stretch
        while self._layout.count() > 1:
            item = self._layout.takeAt(0)
            if item.widget() and item.widget() is not self._placeholder:
                item.widget().deleteLater()

        runs = db.list_test_runs()
        if not runs:
            self._layout.insertWidget(0, self._placeholder)
            self._placeholder.show()
            return

        self._placeholder.hide()
        if self._placeholder.parent() is not None:
            self._layout.removeWidget(self._placeholder)
        for run in runs:
            card = _RunCard(run)
            self._layout.insertWidget(self._layout.count() - 1, card)
