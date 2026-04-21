"""
WorkspaceTabBar — horizontal row of workspace tabs with a "+" new-workspace button.

Each tab shows the workspace name coloured with the workspace's accent colour.
A settings (⚙) button on the active tab opens a popover with:
  • Rename field
  • Colour picker (palette swatches)
  • Tool list (read-only)

Signals
-------
workspace_switched(workspace_id: str)
    Emitted when the user clicks a different tab.
workspace_created()
    Emitted after a new workspace has been successfully created (DB written).
workspace_renamed(workspace_id: str, name: str)
    Emitted after a workspace is renamed.
home_requested()
    Emitted when the user clicks the CHOTU title.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

import app.core.database as db
from app.ui import theme


_PALETTE = [
    "#4A90D9", "#7B68EE", "#3CB371", "#E07B39",
    "#C0557A", "#20B2AA", "#DAA520", "#708090",
]


class WorkspaceTabBar(QWidget):
    """Horizontal bar of named workspace tabs."""

    workspace_switched = Signal(str)   # workspace_id
    workspace_created  = Signal()
    workspace_renamed  = Signal(str, str)  # workspace_id, new_name
    app_settings_requested   = Signal()
    sidebar_toggle_requested = Signal()
    home_requested           = Signal()
    dashboard_requested      = Signal()
    testspace_requested      = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(64)

        self._current_id: str | None = None
        self._tab_widgets: dict[str, _WorkspaceTab] = {}  # ws_id → tab widget

        outer = QHBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 0)
        outer.setSpacing(8)

        surface = QFrame()
        surface.setObjectName("tab_bar_surface")
        surface_layout = QHBoxLayout(surface)
        surface_layout.setContentsMargins(12, 8, 8, 8)
        surface_layout.setSpacing(8)
        outer.addWidget(surface, 1)

        app_col = QVBoxLayout()
        app_col.setContentsMargins(0, 0, 0, 0)
        app_col.setSpacing(1)

        self._home_btn = QPushButton(theme.APP_NAME)
        self._home_btn.setObjectName("home_btn")
        self._home_btn.setToolTip("Open the CHOTU home page")
        self._home_btn.clicked.connect(self.home_requested)
        _face = Path(__file__).parents[3] / "assets" / "CHOTU_robot_face.png"
        if _face.exists():
            self._home_btn.setIcon(QIcon(str(_face)))
            from PySide6.QtCore import QSize
            self._home_btn.setIconSize(QSize(24, 24))
        app_col.addWidget(self._home_btn)

        app_subtitle = QLabel("Your Tiny Assistant")
        app_subtitle.setObjectName("section_label")
        app_subtitle.setToolTip("App-level shell that contains all workspaces")
        app_col.addWidget(app_subtitle)
        surface_layout.addLayout(app_col)

        # Scroll area so tabs don't overflow
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setFixedHeight(38)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setStyleSheet("background: transparent;")

        self._tab_container = QWidget()
        self._tab_container.setStyleSheet("background: transparent;")
        self._tabs_layout = QHBoxLayout(self._tab_container)
        self._tabs_layout.setContentsMargins(4, 0, 0, 0)
        self._tabs_layout.setSpacing(6)
        self._tabs_layout.addStretch()

        self._scroll.setWidget(self._tab_container)
        surface_layout.addWidget(self._scroll, 1)

        self._testspace_btn = QPushButton("🧪")
        self._testspace_btn.setFixedSize(32, 32)
        self._testspace_btn.setToolTip("Open Testspace — batch test queries across provider presets")
        self._testspace_btn.setObjectName("flat_btn")
        self._testspace_btn.clicked.connect(self.testspace_requested)
        surface_layout.addWidget(self._testspace_btn)

        self._dashboard_btn = QPushButton("📊")
        self._dashboard_btn.setFixedSize(32, 32)
        self._dashboard_btn.setToolTip("View usage dashboard — tool calls, endpoints, domains")
        self._dashboard_btn.setObjectName("flat_btn")
        self._dashboard_btn.clicked.connect(self.dashboard_requested)
        surface_layout.addWidget(self._dashboard_btn)

        self._settings_btn = QPushButton("⚙")
        self._settings_btn.setFixedSize(32, 32)
        self._settings_btn.setToolTip("Open connection profiles and app settings")
        self._settings_btn.setObjectName("flat_btn")
        self._settings_btn.clicked.connect(self.app_settings_requested)
        surface_layout.addWidget(self._settings_btn)

        self._sidebar_btn = QPushButton("◧")
        self._sidebar_btn.setFixedSize(32, 32)
        self._sidebar_btn.setToolTip("Show or hide the left sidebar")
        self._sidebar_btn.setObjectName("flat_btn")
        self._sidebar_btn.clicked.connect(self.sidebar_toggle_requested)
        surface_layout.addWidget(self._sidebar_btn)

        # "+" new workspace button
        self._add_btn = QPushButton("+")
        self._add_btn.setFixedSize(36, 36)
        self._add_btn.setToolTip("Create a new workspace with its own fixed tools")
        self._add_btn.setStyleSheet(
            f"QPushButton {{ background: {theme.BG_LIGHT}; color: {theme.ACCENT_HOVER};"
            f" font-size: 20px; border: 1px solid {theme.BORDER_COLOR}; border-radius: 10px; }}"
            f"QPushButton:hover {{ color: #ffffff; background: {theme.ACCENT}; border-color: {theme.ACCENT}; }}"
        )
        self._add_btn.clicked.connect(self._on_add_clicked)
        surface_layout.addWidget(self._add_btn)

    # ── Public API ────────────────────────────────────────────────────────────

    def load_workspaces(self, active_id: str | None = None) -> None:
        """Reload all tabs from DB. Selects *active_id* (or first) tab."""
        # Remove old tab widgets
        for tab in list(self._tab_widgets.values()):
            self._tabs_layout.removeWidget(tab)
            tab.deleteLater()
        self._tab_widgets.clear()

        workspaces = db.list_workspaces()
        if not workspaces:
            return

        for ws in workspaces:
            self._add_tab(ws)

        target = active_id or workspaces[0]["id"]
        self._set_active(target, emit=False)

    def current_workspace_id(self) -> str | None:
        return self._current_id

    def refresh_tab(self, workspace_id: str) -> None:
        """Refresh label/colour for a single tab after rename or colour change."""
        ws = db.get_workspace(workspace_id)
        if not ws:
            return
        tab = self._tab_widgets.get(workspace_id)
        if tab:
            tab.update_from_workspace(ws)

    # ── Internals ─────────────────────────────────────────────────────────────

    def _add_tab(self, ws: dict) -> _WorkspaceTab:
        tab = _WorkspaceTab(ws, parent=self._tab_container)
        tab.clicked.connect(lambda wid=ws["id"]: self._set_active(wid))
        tab.settings_requested.connect(lambda wid=ws["id"]: self._open_settings(wid))
        # Insert before the stretch
        stretch_idx = self._tabs_layout.count() - 1
        self._tabs_layout.insertWidget(stretch_idx, tab)
        self._tab_widgets[ws["id"]] = tab
        return tab

    def _set_active(self, workspace_id: str, emit: bool = True) -> None:
        for wid, tab in self._tab_widgets.items():
            tab.set_active(wid == workspace_id)
        self._current_id = workspace_id
        if emit:
            self.workspace_switched.emit(workspace_id)

    def _on_add_clicked(self) -> None:
        from app.ui.widgets.dialogs import NewWorkspaceDialog
        dlg = NewWorkspaceDialog(parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.result_data()
            ws_id = db.create_workspace(
                data["name"], data["tool_ids"],
                profile_id=data.get("profile_id"),
            )
            ws = db.get_workspace(ws_id)
            if ws:
                self._add_tab(ws)
                self._set_active(ws_id)
                self.workspace_created.emit()

    def _open_settings(self, workspace_id: str) -> None:
        ws = db.get_workspace(workspace_id)
        if not ws:
            return
        dlg = _WorkspaceSettingsPopover(ws, parent=self)
        dlg.renamed.connect(lambda wid, name: self._on_rename_committed(wid, name))
        dlg.color_changed.connect(lambda wid, color: self._on_color_changed(wid, color))
        dlg.profile_changed.connect(lambda wid, pid: db.set_workspace_profile(wid, pid or None))
        # Position near the tab
        tab = self._tab_widgets.get(workspace_id)
        if tab:
            pos = tab.mapToGlobal(tab.rect().bottomLeft())
            dlg.move(pos)
        dlg.exec()

    def _on_rename_committed(self, workspace_id: str, name: str) -> None:
        if not name.strip():
            return
        db.rename_workspace(workspace_id, name.strip())
        self.refresh_tab(workspace_id)
        self.workspace_renamed.emit(workspace_id, name.strip())

    def _on_color_changed(self, workspace_id: str, color: str) -> None:
        db.set_workspace_color(workspace_id, color)
        self.refresh_tab(workspace_id)


# ── Individual tab widget ──────────────────────────────────────────────────────

class _WorkspaceTab(QWidget):
    clicked           = Signal()
    settings_requested = Signal()

    def __init__(self, ws: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ws_id   = ws["id"]
        self._active  = False
        self.setFixedHeight(36)
        self.setMinimumWidth(80)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 4, 0)
        layout.setSpacing(2)

        # Inline label that can be replaced by a QLineEdit on double-click
        self._label = QLabel(ws["name"])
        self._label.setStyleSheet(f"color: {ws['color']}; font-weight: 600; font-size: 12px;")
        self._label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self._label, 1)
        self._label.setToolTip(ws["name"])

        self._settings_btn = QPushButton("⚙")
        self._settings_btn.setFixedSize(20, 20)
        self._settings_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {theme.TEXT_MUTED};"
            f" font-size: 12px; border: none; padding: 0; }}"
            f"QPushButton:hover {{ color: {theme.TEXT_PRIMARY}; }}"
        )
        self._settings_btn.setToolTip("Workspace settings")
        self._settings_btn.clicked.connect(self.settings_requested)
        self._settings_btn.setVisible(False)
        layout.addWidget(self._settings_btn)

        self._update_style()

    def update_from_workspace(self, ws: dict) -> None:
        self._label.setText(ws["name"])
        self._label.setStyleSheet(f"color: {ws['color']}; font-weight: 600; font-size: 12px;")
        self._label.setToolTip(ws["name"])

    def set_active(self, active: bool) -> None:
        self._active = active
        self._settings_btn.setVisible(active)
        self._update_style()

    def _update_style(self) -> None:
        if self._active:
            self.setStyleSheet(
                f"background: {theme.BG_LIGHT}; border: 1px solid {theme.ACCENT};"
                f" border-bottom: 2px solid {theme.ACCENT}; border-radius: 10px;"
            )
        else:
            self.setStyleSheet(
                f"background: {theme.BG_MEDIUM}; border: 1px solid {theme.BORDER_COLOR};"
                f" border-bottom: 2px solid transparent; border-radius: 10px;"
            )

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()


# ── Workspace settings popover ────────────────────────────────────────────────

class _WorkspaceSettingsPopover(QDialog):
    renamed        = Signal(str, str)   # workspace_id, new_name
    color_changed  = Signal(str, str)   # workspace_id, hex_color
    profile_changed = Signal(str, str)  # workspace_id, profile_id ("" = global)

    def __init__(self, ws: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self._ws_id = ws["id"]
        self.setMinimumWidth(260)
        self._build_ui(ws)

    def _build_ui(self, ws: dict) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(8)

        hdr = QLabel(f"Workspace: {ws['name']}")
        hdr.setStyleSheet("font-weight: bold; font-size: 12px;")
        layout.addWidget(hdr)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        layout.addWidget(sep)

        # Rename
        layout.addWidget(QLabel("Name:"))
        self._name_edit = QLineEdit(ws["name"])
        layout.addWidget(self._name_edit)

        rename_btn = QPushButton("Rename")
        rename_btn.clicked.connect(self._apply_rename)
        layout.addWidget(rename_btn)

        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        layout.addWidget(sep2)

        # Colour palette
        layout.addWidget(QLabel("Colour:"))
        swatch_row = QHBoxLayout()
        swatch_row.setSpacing(4)
        for hex_color in _PALETTE:
            swatch = QPushButton()
            swatch.setFixedSize(20, 20)
            swatch.setStyleSheet(
                f"background: {hex_color}; border-radius: 3px; border: 2px solid "
                + (theme.TEXT_PRIMARY if hex_color == ws["color"] else "transparent") + ";"
            )
            swatch.setToolTip(hex_color)
            swatch.clicked.connect(lambda _=False, c=hex_color: self._apply_color(c))
            swatch_row.addWidget(swatch)
        custom_btn = QPushButton("…")
        custom_btn.setFixedSize(20, 20)
        custom_btn.setToolTip("Custom colour")
        custom_btn.setStyleSheet(
            f"background: {theme.BG_MEDIUM}; color: {theme.TEXT_MUTED};"
            f" border-radius: 3px; border: 1px solid {theme.BORDER_COLOR}; font-size: 12px;"
        )
        custom_btn.clicked.connect(self._pick_custom_color)
        swatch_row.addWidget(custom_btn)
        swatch_row.addStretch()
        layout.addLayout(swatch_row)

        sep3 = QFrame()
        sep3.setFrameShape(QFrame.Shape.HLine)
        sep3.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        layout.addWidget(sep3)

        # Tool list (read-only)
        layout.addWidget(QLabel("Tools (fixed):"))
        tool_ids = ws.get("tool_ids") or []
        if tool_ids:
            for t in tool_ids:
                lbl = QLabel(f"  • {t}")
                lbl.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
                layout.addWidget(lbl)
        else:
            lbl = QLabel("  (no tools)")
            lbl.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-style: italic; font-size: 11px;")
            layout.addWidget(lbl)

        sep4 = QFrame()
        sep4.setFrameShape(QFrame.Shape.HLine)
        sep4.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        layout.addWidget(sep4)

        # Provider profile picker
        layout.addWidget(QLabel("Provider Profile:"))
        self._profile_combo = QComboBox()
        self._profile_combo.addItem("Use active profile (global)", "")
        _PROV_LABELS = {
            "lm_studio": "LM Studio", "openrouter": "OpenRouter",
            "ollama": "Ollama", "advanced": "Advanced",
        }
        current_pid = ws.get("profile_id") or ""
        for p in db.list_profiles():
            label = _PROV_LABELS.get(p["provider"], p["provider"])
            self._profile_combo.addItem(f"{p['name']}  [{label}]", p["id"])
            if p["id"] == current_pid:
                self._profile_combo.setCurrentIndex(self._profile_combo.count() - 1)
        layout.addWidget(self._profile_combo)

        apply_profile_btn = QPushButton("Apply Profile")
        apply_profile_btn.clicked.connect(self._apply_profile)
        layout.addWidget(apply_profile_btn)

        close_btn = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_btn.rejected.connect(self.accept)
        layout.addWidget(close_btn)

    def _apply_rename(self) -> None:
        name = self._name_edit.text().strip()
        if name:
            self.renamed.emit(self._ws_id, name)
            self.accept()

    def _apply_color(self, hex_color: str) -> None:
        self.color_changed.emit(self._ws_id, hex_color)
        self.accept()

    def _pick_custom_color(self) -> None:
        color = QColorDialog.getColor(parent=self)
        if color.isValid():
            self._apply_color(color.name())

    def _apply_profile(self) -> None:
        pid = self._profile_combo.currentData() or ""
        self.profile_changed.emit(self._ws_id, pid)
        self.accept()
