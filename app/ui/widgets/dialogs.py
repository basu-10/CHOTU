"""
Dialogs used by the CHOTU UI.

MetadataDialog          — compact popup showing LLM metadata for a message or step.
_RoleConfigWidget       — per-role provider+model selector (used in advanced profile mode).
ProfileEditDialog       — create or edit a single connection profile (basic or advanced mode).
ToolSettingsDialog      — configure per-tool defaults and limits (slides, search, etc.).
ConnectionProfilesDialog — manage all profiles; also houses general settings.
NewWorkspaceDialog      — create a workspace with tool selection and profile assignment.
ForkDialog              — fork a conversation to another workspace.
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
from app.core.config import is_dark_mode, load_config, save_config, get_tool_settings, save_tool_settings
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

        # Mode toggle
        mode_frame = QFrame()
        mode_row   = QHBoxLayout(mode_frame)
        mode_row.setContentsMargins(0, 0, 0, 2)
        mode_row.setSpacing(16)
        mode_lbl = QLabel("Mode:")
        mode_lbl.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 12px;")
        mode_row.addWidget(mode_lbl)
        self._radio_basic = QRadioButton("Basic")
        self._radio_basic.setChecked(True)
        self._radio_basic.setToolTip(
            "One provider for all LLM roles. Simplest setup."
        )
        self._radio_adv   = QRadioButton("Advanced")
        self._radio_adv.setToolTip(
            "Choose a different provider and model for each LLM role independently."
        )
        self._mode_group = QButtonGroup(self)
        self._mode_group.addButton(self._radio_basic, 0)
        self._mode_group.addButton(self._radio_adv,   1)
        mode_row.addWidget(self._radio_basic)
        mode_row.addWidget(self._radio_adv)
        mode_row.addStretch()
        layout.addWidget(mode_frame)

        # Outer stack: 0=basic, 1=advanced
        self._mode_stack = QStackedWidget()

        # ════════════════════════════════════════════════════════════════
        # BASIC PAGE
        # ════════════════════════════════════════════════════════════════
        basic_w = QWidget()
        basic_layout = QVBoxLayout(basic_w)
        basic_layout.setContentsMargins(0, 0, 0, 0)
        basic_layout.setSpacing(8)

        prov_lbl = QLabel("Provider:")
        prov_lbl.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 12px;")
        basic_layout.addWidget(prov_lbl)

        prov_frame = QFrame()
        prov_row   = QHBoxLayout(prov_frame)
        prov_row.setContentsMargins(0, 0, 0, 4)
        prov_row.setSpacing(20)
        self._radio_lms    = QRadioButton("LM Studio")
        self._radio_lms.setChecked(True)
        self._radio_or     = QRadioButton("OpenRouter")
        self._radio_ollama = QRadioButton("Ollama")
        self._prov_group = QButtonGroup(self)
        self._prov_group.addButton(self._radio_lms,    0)
        self._prov_group.addButton(self._radio_or,     1)
        self._prov_group.addButton(self._radio_ollama, 2)
        prov_row.addWidget(self._radio_lms)
        prov_row.addWidget(self._radio_or)
        prov_row.addWidget(self._radio_ollama)
        prov_row.addStretch()
        basic_layout.addWidget(prov_frame)

        self._stack = QStackedWidget()

        # Page 0 — LM Studio
        lms_w    = QWidget()
        lms_form = QFormLayout(lms_w)
        lms_form.setSpacing(8)
        lms_form.setLabelAlignment(Qt.AlignRight)
        lms_form.setContentsMargins(0, 0, 0, 0)
        self._lms_url            = QLineEdit()
        self._lms_url.setPlaceholderText("http://localhost:1234/v1")
        self._lms_model          = QLineEdit()
        self._lms_model.setPlaceholderText("e.g. lfm2.5-1.2b")
        self._lms_model_fallback = QLineEdit()
        self._lms_model_fallback.setPlaceholderText("fallback if agent model fails (optional)")
        self._lms_code_model     = QLineEdit()
        self._lms_code_model.setPlaceholderText("optional — defaults to agent model")
        self._lms_code_fallback  = QLineEdit()
        self._lms_code_fallback.setPlaceholderText("fallback if code gen model fails (optional)")
        self._lms_sum_model      = QLineEdit()
        self._lms_sum_model.setPlaceholderText("optional — defaults to agent model")
        self._lms_sum_fallback   = QLineEdit()
        self._lms_sum_fallback.setPlaceholderText("fallback if summarization model fails (optional)")
        lms_form.addRow("API Base URL:",               self._lms_url)
        lms_form.addRow("Agent Model:",                self._lms_model)
        lms_form.addRow("Agent Fallback Model:",       self._lms_model_fallback)
        lms_form.addRow("Code Gen Model:",             self._lms_code_model)
        lms_form.addRow("Code Gen Fallback:",          self._lms_code_fallback)
        lms_form.addRow("Summarization Model:",        self._lms_sum_model)
        lms_form.addRow("Summarization Fallback:",     self._lms_sum_fallback)
        self._stack.addWidget(lms_w)

        # Page 1 — OpenRouter
        or_w    = QWidget()
        or_form = QFormLayout(or_w)
        or_form.setSpacing(8)
        or_form.setLabelAlignment(Qt.AlignRight)
        or_form.setContentsMargins(0, 0, 0, 0)
        self._or_key              = QLineEdit()
        self._or_key.setPlaceholderText("sk-or-...")
        self._or_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._or_agent_model      = QLineEdit()
        self._or_agent_model.setPlaceholderText("e.g. openai/gpt-4o-mini")
        self._or_agent_fallback   = QLineEdit()
        self._or_agent_fallback.setPlaceholderText("fallback if agent model fails (optional)")
        self._or_code_model       = QLineEdit()
        self._or_code_model.setPlaceholderText("e.g. anthropic/claude-3-5-sonnet (optional)")
        self._or_code_fallback    = QLineEdit()
        self._or_code_fallback.setPlaceholderText("fallback if code gen model fails (optional)")
        self._or_sum_model        = QLineEdit()
        self._or_sum_model.setPlaceholderText("e.g. google/gemini-flash-1.5 (optional)")
        self._or_sum_fallback     = QLineEdit()
        self._or_sum_fallback.setPlaceholderText("fallback if summarization model fails (optional)")
        self._or_chat_model       = QLineEdit()
        self._or_chat_model.setPlaceholderText("e.g. meta-llama/llama-3-8b-instruct (optional)")
        or_form.addRow("API Key:",                    self._or_key)
        or_form.addRow("Agent Model:",                self._or_agent_model)
        or_form.addRow("Agent Fallback Model:",       self._or_agent_fallback)
        or_form.addRow("Code Gen Model:",             self._or_code_model)
        or_form.addRow("Code Gen Fallback:",          self._or_code_fallback)
        or_form.addRow("Summarization Model:",        self._or_sum_model)
        or_form.addRow("Summarization Fallback:",     self._or_sum_fallback)
        or_form.addRow("General Chat Model:",         self._or_chat_model)
        self._stack.addWidget(or_w)

        # Page 2 — Ollama
        oll_w    = QWidget()
        oll_form = QFormLayout(oll_w)
        oll_form.setSpacing(8)
        oll_form.setLabelAlignment(Qt.AlignRight)
        oll_form.setContentsMargins(0, 0, 0, 0)
        self._oll_url            = QLineEdit()
        self._oll_url.setPlaceholderText("http://localhost:11434/v1")
        self._oll_model          = QLineEdit()
        self._oll_model.setPlaceholderText("e.g. llama3.2")
        self._oll_model_fallback = QLineEdit()
        self._oll_model_fallback.setPlaceholderText("fallback if agent model fails (optional)")
        self._oll_code_model     = QLineEdit()
        self._oll_code_model.setPlaceholderText("optional — defaults to agent model")
        self._oll_code_fallback  = QLineEdit()
        self._oll_code_fallback.setPlaceholderText("fallback if code gen model fails (optional)")
        self._oll_sum_model      = QLineEdit()
        self._oll_sum_model.setPlaceholderText("optional — defaults to agent model")
        self._oll_sum_fallback   = QLineEdit()
        self._oll_sum_fallback.setPlaceholderText("fallback if summarization model fails (optional)")
        oll_form.addRow("API Base URL:",               self._oll_url)
        oll_form.addRow("Agent Model:",                self._oll_model)
        oll_form.addRow("Agent Fallback Model:",       self._oll_model_fallback)
        oll_form.addRow("Code Gen Model:",             self._oll_code_model)
        oll_form.addRow("Code Gen Fallback:",          self._oll_code_fallback)
        oll_form.addRow("Summarization Model:",        self._oll_sum_model)
        oll_form.addRow("Summarization Fallback:",     self._oll_sum_fallback)
        self._stack.addWidget(oll_w)

        basic_layout.addWidget(self._stack)
        self._prov_group.idToggled.connect(
            lambda idx, checked: self._stack.setCurrentIndex(idx) if checked else None
        )
        self._mode_stack.addWidget(basic_w)

        # ════════════════════════════════════════════════════════════════
        # ADVANCED PAGE — per-role provider+model
        # ════════════════════════════════════════════════════════════════
        adv_outer = QWidget()
        adv_layout = QVBoxLayout(adv_outer)
        adv_layout.setContentsMargins(0, 0, 0, 0)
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

        # Divider + column headers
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

        # Four role rows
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
        self._mode_stack.addWidget(adv_outer)

        layout.addWidget(self._mode_stack)

        self._mode_group.idToggled.connect(
            lambda idx, checked: self._mode_stack.setCurrentIndex(idx) if checked else None
        )

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        layout.addWidget(sep)

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._save)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _populate(self, profile: dict) -> None:
        self._name_edit.setText(profile.get("name", ""))
        settings = profile.get("settings", {})
        provider = profile.get("provider", "lm_studio")

        if provider == "advanced":
            self._radio_adv.setChecked(True)
            self._mode_stack.setCurrentIndex(1)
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

        self._radio_basic.setChecked(True)
        self._mode_stack.setCurrentIndex(0)
        if provider == "openrouter":
            self._radio_or.setChecked(True)
            self._stack.setCurrentIndex(1)
            self._or_key.setText(settings.get("api_key",                      ""))
            self._or_agent_model.setText(settings.get("agent_model",           ""))
            self._or_agent_fallback.setText(settings.get("agent_model_fallback", ""))
            self._or_code_model.setText(settings.get("code_model",             ""))
            self._or_code_fallback.setText(settings.get("code_model_fallback", ""))
            self._or_sum_model.setText(settings.get("summarization_model",     ""))
            self._or_sum_fallback.setText(settings.get("summarization_model_fallback", ""))
            self._or_chat_model.setText(settings.get("chat_model",             ""))
        elif provider == "ollama":
            self._radio_ollama.setChecked(True)
            self._stack.setCurrentIndex(2)
            self._oll_url.setText(settings.get("api_base",                     ""))
            self._oll_model.setText(settings.get("model",                      ""))
            self._oll_model_fallback.setText(settings.get("model_fallback",    ""))
            self._oll_code_model.setText(settings.get("code_model",            ""))
            self._oll_code_fallback.setText(settings.get("code_model_fallback", ""))
            self._oll_sum_model.setText(settings.get("summarization_model",    ""))
            self._oll_sum_fallback.setText(settings.get("summarization_model_fallback", ""))
        else:
            self._radio_lms.setChecked(True)
            self._stack.setCurrentIndex(0)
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

        if self._radio_adv.isChecked():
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
        elif self._radio_or.isChecked():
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
        elif self._radio_ollama.isChecked():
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


# ── ToolSettingsDialog ────────────────────────────────────────────────────────

class ToolSettingsDialog(QDialog):
    """Configure per-tool defaults and limits (slides, search tools, YouTube)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tool Settings")
        self.setMinimumSize(520, 540)
        self.setModal(True)
        self._build_ui()
        self._load()

    # ── helpers ───────────────────────────────────────────────────────────────

    def _section_label(self, text: str) -> QLabel:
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

    # ── UI construction ───────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(18, 16, 18, 16)

        hdr = QLabel("Tool Settings")
        hdr.setStyleSheet("font-size: 14px; font-weight: bold;")
        layout.addWidget(hdr)

        hint = self._hint(
            "Configure default values and limits for each tool. "
            "Defaults are used when the agent does not specify a value. "
            "Limits cap whatever the agent requests."
        )
        layout.addWidget(hint)

        tabs = QTabWidget()
        layout.addWidget(tabs, 1)

        tabs.addTab(self._build_slides_tab(),   "Slides")
        tabs.addTab(self._build_search_tab(),   "Web / News")
        tabs.addTab(self._build_arxiv_tab(),    "arXiv")
        tabs.addTab(self._build_youtube_tab(),  "YouTube")

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        layout.addWidget(sep)

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._save)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    # ── Tab: Slides ───────────────────────────────────────────────────────────

    def _build_slides_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(10)
        form.setContentsMargins(12, 12, 12, 12)
        form.setLabelAlignment(Qt.AlignRight)

        self._slide_min = self._spin(1, 30, 5, "Minimum number of slides the LLM should produce.")
        self._slide_max = self._spin(1, 50, 10, "Maximum number of slides the LLM should produce.")
        self._slide_img_w = self._spin(640, 3840, 1280, "Image width in pixels (images format only).")
        self._slide_img_h = self._spin(360, 2160, 720, "Image height in pixels (images format only).")
        self._slide_img_w.setFixedWidth(90)
        self._slide_img_h.setFixedWidth(90)
        self._slide_model = QLineEdit()
        self._slide_model.setPlaceholderText("leave blank to use the summarization model chain")
        self._slide_model.setToolTip(
            "Override the model used to structure slides. "
            "Uses the active profile's provider. "
            "Leave blank to fall back to the normal summarization model chain."
        )

        form.addRow("Min slides:", self._slide_min)
        form.addRow("Max slides:", self._slide_max)

        dim_row = QHBoxLayout()
        dim_row.setSpacing(6)
        dim_row.addWidget(self._slide_img_w)
        dim_row.addWidget(QLabel("×"))
        dim_row.addWidget(self._slide_img_h)
        dim_row.addWidget(self._hint("px  (image output only)"))
        dim_row.addStretch()
        form.addRow("Image dimensions:", dim_row)

        form.addRow("Model override:", self._slide_model)
        form.addRow("", self._hint(
            "Min/max control how many slides the LLM aims to produce. "
            "Image dimensions only affect the 'images' format."
        ))
        return w

    # ── Tab: Web / News ───────────────────────────────────────────────────────

    def _build_search_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setSpacing(12)
        layout.setContentsMargins(12, 12, 12, 12)

        layout.addWidget(self._section_label("Web Search  (DuckDuckGo)"))
        web_form = QFormLayout()
        web_form.setSpacing(8)
        web_form.setLabelAlignment(Qt.AlignRight)
        self._web_default = self._spin(1, 20, 4, "Default results when the agent doesn't specify.")
        self._web_limit   = self._spin(1, 50, 10, "Hard cap regardless of what the agent requests.")
        web_form.addRow("Default results:", self._web_default)
        web_form.addRow("Max results limit:", self._web_limit)
        layout.addLayout(web_form)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        layout.addWidget(sep)

        layout.addWidget(self._section_label("News Search  (DuckDuckGo)"))
        news_form = QFormLayout()
        news_form.setSpacing(8)
        news_form.setLabelAlignment(Qt.AlignRight)
        self._news_default = self._spin(1, 30, 8, "Default results when the agent doesn't specify.")
        self._news_limit   = self._spin(1, 50, 15, "Hard cap regardless of what the agent requests.")
        news_form.addRow("Default results:", self._news_default)
        news_form.addRow("Max results limit:", self._news_limit)
        layout.addLayout(news_form)

        layout.addStretch()
        return w

    # ── Tab: arXiv ────────────────────────────────────────────────────────────

    def _build_arxiv_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(10)
        form.setContentsMargins(12, 12, 12, 12)
        form.setLabelAlignment(Qt.AlignRight)

        self._arxiv_default = self._spin(1, 20, 5, "Default papers when the agent doesn't specify.")
        self._arxiv_limit   = self._spin(1, 50, 15, "Hard cap regardless of what the agent requests.")
        form.addRow("Default results:", self._arxiv_default)
        form.addRow("Max results limit:", self._arxiv_limit)
        form.addRow("", self._hint("arXiv does not use a model for retrieval — no model picker needed."))
        return w

    # ── Tab: YouTube ──────────────────────────────────────────────────────────

    def _build_youtube_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(10)
        form.setContentsMargins(12, 12, 12, 12)
        form.setLabelAlignment(Qt.AlignRight)

        self._yt_default = self._spin(1, 10, 3, "Default videos when the agent doesn't specify.")
        self._yt_limit   = self._spin(1, 20, 10, "Hard cap regardless of what the agent requests.")
        self._yt_skip_auto = QCheckBox("Only use manually submitted transcripts")
        self._yt_skip_auto.setToolTip(
            "When enabled, auto-generated captions are skipped entirely. "
            "Videos without manual transcripts will be reported as unavailable."
        )
        form.addRow("Default videos:", self._yt_default)
        form.addRow("Max videos limit:", self._yt_limit)
        form.addRow("", self._yt_skip_auto)
        form.addRow("", self._hint(
            "YouTube does not use a model for transcript retrieval — no model picker needed."
        ))
        return w

    # ── Load / Save ───────────────────────────────────────────────────────────

    def _load(self) -> None:
        ts = get_tool_settings()

        s = ts.get("slides", {})
        self._slide_min.setValue(int(s.get("min_slides", 5)))
        self._slide_max.setValue(int(s.get("max_slides", 10)))
        self._slide_img_w.setValue(int(s.get("img_width", 1280)))
        self._slide_img_h.setValue(int(s.get("img_height", 720)))
        self._slide_model.setText(str(s.get("model_override", "") or ""))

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

    def _save(self) -> None:
        if self._slide_min.value() > self._slide_max.value():
            QMessageBox.warning(
                self, "Invalid values",
                "Slides: min slides cannot be greater than max slides."
            )
            return
        if self._web_default.value() > self._web_limit.value():
            QMessageBox.warning(
                self, "Invalid values",
                "Web Search: default results cannot exceed the max results limit."
            )
            return
        if self._news_default.value() > self._news_limit.value():
            QMessageBox.warning(
                self, "Invalid values",
                "News Search: default results cannot exceed the max results limit."
            )
            return
        if self._arxiv_default.value() > self._arxiv_limit.value():
            QMessageBox.warning(
                self, "Invalid values",
                "arXiv: default results cannot exceed the max results limit."
            )
            return
        if self._yt_default.value() > self._yt_limit.value():
            QMessageBox.warning(
                self, "Invalid values",
                "YouTube: default videos cannot exceed the max videos limit."
            )
            return

        save_tool_settings({
            "slides": {
                "min_slides":     self._slide_min.value(),
                "max_slides":     self._slide_max.value(),
                "img_width":      self._slide_img_w.value(),
                "img_height":     self._slide_img_h.value(),
                "model_override": self._slide_model.text().strip(),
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
        self.accept()


# ── ConnectionProfilesDialog ──────────────────────────────────────────────────

class ConnectionProfilesDialog(QDialog):
    """Manage connection profiles — create, edit, delete, set active."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Connection Profiles")
        self.setMinimumSize(520, 500)
        self.setModal(True)
        self._build_ui()
        self._refresh()
        self._load_general_settings()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(20, 20, 20, 20)

        hdr = QLabel("Connection Profiles")
        hdr.setStyleSheet("font-size: 14px; font-weight: bold;")
        layout.addWidget(hdr)

        note = QLabel(
            "Create profiles for LM Studio, Ollama, or OpenRouter. "
            "Only the active profile (★) is used when sending messages."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        layout.addWidget(note)

        self._list = QListWidget()
        self._list.setMinimumHeight(180)
        layout.addWidget(self._list)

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
        self._active_label.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        layout.addWidget(self._active_label)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        layout.addWidget(sep)

        # ── General Settings ──────────────────────────────────────────
        gen_hdr = QLabel("General Settings")
        gen_hdr.setStyleSheet("font-weight: bold; font-size: 13px;")
        layout.addWidget(gen_hdr)

        tool_settings_row = QHBoxLayout()
        tool_settings_btn = QPushButton("Tool Settings…")
        tool_settings_btn.setToolTip(
            "Configure per-tool defaults and limits for slides, search, arXiv, and YouTube."
        )
        tool_settings_btn.clicked.connect(self._open_tool_settings)
        tool_settings_row.addWidget(tool_settings_btn)
        tool_settings_row.addStretch()
        layout.addLayout(tool_settings_row)

        save_row = QHBoxLayout()
        save_lbl = QLabel("Documents save path:")
        save_lbl.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        save_row.addWidget(save_lbl)
        self._save_loc_edit = QLineEdit()
        self._save_loc_edit.setPlaceholderText("~/Documents/tinyAgent")
        save_row.addWidget(self._save_loc_edit, 1)
        browse_btn = QPushButton("Browse…")
        browse_btn.setObjectName("flat_btn")
        browse_btn.setFixedHeight(28)
        browse_btn.clicked.connect(self._browse_save_location)
        save_row.addWidget(browse_btn)
        save_apply_btn = QPushButton("Apply")
        save_apply_btn.setObjectName("flat_btn")
        save_apply_btn.setFixedHeight(28)
        save_apply_btn.clicked.connect(self._apply_save_location)
        save_row.addWidget(save_apply_btn)
        layout.addLayout(save_row)

        batch_row = QHBoxLayout()
        batch_lbl = QLabel("Max searches per query:")
        batch_lbl.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        batch_row.addWidget(batch_lbl)
        self._max_searches_edit = QLineEdit()
        self._max_searches_edit.setPlaceholderText("8")
        self._max_searches_edit.setFixedWidth(60)
        self._max_searches_edit.setToolTip(
            "Maximum combined web + wiki searches the agent may plan per query.\n"
            "Prevents runaway plans on models that over-search (e.g. cap at 5).\n"
            "Set to 0 for no limit."
        )
        batch_row.addWidget(self._max_searches_edit)
        batch_hint = QLabel("(web + wiki searches combined; 0 = unlimited)")
        batch_hint.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        batch_row.addWidget(batch_hint)
        batch_row.addStretch()
        batch_apply_btn = QPushButton("Apply")
        batch_apply_btn.setObjectName("flat_btn")
        batch_apply_btn.setFixedHeight(28)
        batch_apply_btn.clicked.connect(self._apply_max_searches)
        batch_row.addWidget(batch_apply_btn)
        layout.addLayout(batch_row)

        # ── Appearance ─────────────────────────────────────────────────
        appear_row = QHBoxLayout()
        appear_lbl = QLabel("Theme:")
        appear_lbl.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        appear_row.addWidget(appear_lbl)
        self._dark_mode_cb = QCheckBox("Dark mode")
        self._dark_mode_cb.setToolTip("Toggle between dark and light theme")
        self._dark_mode_cb.setChecked(is_dark_mode())
        self._dark_mode_cb.stateChanged.connect(
            lambda state: theme.apply_theme(bool(state))
        )
        appear_row.addWidget(self._dark_mode_cb)
        appear_row.addStretch()
        layout.addLayout(appear_row)

        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        layout.addWidget(sep2)

        close_box = QDialogButtonBox(QDialogButtonBox.Close)
        close_box.rejected.connect(self.accept)
        layout.addWidget(close_box)

    # ── Profile list management ───────────────────────────────────────

    def _refresh(self) -> None:
        self._list.clear()
        _PROV_LABEL = {"lm_studio": "LM Studio", "openrouter": "OpenRouter", "ollama": "Ollama", "advanced": "Advanced"}
        for p in db.list_profiles():
            star = "★  " if p["is_active"] else "      "
            prov = _PROV_LABEL.get(p["provider"], p["provider"])
            item = QListWidgetItem(f"{star}{p['name']}  [{prov}]")
            item.setData(Qt.UserRole, p)
            if p["is_active"]:
                item.setForeground(QColor(theme.ACCENT_HOVER))
            self._list.addItem(item)

        active = db.get_active_profile()
        if active:
            prov = _PROV_LABEL.get(active["provider"], active["provider"])
            self._active_label.setText(f"Active: {active['name']}  [{prov}]")
        else:
            self._active_label.setText(
                "No active profile — messages will use fallback env-var settings."
            )

    def _selected(self) -> dict | None:
        item = self._list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _new_profile(self) -> None:
        dlg = ProfileEditDialog(self)
        if dlg.exec() == QDialog.Accepted:
            data = dlg.result_data()
            make_active = len(db.list_profiles()) == 0
            db.create_profile(
                data["name"], data["provider"], data["settings"],
                make_active=make_active,
            )
            self._refresh()

    def _edit_profile(self) -> None:
        profile = self._selected()
        if not profile:
            return
        dlg = ProfileEditDialog(self, profile=profile)
        if dlg.exec() == QDialog.Accepted:
            data = dlg.result_data()
            db.update_profile(
                profile["id"], data["name"], data["provider"], data["settings"]
            )
            self._refresh()

    def _set_active(self) -> None:
        profile = self._selected()
        if not profile:
            return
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

    # ── General settings ──────────────────────────────────────────────

    def _open_tool_settings(self) -> None:
        dlg = ToolSettingsDialog(self)
        dlg.exec()

    def _load_general_settings(self) -> None:
        cfg = load_config()
        self._save_loc_edit.setText(cfg.get("save_location", "~/Documents/tinyAgent"))
        self._max_searches_edit.setText(str(cfg.get("max_batch_searches", 8)))
        self._dark_mode_cb.setChecked(cfg.get("dark_mode", True))

    def _browse_save_location(self) -> None:
        start = str(
            Path(self._save_loc_edit.text().strip() or "~/Documents/tinyAgent").expanduser()
        )
        path = QFileDialog.getExistingDirectory(self, "Select Save Folder", start)
        if path:
            self._save_loc_edit.setText(path)

    def _apply_save_location(self) -> None:
        path = self._save_loc_edit.text().strip() or "~/Documents/tinyAgent"
        cfg = load_config()
        cfg["save_location"] = path
        save_config(cfg)
        QMessageBox.information(self, "Saved", f"Save location updated to:\n{path}")

    def _apply_max_searches(self) -> None:
        raw = self._max_searches_edit.text().strip()
        try:
            val = int(raw)
            if val < 0:
                raise ValueError
        except ValueError:
            QMessageBox.warning(
                self, "Invalid value", "Please enter a whole number ≥ 0."
            )
            return
        cfg = load_config()
        cfg["max_batch_searches"] = val
        save_config(cfg)
        label = "unlimited" if val == 0 else str(val)
        QMessageBox.information(
            self, "Saved", f"Max searches per query set to: {label}"
        )


# ── NewWorkspaceDialog ────────────────────────────────────────────────────────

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
        name = self._name_edit.text().strip() or self._name_edit.placeholderText()
        tool_ids = [k for k, cb in self._tool_checks.items() if cb.isChecked()]
        profile_id = self._profile_combo.currentData() or None
        self._result = {"name": name, "tool_ids": tool_ids, "profile_id": profile_id}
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

