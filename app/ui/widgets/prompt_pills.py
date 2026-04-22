"""
PromptPillsBar - horizontal scrollable row of quick-prompt pills.

Shown above the chat input only when at least one prompt exists.
- Compact mode (default): pills in a single scrollable row.
- Expanded mode: pills wrap across multiple lines (FlowLayout).
- Caret button (v/^) at the right edge toggles between modes.
- Right-click a pill for Edit / Delete.
- Adding prompts is done via the composer kebab menu.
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
from app.ui.widgets.flow_layout import FlowLayout


class _PillButton(QPushButton):
    right_clicked = Signal(str)  # prompt_id

    def __init__(self, prompt_id: str, text: str, is_global: bool) -> None:
        short = text if len(text) <= 38 else text[:36] + "\u2026"
        super().__init__(short)
        self._prompt_id = prompt_id
        self.setToolTip(
            text + ("\n\n[global \u2014 shown in all workspaces]" if is_global else "")
        )
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("prompt_pill_global" if is_global else "prompt_pill")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def contextMenuEvent(self, event) -> None:
        self.right_clicked.emit(self._prompt_id)


class PromptPillsBar(QWidget):
    """Compact/expandable pill bar above the chat composer."""

    prompt_selected = Signal(str)

    _COMPACT_H = 34   # height of the single-row scroll area

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._workspace_id: str | None = None
        self._prompts: list[dict] = []
        self._expanded = False

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)

        # ---- compact view: single scrollable row ----
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setFixedHeight(self._COMPACT_H)
        self._compact_container = QWidget()
        self._compact_layout = QHBoxLayout(self._compact_container)
        self._compact_layout.setContentsMargins(2, 2, 2, 2)
        self._compact_layout.setSpacing(6)
        self._compact_layout.addStretch(1)
        self._scroll.setWidget(self._compact_container)
        outer.addWidget(self._scroll, 1)

        # ---- expanded view: wrapping flow layout ----
        self._flow_container = QWidget()
        self._flow_layout = FlowLayout(self._flow_container, margin=2, h_spacing=6, v_spacing=6)
        self._flow_container.hide()
        outer.addWidget(self._flow_container, 1)

        # ---- caret toggle button ----
        self._caret = QPushButton("\u02c5")   # small v
        self._caret.setObjectName("pill_caret_btn")
        self._caret.setFixedSize(22, 22)
        self._caret.setToolTip("Show all prompts")
        self._caret.setCursor(Qt.PointingHandCursor)
        self._caret.clicked.connect(self._toggle_expanded)
        outer.addWidget(self._caret, 0, Qt.AlignmentFlag.AlignTop)

        self.hide()

    # ---- Public API ----

    def load(self, workspace_id: str) -> None:
        self._workspace_id = workspace_id
        self._prompts = db.list_prompts(workspace_id)
        self._expanded = False
        self._rebuild()

    def refresh(self) -> None:
        if self._workspace_id:
            self.load(self._workspace_id)

    def has_prompts(self) -> bool:
        return bool(self._prompts)

    def open_add_dialog(self) -> None:
        dlg = _AddPromptDialog(self._workspace_id, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.refresh()

    # ---- Internals ----

    def _rebuild(self) -> None:
        # Clear compact row
        while self._compact_layout.count() > 1:
            item = self._compact_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        # Clear flow layout
        while self._flow_layout.count():
            item = self._flow_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for p in self._prompts:
            is_global = p["workspace_id"] is None
            # compact pill
            pc = _PillButton(p["id"], p["text"], is_global)
            pc.clicked.connect(lambda _c=False, t=p["text"]: self.prompt_selected.emit(t))
            pc.right_clicked.connect(self._on_pill_context)
            self._compact_layout.insertWidget(self._compact_layout.count() - 1, pc)
            # flow pill
            pf = _PillButton(p["id"], p["text"], is_global)
            pf.clicked.connect(lambda _c=False, t=p["text"]: self.prompt_selected.emit(t))
            pf.right_clicked.connect(self._on_pill_context)
            self._flow_layout.addWidget(pf)

        self._apply_mode()
        self.setVisible(bool(self._prompts))

    def _apply_mode(self) -> None:
        if self._expanded:
            self._scroll.hide()
            self._flow_container.show()
            self._caret.setText("\u02c4")   # small ^
            self._caret.setToolTip("Collapse prompt bar")
        else:
            self._flow_container.hide()
            self._scroll.show()
            self._caret.setText("\u02c5")
            self._caret.setToolTip("Show all prompts")
        self.updateGeometry()

    def _toggle_expanded(self) -> None:
        self._expanded = not self._expanded
        self._apply_mode()

    def _on_pill_context(self, prompt_id: str) -> None:
        # Identify which prompt was right-clicked (could be compact or flow copy)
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
    def __init__(self, workspace_id, parent=None) -> None:
        super().__init__(parent)
        self._workspace_id = workspace_id
        self.setWindowTitle("Add quick-prompt")
        self.setMinimumWidth(400)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(QLabel("Prompt text:"))
        self._editor = QPlainTextEdit()
        self._editor.setPlaceholderText("Enter the prompt\u2026")
        self._editor.setFixedHeight(90)
        layout.addWidget(self._editor)

        scope_row = QHBoxLayout()
        scope_row.setSpacing(8)
        scope_row.addWidget(QLabel("Scope:"))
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
    def __init__(self, prompt_id: str, current_text: str, parent=None) -> None:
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
