"""
WorkspaceTabBar — app header bar with context-sensitive center zone.

The bar has three permanent zones:
  Left  : CHOTU logo / home button (always visible).
  Center: Switches between two states —
    • workspace mode  : a bordered group showing workspace tabs + "+" button.
    • non-workspace   : a compact workspace pill (click to return) + expanded
                        view heading with title and subtitle.
  Right : App-level tool buttons (testspace, dashboard, settings).

The sidebar toggle has been moved to the Sidebar widget itself.

Signals
-------
workspace_switched(workspace_id: str)
workspace_created()
workspace_renamed(workspace_id: str, name: str)
workspace_view_requested()
    Emitted when the collapsed workspace pill is clicked.
app_settings_requested()
home_requested()
dashboard_requested()
testspace_requested()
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

# Metadata for each non-workspace view: (heading_with_icon, subtitle, toolbar_btn_key)
_VIEW_META: dict[str, tuple[str, str, str]] = {
    "home":      ("HOME",               "Start here — open or create workspaces",       ""),
    "testspace": ("🧪  TEST SPACE",     "Batch-test queries across provider presets",   "testspace"),
    "dashboard": ("📊  USAGE DASHBOARD","Tool calls, endpoints and domains at a glance","dashboard"),
}


class WorkspaceTabBar(QWidget):
    """App header bar with an animated context-sensitive center zone."""

    workspace_switched       = Signal(str)        # workspace_id
    workspace_created        = Signal()
    workspace_renamed        = Signal(str, str)   # workspace_id, new_name
    workspace_view_requested = Signal()           # pill clicked → go back to workspace
    workspace_archived       = Signal(str)        # workspace_id
    workspace_deleted        = Signal(str)        # workspace_id
    app_settings_requested   = Signal()
    home_requested           = Signal()
    dashboard_requested      = Signal()
    testspace_requested      = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(64)

        self._current_id:      str | None = None
        self._current_ws_name: str        = "Workspace"
        self._current_ws_color: str       = theme.ACCENT
        self._view_mode:       str        = "workspace"
        self._tab_widgets:     dict[str, _WorkspaceTab] = {}

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        surface = QFrame()
        surface.setObjectName("tab_bar_surface")
        surface_layout = QHBoxLayout(surface)
        surface_layout.setContentsMargins(12, 5, 10, 5)
        surface_layout.setSpacing(8)
        outer.addWidget(surface, 1)

        # ── Left: CHOTU logo ─────────────────────────────────────────────────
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

        # ── Center: context-sensitive zone ───────────────────────────────────
        self._center = QWidget()
        self._center.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        center_h = QHBoxLayout(self._center)
        center_h.setContentsMargins(0, 0, 0, 0)
        center_h.setSpacing(8)
        surface_layout.addWidget(self._center, 1)

        # -- Workspace group (expanded — visible in workspace mode) -----------
        self._ws_group = QFrame()
        self._ws_group.setObjectName("ws_group_frame")
        ws_g_layout = QHBoxLayout(self._ws_group)
        ws_g_layout.setContentsMargins(4, 2, 4, 2)
        ws_g_layout.setSpacing(4)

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
        ws_g_layout.addWidget(self._scroll, 1)

        self._add_btn = QPushButton("+")
        self._add_btn.setObjectName("add_ws_btn")
        self._add_btn.setFixedSize(32, 32)
        self._add_btn.setToolTip("Create a new workspace with its own fixed tools")
        self._add_btn.clicked.connect(self._on_add_clicked)
        ws_g_layout.addWidget(self._add_btn)

        center_h.addWidget(self._ws_group, 1)

        # -- Workspace pill (collapsed — visible when NOT in workspace mode) --
        self._ws_pill = QPushButton()
        self._ws_pill.setObjectName("ws_pill_btn")
        self._ws_pill.setFixedHeight(36)
        self._ws_pill.setToolTip("Switch back to workspace view")
        self._ws_pill.clicked.connect(self.workspace_view_requested)
        self._ws_pill.hide()
        center_h.addWidget(self._ws_pill)

        # -- View heading (expanded — visible when NOT in workspace mode) -----
        self._view_heading = QWidget()
        self._view_heading.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        vh_layout = QVBoxLayout(self._view_heading)
        vh_layout.setContentsMargins(16, 0, 0, 0)
        vh_layout.setSpacing(1)
        vh_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        self._view_title = QLabel("")
        self._view_title.setObjectName("view_heading_title")
        vh_layout.addWidget(self._view_title)

        self._view_subtitle = QLabel("")
        self._view_subtitle.setObjectName("view_heading_subtitle")
        vh_layout.addWidget(self._view_subtitle)

        self._view_heading.hide()
        center_h.addWidget(self._view_heading, 1)

        # ── Right: app-level tools ───────────────────────────────────────────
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

    # ── Public API ────────────────────────────────────────────────────────────

    def load_workspaces(self, active_id: str | None = None) -> None:
        """Reload all tabs from DB. Selects *active_id* (or first) tab."""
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

    def set_view_mode(self, mode: str) -> None:
        """Switch the center zone between workspace group and a view heading.

        mode: "workspace" | "home" | "testspace" | "dashboard"
        """
        if mode == self._view_mode:
            return
        self._view_mode = mode

        if mode == "workspace":
            self._show_workspace_group()
        else:
            self._show_view_heading(mode)

    # ── Internals ─────────────────────────────────────────────────────────────

    def _show_workspace_group(self) -> None:
        """Restore workspace tabs; hide pill/heading; show all toolbar icons."""
        self._ws_pill.hide()
        self._view_heading.hide()
        self._ws_group.show()
        self._testspace_btn.show()
        self._dashboard_btn.show()

    def _show_view_heading(self, mode: str) -> None:
        """Collapse workspace group to pill; show view heading; hide matching toolbar icon."""
        title, subtitle, hide_btn = _VIEW_META.get(mode, (mode.upper(), "", ""))
        self._view_title.setText(title)
        self._view_subtitle.setText(subtitle)

        # Update pill text and accent border for current workspace
        ws_name = self._current_ws_name or "Workspace"
        self._ws_pill.setText(f"  ▣  {ws_name}  ")
        self._ws_pill.setStyleSheet(
            f"QPushButton#ws_pill_btn {{ border-color: {self._current_ws_color}; }}"
        )

        self._ws_group.hide()
        self._ws_pill.show()
        self._view_heading.show()

        # Show/hide toolbar icons — the active view's icon moves into the heading
        self._testspace_btn.setVisible(hide_btn != "testspace")
        self._dashboard_btn.setVisible(hide_btn != "dashboard")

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
        # Keep pill label in sync with the active workspace
        ws = db.get_workspace(workspace_id)
        if ws:
            self._current_ws_name  = ws["name"]
            self._current_ws_color = ws.get("color") or theme.ACCENT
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
                workspace_type=data.get("workspace_type", "standard"),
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
        dlg.archive_requested.connect(self._on_archive_workspace)
        dlg.delete_requested.connect(self._on_delete_workspace)
        # Position near the tab
        tab = self._tab_widgets.get(workspace_id)
        if tab:
            pos = tab.mapToGlobal(tab.rect().bottomLeft())
            dlg.move(pos)
        dlg.exec()

    def _on_archive_workspace(self, workspace_id: str) -> None:
        db.archive_workspace(workspace_id)
        tab = self._tab_widgets.pop(workspace_id, None)
        if tab:
            self._tabs_layout.removeWidget(tab)
            tab.deleteLater()
        # Switch to another workspace if the archived one was active
        if self._current_id == workspace_id:
            remaining = list(self._tab_widgets.keys())
            if remaining:
                self._set_active(remaining[0])
            else:
                self._current_id = None
        self.workspace_archived.emit(workspace_id)

    def _on_delete_workspace(self, workspace_id: str) -> None:
        from PySide6.QtWidgets import QDialog, QLabel, QListWidget, QListWidgetItem, QMessageBox
        ws = db.get_workspace(workspace_id)
        if not ws:
            return
        sessions = db.list_sessions(workspace_id, include_archived=True)
        # Build confirmation dialog with session preview
        confirm = QMessageBox(self)
        confirm.setIcon(QMessageBox.Icon.Warning)
        confirm.setWindowTitle("Permanently Delete Workspace")
        n = len(sessions)
        preview = ", ".join(s["title"] for s in sessions[:5])
        if n > 5:
            preview += f" … and {n - 5} more"
        detail = (
            f"Workspace: {ws['name']}\n"
            f"This will permanently delete {n} chat session{'s' if n != 1 else ''}"
            + (f":\n  {preview}" if sessions else ".")
        )
        confirm.setText(f"Permanently delete workspace '{ws['name']}' and all its data?")
        confirm.setDetailedText(detail)
        confirm.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel
        )
        confirm.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if confirm.exec() != QMessageBox.StandardButton.Yes:
            return
        db.delete_workspace(workspace_id)
        tab = self._tab_widgets.pop(workspace_id, None)
        if tab:
            self._tabs_layout.removeWidget(tab)
            tab.deleteLater()
        if self._current_id == workspace_id:
            remaining = list(self._tab_widgets.keys())
            if remaining:
                self._set_active(remaining[0])
            else:
                self._current_id = None
        self.workspace_deleted.emit(workspace_id)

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
    clicked            = Signal()
    settings_requested = Signal()

    def __init__(self, ws: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ws_id  = ws["id"]
        self._active = False
        self.setFixedHeight(36)
        self.setMinimumWidth(80)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pos: self.settings_requested.emit()
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 10, 0)
        layout.setSpacing(2)

        self._label = QLabel(ws["name"])
        self._label.setStyleSheet(f"color: {ws['color']}; font-weight: 600; font-size: 12px;")
        self._label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self._label, 1)

        self._react_badge = QLabel("⚡")
        self._react_badge.setStyleSheet(
            "color: #FFD700; font-size: 10px; padding: 0 2px;"
        )
        self._react_badge.setToolTip("ReAct workspace — Think → Act → Observe loop")
        layout.addWidget(self._react_badge)

        self._update_from(ws)
        self._update_style()

    def _update_from(self, ws: dict) -> None:
        """Refresh label text, colour, badge visibility, and tooltip from a workspace dict."""
        is_react = ws.get("workspace_type", "standard") == "react"
        self._label.setText(ws["name"])
        self._label.setStyleSheet(f"color: {ws['color']}; font-weight: 600; font-size: 12px;")
        tip = f"{ws['name']}  [⚡ ReAct]  —  right-click for settings" if is_react \
            else f"{ws['name']}  —  right-click for settings"
        self._label.setToolTip(tip)
        self.setToolTip(tip)
        self._react_badge.setVisible(is_react)

    def update_from_workspace(self, ws: dict) -> None:
        self._update_from(ws)

    def set_active(self, active: bool) -> None:
        self._active = active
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
        else:
            super().mousePressEvent(event)


# ── Workspace settings popover ────────────────────────────────────────────────

class _WorkspaceSettingsPopover(QDialog):
    renamed          = Signal(str, str)   # workspace_id, new_name
    color_changed    = Signal(str, str)   # workspace_id, hex_color
    profile_changed  = Signal(str, str)  # workspace_id, profile_id ("" = global)
    archive_requested = Signal(str)       # workspace_id
    delete_requested  = Signal(str)       # workspace_id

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

        sep5 = QFrame()
        sep5.setFrameShape(QFrame.Shape.HLine)
        sep5.setStyleSheet(f"color: {theme.BORDER_COLOR};")
        layout.addWidget(sep5)

        archive_btn = QPushButton("Archive Workspace")
        archive_btn.setStyleSheet(
            f"QPushButton {{ color: {theme.TEXT_MUTED}; text-align: left; }}"
            f"QPushButton:hover {{ color: {theme.TEXT_PRIMARY}; }}"
        )
        archive_btn.setToolTip("Hide this workspace (can be restored later)")
        archive_btn.clicked.connect(self._on_archive)
        layout.addWidget(archive_btn)

        delete_btn = QPushButton("Delete Workspace Permanently…")
        delete_btn.setStyleSheet(
            "QPushButton { color: #c0392b; text-align: left; }"
            "QPushButton:hover { color: #e74c3c; }"
        )
        delete_btn.setToolTip("Permanently delete this workspace and all its sessions")
        delete_btn.clicked.connect(self._on_delete)
        layout.addWidget(delete_btn)

        close_btn = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_btn.rejected.connect(self.accept)
        layout.addWidget(close_btn)

    def _on_archive(self) -> None:
        self.archive_requested.emit(self._ws_id)
        self.accept()

    def _on_delete(self) -> None:
        self.delete_requested.emit(self._ws_id)
        self.accept()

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
