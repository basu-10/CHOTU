"""
DashboardPage — aggregated usage statistics across all workspaces and sessions.

Shows:
  • Tool call counts grouped by tool category
  • LLM endpoint calls grouped by model and provider
  • URL domains reached via visit_url
  • Per-workspace breakdown table
"""

from __future__ import annotations

from urllib.parse import urlparse

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QProgressBar,
    QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

import app.core.database as db
from app.ui import theme

# ── Provider inference ────────────────────────────────────────────────────────

_OR_PREFIXES = (
    "openai/", "anthropic/", "google/", "meta-llama/", "mistralai/",
    "cohere/", "perplexity/", "deepseek/", "qwen/", "nvidia/",
    "x-ai/", "microsoft/", "01-ai/", "nousresearch/", "moonshotai/",
)

_TOOL_CATEGORIES: dict[str, list[str]] = {
    "Search & Discovery": ["web_search", "news_search", "wiki_search", "arxiv_search",
                           "youtube_transcript"],
    "Content Retrieval":  ["visit_url"],
    "Output & Export":    ["save_text", "create_slides"],
}


def _infer_provider(model: str) -> str:
    ml = model.lower()
    if any(ml.startswith(p) for p in _OR_PREFIXES) or ("/" in model and "localhost" not in ml):
        return "OpenRouter"
    if "localhost:11434" in ml or "ollama" in ml:
        return "Ollama"
    return "LM Studio / Local"


def _short_domain(domain: str) -> str:
    """Strip www. prefix for display."""
    return domain.removeprefix("www.")


# ── Reusable bar-chart row ────────────────────────────────────────────────────

class _BarRow(QWidget):
    """One labelled bar row: label | bar | count."""

    def __init__(
        self,
        label: str,
        value: int,
        max_val: int,
        color: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 2, 0, 2)
        row.setSpacing(8)

        lbl = QLabel(label)
        lbl.setFixedWidth(180)
        lbl.setStyleSheet(f"color: {theme.TEXT_PRIMARY}; font-size: 12px;")
        lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(lbl)

        bar = QProgressBar()
        bar.setRange(0, max(max_val, 1))
        bar.setValue(value)
        bar.setTextVisible(False)
        bar.setFixedHeight(14)
        bar.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        bar.setStyleSheet(
            f"QProgressBar {{ background: {theme.BG_DARK}; border: none; border-radius: 3px; }}"
            f"QProgressBar::chunk {{ background: {color}; border-radius: 3px; }}"
        )
        row.addWidget(bar, 1)

        cnt = QLabel(str(value))
        cnt.setFixedWidth(36)
        cnt.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        cnt.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 12px;")
        row.addWidget(cnt)


# ── Section card ──────────────────────────────────────────────────────────────

def _make_card(title: str) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("home_card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(18, 16, 18, 16)
    layout.setSpacing(8)
    heading = QLabel(title)
    heading.setObjectName("section_label")
    layout.addWidget(heading)
    return card, layout


def _divider() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setStyleSheet(f"color: {theme.BORDER_COLOR};")
    return line


# ── Main dashboard widget ─────────────────────────────────────────────────────

class DashboardPage(QWidget):
    """Scrollable usage-statistics dashboard."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(0)

        # ── Top bar ────────────────────────────────────────────────────
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 12)

        title = QLabel("USAGE DASHBOARD")
        title.setStyleSheet(
            f"color: {theme.ACCENT_HOVER}; font-weight: 800; font-size: 13px;"
            f" letter-spacing: 1.8px;"
        )
        top.addWidget(title)
        top.addStretch()

        self._refresh_btn = QPushButton("↺  Refresh")
        self._refresh_btn.setObjectName("flat_btn")
        self._refresh_btn.setFixedHeight(26)
        self._refresh_btn.clicked.connect(self.refresh)
        top.addWidget(self._refresh_btn)

        root.addLayout(top)

        # ── Scroll area ────────────────────────────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        root.addWidget(scroll, 1)

        self._container = QWidget()
        self._content   = QVBoxLayout(self._container)
        self._content.setContentsMargins(0, 0, 0, 0)
        self._content.setSpacing(14)
        scroll.setWidget(self._container)

        self._placeholder = QLabel("No run data yet. Run a query to see statistics here.")
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._placeholder.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 13px;")
        self._content.addWidget(self._placeholder)
        self._content.addStretch(1)

    # ── Public ────────────────────────────────────────────────────────

    def refresh(self) -> None:
        """Re-query the database and rebuild the content area."""
        stats = db.get_usage_stats()
        self._rebuild(stats)

    # ── Internal ──────────────────────────────────────────────────────

    def _rebuild(self, stats: dict) -> None:
        # Clear existing content
        while self._content.count():
            item = self._content.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        total_runs = stats.get("total_runs", 0)
        if total_runs == 0:
            lbl = QLabel("No run data yet. Run a query to see statistics here.")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 13px;")
            self._content.addWidget(lbl)
            self._content.addStretch(1)
            return

        # ── Summary strip ──────────────────────────────────────────────
        summary_card, summary_layout = _make_card("OVERVIEW")
        summary_row = QHBoxLayout()
        summary_row.setSpacing(24)
        tool_calls  = stats.get("tool_calls", {})
        llm_calls   = stats.get("llm_calls", {})
        url_domains = stats.get("url_domains", {})
        total_tc    = sum(tool_calls.values())
        total_llm   = sum(v["planner"] + v["synthesizer"] for v in llm_calls.values())
        total_urls  = sum(url_domains.values())

        for label, value in [
            ("Total Runs",        total_runs),
            ("Tool Calls",        total_tc),
            ("LLM Calls",         total_llm),
            ("URLs Visited",      total_urls),
            ("Unique Models",     len(llm_calls)),
            ("Unique Domains",    len(url_domains)),
        ]:
            stat_col = QVBoxLayout()
            stat_col.setSpacing(2)
            num = QLabel(str(value))
            num.setStyleSheet(
                f"color: {theme.ACCENT_HOVER}; font-size: 22px; font-weight: 800;"
            )
            num.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_w = QLabel(label)
            lbl_w.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
            lbl_w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            stat_col.addWidget(num)
            stat_col.addWidget(lbl_w)
            summary_row.addLayout(stat_col)

        summary_layout.addLayout(summary_row)
        self._content.addWidget(summary_card)

        # ── Two-column row: Tool Calls + LLM Calls ─────────────────────
        two_col = QHBoxLayout()
        two_col.setSpacing(14)
        two_col.addWidget(self._build_tool_calls_card(tool_calls), 1)
        two_col.addWidget(self._build_llm_calls_card(llm_calls), 1)
        self._content.addLayout(two_col)

        # ── URL Domains ────────────────────────────────────────────────
        if url_domains:
            self._content.addWidget(self._build_url_domains_card(url_domains))

        # ── Per-workspace breakdown ────────────────────────────────────
        per_ws = stats.get("per_workspace", {})
        if per_ws:
            self._content.addWidget(self._build_workspace_card(per_ws))

        self._content.addStretch(1)

    # ── Card builders ──────────────────────────────────────────────────

    def _build_tool_calls_card(self, tool_calls: dict) -> QFrame:
        card, layout = _make_card("TOOL CALLS")
        if not tool_calls:
            layout.addWidget(QLabel("No tool calls recorded."))
            return card

        max_val = max(tool_calls.values(), default=1)

        _CAT_COLORS = {
            "Search & Discovery": "#3b82f6",
            "Content Retrieval":  "#8b5cf6",
            "Output & Export":    "#10b981",
        }
        _UNKNOWN_COLOR = "#64748b"

        # Build reverse-lookup from tool name to category
        tool_to_cat: dict[str, str] = {}
        for cat, tools in _TOOL_CATEGORIES.items():
            for t in tools:
                tool_to_cat[t] = cat

        rendered_cats: set[str] = set()
        # Render by category order, then unknowns at the end
        for cat, tools in _TOOL_CATEGORIES.items():
            cat_tools = [(t, tool_calls[t]) for t in tools if t in tool_calls]
            if not cat_tools:
                continue
            if cat not in rendered_cats:
                cat_lbl = QLabel(cat.upper())
                cat_lbl.setStyleSheet(
                    f"color: {theme.TEXT_MUTED}; font-size: 10px; letter-spacing: 1px;"
                )
                layout.addWidget(cat_lbl)
                rendered_cats.add(cat)
            for tool_name, count in sorted(cat_tools, key=lambda x: -x[1]):
                layout.addWidget(_BarRow(tool_name, count, max_val, _CAT_COLORS[cat]))

        # Unknown tools (not in any category)
        unknown = [(t, c) for t, c in tool_calls.items() if t not in tool_to_cat]
        if unknown:
            other_lbl = QLabel("OTHER")
            other_lbl.setStyleSheet(
                f"color: {theme.TEXT_MUTED}; font-size: 10px; letter-spacing: 1px;"
            )
            layout.addWidget(other_lbl)
            for tool_name, count in sorted(unknown, key=lambda x: -x[1]):
                layout.addWidget(_BarRow(tool_name, count, max_val, _UNKNOWN_COLOR))

        return card

    def _build_llm_calls_card(self, llm_calls: dict) -> QFrame:
        card, layout = _make_card("LLM ENDPOINT CALLS")
        if not llm_calls:
            layout.addWidget(QLabel("No LLM calls recorded."))
            return card

        # Group models by provider
        by_provider: dict[str, list[tuple[str, int, int]]] = {}
        for model, roles in llm_calls.items():
            p = _infer_provider(model)
            by_provider.setdefault(p, []).append((model, roles["planner"], roles["synthesizer"]))

        _PROV_COLORS = {
            "OpenRouter":       "#f59e0b",
            "Ollama":           "#34d399",
            "LM Studio / Local": "#60a5fa",
        }
        _DEFAULT_COLOR = "#94a3b8"

        max_val = max(
            (v["planner"] + v["synthesizer"] for v in llm_calls.values()), default=1
        )

        for provider, entries in sorted(by_provider.items()):
            prov_lbl = QLabel(provider.upper())
            prov_lbl.setStyleSheet(
                f"color: {theme.TEXT_MUTED}; font-size: 10px; letter-spacing: 1px;"
            )
            layout.addWidget(prov_lbl)
            color = _PROV_COLORS.get(provider, _DEFAULT_COLOR)
            for model, planner, synthesizer in sorted(entries, key=lambda x: -(x[1] + x[2])):
                total = planner + synthesizer
                # Shorten long model names for display
                display = model if len(model) <= 32 else "…" + model[-30:]
                row_widget = _BarRow(display, total, max_val, color)
                row_widget.setToolTip(
                    f"{model}\nPlanner calls: {planner}  |  Synthesizer calls: {synthesizer}"
                )
                layout.addWidget(row_widget)

        # Role breakdown sub-label
        role_note = QLabel("Hover over a row for planner / synthesizer split.")
        role_note.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 10px; font-style: italic;")
        layout.addWidget(role_note)

        return card

    def _build_url_domains_card(self, url_domains: dict) -> QFrame:
        card, layout = _make_card("URL DOMAINS VISITED  (via visit_url)")
        max_val = max(url_domains.values(), default=1)
        color   = "#8b5cf6"
        for domain, count in list(url_domains.items())[:20]:   # cap at 20 rows
            layout.addWidget(_BarRow(_short_domain(domain), count, max_val, color))
        if len(url_domains) > 20:
            more = QLabel(f"… and {len(url_domains) - 20} more domain(s).")
            more.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
            layout.addWidget(more)
        return card

    def _build_workspace_card(self, per_ws: dict) -> QFrame:
        card, layout = _make_card("PER-WORKSPACE BREAKDOWN")

        # Header row
        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(6)

        _hdr = f"color: {theme.TEXT_MUTED}; font-size: 11px; font-weight: 600;"
        for col, text in enumerate(["Workspace", "Runs", "Tool Calls", "LLM Calls"]):
            lbl = QLabel(text)
            lbl.setStyleSheet(_hdr)
            grid.addWidget(lbl, 0, col)

        # Separator
        sep = _divider()
        grid.addWidget(sep, 1, 0, 1, 4)

        row_idx = 2
        _val_style = f"color: {theme.TEXT_PRIMARY}; font-size: 12px;"
        for ws_id, info in sorted(
            per_ws.items(), key=lambda x: -x[1].get("runs", 0)
        ):
            if info.get("runs", 0) == 0:
                continue
            color = info.get("color", "#4A90D9")
            name_lbl = QLabel(f"● {info['name']}")
            name_lbl.setStyleSheet(
                f"color: {color}; font-size: 12px; font-weight: 600;"
            )
            grid.addWidget(name_lbl, row_idx, 0)
            for col, key in enumerate(["runs", "tool_calls", "llm_calls"], start=1):
                v = QLabel(str(info.get(key, 0)))
                v.setStyleSheet(_val_style)
                v.setAlignment(Qt.AlignmentFlag.AlignCenter)
                grid.addWidget(v, row_idx, col)
            row_idx += 1

        layout.addLayout(grid)
        return card
