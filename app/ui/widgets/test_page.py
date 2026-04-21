"""
TestPage — batch query testing across multiple provider profiles.

Layout
------
Left panel (config, ~38%):
  • Test name
  • PROVIDERS  — checkboxes per available connection profile
  • TOOLS      — checkboxes per available tool
  • QUERIES    — editable list; each query is standalone or follow-up
  • SETTINGS   — max runs/minute
  • [▶ Start] [⬛ Stop] [🗑 Clear results]

Right panel (results, ~62%):
  • Scrollable list of TestResultCard widgets, one per (provider × query)
  • Cards are added as test cells are registered and updated live
"""

from __future__ import annotations

import uuid

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
    QSplitter, QTextEdit, QVBoxLayout, QWidget,
)

import app.core.database as db
from app.agent.models import AgentStep
from app.agent.test_runner import TestRunner
from app.agent.tools import TOOL_MAP
from app.ui import theme
from app.ui.widgets.test_result_card import TestResultCard


# ── Helpers ───────────────────────────────────────────────────────────────────

def _section_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("section_label")
    return lbl


def _card_frame() -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("home_card")
    v = QVBoxLayout(f)
    v.setContentsMargins(14, 12, 14, 12)
    v.setSpacing(8)
    return f, v


def _hline() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setStyleSheet(f"color: {theme.BORDER_COLOR};")
    return line


# ── Query row ─────────────────────────────────────────────────────────────────

class _QueryRow(QFrame):
    """One query row: text area + kind toggle + remove button."""

    def __init__(
        self,
        text: str = "",
        kind: str = "standalone",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        self._text = QTextEdit()
        self._text.setPlaceholderText("Enter query…")
        self._text.setPlainText(text)
        self._text.setFixedHeight(54)
        self._text.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        row.addWidget(self._text, 1)

        right = QVBoxLayout()
        right.setSpacing(4)

        self._kind_combo = QComboBox()
        self._kind_combo.addItems(["standalone", "follow-up"])
        self._kind_combo.setCurrentText("standalone" if kind == "standalone" else "follow-up")
        self._kind_combo.setFixedWidth(100)
        self._kind_combo.setToolTip(
            "standalone: fresh session every time\n"
            "follow-up: continues from the previous query in the same session"
        )
        right.addWidget(self._kind_combo)

        remove_btn = QPushButton("✕")
        remove_btn.setObjectName("flat_btn")
        remove_btn.setFixedSize(28, 28)
        remove_btn.setToolTip("Remove this query")
        remove_btn.clicked.connect(self._remove)
        right.addWidget(remove_btn, alignment=Qt.AlignmentFlag.AlignRight)

        row.addLayout(right)

    def get_query(self) -> dict:
        kind = self._kind_combo.currentText()
        return {
            "text": self._text.toPlainText().strip(),
            "kind": "followup" if kind == "follow-up" else "standalone",
        }

    def _remove(self) -> None:
        parent = self.parent()
        self.setParent(None)  # type: ignore[arg-type]
        self.deleteLater()
        # Shrink parent layout by re-triggering layout pass
        if parent:
            parent.adjustSize()


# ── Config panel ──────────────────────────────────────────────────────────────

class _ConfigPanel(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._provider_checks: dict[str, QCheckBox] = {}   # profile_id → checkbox
        self._tool_checks: dict[str, QCheckBox] = {}        # tool_id    → checkbox
        self._query_rows:  list[_QueryRow] = []

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        container = QWidget()
        self._content = QVBoxLayout(container)
        self._content.setContentsMargins(4, 4, 4, 4)
        self._content.setSpacing(10)
        scroll.setWidget(container)

        self._build()

    def _build(self) -> None:
        # ── Test name ──────────────────────────────────────────────────
        name_card, name_layout = _card_frame()
        name_layout.addWidget(_section_label("TEST NAME"))
        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText("My Test Run")
        self._name_edit.setText("Test Run")
        name_layout.addWidget(self._name_edit)
        self._content.addWidget(name_card)

        # ── Providers ──────────────────────────────────────────────────
        prov_card, self._prov_layout = _card_frame()
        self._prov_layout.addWidget(_section_label("PROVIDERS"))
        self._content.addWidget(prov_card)
        self.reload_providers()

        # ── Tools ─────────────────────────────────────────────────────
        tools_card, self._tools_layout = _card_frame()
        self._tools_layout.addWidget(_section_label("TOOLS"))
        for tool_id, tool_fn in TOOL_MAP.items():
            cb = QCheckBox(tool_id)
            cb.setChecked(True)
            desc = getattr(tool_fn, "description", "")
            if desc:
                cb.setToolTip(desc[:120])
            self._tools_layout.addWidget(cb)
            self._tool_checks[tool_id] = cb
        self._content.addWidget(tools_card)

        # ── Queries ───────────────────────────────────────────────────
        queries_card, self._queries_layout = _card_frame()
        queries_card_header = QHBoxLayout()
        queries_card_header.addWidget(_section_label("QUERIES"))
        queries_card_header.addStretch()

        add_standalone = QPushButton("+ Standalone")
        add_standalone.setObjectName("flat_btn")
        add_standalone.setFixedHeight(24)
        add_standalone.setToolTip("Add a standalone query (runs with fresh context)")
        add_standalone.clicked.connect(lambda: self._add_query("standalone"))
        queries_card_header.addWidget(add_standalone)

        add_followup = QPushButton("+ Follow-up")
        add_followup.setObjectName("flat_btn")
        add_followup.setFixedHeight(24)
        add_followup.setToolTip("Add a follow-up query (continues previous query in same session)")
        add_followup.clicked.connect(lambda: self._add_query("followup"))
        queries_card_header.addWidget(add_followup)

        self._queries_layout.addLayout(queries_card_header)

        self._queries_layout.addWidget(QLabel(
            "standalone = fresh session  |  follow-up = continues from previous query"
        ))
        self._content.addWidget(queries_card)

        # ── Settings ──────────────────────────────────────────────────
        settings_card, settings_layout = _card_frame()
        settings_layout.addWidget(_section_label("RATE LIMITING"))

        rpm_row = QHBoxLayout()
        rpm_row.addWidget(QLabel("Max runs / minute"))
        self._rpm_spin = QSpinBox()
        self._rpm_spin.setRange(0, 120)
        self._rpm_spin.setValue(10)
        self._rpm_spin.setSpecialValueText("Unlimited")
        self._rpm_spin.setToolTip(
            "Maximum number of agent runs per minute across all providers.\n"
            "0 = no limit (use carefully with rate-limited APIs)."
        )
        rpm_row.addWidget(self._rpm_spin)
        rpm_row.addStretch()
        settings_layout.addLayout(rpm_row)
        self._content.addWidget(settings_card)

        self._content.addStretch(1)

    # ── Public ────────────────────────────────────────────────────────

    def reload_providers(self) -> None:
        """Refresh provider checkboxes from the DB."""
        # Remove old checkboxes (skip index 0 = section_label)
        for cb in list(self._provider_checks.values()):
            self._prov_layout.removeWidget(cb)
            cb.deleteLater()
        self._provider_checks.clear()

        profiles = db.list_profiles()
        if not profiles:
            none_lbl = QLabel("No profiles configured. Add one in ⚙ Settings.")
            none_lbl.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
            self._prov_layout.addWidget(none_lbl)
            return

        for p in profiles:
            cb = QCheckBox(f"{p['name']}  ({p['provider']})")
            cb.setChecked(True)
            cb.setProperty("profile_id", p["id"])
            self._prov_layout.addWidget(cb)
            self._provider_checks[p["id"]] = cb

    def get_config(self) -> dict | None:
        """Return config dict or None if validation fails."""
        name = self._name_edit.text().strip() or "Test Run"

        profile_ids = [
            pid for pid, cb in self._provider_checks.items() if cb.isChecked()
        ]
        if not profile_ids:
            return None   # caller shows error

        tool_ids = [tid for tid, cb in self._tool_checks.items() if cb.isChecked()]

        queries = []
        for row in self._query_rows:
            q = row.get_query()
            if q["text"]:
                queries.append(q)
        if not queries:
            return None   # caller shows error

        return {
            "name":        name,
            "profile_ids": profile_ids,
            "tool_ids":    tool_ids,
            "queries":     queries,
            "max_rpm":     self._rpm_spin.value(),
        }

    def _add_query(self, kind: str) -> None:
        row = _QueryRow(kind=kind)
        self._query_rows.append(row)
        # Insert before the stretch
        self._queries_layout.addWidget(row)


# ── Results panel ─────────────────────────────────────────────────────────────

class _ResultsPanel(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cards: dict[str, TestResultCard] = {}   # cell_id → card

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header = QLabel("RESULTS")
        header.setObjectName("section_label")
        header.setContentsMargins(4, 8, 0, 6)
        outer.addWidget(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll, 1)

        self._container = QWidget()
        self._layout    = QVBoxLayout(self._container)
        self._layout.setContentsMargins(4, 0, 4, 4)
        self._layout.setSpacing(8)
        self._layout.addStretch(1)
        scroll.setWidget(self._container)

        self._placeholder = QLabel(
            "Configure providers, tools, and queries on the left,\n"
            "then click ▶ Start to run the batch test."
        )
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._placeholder.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 13px;"
        )
        self._layout.insertWidget(0, self._placeholder)

    def add_cell(
        self,
        cell_id: str,
        provider_name: str,
        query_text: str,
        query_kind: str,
        query_idx: int,
    ) -> TestResultCard:
        if self._placeholder.isVisible():
            self._placeholder.hide()
        card = TestResultCard(cell_id, provider_name, query_text, query_kind, query_idx)
        # Insert before the trailing stretch
        self._layout.insertWidget(self._layout.count() - 1, card)
        self._cards[cell_id] = card
        return card

    def get_card(self, cell_id: str) -> TestResultCard | None:
        return self._cards.get(cell_id)

    def clear(self) -> None:
        for card in list(self._cards.values()):
            self._layout.removeWidget(card)
            card.deleteLater()
        self._cards.clear()
        self._placeholder.show()


# ── Main TestPage ─────────────────────────────────────────────────────────────

class TestPage(QWidget):
    """Batch test runner page — full layout."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._runner = TestRunner(self)
        self._is_running = False

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(8)

        # ── Top bar ────────────────────────────────────────────────────
        top = QHBoxLayout()
        title = QLabel("TESTSPACE")
        title.setStyleSheet(
            f"color: {theme.ACCENT_HOVER}; font-weight: 800; font-size: 13px;"
            f" letter-spacing: 1.8px;"
        )
        top.addWidget(title)

        subtitle = QLabel(
            "Run queries across multiple provider presets and compare results."
        )
        subtitle.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        top.addWidget(subtitle)
        top.addStretch()

        self._start_btn = QPushButton("▶  Start")
        self._start_btn.setObjectName("flat_btn")
        self._start_btn.setFixedHeight(28)
        self._start_btn.clicked.connect(self._on_start)
        top.addWidget(self._start_btn)

        self._stop_btn = QPushButton("⬛  Stop")
        self._stop_btn.setObjectName("flat_btn")
        self._stop_btn.setFixedHeight(28)
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self._on_stop)
        top.addWidget(self._stop_btn)

        self._clear_btn = QPushButton("🗑  Clear")
        self._clear_btn.setObjectName("flat_btn")
        self._clear_btn.setFixedHeight(28)
        self._clear_btn.setToolTip("Clear all result cards")
        self._clear_btn.clicked.connect(self._on_clear)
        top.addWidget(self._clear_btn)

        root.addLayout(top)
        root.addWidget(_hline())

        # ── Splitter ───────────────────────────────────────────────────
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(2)

        self._config  = _ConfigPanel()
        self._results = _ResultsPanel()

        splitter.addWidget(self._config)
        splitter.addWidget(self._results)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([360, 640])

        root.addWidget(splitter, 1)

        # ── Runner signals ─────────────────────────────────────────────
        self._runner.run_started.connect(self._on_run_started)
        self._runner.cell_started.connect(self._on_cell_started)
        self._runner.cell_step.connect(self._on_cell_step)
        self._runner.cell_done.connect(self._on_cell_done)
        self._runner.cell_error.connect(self._on_cell_error)
        self._runner.run_finished.connect(self._on_run_finished)
        self._runner.run_stopped.connect(self._on_run_finished)

    # ── Button handlers ───────────────────────────────────────────────

    def _on_start(self) -> None:
        if self._is_running:
            return
        self._config.reload_providers()
        config = self._config.get_config()
        if config is None:
            self._show_error(
                "Please select at least one provider and add at least one query."
            )
            return
        self._results.clear()
        self._runner.start(config)

    def _on_stop(self) -> None:
        self._runner.stop()
        self._stop_btn.setEnabled(False)

    def _on_clear(self) -> None:
        if not self._is_running:
            self._results.clear()

    def _show_error(self, msg: str) -> None:
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.warning(self, "Cannot Start Test", msg)

    # ── Runner signal handlers ────────────────────────────────────────

    @Slot(str)
    def _on_run_started(self, run_id: str) -> None:
        self._is_running = True
        self._start_btn.setEnabled(False)
        self._stop_btn.setEnabled(True)

    @Slot(str, str, str, str, str)
    def _on_cell_started(
        self,
        run_id: str,
        cell_id: str,
        provider_name: str,
        query_text: str,
        query_kind: str,
    ) -> None:
        q_idx = len(self._results._cards)   # monotonically increasing display index
        card = self._results.add_cell(
            cell_id, provider_name, query_text, query_kind, q_idx,
        )
        card.set_status("running")

    @Slot(str, str, object)
    def _on_cell_step(self, run_id: str, cell_id: str, step: AgentStep) -> None:
        card = self._results.get_card(cell_id)
        if card:
            card.add_step(step)

    @Slot(str, str, str, float)
    def _on_cell_done(
        self, run_id: str, cell_id: str, answer: str, latency_s: float
    ) -> None:
        card = self._results.get_card(cell_id)
        if card:
            card.set_done(answer, latency_s)

    @Slot(str, str, str)
    def _on_cell_error(self, run_id: str, cell_id: str, error: str) -> None:
        card = self._results.get_card(cell_id)
        if card:
            card.set_error(error)

    @Slot(str)
    def _on_run_finished(self, run_id: str) -> None:
        self._is_running = False
        self._start_btn.setEnabled(True)
        self._stop_btn.setEnabled(False)
