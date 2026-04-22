"""
TestRunHistoryBrowser — browse, inspect, and delete past test runs.

Each run is displayed as a collapsible card showing:
  • Run name, status, date, query/provider counts
  • Expanded: the original config parameters + per-cell results
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

import app.core.database as db
from app.core.config import get_save_dir
from app.ui import theme
from app.ui.widgets.auto_text_browser import AutoTextBrowser
from app.ui.widgets.step_widget import StepWidget
from app.agent.models import AgentStep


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


# ── export helpers ──────────────────────────────────────────────────────────

def _safe_name(name: str) -> str:
    """Return a filesystem-safe version of a run name."""
    return re.sub(r'[^\w\s\-]', '', name).strip().replace(' ', '_') or 'test_run'


def _write_text_summary(run: dict, cells: list[dict], path: Path) -> None:
    """Write a human-readable summary of a test run to *path*."""
    cfg = run.get("config", {})
    lines = [
        "TEST RUN SUMMARY",
        "=" * 60,
        f"Name    : {run.get('name', '—')}",
        f"Status  : {run.get('status', '—')}",
        f"Date    : {run.get('created_at', '—')[:19].replace('T', ' ')}",
        "",
    ]
    provider_names = cfg.get("profile_names", []) or [
        str(p) for p in cfg.get("profile_ids", [])
    ]
    lines.append(f"Providers ({len(provider_names)}): {', '.join(provider_names) or '—'}")
    queries = cfg.get("queries", [])
    lines.append(f"Queries   ({len(queries)}):")
    for i, q in enumerate(queries, 1):
        lines.append(f"  {i}. [{q.get('kind', 'standalone')}] {q.get('text', '')}")
    rpm = cfg.get("max_rpm", 0)
    lines.append(f"Rate limit: {f'{rpm} runs/min' if rpm > 0 else 'unlimited'}")
    lines += ["", "=" * 60, "RESULTS", "=" * 60, ""]

    by_provider: dict[str, list[dict]] = {}
    for cell in cells:
        by_provider.setdefault(cell["provider_name"], []).append(cell)

    for provider, pcells in by_provider.items():
        lines.append(f"PROVIDER: {provider}")
        lines.append("-" * 40)
        for cell in pcells:
            lines.append(f"  Query [{cell.get('query_kind', 'standalone')}]: {cell.get('query_text', '')}")
            lines.append(f"  Status : {cell.get('status', '—')}")
            if cell.get("latency_s") is not None:
                lines.append(f"  Latency: {cell['latency_s']:.2f}s")
            steps = cell.get("steps", [])
            tool_calls = [s for s in steps if s.get("kind") == "tool_call"]
            if tool_calls:
                lines.append(f"  Tools called ({len(tool_calls)}):")
                for s in tool_calls:
                    lines.append(f"    • {s.get('label', '—')}")
                    detail = (s.get("detail") or "").strip()
                    if detail:
                        lines.append(f"      {detail[:200]}")
            answer = (cell.get("final_answer") or "").strip()
            if answer:
                lines.append("  Answer:")
                for aline in answer.splitlines()[:20]:
                    lines.append(f"    {aline}")
                if len(answer.splitlines()) > 20:
                    lines.append("    [... truncated ...]")
            error = cell.get("error", "")
            if error:
                lines.append(f"  Error: {error}")
            lines.append("")
        lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")


def _write_excel(run: dict, cells: list[dict], path: Path) -> None:
    """Write tool calls and run details to an Excel workbook at *path*."""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill
    except ImportError:
        raise RuntimeError(
            "openpyxl is required for Excel export.\n"
            "Install it with:  pip install openpyxl"
        )

    wb = openpyxl.Workbook()

    # ── Sheet 1: Overview ─────────────────────────────────────────────
    ws_ov = wb.active
    ws_ov.title = "Overview"
    cfg = run.get("config", {})
    provider_names = cfg.get("profile_names", []) or [
        str(p) for p in cfg.get("profile_ids", [])
    ]
    ov_rows = [
        ("Run Name",    run.get("name", "—")),
        ("Status",      run.get("status", "—")),
        ("Date",        run.get("created_at", "—")[:19].replace("T", " ")),
        ("Providers",   ", ".join(provider_names) or "—"),
        ("Query Count", str(len(cfg.get("queries", [])))),
        ("Cell Count",  str(len(cells))),
        ("Rate Limit",  f"{cfg.get('max_rpm', 0)} rpm" if cfg.get("max_rpm") else "unlimited"),
    ]
    key_font = Font(bold=True)
    for i, (key, val) in enumerate(ov_rows, 1):
        ws_ov.cell(i, 1, key).font = key_font
        ws_ov.cell(i, 2, val)
    ws_ov.column_dimensions["A"].width = 18
    ws_ov.column_dimensions["B"].width = 50

    # ── Sheet 2: Tool Calls ───────────────────────────────────────────
    ws_tc = wb.create_sheet("Tool Calls")
    headers = ["Provider", "Query Kind", "Query", "Step #", "Kind", "Label", "Detail", "Latency (s)"]
    hdr_font = Font(bold=True)
    for col, h in enumerate(headers, 1):
        ws_tc.cell(1, col, h).font = hdr_font
    ws_tc.freeze_panes = "A2"

    row_num = 2
    for cell in cells:
        steps = cell.get("steps", [])
        if not steps:
            ws_tc.cell(row_num, 1, cell.get("provider_name", ""))
            ws_tc.cell(row_num, 2, cell.get("query_kind", ""))
            ws_tc.cell(row_num, 3, cell.get("query_text", ""))
            ws_tc.cell(row_num, 4, "—")
            ws_tc.cell(row_num, 5, cell.get("status", ""))
            ws_tc.cell(row_num, 6, "—")
            ws_tc.cell(row_num, 7, "—")
            ws_tc.cell(row_num, 8, cell.get("latency_s") or "")
            row_num += 1
        else:
            for step_num, step in enumerate(steps, 1):
                ws_tc.cell(row_num, 1, cell.get("provider_name", ""))
                ws_tc.cell(row_num, 2, cell.get("query_kind", ""))
                ws_tc.cell(row_num, 3, cell.get("query_text", ""))
                ws_tc.cell(row_num, 4, step_num)
                ws_tc.cell(row_num, 5, step.get("kind", ""))
                ws_tc.cell(row_num, 6, step.get("label", ""))
                detail = (step.get("detail") or "").strip()
                ws_tc.cell(row_num, 7, detail[:32767])  # Excel cell char limit
                if step_num == len(steps):
                    ws_tc.cell(row_num, 8, cell.get("latency_s") or "")
                row_num += 1

    col_widths = {"A": 18, "B": 12, "C": 50, "D": 8, "E": 14, "F": 30, "G": 60, "H": 12}
    for letter, width in col_widths.items():
        ws_tc.column_dimensions[letter].width = width

    wb.save(str(path))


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

        steps = cell.get("steps") or []
        if steps:
            for s in steps:
                step = AgentStep(
                    kind=s.get("kind", "thinking"),
                    label=s.get("label", ""),
                    detail=s.get("detail", ""),
                    meta=s.get("meta"),
                )
                body_layout.addWidget(StepWidget(step))

        answer = cell.get("final_answer") or ""
        error  = cell.get("error") or ""
        if answer.strip():
            import re
            normalised = re.sub(r'<br\s*/?>', '\n', answer, flags=re.IGNORECASE)
            ans_box = AutoTextBrowser()
            ans_box.setMarkdown(normalised)
            body_layout.addWidget(ans_box)
        if error:
            err_lbl = QLabel(f"Error: {error}")
            err_lbl.setWordWrap(True)
            err_lbl.setStyleSheet("color: #ef4444; font-size: 11px;")
            body_layout.addWidget(err_lbl)
        if not steps and not answer.strip() and not error:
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

        exp_btn = QPushButton("↗")
        exp_btn.setObjectName("icon_btn")
        exp_btn.setFixedSize(26, 26)
        exp_btn.setToolTip("Export this run")
        exp_btn.clicked.connect(self._export)
        hdr_row.addWidget(exp_btn)

        del_btn = QPushButton("🗑")
        del_btn.setFixedSize(26, 26)
        del_btn.setToolTip("Delete this run")
        del_btn.setStyleSheet(
            "QPushButton { background: transparent; border: 1px solid "
            + theme.BORDER_COLOR
            + "; border-radius: 4px; font-size: 13px; padding: 0; color: "
            + theme.TEXT_MUTED
            + "; } QPushButton:hover { color: #ef4444; background: rgba(239,68,68,0.12);"
            " border-color: #ef4444; }"
        )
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
        reply = QMessageBox.question(
            self,
            "Delete Test Run",
            f"Delete '{self._run.get('name', 'this run')}' permanently?\nThis cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        db.delete_test_run(self._run["id"])
        self.setParent(None)
        self.deleteLater()

    def _export(self) -> None:
        dest_root = QFileDialog.getExistingDirectory(
            self, "Select Export Location", str(Path.home()),
        )
        if not dest_root:
            return

        run_name   = _safe_name(self._run.get("name", "test_run"))
        export_dir = Path(dest_root) / run_name

        try:
            export_dir.mkdir(parents=True, exist_ok=True)
            cells = db.get_test_cells(self._run["id"])

            # ── Text summary ───────────────────────────────────────────
            _write_text_summary(
                self._run, cells, export_dir / f"{run_name}_summary.txt"
            )

            # ── Excel ──────────────────────────────────────────────────
            try:
                _write_excel(
                    self._run, cells, export_dir / f"{run_name}_tools.xlsx"
                )
            except RuntimeError as exc:
                QMessageBox.warning(self, "Excel Export Skipped", str(exc))

            # ── Session files (optional) ───────────────────────────────
            ask = QMessageBox.question(
                self,
                "Include Session Files?",
                "Do you also want to export session files from your Documents folder?\n"
                "(App-generated slides, PPTs, logs, etc.)",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ask == QMessageBox.StandardButton.Yes:
                session_src = QFileDialog.getExistingDirectory(
                    self,
                    "Select Session Folder to Include",
                    str(get_save_dir()),
                )
                if session_src:
                    target = export_dir / "session_files"
                    target.mkdir(exist_ok=True)
                    for item in Path(session_src).iterdir():
                        dest = target / item.name
                        if item.is_dir():
                            shutil.copytree(str(item), str(dest), dirs_exist_ok=True)
                        else:
                            shutil.copy2(str(item), str(dest))

            QMessageBox.information(
                self, "Export Complete",
                f"Test run exported to:\n{export_dir}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Export Failed", str(exc))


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
