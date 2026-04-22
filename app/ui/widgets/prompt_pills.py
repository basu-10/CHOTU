"""
PromptPillsBar — horizontal scrollable row of quick-prompt pills.

Shown above the chat input only when at least one prompt exists.
Clicking a pill inserts its text into the composer; right-clicking
offers Edit / Delete.  Adding prompts is done via the composer's ⋮ menu.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
    QMenu, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)

import app.core.database as db
from app.ui import theme


class _PillButton(QPushButton):
    """Single pill.  Emits right_clicked(prompt_id) for context-menu handling."""

    right_clicked = Signal(str)          # prompt_id

    def __init__(self, prompt_id: str, text: str, is_global: bool) -> None:
        short = text if len(text) <= 38 else text[:36] + "…"
        super().__init__(short)
        self._prompt_id = prompt_id
        self._is_global = is_global
        self.setToolTip(
            text + ("\n\n[global — shown in all workspaces]" if is_global else "")
        )
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("prompt_pill_global" if is_global else "prompt_pill")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def contextMenuEvent(self, event) -> None:
        self.right_clicked.emit(self._prompt_id)


class PromptPillsBar(QWidget):
    """
    Horizontally scrollable pill bar.

    Signals
    -------
    prompt_selected(str)   — full text of the clicked prompt
    """

    prompt_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._workspace_id: str | None = None
        self._prompts: list[dict] = []

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setFixedHeight(34)

        self._pill_container = QWidget()
        self._pill_layout = QHBoxLayout(self._pill_container)
        self._pill_layout.setContentsMargins(2, 2, 2, 2)
        self._pill_layout.setSpacing(6)
        self._pill_layout.addStretch(1)

        self._scroll.setWidget(self._pill_container)
        root.addWidget(self._scroll, 1)

        self.hide()  # entirely hidden until at least one prompt exists

    # ── Public API ────────────────────────────────────────────────────────────

    def load(self, workspace_id: str) -> None:
        """Reload pills for *workspace_id* from the database."""
        self._workspace_id = workspace_id
        self._prompts = db.list_prompts(workspace_id)
        self._rebuild()

    def refresh(self) -> None:
        if self._workspace_id:
            self.load(self._workspace_id)

    def has_prompts(self) -> bool:
        return bool(self._prompts)

    def open_add_dialog(self) -> None:
        """Open the Add prompt dialog (called by the composer ⋮ menu)."""
        dlg = _AddPromptDialog(self._workspace_id, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.refresh()

    # ── Internals ─────────────────────────────────────────────────────────────

    def _rebuild(self) -> None:
        # Remove all pills (keep the trailing stretch)
        while self._pill_layout.count() > 1:
            item = self._pill_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for p in self._prompts:
            is_global = p["workspace_id"] is None
            pill = _PillButton(p["id"], p["text"], is_global)
            pill.clicked.connect(lambda _checked=False, t=p["text"]: self.prompt_selected.emit(t))
            pill.right_clicked.connect(self._on_pill_context)
            self._pill_layout.insertWidget(self._pill_layout.count() - 1, pill)

        # Show the bar only when there are prompts
        self.setVisible(bool(self._prompts))

    def _on_pill_context(self, prompt_id: str) -> None:
        prompt = next((p for p in self._prompts if p["id"] == prompt_id), None)
        if not prompt:
            return

        menu = QMenu(self)
        edit_act   = menu.addAction("Edit")
        menu.addSeparator()
        delete_act = menu.addAction("Delete")
        chosen = menu.exec(self.cursor().pos())

        if chosen == delete_act:
            db.delete_prompt(prompt_id)
            self.refresh()
        elif chosen == edit_act:
            dlg = _EditPromptDialog(prompt_id, prompt["text"], self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self.refresh()


class _AddPromptDialog(QDialog):
    """Small dialog to add a prompt, with a workspace/global scope toggle."""

    def __init__(self, workspace_id: str | None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._workspace_id = workspace_id
        self.setWindowTitle("Add quick-prompt")
        self.setMinimumWidth(400)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        layout.addWidget(QLabel("Prompt text:"))
        self._editor = QPlainTextEdit()
        self._editor.setPlaceholderText("Enter the prompt…")
        self._editor.setFixedHeight(90)
        layout.addWidget(self._editor)

        # Scope toggle
        scope_row = QHBoxLayout()
        scope_row.setSpacing(8)
        scope_label = QLabel("Scope:")
        scope_row.addWidget(scope_label)

        self._ws_btn = QPushButton("This workspace")
        self._ws_btn.setCheckable(True)
        self._ws_btn.setChecked(True)
        self._ws_btn.setObjectName("flat_btn")
        self._ws_btn.clicked.connect(lambda: self._set_scope("workspace"))

        self._global_btn = QPushButton("All workspaces")
        self._global_btn.setCheckable(True)
        self._global_btn.setObjectName("flat_btn")
        self._global_btn.clicked.connect(lambda: self._set_scope("global"))

        scope_row.addWidget(self._ws_btn)
        scope_row.addWidget(self._global_btn)
        scope_row.addStretch()
        layout.addLayout(scope_row)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self._accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

        self._scope = "workspace"

    def _set_scope(self, scope: str) -> None:
        self._scope = scope
        self._ws_btn.setChecked(scope == "workspace")
        self._global_btn.setChecked(scope == "global")

    def _accept(self) -> None:
        text = self._editor.toPlainText().strip()
        if not text:
            return
        ws_id = self._workspace_id if self._scope == "workspace" else None
        db.create_prompt(text, ws_id)
        self.accept()


class _EditPromptDialog(QDialog):
    def __init__(self, prompt_id: str, current_text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._prompt_id = prompt_id
        self.setWindowTitle("Edit quick-prompt")
        self.setMinimumWidth(400)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(QLabel("Prompt text:"))

        self._editor = QPlainTextEdit()
        self._editor.setPlainText(current_text)
        self._editor.setFixedHeight(90)
        layout.addWidget(self._editor)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self._accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _accept(self) -> None:
        text = self._editor.toPlainText().strip()
        if not text:
            return
        db.update_prompt(self._prompt_id, text)
        self.accept()
