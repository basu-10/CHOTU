"""
StepsPanel — right-side panel that streams and displays agent steps.

The panel provides two view modes toggled by header buttons:
  • Steps  — collapsible StepWidget cards (default)
  • Log    — plain-text monospace log (copy-friendly)

Both views update in real time as the agent runs.
"""

from __future__ import annotations

import html as _html
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QSizePolicy, QStackedWidget,
    QTextEdit, QVBoxLayout, QWidget,
)

from app.agent.models import AgentStep
from app.core.logger import log as _splog
from app.ui import theme
from app.ui.widgets.step_widget import StepWidget

_STEP_KIND_PAD = 12   # column width for the [KIND] tag in the log view


class StepsPanel(QFrame):
    """Right-side panel that streams agent steps in real time."""

    toggle_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inspector_panel")
        self.setMinimumWidth(260)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)

        self._session_folder: Path | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Collapse button — mirrors sidebar "◁ Hide"
        collapse_row = QHBoxLayout()
        collapse_row.setContentsMargins(0, 0, 0, 0)
        self._collapse_btn = QPushButton("▷  Hide")
        self._collapse_btn.setObjectName("flat_btn")
        self._collapse_btn.setFixedHeight(26)
        self._collapse_btn.setToolTip("Collapse the run details panel")
        self._collapse_btn.clicked.connect(self.toggle_requested)
        collapse_row.addStretch()
        collapse_row.addWidget(self._collapse_btn)
        layout.addLayout(collapse_row)

        # Header
        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)

        title = QLabel("RUN DETAILS")
        title.setStyleSheet(
            f"color: {theme.ACCENT_HOVER}; font-weight: 800; font-size: 10px; "
            f"letter-spacing: 1.8px; padding: 0;"
        )
        title_col.addWidget(title)

        subtitle = QLabel("Readable steps for normal use, verbose logs for advanced inspection.")
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 11px;"
        )
        title_col.addWidget(subtitle)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        header.addLayout(title_col, 1)

        self._steps_btn = QPushButton("Steps")
        self._steps_btn.setObjectName("flat_btn")
        self._steps_btn.setFixedHeight(24)
        self._steps_btn.setToolTip("Show the human-readable execution steps")
        self._steps_btn.clicked.connect(lambda: self._set_view("steps"))
        header.addWidget(self._steps_btn)

        self._log_btn = QPushButton("Log")
        self._log_btn.setObjectName("flat_btn")
        self._log_btn.setFixedHeight(24)
        self._log_btn.setToolTip("Show the formatted raw run log")
        self._log_btn.clicked.connect(lambda: self._set_view("log"))
        header.addWidget(self._log_btn)

        self._copy_log_btn = QPushButton("⎘ Log")
        self._copy_log_btn.setObjectName("flat_btn")
        self._copy_log_btn.setFixedHeight(24)
        self._copy_log_btn.setToolTip("Copy all log text to clipboard")
        self._copy_log_btn.clicked.connect(self._copy_log)
        self._copy_log_btn.hide()   # only visible in Log view
        header.addWidget(self._copy_log_btn)

        self._folder_btn = QPushButton("📂")
        self._folder_btn.setObjectName("flat_btn")
        self._folder_btn.setFixedHeight(24)
        self._folder_btn.setToolTip("Open the current session folder")
        self._folder_btn.clicked.connect(self._open_session_folder)
        self._folder_btn.setEnabled(False)
        header.addWidget(self._folder_btn)

        layout.addLayout(header)

        # ── Stacked views ─────────────────────────────────────────────
        self._view_stack = QStackedWidget()

        # Page 0 — Steps view (collapsible cards)
        steps_page  = QWidget()
        sp_layout   = QVBoxLayout(steps_page)
        sp_layout.setContentsMargins(0, 0, 0, 0)
        sp_layout.setSpacing(0)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)

        self._container = QWidget()
        self._vbox = QVBoxLayout(self._container)
        self._vbox.setContentsMargins(0, 0, 0, 0)
        self._vbox.setSpacing(4)
        self._vbox.addStretch()

        self._scroll.setWidget(self._container)
        sp_layout.addWidget(self._scroll)
        self._view_stack.addWidget(steps_page)

        # Page 1 — Log view (plain text, monospace)
        log_page  = QWidget()
        lp_layout = QVBoxLayout(log_page)
        lp_layout.setContentsMargins(0, 0, 0, 0)
        lp_layout.setSpacing(0)

        self._log_edit = QTextEdit()
        self._log_edit.setObjectName("log_surface")
        self._log_edit.setReadOnly(True)
        self._log_edit.setAcceptRichText(True)
        self._log_edit.setStyleSheet(
            f"QTextEdit {{ background: {theme.BG_DARK}; border: 1px solid {theme.BORDER_COLOR}; "
            f"border-radius: 10px; "
            f"color: {theme.TEXT_PRIMARY}; font-family: 'Courier New', monospace; "
            f"font-size: 11px; padding: 8px; }}"
        )
        lp_layout.addWidget(self._log_edit)
        self._view_stack.addWidget(log_page)

        layout.addWidget(self._view_stack)

        self._spinner = QLabel("Thinking…")
        self._spinner.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-style: italic;"
        )
        self._spinner.hide()
        layout.addWidget(self._spinner)

        self._queued_label = QLabel("")
        self._queued_label.setStyleSheet(
            f"color: {theme.ACCENT}; font-style: italic; font-size: 11px; padding: 2px 0;"
        )
        self._queued_label.hide()
        layout.addWidget(self._queued_label)

        self._set_view("steps")

    # ── View toggle ───────────────────────────────────────────────────

    def _set_view(self, view: str) -> None:
        is_steps = (view == "steps")
        self._view_stack.setCurrentIndex(0 if is_steps else 1)
        self._copy_log_btn.setVisible(not is_steps)
        active_ss = (
            f"QPushButton {{ background-color: {theme.ACCENT}; color: #ffffff; "
            f"border: none; border-radius: 4px; padding: 3px 10px; "
            f"font-size: 11px; font-weight: 600; }}"
        )
        inactive_ss = (
            f"QPushButton {{ background-color: transparent; color: {theme.ACCENT}; "
            f"border: 1px solid {theme.BORDER_COLOR}; border-radius: 4px; "
            f"padding: 3px 10px; font-size: 11px; font-weight: 500; }}"
            f"QPushButton:hover {{ color: #ffffff; background-color: {theme.ACCENT}; "
            f"border-color: {theme.ACCENT}; }}"
        )
        self._steps_btn.setStyleSheet(active_ss if is_steps else inactive_ss)
        self._log_btn.setStyleSheet(inactive_ss if is_steps else active_ss)

    # ── Session folder ────────────────────────────────────────────────

    def set_session_folder(self, folder: "Path | None") -> None:
        """Update the session folder path and enable/disable the Open Folder button."""
        self._session_folder = folder
        self._folder_btn.setEnabled(folder is not None)

    def _open_session_folder(self) -> None:
        if self._session_folder and self._session_folder.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._session_folder)))
        elif self._session_folder:
            # Folder may not exist yet (no run completed) — create and open it
            self._session_folder.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._session_folder)))

    # ── Log helpers ───────────────────────────────────────────────────

    def _append_log_html(self, html_str: str) -> None:
        """Append HTML to the log; scroll to bottom."""
        self._log_edit.append(html_str)
        sb = self._log_edit.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _copy_log(self) -> None:
        QApplication.clipboard().setText(self._log_edit.toPlainText())

    def _build_run_header_html(
        self,
        agent_model: str,
        query: str,
        sum_model: str = "",
        profile_info: dict | None = None,
    ) -> str:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if profile_info:
            provider     = profile_info.get("provider", "")
            profile_name = profile_info.get("profile_name", "")
            prov_label   = (
                "OpenRouter" if provider == "openrouter"
                else "LM Studio" if provider == "lm_studio"
                else "Ollama" if provider == "ollama"
                else "Advanced" if provider == "advanced"
                else "Env Variables"
            )
            model_html = (
                f'<span style="color:{theme.ACCENT_HOVER}; font-weight:bold;">Profile&nbsp;</span>'
                f'<span style="color:{theme.TEXT_MUTED};">{_html.escape(profile_name)}'
                f' ({_html.escape(prov_label)})</span><br>'
            )
            if provider == "advanced":
                # Show per-role model names from the flattened profile_info keys
                role_keys = [
                    ("Agent",                   "agent_model"),
                    ("Agent Fallback",          "agent_fallback_model"),
                    ("Code Gen",                "code_model"),
                    ("Code Gen Fallback",       "code_fallback_model"),
                    ("Summarization",           "summarization_model"),
                    ("Summarization Fallback",  "summarization_fallback_model"),
                ]
                for role_label, key in role_keys:
                    val = profile_info.get(key, "")
                    if val:
                        model_html += (
                            f'<span style="color:{theme.ACCENT_HOVER}; font-weight:bold;">'
                            f'{_html.escape(role_label)}&nbsp;</span>'
                            f'<span style="color:{theme.TEXT_MUTED};">'
                            f'{_html.escape(val)}</span><br>'
                        )
            elif provider == "openrouter":
                role_keys = [
                    ("Agent",                   "agent_model"),
                    ("Code Gen",                "code_model"),
                    ("Summarization",           "summarization_model"),
                    ("Summarization Fallback",  "summarization_model_fallback"),
                    ("Chat",                    "chat_model"),
                ]
                for role_label, key in role_keys:
                    val = profile_info.get(key, "")
                    if val:
                        model_html += (
                            f'<span style="color:{theme.ACCENT_HOVER}; font-weight:bold;">'
                            f'{_html.escape(role_label)}&nbsp;</span>'
                            f'<span style="color:{theme.TEXT_MUTED};">'
                            f'{_html.escape(val)}</span><br>'
                        )
            else:
                api_base = profile_info.get("api_base", "")
                for role_label, key in [
                    ("Agent",           "agent_model"),
                    ("Code Gen",        "code_model"),
                    ("Summarization",   "summarization_model"),
                ]:
                    mdl = profile_info.get(key, "")
                    if mdl:
                        mdl_str = f"{mdl}  [{api_base}]" if (api_base and key == "agent_model") else mdl
                        model_html += (
                            f'<span style="color:{theme.ACCENT_HOVER}; font-weight:bold;">'
                            f'{_html.escape(role_label)}&nbsp;</span>'
                            f'<span style="color:{theme.TEXT_MUTED};">'
                            f'{_html.escape(mdl_str)}</span><br>'
                        )
        elif sum_model and sum_model != agent_model:
            model_html = (
                f'<span style="color:{theme.ACCENT_HOVER}; font-weight:bold;">Agent Model&nbsp;</span>'
                f'<span style="color:{theme.TEXT_MUTED};">{_html.escape(agent_model)}</span><br>'
                f'<span style="color:{theme.ACCENT_HOVER}; font-weight:bold;">Summary Model&nbsp;</span>'
                f'<span style="color:{theme.TEXT_MUTED};">{_html.escape(sum_model)}</span><br>'
            )
        else:
            model_html = (
                f'<span style="color:{theme.ACCENT_HOVER}; font-weight:bold;">Model&nbsp;</span>'
                f'<span style="color:{theme.TEXT_MUTED};">{_html.escape(agent_model)}</span><br>'
            )
        return (
            f'<hr style="border:1px solid {theme.BORDER_COLOR}; margin:4px 0;">'
            f'<span style="color:{theme.ACCENT_HOVER}; font-weight:bold;">Run&nbsp;</span>'
            f'<span style="color:{theme.TEXT_MUTED};">{ts}</span><br>'
            + model_html
            + f'<span style="color:{theme.ACCENT_HOVER}; font-weight:bold;">Query&nbsp;</span>'
            f'<span style="color:{theme.TEXT_PRIMARY};">{_html.escape(query)}</span>'
            f'<hr style="border:1px solid {theme.BORDER_COLOR}; margin:4px 0;">'
        )

    # ── Public API ────────────────────────────────────────────────────

    def set_run_header(
        self,
        agent_model: str,
        query: str,
        sum_model: str = "",
        profile_info: dict | None = None,
    ) -> None:
        """Append a run header to the log AND insert a query separator in Steps view."""
        self._append_log_html(
            self._build_run_header_html(agent_model, query, sum_model, profile_info)
        )
        sep_widget = QLabel(
            f"<b style='color:{theme.ACCENT_HOVER};'>▶ {_html.escape(query)}</b>"
        )
        sep_widget.setWordWrap(True)
        sep_widget.setContentsMargins(6, 6, 6, 4)
        sep_widget.setStyleSheet(
            f"QLabel {{ background: {theme.BG_LIGHT}; border: 1px solid {theme.BORDER_COLOR}; border-left: 3px solid {theme.ACCENT}; "
            f"color: {theme.TEXT_PRIMARY}; font-size: 11px; border-radius: 3px; "
            f"padding: 4px 8px; margin-bottom: 2px; }}"
        )
        self._vbox.insertWidget(self._vbox.count() - 1, sep_widget)
        QTimer.singleShot(50, self._scroll_to_bottom)

    def add_step(self, step: AgentStep) -> None:
        """Add a step to both the Steps view (card) and the Log view."""
        _splog.debug("add_step  kind=%s  start", step.kind)
        self._spinner.hide()

        _splog.debug("add_step  creating StepWidget")
        widget = StepWidget(step)
        _splog.debug("add_step  inserting widget into layout")
        self._vbox.insertWidget(self._vbox.count() - 1, widget)
        QTimer.singleShot(50, self._scroll_to_bottom)

        color    = theme.STEP_LABEL_COLORS.get(step.kind, theme.TEXT_PRIMARY)
        tag_text = f"[{step.kind.upper():{_STEP_KIND_PAD}}]"
        llm_tag  = ""
        llm_model = (step.meta or {}).get("llm_model") or (step.meta or {}).get("model", "")
        if llm_model and step.kind in ("thinking", "answer", "tool_call"):
            llm_tag = (
                f' <span style="color:{theme.TEXT_MUTED}; font-size:10px;"'
                f' title="LLM model used for this step">'
                f'[llm: {_html.escape(str(llm_model))}]</span>'
            )
        log_html = (
            f'<span style="color:{color}; font-weight:bold;">{_html.escape(tag_text)}</span>'
            f'<span style="color:{theme.TEXT_PRIMARY};"> {_html.escape(step.label)}</span>'
            + llm_tag
        )
        if step.detail.strip():
            snippet = step.detail[:400]
            if len(step.detail) > 400:
                snippet += f"… ({len(step.detail)} chars total)"
            indent       = "&nbsp;" * (_STEP_KIND_PAD + 3)
            detail_lines = _html.escape(snippet).replace("\n", f"<br>{indent}")
            log_html += (
                f"<br>{indent}"
                f'<span style="color:{theme.TEXT_MUTED};">{detail_lines}</span>'
            )
        # Context token breakdown (present on thinking / answer steps from LLM nodes)
        ctx = (step.meta or {}).get("context_stats")
        if ctx:
            total = ctx.get("total", 0)
            parts = []
            for key, label in [
                ("plan_prompt",   "plan prompt"),
                ("system_prompt", "system prompt"),
                ("conv_history",  "conv history"),
                ("tool_results",  "tool results"),
            ]:
                val = ctx.get(key)
                if val:
                    parts.append(f"{label}&nbsp;{val:,}")
            breakdown = " &nbsp;|&nbsp; ".join(parts)
            indent = "&nbsp;" * (_STEP_KIND_PAD + 3)
            log_html += (
                f"<br>{indent}"
                f'<span style="color:{theme.ACCENT}; font-size:10px;" '
                f'title="Estimated token count (chars÷4 approximation)">'
                f'~{total:,} tokens: {breakdown}</span>'
            )
        _splog.debug("add_step  appending log html")
        self._append_log_html(log_html)
        _splog.debug("add_step  done  kind=%s", step.kind)

    def set_thinking(self, active: bool) -> None:
        self._spinner.setVisible(active)
        if active:
            self._queued_label.hide()

    def set_queued(self, position: int) -> None:
        """Show a 'waiting in queue' indicator (position = 1-based queue slot)."""
        self._spinner.hide()
        if position > 0:
            self._queued_label.setText(f"Queued — waiting for position {position} to run…")
        else:
            self._queued_label.setText("Queued — waiting to run…")
        self._queued_label.show()

    def clear_steps(self) -> None:
        self._queued_label.hide()
        while self._vbox.count() > 1:
            item = self._vbox.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._log_edit.clear()

    def restore_run_to_log(self, tool_steps: list, meta: dict) -> None:
        """Replay stored step dicts into the log view (used on session restore)."""
        agent_model  = meta.get("agent_model") or meta.get("model", "unknown")
        sum_model    = meta.get("sum_model", "")
        query        = meta.get("query", "")
        profile_info = meta.get("profile_info")
        if query:
            self._append_log_html(
                self._build_run_header_html(agent_model, query, sum_model, profile_info)
            )
        for s in tool_steps:
            step = AgentStep(
                kind=s.get("kind",   "tool_call"),
                label=s.get("label", ""),
                detail=s.get("detail", ""),
                meta=s.get("meta"),
            )
            color    = theme.STEP_LABEL_COLORS.get(step.kind, theme.TEXT_PRIMARY)
            tag_text = f"[{step.kind.upper():{_STEP_KIND_PAD}}]"
            llm_tag  = ""
            llm_model = (step.meta or {}).get("llm_model") or (step.meta or {}).get("model", "")
            if llm_model and step.kind in ("thinking", "answer", "tool_call"):
                llm_tag = (
                    f' <span style="color:{theme.TEXT_MUTED}; font-size:10px;">'
                    f'[llm: {_html.escape(str(llm_model))}]</span>'
                )
            log_html = (
                f'<span style="color:{color}; font-weight:bold;">{_html.escape(tag_text)}</span>'
                f'<span style="color:{theme.TEXT_PRIMARY};"> {_html.escape(step.label)}</span>'
                + llm_tag
            )
            if step.detail.strip():
                snippet = step.detail[:400]
                if len(step.detail) > 400:
                    snippet += f"… ({len(step.detail)} chars total)"
                indent       = "&nbsp;" * (_STEP_KIND_PAD + 3)
                detail_lines = _html.escape(snippet).replace("\n", f"<br>{indent}")
                log_html += (
                    f"<br>{indent}"
                    f'<span style="color:{theme.TEXT_MUTED};">{detail_lines}</span>'
                )
            ctx = (step.meta or {}).get("context_stats")
            if ctx:
                total  = ctx.get("total", 0)
                parts  = []
                for key, lbl in [
                    ("plan_prompt",   "plan prompt"),
                    ("system_prompt", "system prompt"),
                    ("conv_history",  "conv history"),
                    ("tool_results",  "tool results"),
                ]:
                    val = ctx.get(key)
                    if val:
                        parts.append(f"{lbl}&nbsp;{val:,}")
                breakdown = " &nbsp;|&nbsp; ".join(parts)
                indent    = "&nbsp;" * (_STEP_KIND_PAD + 3)
                log_html += (
                    f"<br>{indent}"
                    f'<span style="color:{theme.ACCENT}; font-size:10px;" '
                    f'title="Estimated token count (chars÷4 approximation)">'
                    f'~{total:,} tokens: {breakdown}</span>'
                )
            self._append_log_html(log_html)

    # ── Internals ─────────────────────────────────────────────────────

    def _scroll_to_bottom(self) -> None:
        sb = self._scroll.verticalScrollBar()
        sb.setValue(sb.maximum())
