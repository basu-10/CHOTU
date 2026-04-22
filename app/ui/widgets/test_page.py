"""
TestPage — batch query testing across multiple provider profiles.

Layout
------
Left panel (config, ~38%):
  • Test name
  • PROVIDERS  — expandable rows per profile (checkbox + hover tooltip + details)
  • TOOLS      — override toggle, warning, per-tool checkboxes
  • QUERIES    — grouped as standalone or follow-up chains
  • SETTINGS   — max runs/minute

Right panel (stacked, ~62%):
  [0] _ResultsPanel  — live cards for the current run
  [1] TestRunHistoryBrowser — browsable history of past runs
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
    QSplitter, QStackedWidget, QTextEdit, QVBoxLayout, QWidget,
)

import app.core.database as db
from app.agent.models import AgentStep
from app.agent.test_runner import TestRunner
from app.agent.tools import TOOL_MAP
from app.core.logger import log as _log
from app.ui import theme
from app.ui.widgets.test_result_card import TestResultCard
from app.ui.widgets.test_run_history import TestRunHistoryBrowser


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


# ── Query groups ──────────────────────────────────────────────────────────────

class _StandaloneGroup(QFrame):
    """A single standalone query field."""

    def __init__(
        self,
        text: str = "",
        on_change: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_change = on_change
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        accent = QFrame()
        accent.setFixedWidth(3)
        accent.setStyleSheet(
            f"background: {theme.ACCENT}; border-radius: 1px; min-height: 40px;"
        )
        layout.addWidget(accent)

        self._text = QTextEdit()
        self._text.setPlaceholderText("Enter standalone query… (runs in a fresh session)")
        self._text.setFixedHeight(52)
        self._text.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._text.setPlainText(text)
        self._text.textChanged.connect(self._notify_changed)
        layout.addWidget(self._text, 1)

        rm = QPushButton("✕")
        rm.setObjectName("flat_btn")
        rm.setFixedSize(24, 24)
        rm.setToolTip("Remove")
        rm.clicked.connect(self._remove)
        layout.addWidget(rm, alignment=Qt.AlignmentFlag.AlignTop)

    def get_queries(self) -> list[dict]:
        text = self._text.toPlainText().strip()
        return [{"text": text, "kind": "standalone"}] if text else []

    def export_state(self) -> dict:
        return {
            "type": "standalone",
            "text": self._text.toPlainText(),
        }

    def _notify_changed(self) -> None:
        if self._on_change:
            self._on_change()

    def _remove(self) -> None:
        self._notify_changed()
        self.setParent(None)   # type: ignore[arg-type]
        self.deleteLater()


class _FollowupGroup(QFrame):
    """A follow-up chain: first field starts a new session, rest are follow-ups."""

    def __init__(
        self,
        fields: list[str] | None = None,
        on_change: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_change = on_change
        self._fields: list[QTextEdit] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)

        # header row
        hdr = QHBoxLayout()
        chain_lbl = QLabel("FOLLOW-UP CHAIN")
        chain_lbl.setStyleSheet(
            f"color: {theme.ACCENT_HOVER}; font-size: 10px; font-weight: 700;"
            f" letter-spacing: 0.8px;"
        )
        hdr.addWidget(chain_lbl)
        hdr.addStretch()

        add_btn = QPushButton("+ add follow-up query")
        add_btn.setObjectName("flat_btn")
        add_btn.setFixedHeight(20)
        add_btn.setToolTip("Add another follow-up query to this chain")
        add_btn.clicked.connect(self._add_followup_field)
        hdr.addWidget(add_btn)

        rm_grp = QPushButton("✕ remove group")
        rm_grp.setObjectName("flat_btn")
        rm_grp.setFixedHeight(20)
        rm_grp.clicked.connect(self._remove)
        hdr.addWidget(rm_grp)
        outer.addLayout(hdr)

        self._fields_layout = QVBoxLayout()
        self._fields_layout.setSpacing(4)
        outer.addLayout(self._fields_layout)

        initial_fields = fields or ["", ""]
        for index, value in enumerate(initial_fields):
            self._add_field(
                "Starting question (opens a fresh session)"
                if index == 0 else
                ("Follow-up query (continues from the starting question above)" if index == 1 else f"Follow-up query #{index + 1}  (continues from #{index})"),
                is_start=index == 0,
                text=value,
            )

    def _add_field(self, placeholder: str, is_start: bool = False, text: str = "") -> None:
        row = QHBoxLayout()
        row.setSpacing(6)

        accent = QFrame()
        accent.setFixedWidth(3)
        color = theme.ACCENT if is_start else theme.TEXT_MUTED
        accent.setStyleSheet(f"background: {color}; border-radius: 1px; min-height: 36px;")
        row.addWidget(accent)

        marker = QLabel("◎" if is_start else "↳")
        marker.setFixedWidth(14)
        marker.setStyleSheet(
            f"color: {theme.ACCENT if is_start else theme.TEXT_MUTED}; font-size: 12px;"
        )
        row.addWidget(marker)

        field = QTextEdit()
        field.setPlaceholderText(placeholder)
        field.setFixedHeight(48)
        field.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        field.setPlainText(text)
        field.textChanged.connect(self._notify_changed)
        row.addWidget(field, 1)

        self._fields.append(field)
        self._fields_layout.addLayout(row)

    def _add_followup_field(self) -> None:
        n = len(self._fields)
        self._add_field(f"Follow-up query #{n}  (continues from #{n - 1})")
        self._notify_changed()

    def get_queries(self) -> list[dict]:
        results = []
        for i, field in enumerate(self._fields):
            text = field.toPlainText().strip()
            if text:
                results.append({
                    "text": text,
                    "kind": "standalone" if i == 0 else "followup",
                })
        return results

    def export_state(self) -> dict:
        return {
            "type": "followup",
            "fields": [field.toPlainText() for field in self._fields],
        }

    def _notify_changed(self) -> None:
        if self._on_change:
            self._on_change()

    def _remove(self) -> None:
        self._notify_changed()
        self.setParent(None)   # type: ignore[arg-type]
        self.deleteLater()


# ── Provider row ──────────────────────────────────────────────────────────────

class _ProviderRow(QWidget):
    """Checkbox + expandable details for one connection profile."""

    def __init__(
        self,
        profile: dict,
        on_change: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._profile  = profile
        self._expanded = False
        self._on_change = on_change

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # checkbox (left, handles its own click)
        self._checkbox = QCheckBox()
        self._checkbox.setChecked(True)
        self._checkbox.toggled.connect(self._notify_changed)

        # right clickable area (expand/collapse)
        right_area = QWidget()
        right_area.setStyleSheet("background: transparent;")
        right_area.setCursor(Qt.CursorShape.PointingHandCursor)
        right_row = QHBoxLayout(right_area)
        right_row.setContentsMargins(0, 0, 0, 0)
        right_row.setSpacing(8)

        name_lbl = QLabel(f"<b>{profile['name']}</b>")
        name_lbl.setStyleSheet(f"color: {theme.TEXT_PRIMARY}; font-size: 12px;")
        right_row.addWidget(name_lbl, 1)

        badge = QLabel(profile["provider"])
        badge.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 10px;"
            f" border-radius: 3px; padding: 1px 5px;"
        )
        right_row.addWidget(badge)

        self._arrow = QLabel("▸")
        self._arrow.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        right_row.addWidget(self._arrow)

        # Build hover tooltip — show provider + model(s) only, no keys
        settings  = profile.get("settings", {})
        tip_lines = self._build_display_rows(settings)
        right_area.setToolTip("\n".join(tip_lines) if tip_lines else profile["name"])
        right_area.mousePressEvent = lambda _: self._toggle()

        hdr_row = QHBoxLayout()
        hdr_row.setContentsMargins(2, 4, 2, 4)
        hdr_row.setSpacing(6)
        hdr_row.addWidget(self._checkbox)
        hdr_row.addWidget(right_area, 1)
        outer.addLayout(hdr_row)

        # expandable body
        self._body = QFrame()
        self._body.setStyleSheet(
            f"border-left: 2px solid {theme.ACCENT}; margin-left: 28px;"
        )
        self._body.hide()
        body_layout = QVBoxLayout(self._body)
        body_layout.setContentsMargins(10, 6, 10, 8)
        body_layout.setSpacing(3)

        if settings:
            display_rows = self._build_display_rows(settings)
            if display_rows:
                for row_text in display_rows:
                    row_lbl = QLabel(row_text)
                    row_lbl.setStyleSheet(f"font-size: 11px; color: {theme.TEXT_PRIMARY};")
                    row_lbl.setWordWrap(True)
                    row_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
                    body_layout.addWidget(row_lbl)
            else:
                body_layout.addWidget(QLabel("No display settings."))
        else:
            body_layout.addWidget(QLabel("No settings configured."))

        outer.addWidget(self._body)

    @staticmethod
    def _build_display_rows(settings: dict) -> list[str]:
        """Extract provider + model info from settings for display/tooltip.
        Handles both simple flat settings and advanced per-role dicts.
        Skips API keys and other secrets.
        """
        rows: list[str] = []
        for k, v in settings.items():
            # Skip any plain secret keys at the top level
            if any(s in k.lower() for s in ("key", "secret", "token", "password")):
                continue
            if isinstance(v, dict):
                # Advanced profile: v is a role config dict with provider/model/api_key
                sub_provider = v.get("provider", "")
                sub_model    = v.get("model", "")
                if sub_provider or sub_model:
                    parts = [p for p in (sub_provider, sub_model) if p]
                    rows.append(f"{k}:  {' · '.join(parts)}")
            else:
                # Simple key: show as-is (already filtered secrets above)
                display_v = str(v)
                if len(display_v) > 60:
                    display_v = display_v[:60] + "…"
                rows.append(f"{k}:  {display_v}")
        return rows

    def _toggle(self) -> None:
        self._expanded = not self._expanded
        self._body.setVisible(self._expanded)
        self._arrow.setText("▾" if self._expanded else "▸")

    @property
    def profile_id(self) -> str:
        return self._profile["id"]

    @property
    def profile_name(self) -> str:
        return self._profile["name"]

    @property
    def is_checked(self) -> bool:
        return self._checkbox.isChecked()

    def set_checked(self, checked: bool) -> None:
        self._checkbox.setChecked(checked)

    def _notify_changed(self) -> None:
        if self._on_change:
            self._on_change()


# ── Config panel ──────────────────────────────────────────────────────────────

class _ConfigPanel(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._provider_checks: dict[str, QCheckBox] = {}   # profile_id → checkbox
        self._tool_checks: dict[str, QCheckBox] = {}        # tool_id    → checkbox
        self._query_rows:  list[_QueryRow] = []


# ── Config panel ──────────────────────────────────────────────────────────────

class _ConfigPanel(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._provider_rows:  list[_ProviderRow] = []
        self._tool_checks:    dict[str, QCheckBox] = {}
        self._query_groups:   list[QWidget] = []   # _StandaloneGroup | _FollowupGroup
        self._is_restoring_state = False
        self._is_building = True
        self._saved_state = db.get_testspace_state()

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
        self._is_building = False
        self._restore_state()

    def _build(self) -> None:
        # ── Test name ──────────────────────────────────────────────────
        name_card, name_layout = _card_frame()
        name_layout.addWidget(_section_label("TEST NAME"))
        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText("My Test Run")
        self._name_edit.setText("Test Run")
        self._name_edit.textChanged.connect(self._persist_state)
        name_layout.addWidget(self._name_edit)
        self._content.addWidget(name_card)

        # ── Providers ──────────────────────────────────────────────────
        prov_card, self._prov_layout = _card_frame()
        self._prov_layout.addWidget(_section_label("PROVIDERS"))
        hint = QLabel("Hover a provider to preview LLM settings.  Click name to expand.")
        hint.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 10px;")
        hint.setWordWrap(True)
        self._prov_layout.addWidget(hint)
        self._content.addWidget(prov_card)
        self.reload_providers()

        # ── Tools ─────────────────────────────────────────────────────
        tools_card, tools_layout = _card_frame()
        tools_hdr = QHBoxLayout()
        tools_hdr.addWidget(_section_label("TOOLS"))
        tools_hdr.addStretch()
        self._override_btn = QPushButton("Allow Override: OFF")
        self._override_btn.setCheckable(True)
        self._override_btn.setObjectName("flat_btn")
        self._override_btn.setFixedHeight(22)
        self._override_btn.setToolTip(
            "When ON, tool selections below override the tools\n"
            "configured in the Settings panel for this test run."
        )
        self._override_btn.toggled.connect(self._on_override_toggled)
        self._override_btn.toggled.connect(self._persist_state)
        tools_hdr.addWidget(self._override_btn)
        tools_layout.addLayout(tools_hdr)

        self._tools_warning = QLabel(
            "⚠  These tool selections OVERRIDE the tool settings from the Settings panel."
        )
        self._tools_warning.setWordWrap(True)
        self._tools_warning.setStyleSheet(
            "color: #f59e0b; font-size: 10px;"
            " background: #2a1f05; border: 1px solid #f59e0b;"
            " border-radius: 3px; padding: 4px 6px;"
        )
        self._tools_warning.hide()
        tools_layout.addWidget(self._tools_warning)

        self._tools_container = QWidget()
        tc_layout = QVBoxLayout(self._tools_container)
        tc_layout.setContentsMargins(0, 0, 0, 0)
        tc_layout.setSpacing(4)
        for tool_id, tool_fn in TOOL_MAP.items():
            cb = QCheckBox(tool_id)
            cb.setChecked(True)
            cb.toggled.connect(self._persist_state)
            desc = getattr(tool_fn, "description", "")
            if desc:
                cb.setToolTip(desc[:140])
            tc_layout.addWidget(cb)
            self._tool_checks[tool_id] = cb
        self._tools_container.hide()
        tools_layout.addWidget(self._tools_container)
        self._content.addWidget(tools_card)

        # ── Queries ───────────────────────────────────────────────────
        queries_card, self._queries_layout = _card_frame()
        qhdr = QHBoxLayout()
        qhdr.addWidget(_section_label("QUERIES"))
        qhdr.addStretch()

        add_sa = QPushButton("+ Standalone")
        add_sa.setObjectName("flat_btn")
        add_sa.setFixedHeight(24)
        add_sa.setToolTip("Add a standalone query — runs in a fresh session")
        add_sa.clicked.connect(self._add_standalone)
        qhdr.addWidget(add_sa)

        add_fu = QPushButton("+ Follow-up")
        add_fu.setObjectName("flat_btn")
        add_fu.setFixedHeight(24)
        add_fu.setToolTip(
            "Add a follow-up chain — the first field starts a session,\n"
            "additional fields continue it in order"
        )
        add_fu.clicked.connect(self._add_followup)
        qhdr.addWidget(add_fu)
        self._queries_layout.addLayout(qhdr)
        self._content.addWidget(queries_card)

        # ── Rate limiting ─────────────────────────────────────────────
        settings_card, settings_layout = _card_frame()
        settings_layout.addWidget(_section_label("RATE LIMITING"))
        rpm_row = QHBoxLayout()
        rpm_row.addWidget(QLabel("Max runs / minute"))
        self._rpm_spin = QSpinBox()
        self._rpm_spin.setRange(0, 120)
        self._rpm_spin.setValue(10)
        self._rpm_spin.setSpecialValueText("Unlimited")
        self._rpm_spin.setToolTip("Maximum agent runs per minute (0 = no limit).")
        self._rpm_spin.valueChanged.connect(self._persist_state)
        rpm_row.addWidget(self._rpm_spin)
        rpm_row.addStretch()
        settings_layout.addLayout(rpm_row)
        self._content.addWidget(settings_card)

        self._content.addStretch(1)

    # ── Slots ─────────────────────────────────────────────────────────

    def _on_override_toggled(self, checked: bool) -> None:
        self._override_btn.setText(
            "Allow Override: ON" if checked else "Allow Override: OFF"
        )
        self._tools_warning.setVisible(checked)
        self._tools_container.setVisible(checked)

    def _add_standalone(self) -> None:
        grp = _StandaloneGroup(on_change=self._persist_state)
        self._query_groups.append(grp)
        self._queries_layout.addWidget(grp)
        self._persist_state()

    def _add_followup(self) -> None:
        grp = _FollowupGroup(on_change=self._persist_state)
        self._query_groups.append(grp)
        self._queries_layout.addWidget(grp)
        self._persist_state()

    # ── Public ────────────────────────────────────────────────────────

    def reload_providers(self) -> None:
        for row in list(self._provider_rows):
            self._prov_layout.removeWidget(row)
            row.deleteLater()
        self._provider_rows.clear()

        profiles = db.list_profiles()
        if not profiles:
            none_lbl = QLabel("No profiles configured. Add one in ⚙ Settings.")
            none_lbl.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
            self._prov_layout.addWidget(none_lbl)
            return

        selected_ids = set(self._saved_state.get("profile_ids", []))
        for p in profiles:
            row = _ProviderRow(p, on_change=self._persist_state)
            if selected_ids:
                row.set_checked(p["id"] in selected_ids)
            self._prov_layout.addWidget(row)
            self._provider_rows.append(row)

        if not self._is_restoring_state:
            self._persist_state()

    def _snapshot_state(self) -> dict:
        from shiboken6 import isValid

        self._query_groups = [g for g in self._query_groups if isValid(g)]
        return {
            "name": self._name_edit.text().strip() or "Test Run",
            "profile_ids": [r.profile_id for r in self._provider_rows if r.is_checked],
            "tool_override": self._override_btn.isChecked(),
            "tool_ids": [tid for tid, cb in self._tool_checks.items() if cb.isChecked()],
            "queries": [grp.export_state() for grp in self._query_groups],
            "max_rpm": self._rpm_spin.value(),
        }

    def _persist_state(self, *_args) -> None:
        if self._is_restoring_state or self._is_building:
            return
        self._saved_state = self._snapshot_state()
        db.save_testspace_state(self._saved_state)

    def _clear_query_groups(self) -> None:
        for grp in list(self._query_groups):
            self._queries_layout.removeWidget(grp)
            grp.deleteLater()
        self._query_groups.clear()

    def _restore_state(self) -> None:
        state = self._saved_state
        if not state:
            return

        self._is_restoring_state = True
        try:
            self._name_edit.setText(state.get("name", "Test Run"))
            self._override_btn.setChecked(bool(state.get("tool_override", False)))

            selected_tool_ids = set(state.get("tool_ids", []))
            if selected_tool_ids:
                for tool_id, cb in self._tool_checks.items():
                    cb.setChecked(tool_id in selected_tool_ids)

            max_rpm = state.get("max_rpm")
            if isinstance(max_rpm, int):
                self._rpm_spin.setValue(max_rpm)

            self.reload_providers()

            self._clear_query_groups()
            for group_state in state.get("queries", []):
                if group_state.get("type") == "followup":
                    grp = _FollowupGroup(
                        fields=group_state.get("fields") or ["", ""],
                        on_change=self._persist_state,
                    )
                else:
                    grp = _StandaloneGroup(
                        text=group_state.get("text", ""),
                        on_change=self._persist_state,
                    )
                self._query_groups.append(grp)
                self._queries_layout.addWidget(grp)
        finally:
            self._is_restoring_state = False

    def get_config(self) -> dict | None:
        name = self._name_edit.text().strip() or "Test Run"

        profile_ids   = [r.profile_id   for r in self._provider_rows if r.is_checked]
        profile_names = [r.profile_name for r in self._provider_rows if r.is_checked]
        if not profile_ids:
            return None

        tool_override = self._override_btn.isChecked()
        tool_ids = (
            [tid for tid, cb in self._tool_checks.items() if cb.isChecked()]
            if tool_override
            else list(TOOL_MAP.keys())   # no override → all tools enabled (workspace default)
        )

        # Prune groups whose C++ objects have been destroyed (deleteLater may
        # already have fired) — calling any method on a dead wrapper raises
        # RuntimeError from shiboken.
        from shiboken6 import isValid
        self._query_groups = [g for g in self._query_groups if isValid(g)]
        queries: list[dict] = []
        for grp in self._query_groups:
            queries.extend(grp.get_queries())

        if not queries:
            return None

        return {
            "name":          name,
            "profile_ids":   profile_ids,
            "profile_names": profile_names,
            "tool_ids":      tool_ids,
            "tool_override": tool_override,
            "queries":       queries,
            "max_rpm":       self._rpm_spin.value(),
        }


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
        self._runner     = TestRunner(self)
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

        self._history_btn = QPushButton("📋  History")
        self._history_btn.setObjectName("flat_btn")
        self._history_btn.setFixedHeight(28)
        self._history_btn.setCheckable(True)
        self._history_btn.setToolTip("Browse past test runs")
        self._history_btn.toggled.connect(self._on_history_toggled)
        top.addWidget(self._history_btn)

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
        self._history = TestRunHistoryBrowser()

        # Right side stacked: index 0 = results, 1 = history
        self._right_stack = QStackedWidget()
        self._right_stack.addWidget(self._results)
        self._right_stack.addWidget(self._history)

        splitter.addWidget(self._config)
        splitter.addWidget(self._right_stack)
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

    # ── Handlers ─────────────────────────────────────────────────────

    @Slot(bool)
    def _on_history_toggled(self, checked: bool) -> None:
        self._right_stack.setCurrentIndex(1 if checked else 0)
        self._history_btn.setText("✕  History" if checked else "📋  History")
        if checked:
            self._history.load()

    def _on_start(self) -> None:
        if self._is_running:
            return
        try:
            self._config.reload_providers()
            config = self._config.get_config()
            if config is None:
                self._show_error(
                    "Please select at least one provider and add at least one query."
                )
                return
            _log.info(
                "TestPage: starting run '%s' — %d provider(s), %d quer(ies)",
                config.get("name"),
                len(config.get("profile_ids", [])),
                len(config.get("queries", [])),
            )
            # Switch to live results view
            self._history_btn.setChecked(False)
            self._results.clear()
            self._runner.start(config)
        except Exception:
            _log.exception("TestPage: _on_start failed")
            raise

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
