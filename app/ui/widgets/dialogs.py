"""
Dialogs used by the CHOTU UI.

MetadataDialog    — compact popup showing LLM metadata for a message or step.
_RoleConfigWidget — per-role provider+model selector (used in advanced profile mode).
ProfileEditDialog — create or edit a single connection profile (basic or advanced mode).
SettingsDialog    — unified 3-tab settings: Connections | Tools | General.
                    ConnectionProfilesDialog and ToolSettingsDialog are kept as aliases.
NewWorkspaceDialog — create a workspace with tool selection and profile assignment.
ForkDialog         — fork a conversation to another workspace.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QRadioButton, QScrollArea,
    QSpinBox, QStackedWidget, QTabWidget, QVBoxLayout, QWidget,
)

import app.core.database as db
from app.core.config import (
    get_max_batch_searches,
    get_react_max_steps,
    get_save_dir,
    get_theme_mode,
    get_tool_settings,
    save_tool_settings,
    set_max_batch_searches,
    set_react_max_steps,
    set_save_location,
)
from app.ui import theme
from app.ui.widgets.auto_text_browser import AutoTextBrowser


# ── MetadataDialog ────────────────────────────────────────────────────────────

class MetadataDialog(QDialog):
    """Compact popup showing LLM metadata for a message or step."""

    _KNOWN_LABELS = {
        "model":             "Model",
        "prompt_tokens":     "Prompt tokens",
        "completion_tokens": "Completion tokens",
        "total_tokens":      "Total tokens",
        "latency_s":         "Latency (s)",
        "batch_tool_calls":  "Tool calls (batch)",
    }

    def __init__(
        self,
        metadata: dict,
        title: str = "Message Details",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(380)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(18, 16, 18, 16)

        hdr = QLabel(title)
        hdr.setStyleSheet(
            f"color: {theme.ACCENT_HOVER}; font-size: 13px; font-weight: bold;"
        )
        layout.addWidget(hdr)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        layout.addWidget(sep)

        if metadata:
            grid = QFormLayout()
            grid.setSpacing(6)
            grid.setLabelAlignment(Qt.AlignRight)
            for key, label in self._KNOWN_LABELS.items():
                if key in metadata:
                    self._add_row(grid, label, str(metadata[key]))
            for key, val in metadata.items():
                if key not in self._KNOWN_LABELS:
                    self._add_row(grid, key, str(val))
            layout.addLayout(grid)
        else:
            no_data = QLabel("No metadata available for this message.")
            no_data.setStyleSheet(
                f"color: {theme.TEXT_MUTED}; font-style: italic;"
            )
            layout.addWidget(no_data)

        close_box = QDialogButtonBox(QDialogButtonBox.Close)
        close_box.rejected.connect(self.accept)
        layout.addWidget(close_box)

    def _add_row(self, grid: QFormLayout, label: str, value: str) -> None:
        val_lbl = QLabel(value)
        val_lbl.setStyleSheet(f"color: {theme.TEXT_PRIMARY};")
        key_lbl = QLabel(f"{label}:")
        key_lbl.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        grid.addRow(key_lbl, val_lbl)


# ── _RoleConfigWidget ─────────────────────────────────────────────────────────

class _RoleConfigWidget(QWidget):
    """Compact one-row widget: role label + provider combo + api_base + model.

    Used inside ProfileEditDialog advanced mode.  One instance per LLM role
    (Agent, Agent Fallback, Code Gen, Code Gen Fallback).
    """

    _PROVIDERS = [
        ("LM Studio", "lm_studio", "http://localhost:1234/v1"),
        ("Ollama",    "ollama",    "http://localhost:11434/v1"),
        ("OpenRouter","openrouter",""),
    ]

    def __init__(self, label: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 2, 0, 2)
        row.setSpacing(6)

        lbl = QLabel(label)
        lbl.setFixedWidth(140)
        lbl.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        row.addWidget(lbl)

        self._combo = QComboBox()
        for name, _, _ in self._PROVIDERS:
            self._combo.addItem(name)
        self._combo.setFixedWidth(100)
        row.addWidget(self._combo)

        self._base_edit = QLineEdit()
        self._base_edit.setPlaceholderText("API Base URL")
        self._base_edit.setFixedWidth(190)
        row.addWidget(self._base_edit)

        self._model_edit = QLineEdit()
        self._model_edit.setPlaceholderText("Model name / path")
        row.addWidget(self._model_edit, 1)

        self._combo.currentIndexChanged.connect(self._on_provider_changed)
        self._on_provider_changed(0)

    def _on_provider_changed(self, idx: int) -> None:
        provider = self._PROVIDERS[idx][1]
        is_or = provider == "openrouter"
        self._base_edit.setVisible(not is_or)
        if not is_or:
            default = self._PROVIDERS[idx][2]
            self._base_edit.setPlaceholderText(default)

    def get_config(self, shared_or_key: str = "") -> dict:
        """Return a role-config dict suitable for the advanced settings payload."""
        idx      = self._combo.currentIndex()
        provider = self._PROVIDERS[idx][1]
        model    = self._model_edit.text().strip()
        if provider == "openrouter":
            return {"provider": "openrouter", "api_key": shared_or_key, "model": model}
        default_base = self._PROVIDERS[idx][2]
        api_base = self._base_edit.text().strip() or default_base
        return {"provider": provider, "api_base": api_base, "model": model}

    def set_config(self, cfg: dict) -> None:
        """Populate widget from a saved role-config dict."""
        provider = cfg.get("provider", "lm_studio")
        for i, (_, p, _) in enumerate(self._PROVIDERS):
            if p == provider:
                self._combo.setCurrentIndex(i)
                break
        if provider != "openrouter":
            self._base_edit.setText(cfg.get("api_base", ""))
        self._model_edit.setText(cfg.get("model", ""))


# ── ProfileEditDialog ─────────────────────────────────────────────────────────

class ProfileEditDialog(QDialog):
    """Create or edit a single connection profile."""

    def __init__(
        self,
        parent: QWidget | None = None,
        profile: dict | None = None,
    ) -> None:
        super().__init__(parent)
        self._profile  = profile
        self._result: dict = {}
        self.setWindowTitle("Edit Profile" if profile else "New Profile")
        self.setMinimumWidth(500)
        self.setModal(True)
        self._build_ui()
        if profile:
            self._populate(profile)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        hdr = QLabel("Edit Profile" if self._profile else "New Profile")
        hdr.setStyleSheet("font-size: 14px; font-weight: bold;")
        layout.addWidget(hdr)

        # Name field
        name_form = QFormLayout()
        name_form.setSpacing(8)
        name_form.setLabelAlignment(Qt.AlignRight)
        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText("Profile name")
        name_form.addRow("Name:", self._name_edit)
        layout.addLayout(name_form)

        # Outer mode tabs: Basic | Advanced
        self._mode_tabs = QTabWidget()

        # ════════════════════════════════════════════════════════════════
        # BASIC TAB — single provider, shared model settings
        # ════════════════════════════════════════════════════════════════
        basic_w = QWidget()
        basic_layout = QVBoxLayout(basic_w)
        basic_layout.setContentsMargins(4, 8, 4, 4)
        basic_layout.setSpacing(4)

        # Inner provider tabs: LM Studio | OpenRouter | Ollama
        self._prov_tabs = QTabWidget()

        # Tab 0 — LM Studio
        lms_w    = QWidget()
        lms_form = QFormLayout(lms_w)
        lms_form.setSpacing(8)
        lms_form.setLabelAlignment(Qt.AlignRight)
        lms_form.setContentsMargins(8, 10, 8, 8)
        self._lms_url            = QLineEdit()
        self._lms_url.setPlaceholderText("http://localhost:1234/v1")
        self._lms_model          = QLineEdit()
        self._lms_model.setPlaceholderText("e.g. lfm2.5-1.2b")
        self._lms_model_fallback = QLineEdit()
        self._lms_model_fallback.setPlaceholderText("optional")
        self._lms_code_model     = QLineEdit()
        self._lms_code_model.setPlaceholderText("optional — defaults to agent model")
        self._lms_code_fallback  = QLineEdit()
        self._lms_code_fallback.setPlaceholderText("optional")
        self._lms_sum_model      = QLineEdit()
        self._lms_sum_model.setPlaceholderText("optional — defaults to agent model")
        self._lms_sum_fallback   = QLineEdit()
        self._lms_sum_fallback.setPlaceholderText("optional")
        lms_form.addRow("API Base URL:",           self._lms_url)
        lms_form.addRow("Agent Model:",            self._lms_model)
        lms_form.addRow("Agent Fallback:",         self._lms_model_fallback)
        lms_form.addRow("Code Gen Model:",         self._lms_code_model)
        lms_form.addRow("Code Gen Fallback:",      self._lms_code_fallback)
        lms_form.addRow("Summarization Model:",    self._lms_sum_model)
        lms_form.addRow("Summarization Fallback:", self._lms_sum_fallback)
        self._prov_tabs.addTab(lms_w, "LM Studio")

        # Tab 1 — OpenRouter
        or_w    = QWidget()
        or_form = QFormLayout(or_w)
        or_form.setSpacing(8)
        or_form.setLabelAlignment(Qt.AlignRight)
        or_form.setContentsMargins(8, 10, 8, 8)
        self._or_key              = QLineEdit()
        self._or_key.setPlaceholderText("sk-or-...")
        self._or_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._or_agent_model      = QLineEdit()
        self._or_agent_model.setPlaceholderText("e.g. openai/gpt-4o-mini")
        self._or_agent_fallback   = QLineEdit()
        self._or_agent_fallback.setPlaceholderText("optional")
        self._or_code_model       = QLineEdit()
        self._or_code_model.setPlaceholderText("optional")
        self._or_code_fallback    = QLineEdit()
        self._or_code_fallback.setPlaceholderText("optional")
        self._or_sum_model        = QLineEdit()
        self._or_sum_model.setPlaceholderText("optional")
        self._or_sum_fallback     = QLineEdit()
        self._or_sum_fallback.setPlaceholderText("optional")
        self._or_chat_model       = QLineEdit()
        self._or_chat_model.setPlaceholderText("optional")
        or_form.addRow("API Key:",                 self._or_key)
        or_form.addRow("Agent Model:",             self._or_agent_model)
        or_form.addRow("Agent Fallback:",          self._or_agent_fallback)
        or_form.addRow("Code Gen Model:",          self._or_code_model)
        or_form.addRow("Code Gen Fallback:",       self._or_code_fallback)
        or_form.addRow("Summarization Model:",     self._or_sum_model)
        or_form.addRow("Summarization Fallback:",  self._or_sum_fallback)
        or_form.addRow("General Chat Model:",      self._or_chat_model)
        self._prov_tabs.addTab(or_w, "OpenRouter")

        # Tab 2 — Ollama
        oll_w    = QWidget()
        oll_form = QFormLayout(oll_w)
        oll_form.setSpacing(8)
        oll_form.setLabelAlignment(Qt.AlignRight)
        oll_form.setContentsMargins(8, 10, 8, 8)
        self._oll_url            = QLineEdit()
        self._oll_url.setPlaceholderText("http://localhost:11434/v1")
        self._oll_model          = QLineEdit()
        self._oll_model.setPlaceholderText("e.g. llama3.2")
        self._oll_model_fallback = QLineEdit()
        self._oll_model_fallback.setPlaceholderText("optional")
        self._oll_code_model     = QLineEdit()
        self._oll_code_model.setPlaceholderText("optional — defaults to agent model")
        self._oll_code_fallback  = QLineEdit()
        self._oll_code_fallback.setPlaceholderText("optional")
        self._oll_sum_model      = QLineEdit()
        self._oll_sum_model.setPlaceholderText("optional — defaults to agent model")
        self._oll_sum_fallback   = QLineEdit()
        self._oll_sum_fallback.setPlaceholderText("optional")
        oll_form.addRow("API Base URL:",           self._oll_url)
        oll_form.addRow("Agent Model:",            self._oll_model)
        oll_form.addRow("Agent Fallback:",         self._oll_model_fallback)
        oll_form.addRow("Code Gen Model:",         self._oll_code_model)
        oll_form.addRow("Code Gen Fallback:",      self._oll_code_fallback)
        oll_form.addRow("Summarization Model:",    self._oll_sum_model)
        oll_form.addRow("Summarization Fallback:", self._oll_sum_fallback)
        self._prov_tabs.addTab(oll_w, "Ollama")

        basic_layout.addWidget(self._prov_tabs)
        self._mode_tabs.addTab(basic_w, "Basic")

        # ════════════════════════════════════════════════════════════════
        # ADVANCED TAB — per-role provider+model
        # ════════════════════════════════════════════════════════════════
        adv_outer = QWidget()
        adv_layout = QVBoxLayout(adv_outer)
        adv_layout.setContentsMargins(8, 10, 8, 8)
        adv_layout.setSpacing(8)

        adv_info = QLabel(
            "Each LLM role can use a different provider and model.\n"
            "The shared OpenRouter API key is used for any role set to OpenRouter."
        )
        adv_info.setWordWrap(True)
        adv_info.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        adv_layout.addWidget(adv_info)

        # Shared OpenRouter key
        or_key_row = QHBoxLayout()
        or_key_lbl = QLabel("OpenRouter API Key:")
        or_key_lbl.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        or_key_row.addWidget(or_key_lbl)
        self._adv_or_key = QLineEdit()
        self._adv_or_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._adv_or_key.setPlaceholderText("sk-or-...  (shared across all OpenRouter roles)")
        or_key_row.addWidget(self._adv_or_key, 1)
        adv_layout.addLayout(or_key_row)

        # Column headers
        col_hdr = QHBoxLayout()
        for text, width in [("Role", 140), ("Provider", 100), ("API Base URL", 190), ("Model", 0)]:
            lbl = QLabel(text)
            lbl.setStyleSheet(
                f"color: {theme.TEXT_MUTED}; font-size: 10px; font-weight: bold;"
            )
            if width:
                lbl.setFixedWidth(width)
            col_hdr.addWidget(lbl, 0 if width else 1)
        adv_layout.addLayout(col_hdr)

        sep_adv = QFrame()
        sep_adv.setFrameShape(QFrame.Shape.HLine)
        sep_adv.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        adv_layout.addWidget(sep_adv)

        self._role_agent    = _RoleConfigWidget("Agent Model")
        self._role_agent_fb = _RoleConfigWidget("Agent Fallback")
        self._role_code     = _RoleConfigWidget("Code Gen Model")
        self._role_code_fb  = _RoleConfigWidget("Code Gen Fallback")
        self._role_sum      = _RoleConfigWidget("Summarization Model")
        self._role_sum_fb   = _RoleConfigWidget("Summarization Fallback")
        for r in (
            self._role_agent, self._role_agent_fb,
            self._role_code,  self._role_code_fb,
            self._role_sum,   self._role_sum_fb,
        ):
            adv_layout.addWidget(r)

        adv_layout.addStretch()
        self._mode_tabs.addTab(adv_outer, "Advanced")

        layout.addWidget(self._mode_tabs)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        layout.addWidget(sep)

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._save)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

        # Pre-populate sensible defaults for new profiles
        if not self._profile:
            self._lms_url.setText("http://localhost:1234/v1")
            self._lms_model.setText("lfm2.5-1.2b")
            self._oll_url.setText("http://localhost:11434/v1")
            self._oll_model.setText("llama3.2")
            self._or_agent_model.setText("openai/gpt-4o-mini")

    def _populate(self, profile: dict) -> None:
        self._name_edit.setText(profile.get("name", ""))
        settings = profile.get("settings", {})
        provider = profile.get("provider", "lm_studio")

        if provider == "advanced":
            self._mode_tabs.setCurrentIndex(1)
            self._adv_or_key.setText(settings.get("or_api_key", ""))
            for attr, key in [
                ("_role_agent",    "agent"),
                ("_role_agent_fb", "agent_fallback"),
                ("_role_code",     "code"),
                ("_role_code_fb",  "code_fallback"),
                ("_role_sum",      "summarization"),
                ("_role_sum_fb",   "summarization_fallback"),
            ]:
                cfg = settings.get(key) or {}
                if cfg:
                    getattr(self, attr).set_config(cfg)
            return

        self._mode_tabs.setCurrentIndex(0)
        if provider == "openrouter":
            self._prov_tabs.setCurrentIndex(1)
            self._or_key.setText(settings.get("api_key",                      ""))
            self._or_agent_model.setText(settings.get("agent_model",           ""))
            self._or_agent_fallback.setText(settings.get("agent_model_fallback", ""))
            self._or_code_model.setText(settings.get("code_model",             ""))
            self._or_code_fallback.setText(settings.get("code_model_fallback", ""))
            self._or_sum_model.setText(settings.get("summarization_model",     ""))
            self._or_sum_fallback.setText(settings.get("summarization_model_fallback", ""))
            self._or_chat_model.setText(settings.get("chat_model",             ""))
        elif provider == "ollama":
            self._prov_tabs.setCurrentIndex(2)
            self._oll_url.setText(settings.get("api_base",                     ""))
            self._oll_model.setText(settings.get("model",                      ""))
            self._oll_model_fallback.setText(settings.get("model_fallback",    ""))
            self._oll_code_model.setText(settings.get("code_model",            ""))
            self._oll_code_fallback.setText(settings.get("code_model_fallback", ""))
            self._oll_sum_model.setText(settings.get("summarization_model",    ""))
            self._oll_sum_fallback.setText(settings.get("summarization_model_fallback", ""))
        else:
            self._prov_tabs.setCurrentIndex(0)
            self._lms_url.setText(settings.get("api_base",                     ""))
            self._lms_model.setText(settings.get("model",                      ""))
            self._lms_model_fallback.setText(settings.get("model_fallback",    ""))
            self._lms_code_model.setText(settings.get("code_model",            ""))
            self._lms_code_fallback.setText(settings.get("code_model_fallback", ""))
            self._lms_sum_model.setText(settings.get("summarization_model",    ""))
            self._lms_sum_fallback.setText(settings.get("summarization_model_fallback", ""))

    def _save(self) -> None:
        name = self._name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Validation", "Profile name is required.")
            return

        if self._mode_tabs.currentIndex() == 1:
            provider = "advanced"
            shared_key = self._adv_or_key.text().strip()
            settings = {
                "or_api_key":             shared_key,
                "agent":                  self._role_agent.get_config(shared_key),
                "agent_fallback":         self._role_agent_fb.get_config(shared_key),
                "code":                   self._role_code.get_config(shared_key),
                "code_fallback":          self._role_code_fb.get_config(shared_key),
                "summarization":          self._role_sum.get_config(shared_key),
                "summarization_fallback": self._role_sum_fb.get_config(shared_key),
            }
        elif self._prov_tabs.currentIndex() == 1:
            provider = "openrouter"
            settings = {
                "api_key":                          self._or_key.text().strip(),
                "agent_model":                      self._or_agent_model.text().strip(),
                "agent_model_fallback":             self._or_agent_fallback.text().strip(),
                "code_model":                       self._or_code_model.text().strip(),
                "code_model_fallback":              self._or_code_fallback.text().strip(),
                "summarization_model":              self._or_sum_model.text().strip(),
                "summarization_model_fallback":     self._or_sum_fallback.text().strip(),
                "chat_model":                       self._or_chat_model.text().strip(),
            }
        elif self._prov_tabs.currentIndex() == 2:
            provider = "ollama"
            settings = {
                "api_base":                         self._oll_url.text().strip() or "http://localhost:11434/v1",
                "model":                            self._oll_model.text().strip(),
                "model_fallback":                   self._oll_model_fallback.text().strip(),
                "code_model":                       self._oll_code_model.text().strip(),
                "code_model_fallback":              self._oll_code_fallback.text().strip(),
                "summarization_model":              self._oll_sum_model.text().strip(),
                "summarization_model_fallback":     self._oll_sum_fallback.text().strip(),
            }
        else:
            provider = "lm_studio"
            settings = {
                "api_base":                         self._lms_url.text().strip() or "http://localhost:1234/v1",
                "model":                            self._lms_model.text().strip(),
                "model_fallback":                   self._lms_model_fallback.text().strip(),
                "code_model":                       self._lms_code_model.text().strip(),
                "code_model_fallback":              self._lms_code_fallback.text().strip(),
                "summarization_model":              self._lms_sum_model.text().strip(),
                "summarization_model_fallback":     self._lms_sum_fallback.text().strip(),
            }
        self._result = {"name": name, "provider": provider, "settings": settings}
        self.accept()

    def result_data(self) -> dict:
        return self._result


# ── _HelpDialog ───────────────────────────────────────────────────────────────

class _HelpDialog(QDialog):
    """Small scrollable help popup with HTML content."""

    def __init__(self, title: str, html: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(520, 420)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)

        hdr = QLabel(title)
        hdr.setStyleSheet(
            f"color: {theme.ACCENT_HOVER}; font-size: 14px; font-weight: bold;"
        )
        layout.addWidget(hdr)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        layout.addWidget(sep)

        browser = AutoTextBrowser()
        browser.document().setDefaultStyleSheet(
            f"""
            body  {{ color:{theme.TEXT_PRIMARY}; font-family:'Segoe UI',Arial,sans-serif;
                     font-size:13px; background:transparent; margin:0; padding:0; }}
            h4    {{ color:{theme.ACCENT_HOVER}; margin:10px 0 4px 0; font-size:13px; }}
            p,li  {{ color:{theme.TEXT_PRIMARY}; line-height:1.55; }}
            ul    {{ margin:2px 0 6px 0; padding-left:18px; }}
            code  {{ background:{theme.BG_LIGHT}; color:{theme.ACCENT_HOVER};
                     padding:1px 5px; border-radius:3px;
                     font-family:'Courier New',monospace; font-size:12px; }}
            a     {{ color:{theme.ACCENT_HOVER}; }}
            .muted{{ color:{theme.TEXT_MUTED}; font-size:11px; }}
            """
        )
        browser.setHtml(html)
        browser.setOpenExternalLinks(True)
        browser.setReadOnly(True)
        layout.addWidget(browser, 1)

        close_box = QDialogButtonBox(QDialogButtonBox.Close)
        close_box.rejected.connect(self.accept)
        layout.addWidget(close_box)


# ── SettingsDialog ────────────────────────────────────────────────────────────

_HELP_CONNECTIONS = """
<h4>Connection Profiles</h4>
<p>A <b>profile</b> tells CHOTU which LLM backend to use.
Only the <b>active profile (★)</b> is used when sending messages.</p>

<h4>LM Studio &nbsp;—&nbsp; local inference</h4>
<ul>
  <li>Download and install from <a href="https://lmstudio.ai">lmstudio.ai</a></li>
  <li>Load a model and start the local server (default port <b>1234</b>)</li>
  <li><b>API Base URL:</b> <code>http://localhost:1234/v1</code></li>
  <li><b>Agent Model:</b> the identifier shown in LM Studio, e.g.&nbsp;<code>lfm2.5-1.2b</code></li>
  <li><b>Fallback:</b> a secondary model used if the primary fails (optional)</li>
  <li>Code Gen and Summarization models default to the Agent model if left blank</li>
</ul>

<h4>Ollama &nbsp;—&nbsp; local inference</h4>
<ul>
  <li>Install from <a href="https://ollama.com">ollama.com</a></li>
  <li>Pull a model: <code>ollama pull llama3.2</code></li>
  <li><b>API Base URL:</b> <code>http://localhost:11434/v1</code></li>
  <li><b>Agent Model:</b> e.g.&nbsp;<code>llama3.2</code>, <code>mistral</code>, <code>phi4</code></li>
</ul>

<h4>OpenRouter &nbsp;—&nbsp; cloud models</h4>
<ul>
  <li>Sign up at <a href="https://openrouter.ai">openrouter.ai</a> and create an API key</li>
  <li><b>API Key:</b> starts with <code>sk-or-v1-…</code></li>
  <li><b>Agent Model:</b> e.g.&nbsp;<code>openai/gpt-4o-mini</code>,
      <code>anthropic/claude-3-haiku</code>, <code>google/gemini-flash-1.5</code></li>
  <li>Browse all models at <a href="https://openrouter.ai/models">openrouter.ai/models</a></li>
</ul>

<h4>Advanced Mode</h4>
<p>Assign a <b>different provider and model</b> to each LLM role independently —
useful for mixing a cheap model for summarization with a smarter one for the agent.</p>
"""

_HELP_TOOLS = """
<h4>Tool Settings</h4>
<p>Each tool has a <b>default</b> (what is used when the agent does not specify) and a
<b>limit</b> (hard cap regardless of what the agent requests).</p>

<h4>Slides</h4>
<ul>
  <li><b>Min / Max slides:</b> controls how many slides the LLM targets when generating a deck</li>
  <li><b>Image dimensions:</b> width × height in pixels for image-format exports (e.g.&nbsp;<code>1280 × 720</code>)</li>
  <li><b>LLM role override:</b> pick which model role structures the slide content;
      leave on default to use the normal summarization chain</li>
</ul>

<h4>Web Search &amp; News Search &nbsp;(DuckDuckGo)</h4>
<ul>
  <li><b>Default results:</b> how many results the agent fetches when it does not specify —
      lower values are faster; higher values give broader coverage</li>
  <li><b>Max results limit:</b> ceiling the agent cannot exceed even if it requests more</li>
  <li>No API key required — DuckDuckGo is used directly</li>
</ul>

<h4>arXiv</h4>
<ul>
  <li>Searches the <a href="https://arxiv.org">arxiv.org</a> preprint server</li>
  <li>No API key needed</li>
  <li>Tune default and max result counts to control context size</li>
</ul>

<h4>YouTube Transcript</h4>
<ul>
  <li>Fetches captions/transcripts from YouTube videos</li>
  <li><b>Default / Max videos:</b> how many videos are processed per request</li>
  <li><b>Manual transcripts only:</b> skip auto-generated captions — useful when
      auto-captions are noisy or inaccurate</li>
  <li>No API key required</li>
</ul>
"""

_HELP_GENERAL = """
<h4>General Settings</h4>

<h4>Documents save path</h4>
<p>Where CHOTU saves output files (transcripts, slides, exported text, etc.).</p>
<ul>
  <li>Default: <code>~/Documents/tinyAgent</code></li>
  <li>Each workspace gets its own sub-folder; sessions are nested inside</li>
  <li>Click <b>Browse…</b> to pick a folder, then <b>Apply</b> to save</li>
</ul>

<h4>Max searches per query</h4>
<p>Caps the total number of web + wiki searches the agent may plan for a single query.</p>
<ul>
  <li>Prevents runaway search loops on models that over-plan</li>
  <li>Set to <code>0</code> for no limit</li>
  <li>Recommended starting value: <code>8</code></li>
</ul>

<h4>Theme</h4>
<ul>
  <li><b>Auto:</b> follows the Windows system colour scheme — updates live when you
      change it in Windows Settings → Personalisation → Colours</li>
  <li><b>Dark:</b> always uses the dark palette regardless of system setting</li>
  <li><b>Light:</b> always uses the light palette</li>
</ul>
"""


class SettingsDialog(QDialog):
    """
    Unified settings dialog with three tabs:
      0 — Connections  (profile CRUD)
      1 — Tools        (per-tool defaults & limits)
      2 — General      (save path, search cap, theme)
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        initial_tab: int = 0,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumSize(620, 560)
        self.setModal(True)
        self._build_ui()
        self._refresh()
        self._load_tools()
        self._load_general_settings()
        self._tabs.setCurrentIndex(initial_tab)

    # ── shared widget helpers ─────────────────────────────────────────

    def _section(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet(
            f"color: {theme.ACCENT_HOVER}; font-size: 12px; font-weight: bold;"
        )
        return lbl

    def _hint(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        return lbl

    def _spin(self, lo: int, hi: int, default: int, tooltip: str = "") -> QSpinBox:
        sb = QSpinBox()
        sb.setRange(lo, hi)
        sb.setValue(default)
        sb.setFixedWidth(80)
        if tooltip:
            sb.setToolTip(tooltip)
        return sb

    @staticmethod
    def _q_btn(help_html: str, help_title: str, parent: "SettingsDialog") -> QPushButton:
        btn = QPushButton("?")
        btn.setFixedSize(26, 26)
        btn.setToolTip("Show setup guide")
        btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {theme.ACCENT_HOVER}; "
            f"border: 1px solid {theme.BORDER_COLOR}; border-radius: 13px; "
            f"font-size: 12px; font-weight: bold; padding: 0; }}"
            f"QPushButton:hover {{ background: {theme.BG_LIGHT}; "
            f"border-color: {theme.ACCENT_HOVER}; }}"
        )
        btn.clicked.connect(lambda: _HelpDialog(help_title, help_html, parent).exec())
        return btn

    def _tab_header(
        self,
        title: str,
        subtitle: str,
        help_html: str,
        help_title: str,
    ) -> QWidget:
        """Returns a header bar widget: bold title · muted subtitle · ? button."""
        w = QWidget()
        w.setStyleSheet(
            f"QWidget {{ background: {theme.BG_MEDIUM}; border-radius: 10px; }}"
        )
        row = QHBoxLayout(w)
        row.setContentsMargins(14, 10, 10, 10)
        row.setSpacing(10)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        t = QLabel(title)
        t.setStyleSheet(
            f"color: {theme.TEXT_PRIMARY}; font-size: 14px; font-weight: 700; background: transparent;"
        )
        text_col.addWidget(t)
        s = QLabel(subtitle)
        s.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 11px; background: transparent;"
        )
        text_col.addWidget(s)
        row.addLayout(text_col, 1)
        row.addWidget(self._q_btn(help_html, help_title, self))
        return w

    # ── overall layout ────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._tabs = QTabWidget()
        self._tabs.setDocumentMode(True)
        self._tabs.addTab(self._build_connections_tab(), "  Connections  ")
        self._tabs.addTab(self._build_tools_tab(),       "  Tools  ")
        self._tabs.addTab(self._build_general_tab(),     "  General  ")
        root.addWidget(self._tabs, 1)

        foot = QWidget()
        foot.setStyleSheet(
            f"background: {theme.BG_MEDIUM}; border-top: 1px solid {theme.BORDER_COLOR};"
        )
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(16, 8, 16, 8)
        fl.addStretch()
        close_btn = QPushButton("Close")
        close_btn.setFixedWidth(90)
        close_btn.clicked.connect(self.accept)
        fl.addWidget(close_btn)
        root.addWidget(foot)

    # ══════════════════════════════════════════════════════════════════
    # TAB 0 — Connections
    # ══════════════════════════════════════════════════════════════════

    def _build_connections_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        layout.addWidget(self._tab_header(
            "Connection Profiles",
            "Create profiles for LM Studio, Ollama, or OpenRouter. "
            "Only the active profile (★) is used when sending messages.",
            _HELP_CONNECTIONS, "Connection Profiles — Setup Guide",
        ))

        self._profile_list = QListWidget()
        self._profile_list.setMinimumHeight(160)
        layout.addWidget(self._profile_list, 1)

        btn_row = QHBoxLayout()
        self._new_btn      = QPushButton("New Profile")
        self._edit_btn     = QPushButton("Edit")
        self._activate_btn = QPushButton("Set Active")
        self._delete_btn   = QPushButton("Delete")
        for btn in (self._edit_btn, self._activate_btn, self._delete_btn):
            btn.setObjectName("flat_btn")
        self._new_btn.clicked.connect(self._new_profile)
        self._edit_btn.clicked.connect(self._edit_profile)
        self._activate_btn.clicked.connect(self._set_active)
        self._delete_btn.clicked.connect(self._delete_profile)
        for btn in (self._new_btn, self._edit_btn, self._activate_btn, self._delete_btn):
            btn_row.addWidget(btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        self._active_label = QLabel()
        self._active_label.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 11px;"
        )
        layout.addWidget(self._active_label)
        return tab

    # ══════════════════════════════════════════════════════════════════
    # TAB 1 — Tools
    # ══════════════════════════════════════════════════════════════════

    def _build_tools_tab(self) -> QWidget:
        tab = QWidget()
        outer = QVBoxLayout(tab)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)

        outer.addWidget(self._tab_header(
            "Tool Settings",
            "Configure default values and hard limits for each tool.",
            _HELP_TOOLS, "Tool Settings — Guide",
        ))

        inner_tabs = QTabWidget()
        inner_tabs.addTab(self._build_slides_tab(),  "Slides")
        inner_tabs.addTab(self._build_search_tab(),  "Web & News")
        inner_tabs.addTab(self._build_arxiv_tab(),   "arXiv")
        inner_tabs.addTab(self._build_youtube_tab(), "YouTube")
        outer.addWidget(inner_tabs, 1)

        save_row = QHBoxLayout()
        save_row.addStretch()
        save_btn = QPushButton("Save tool settings")
        save_btn.clicked.connect(self._save_tools)
        save_row.addWidget(save_btn)
        outer.addLayout(save_row)
        return tab

    def _build_slides_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(10)
        form.setContentsMargins(14, 14, 14, 14)
        form.setLabelAlignment(Qt.AlignRight)

        self._slide_min   = self._spin(1, 30, 5)
        self._slide_max   = self._spin(1, 60, 10)
        self._slide_img_w = self._spin(320, 3840, 1280)
        self._slide_img_h = self._spin(240, 2160, 720)

        self._slide_role = QComboBox()
        for label, key in [
            ("(default — summarization chain)", ""),
            ("Agent",                  "agent"),
            ("Agent Fallback",         "agent_fallback"),
            ("Code Gen",               "code"),
            ("Code Gen Fallback",      "code_fallback"),
            ("Summarization",          "summarization"),
            ("Summarization Fallback", "summarization_fallback"),
        ]:
            self._slide_role.addItem(label, key)
        self._slide_role.setToolTip(
            "Which model role structures the slides. Default uses the summarization chain."
        )

        form.addRow("Min slides:", self._slide_min)
        form.addRow("Max slides:", self._slide_max)

        dim_row = QHBoxLayout()
        dim_row.setSpacing(6)
        dim_row.addWidget(self._slide_img_w)
        dim_row.addWidget(QLabel("×"))
        dim_row.addWidget(self._slide_img_h)
        dim_row.addWidget(self._hint("px — image output only"))
        dim_row.addStretch()
        form.addRow("Image size:", dim_row)
        form.addRow("LLM role:", self._slide_role)
        return w

    def _build_search_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setSpacing(12)
        layout.setContentsMargins(14, 14, 14, 14)

        layout.addWidget(self._section("Web Search  (DuckDuckGo)"))
        web_form = QFormLayout()
        web_form.setSpacing(8)
        web_form.setLabelAlignment(Qt.AlignRight)
        self._web_default = self._spin(1, 20, 4, "Default results when the agent does not specify.")
        self._web_limit   = self._spin(1, 50, 10, "Hard cap regardless of what the agent requests.")
        web_form.addRow("Default results:", self._web_default)
        web_form.addRow("Max limit:", self._web_limit)
        layout.addLayout(web_form)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        layout.addWidget(sep)

        layout.addWidget(self._section("News Search  (DuckDuckGo)"))
        news_form = QFormLayout()
        news_form.setSpacing(8)
        news_form.setLabelAlignment(Qt.AlignRight)
        self._news_default = self._spin(1, 30, 8,  "Default results when the agent does not specify.")
        self._news_limit   = self._spin(1, 50, 15, "Hard cap regardless of what the agent requests.")
        news_form.addRow("Default results:", self._news_default)
        news_form.addRow("Max limit:", self._news_limit)
        layout.addLayout(news_form)
        layout.addStretch()
        return w

    def _build_arxiv_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(10)
        form.setContentsMargins(14, 14, 14, 14)
        form.setLabelAlignment(Qt.AlignRight)

        self._arxiv_default = self._spin(1, 20, 5,  "Default papers when the agent does not specify.")
        self._arxiv_limit   = self._spin(1, 50, 15, "Hard cap regardless of what the agent requests.")
        form.addRow("Default results:", self._arxiv_default)
        form.addRow("Max limit:", self._arxiv_limit)
        form.addRow("", self._hint("arXiv retrieval does not use an LLM — no model picker needed."))
        return w

    def _build_youtube_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(10)
        form.setContentsMargins(14, 14, 14, 14)
        form.setLabelAlignment(Qt.AlignRight)

        self._yt_default   = self._spin(1, 10, 3,  "Default videos when the agent does not specify.")
        self._yt_limit     = self._spin(1, 20, 10, "Hard cap regardless of what the agent requests.")
        self._yt_skip_auto = QCheckBox("Manual transcripts only")
        self._yt_skip_auto.setToolTip(
            "Skip auto-generated captions; report videos without manual transcripts as unavailable."
        )
        form.addRow("Default videos:", self._yt_default)
        form.addRow("Max limit:", self._yt_limit)
        form.addRow("", self._yt_skip_auto)
        form.addRow("", self._hint("No API key required — transcripts are fetched directly from YouTube."))
        return w

    # ══════════════════════════════════════════════════════════════════
    # TAB 2 — General
    # ══════════════════════════════════════════════════════════════════

    def _build_general_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(14)

        layout.addWidget(self._tab_header(
            "General Settings",
            "Save location, search caps, and visual theme.",
            _HELP_GENERAL, "General Settings — Guide",
        ))

        # ── Save location ─────────────────────────────────────────────
        save_card = QFrame()
        save_card.setObjectName("home_card")
        save_cl = QVBoxLayout(save_card)
        save_cl.setContentsMargins(14, 12, 14, 12)
        save_cl.setSpacing(8)
        save_cl.addWidget(self._section("Documents save path"))
        save_row = QHBoxLayout()
        self._save_loc_edit = QLineEdit()
        self._save_loc_edit.setPlaceholderText("~/Documents/tinyAgent")
        save_row.addWidget(self._save_loc_edit, 1)
        browse_btn = QPushButton("Browse…")
        browse_btn.setObjectName("flat_btn")
        browse_btn.setFixedHeight(30)
        browse_btn.clicked.connect(self._browse_save_location)
        save_row.addWidget(browse_btn)
        save_apply_btn = QPushButton("Apply")
        save_apply_btn.setObjectName("flat_btn")
        save_apply_btn.setFixedHeight(30)
        save_apply_btn.clicked.connect(self._apply_save_location)
        save_row.addWidget(save_apply_btn)
        save_cl.addLayout(save_row)
        layout.addWidget(save_card)

        # ── Max searches ──────────────────────────────────────────────
        search_card = QFrame()
        search_card.setObjectName("home_card")
        sc_l = QVBoxLayout(search_card)
        sc_l.setContentsMargins(14, 12, 14, 12)
        sc_l.setSpacing(8)
        sc_l.addWidget(self._section("Max searches per query"))
        srch_row = QHBoxLayout()
        self._max_searches_edit = QLineEdit()
        self._max_searches_edit.setPlaceholderText("8")
        self._max_searches_edit.setFixedWidth(70)
        self._max_searches_edit.setToolTip(
            "Maximum combined web + wiki searches per query (0 = unlimited)."
        )
        srch_row.addWidget(self._max_searches_edit)
        srch_row.addWidget(self._hint("web + wiki combined  ·  0 = unlimited"))
        srch_row.addStretch()
        srch_apply = QPushButton("Apply")
        srch_apply.setObjectName("flat_btn")
        srch_apply.setFixedHeight(30)
        srch_apply.clicked.connect(self._apply_max_searches)
        srch_row.addWidget(srch_apply)
        sc_l.addLayout(srch_row)
        layout.addWidget(search_card)

        # ── ReAct max steps ───────────────────────────────────────────
        react_card = QFrame()
        react_card.setObjectName("home_card")
        rc_l = QVBoxLayout(react_card)
        rc_l.setContentsMargins(14, 12, 14, 12)
        rc_l.setSpacing(8)
        rc_l.addWidget(self._section("ReAct agent — max reasoning steps"))
        react_row = QHBoxLayout()
        self._react_steps_spin = QSpinBox()
        self._react_steps_spin.setRange(1, 20)
        self._react_steps_spin.setFixedWidth(70)
        self._react_steps_spin.setToolTip(
            "Maximum Think→Act cycles per query in ReAct workspaces (1–20)."
        )
        react_row.addWidget(self._react_steps_spin)
        react_row.addWidget(self._hint("Think → Act cycles per query  ·  default 5"))
        react_row.addStretch()
        react_apply = QPushButton("Apply")
        react_apply.setObjectName("flat_btn")
        react_apply.setFixedHeight(30)
        react_apply.clicked.connect(self._apply_react_max_steps)
        react_row.addWidget(react_apply)
        rc_l.addLayout(react_row)
        layout.addWidget(react_card)

        # ── Theme ─────────────────────────────────────────────────────
        theme_card = QFrame()
        theme_card.setObjectName("home_card")
        tc_l = QVBoxLayout(theme_card)
        tc_l.setContentsMargins(14, 12, 14, 12)
        tc_l.setSpacing(8)
        tc_l.addWidget(self._section("Theme"))

        rb_row = QHBoxLayout()
        rb_row.setSpacing(16)
        self._theme_auto_rb  = QRadioButton("Auto  (follow Windows)")
        self._theme_dark_rb  = QRadioButton("Dark")
        self._theme_light_rb = QRadioButton("Light")
        self._theme_auto_rb.setToolTip("Follows Windows system colour scheme in real time")
        self._theme_dark_rb.setToolTip("Always use dark mode")
        self._theme_light_rb.setToolTip("Always use light mode")
        _grp = QButtonGroup(self)
        for rb in (self._theme_auto_rb, self._theme_dark_rb, self._theme_light_rb):
            _grp.addButton(rb)
            rb_row.addWidget(rb)
        rb_row.addStretch()
        self._theme_auto_rb.toggled.connect(lambda on: on and self._apply_theme_mode("auto"))
        self._theme_dark_rb.toggled.connect(lambda on: on and self._apply_theme_mode("dark"))
        self._theme_light_rb.toggled.connect(lambda on: on and self._apply_theme_mode("light"))
        tc_l.addLayout(rb_row)
        layout.addWidget(theme_card)

        layout.addStretch()
        return tab

    # ══════════════════════════════════════════════════════════════════
    # Connections logic
    # ══════════════════════════════════════════════════════════════════

    def _refresh(self) -> None:
        self._profile_list.clear()
        _PROV = {"lm_studio": "LM Studio", "openrouter": "OpenRouter",
                 "ollama": "Ollama", "advanced": "Advanced"}
        for p in db.list_profiles():
            star = "★  " if p["is_active"] else "      "
            prov = _PROV.get(p["provider"], p["provider"])
            item = QListWidgetItem(f"{star}{p['name']}  [{prov}]")
            item.setData(Qt.UserRole, p)
            if p["is_active"]:
                item.setForeground(QColor(theme.ACCENT_HOVER))
            self._profile_list.addItem(item)

        active = db.get_active_profile()
        if active:
            prov = _PROV.get(active["provider"], active["provider"])
            self._active_label.setText(f"Active: {active['name']}  [{prov}]")
        else:
            self._active_label.setText(
                "No active profile — messages will use fallback env-var settings."
            )

    def _selected(self) -> dict | None:
        item = self._profile_list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _new_profile(self) -> None:
        dlg = ProfileEditDialog(self)
        if dlg.exec() == QDialog.Accepted:
            data = dlg.result_data()
            db.create_profile(
                data["name"], data["provider"], data["settings"],
                make_active=len(db.list_profiles()) == 0,
            )
            self._refresh()

    def _edit_profile(self) -> None:
        profile = self._selected()
        if not profile:
            return
        dlg = ProfileEditDialog(self, profile=profile)
        if dlg.exec() == QDialog.Accepted:
            data = dlg.result_data()
            db.update_profile(profile["id"], data["name"], data["provider"], data["settings"])
            self._refresh()

    def _set_active(self) -> None:
        profile = self._selected()
        if profile:
            db.set_active_profile(profile["id"])
            self._refresh()

    def _delete_profile(self) -> None:
        profile = self._selected()
        if not profile:
            return
        reply = QMessageBox.question(
            self, "Delete Profile",
            f"Delete profile '{profile['name']}'?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            db.delete_profile(profile["id"])
            self._refresh()

    # ══════════════════════════════════════════════════════════════════
    # Tools logic
    # ══════════════════════════════════════════════════════════════════

    def _load_tools(self) -> None:
        ts = get_tool_settings()

        s = ts.get("slides", {})
        self._slide_min.setValue(int(s.get("min_slides", 5)))
        self._slide_max.setValue(int(s.get("max_slides", 10)))
        self._slide_img_w.setValue(int(s.get("img_width", 1280)))
        self._slide_img_h.setValue(int(s.get("img_height", 720)))
        saved_role = str(s.get("model_override", "") or "")
        for i in range(self._slide_role.count()):
            if self._slide_role.itemData(i) == saved_role:
                self._slide_role.setCurrentIndex(i)
                break

        w = ts.get("web_search", {})
        self._web_default.setValue(int(w.get("default_max_results", 4)))
        self._web_limit.setValue(int(w.get("max_results_limit", 10)))

        n = ts.get("news_search", {})
        self._news_default.setValue(int(n.get("default_max_results", 8)))
        self._news_limit.setValue(int(n.get("max_results_limit", 15)))

        a = ts.get("arxiv", {})
        self._arxiv_default.setValue(int(a.get("default_max_results", 5)))
        self._arxiv_limit.setValue(int(a.get("max_results_limit", 15)))

        yt = ts.get("youtube_transcript", {})
        self._yt_default.setValue(int(yt.get("default_max_videos", 3)))
        self._yt_limit.setValue(int(yt.get("max_videos_limit", 10)))
        self._yt_skip_auto.setChecked(bool(yt.get("skip_auto_generated", False)))

    def _save_tools(self) -> None:
        if self._slide_min.value() > self._slide_max.value():
            QMessageBox.warning(self, "Invalid values",
                "Slides: min slides cannot exceed max slides.")
            return
        for name, dflt, lim in [
            ("Web Search",  self._web_default,  self._web_limit),
            ("News Search", self._news_default, self._news_limit),
            ("arXiv",       self._arxiv_default, self._arxiv_limit),
            ("YouTube",     self._yt_default,   self._yt_limit),
        ]:
            if dflt.value() > lim.value():
                QMessageBox.warning(self, "Invalid values",
                    f"{name}: default cannot exceed the max limit.")
                return

        save_tool_settings({
            "slides": {
                "min_slides":     self._slide_min.value(),
                "max_slides":     self._slide_max.value(),
                "img_width":      self._slide_img_w.value(),
                "img_height":     self._slide_img_h.value(),
                "model_override": self._slide_role.currentData() or "",
            },
            "web_search": {
                "default_max_results": self._web_default.value(),
                "max_results_limit":   self._web_limit.value(),
            },
            "news_search": {
                "default_max_results": self._news_default.value(),
                "max_results_limit":   self._news_limit.value(),
            },
            "arxiv": {
                "default_max_results": self._arxiv_default.value(),
                "max_results_limit":   self._arxiv_limit.value(),
            },
            "youtube_transcript": {
                "default_max_videos":  self._yt_default.value(),
                "max_videos_limit":    self._yt_limit.value(),
                "skip_auto_generated": self._yt_skip_auto.isChecked(),
            },
        })
        QMessageBox.information(self, "Saved", "Tool settings saved.")

    # ══════════════════════════════════════════════════════════════════
    # General logic
    # ══════════════════════════════════════════════════════════════════

    def _load_general_settings(self) -> None:
        self._save_loc_edit.setText(str(get_save_dir()))
        self._max_searches_edit.setText(str(get_max_batch_searches()))
        self._react_steps_spin.setValue(get_react_max_steps())
        mode = get_theme_mode()
        if mode == "auto":
            self._theme_auto_rb.setChecked(True)
        elif mode == "light":
            self._theme_light_rb.setChecked(True)
        else:
            self._theme_dark_rb.setChecked(True)

    def _apply_theme_mode(self, mode: str) -> None:
        from app.core.config import set_theme_mode
        from app.ui.theme import current_is_dark
        set_theme_mode(mode)
        theme.apply_theme(current_is_dark())

    def _browse_save_location(self) -> None:
        start = str(
            Path(self._save_loc_edit.text().strip() or "~/Documents/tinyAgent").expanduser()
        )
        path = QFileDialog.getExistingDirectory(self, "Select Save Folder", start)
        if path:
            self._save_loc_edit.setText(path)

    def _apply_save_location(self) -> None:
        path = self._save_loc_edit.text().strip() or "~/Documents/tinyAgent"
        set_save_location(path)
        saved_path = str(get_save_dir())
        self._save_loc_edit.setText(saved_path)
        QMessageBox.information(self, "Saved", f"Save location updated to:\n{saved_path}")

    def _apply_max_searches(self) -> None:
        raw = self._max_searches_edit.text().strip()
        try:
            val = int(raw)
            if val < 0:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "Invalid value", "Please enter a whole number ≥ 0.")
            return
        set_max_batch_searches(val)
        self._max_searches_edit.setText(str(get_max_batch_searches()))
        label = "unlimited" if val == 0 else str(val)
        QMessageBox.information(self, "Saved", f"Max searches per query set to: {label}")

    def _apply_react_max_steps(self) -> None:
        val = self._react_steps_spin.value()
        set_react_max_steps(val)
        self._react_steps_spin.setValue(get_react_max_steps())
        QMessageBox.information(self, "Saved", f"ReAct max steps set to: {val}")


# Backward-compatibility aliases
ConnectionProfilesDialog = SettingsDialog


class ToolSettingsDialog(SettingsDialog):
    """Legacy shim — opens the Settings dialog on the Tools tab."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, initial_tab=1)


class NewWorkspaceDialog(QDialog):
    """
    Dialog for creating a new workspace.

    Fields
    ------
    • Name text input
    • Tool checkboxes (all tools from TOOL_MAP)

    The tool selection is permanent — users must fork to use different tools.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("New Workspace")
        self.setMinimumWidth(380)
        self.setModal(True)
        self._result: dict = {}
        self._build_ui()

    def _build_ui(self) -> None:
        from app.agent.tools import TOOL_MAP
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(20, 18, 20, 18)

        hdr = QLabel("New Workspace")
        hdr.setStyleSheet("font-size: 14px; font-weight: bold;")
        layout.addWidget(hdr)

        note = QLabel(
            "A workspace is a persistent context with fixed tools and multiple chats."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        layout.addWidget(note)

        form = QFormLayout()
        form.setSpacing(8)
        form.setLabelAlignment(Qt.AlignRight)
        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText(db.next_workspace_name())
        self._name_edit.setToolTip("Name for the new workspace tab")
        form.addRow("Name:", self._name_edit)
        layout.addLayout(form)

        tools_lbl = QLabel("Tools:")
        tools_lbl.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        layout.addWidget(tools_lbl)

        self._tool_checks: dict[str, QCheckBox] = {}
        for tool_name, tool in TOOL_MAP.items():
            cb = QCheckBox(tool_name)
            cb.setChecked(True)
            cb.setToolTip(getattr(tool, "description", tool_name))
            self._tool_checks[tool_name] = cb
            layout.addWidget(cb)

        notice = QLabel(
            "Tool selection is permanent for this workspace.\n"
            "To use different tools, copy a conversation to another workspace."
        )
        notice.setWordWrap(True)
        notice.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px; font-style: italic;")
        layout.addWidget(notice)

        # Workspace type
        type_lbl = QLabel("Workflow type:")
        type_lbl.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        layout.addWidget(type_lbl)

        self._type_standard_rb = QRadioButton(
            "Standard  (Plan → Execute → Summarize)"
        )
        self._type_react_rb = QRadioButton(
            "⚡ ReAct  (Think → Act → Observe loop)"
        )
        self._type_standard_rb.setToolTip(
            "Classic parallel planning graph.  The planner decides all tools upfront, "
            "runs them in parallel, then a synthesizer writes the final answer."
        )
        self._type_react_rb.setToolTip(
            "Iterative ReAct loop.  The agent reasons, picks tools, sees results, "
            "then reasons again until it has enough information to answer."
        )
        self._type_standard_rb.setChecked(True)
        _type_grp = QButtonGroup(self)
        _type_grp.addButton(self._type_standard_rb)
        _type_grp.addButton(self._type_react_rb)
        layout.addWidget(self._type_standard_rb)
        layout.addWidget(self._type_react_rb)

        # Profile picker
        profile_form = QFormLayout()
        profile_form.setSpacing(8)
        profile_form.setLabelAlignment(Qt.AlignRight)
        self._profile_combo = QComboBox()
        self._profile_combo.addItem("Use active profile (global)", "")
        _PROV_LABELS = {
            "lm_studio":  "LM Studio",
            "openrouter": "OpenRouter",
            "ollama":     "Ollama",
            "advanced":   "Advanced",
        }
        for p in db.list_profiles():
            label = _PROV_LABELS.get(p["provider"], p["provider"])
            self._profile_combo.addItem(f"{p['name']}  [{label}]", p["id"])
        self._profile_combo.setToolTip(
            "Choose which provider profile this workspace uses.\n"
            "Select 'Use active profile (global)' to follow the application default."
        )
        profile_form.addRow("Provider Profile:", self._profile_combo)
        layout.addLayout(profile_form)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        layout.addWidget(sep)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _accept(self) -> None:
        name           = self._name_edit.text().strip() or self._name_edit.placeholderText()
        tool_ids       = [k for k, cb in self._tool_checks.items() if cb.isChecked()]
        profile_id     = self._profile_combo.currentData() or None
        workspace_type = "react" if self._type_react_rb.isChecked() else "standard"
        self._result   = {
            "name":           name,
            "tool_ids":       tool_ids,
            "profile_id":     profile_id,
            "workspace_type": workspace_type,
        }
        self.accept()

    def result_data(self) -> dict:
        return self._result


# ── ForkDialog ────────────────────────────────────────────────────────────────

class ForkDialog(QDialog):
    """
    Dialog for forking the current session to another workspace.

    Shows a list of existing workspaces (with their tool sets) and an option
    to create a new workspace.  Returns the target workspace_id (or None if
    the user wants to create a new one — the caller handles that case).
    """

    def __init__(self, source_session_id: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Copy Conversation To…")
        self.setMinimumWidth(400)
        self.setModal(True)
        self._source_session_id = source_session_id
        self._result_workspace_id: str | None = None
        self._create_new: bool = False
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(20, 18, 20, 18)

        hdr = QLabel("Copy conversation to workspace")
        hdr.setStyleSheet("font-size: 14px; font-weight: bold;")
        layout.addWidget(hdr)

        note = QLabel(
            "Select a destination workspace.  The conversation history will be "
            "copied with fresh IDs.  The agent will use the destination workspace's tool set."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        layout.addWidget(note)

        self._ws_list = QListWidget()
        self._ws_list.setToolTip("Select the destination workspace for this copied conversation")
        workspaces = db.list_workspaces()
        for ws in workspaces:
            tool_str = ", ".join(ws["tool_ids"]) or "(no tools)"
            item = QListWidgetItem(f"{ws['name']}  —  [{tool_str}]")
            item.setData(Qt.UserRole, ws["id"])
            item.setToolTip(
                f"{ws['name']}\nFixed tools: {tool_str}"
            )
            self._ws_list.addItem(item)
        if self._ws_list.count():
            self._ws_list.setCurrentRow(0)
        layout.addWidget(self._ws_list)

        self._new_ws_btn = QPushButton("＋  Create new workspace…")
        self._new_ws_btn.setObjectName("flat_btn")
        self._new_ws_btn.clicked.connect(self._select_new_workspace)
        layout.addWidget(self._new_ws_btn)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        layout.addWidget(sep)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _select_new_workspace(self) -> None:
        self._create_new = True
        self._result_workspace_id = None
        self.accept()

    def _accept(self) -> None:
        item = self._ws_list.currentItem()
        if item:
            self._result_workspace_id = item.data(Qt.UserRole)
        self.accept()

    def wants_new_workspace(self) -> bool:
        return self._create_new

    def target_workspace_id(self) -> str | None:
        return self._result_workspace_id

