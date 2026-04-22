"""
Application theme — colour palettes, stylesheet builder and runtime switcher.

All UI widgets read colours through this module at **widget-construction time**
using attribute access on the module (e.g. ``theme.ACCENT``).  Calling
``apply_theme(dark)`` updates the module-level globals and re-applies the
stylesheet to the running QApplication, so existing widgets pick up the new
QSS rules automatically while the Python-level colour names are immediately
available to any widget created afterwards.
"""

from __future__ import annotations

import base64
import sys

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from app.core.config import get_theme_mode


def is_system_dark() -> bool:
    """Return True if the OS is currently set to a dark colour scheme.

    Reads HKCU\\...\\Personalize\\AppsUseLightTheme on Windows.
    Returns True (dark) on non-Windows or when the key is absent.
    """
    if sys.platform != "win32":
        return True
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        )
        value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        winreg.CloseKey(key)
        return value == 0          # 0 = dark, 1 = light
    except Exception:
        return True


def current_is_dark() -> bool:
    """Return the effective dark-mode state, honouring the 'auto' mode."""
    mode = get_theme_mode()
    if mode == "auto":
        return is_system_dark()
    return mode == "dark"


# ── Theme-change signal emitter ───────────────────────────────────────────────

class _ThemeEmitter(QObject):
    """Singleton QObject that broadcasts theme changes."""
    theme_changed = Signal(bool)   # True = dark, False = light


emitter: _ThemeEmitter = _ThemeEmitter()

APP_NAME = "CHOTU"

# ── Checkmark SVG injected into QSS for checked indicators ───────────────────
_CHK_B64 = base64.b64encode(
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 14 14">'
    b'<path d="M2,8 L5,11 L12,3" fill="none" stroke="white"'
    b' stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
    b'</svg>'
).decode()

# ── Colour palettes ───────────────────────────────────────────────────────────

_DARK: dict = {
    "BG_DARK":      "#0b1020",
    "BG_MEDIUM":    "#111831",
    "BG_LIGHT":     "#192442",
    "ACCENT":       "#2f7d4b",
    "ACCENT_HOVER": "#419a60",
    "TEXT_PRIMARY": "#e6edf8",
    "TEXT_MUTED":   "#7f8da8",
    "USER_BUBBLE":  "#16284e",
    "BOT_BUBBLE":   "#10182d",
    "BORDER_COLOR": "#243250",
    "STEP_COLORS": {
        "thinking":    "#16202e",
        "tool_call":   "#141c30",
        "tool_result": "#1a1830",
        "answer":      "#131e28",
    },
    "STEP_BORDER_COLORS": {
        "thinking":    "#2a4080",
        "tool_call":   "#2952c8",
        "tool_result": "#4030a0",
        "answer":      "#1a6060",
    },
    "STEP_LABEL_COLORS": {
        "thinking":    "#818cf8",
        "tool_call":   "#60a5fa",
        "tool_result": "#a78bfa",
        "answer":      "#34d399",
    },
    "SCROLLBAR_HANDLE": "#34466b",
}

_LIGHT: dict = {
    "BG_DARK":      "#f4f7fb",
    "BG_MEDIUM":    "#e8eef8",
    "BG_LIGHT":     "#d6e1f0",
    "ACCENT":       "#2f7d4b",
    "ACCENT_HOVER": "#26663d",
    "TEXT_PRIMARY": "#10203b",
    "TEXT_MUTED":   "#5f708d",
    "USER_BUBBLE":  "#dce9ff",
    "BOT_BUBBLE":   "#fbfdff",
    "BORDER_COLOR": "#cfd9ea",
    "STEP_COLORS": {
        "thinking":    "#eff6ff",
        "tool_call":   "#eff6ff",
        "tool_result": "#f5f3ff",
        "answer":      "#ecfdf5",
    },
    "STEP_BORDER_COLORS": {
        "thinking":    "#93c5fd",
        "tool_call":   "#60a5fa",
        "tool_result": "#c4b5fd",
        "answer":      "#6ee7b7",
    },
    "STEP_LABEL_COLORS": {
        "thinking":    "#1d4ed8",
        "tool_call":   "#1d4ed8",
        "tool_result": "#7c3aed",
        "answer":      "#059669",
    },
    "SCROLLBAR_HANDLE": "#b6c4d9",
}


# ── Module-level colour aliases (updated by apply_theme()) ────────────────────

BG_DARK      = _DARK["BG_DARK"]
BG_MEDIUM    = _DARK["BG_MEDIUM"]
BG_LIGHT     = _DARK["BG_LIGHT"]
ACCENT       = _DARK["ACCENT"]
ACCENT_HOVER = _DARK["ACCENT_HOVER"]
TEXT_PRIMARY = _DARK["TEXT_PRIMARY"]
TEXT_MUTED   = _DARK["TEXT_MUTED"]
USER_BUBBLE  = _DARK["USER_BUBBLE"]
BOT_BUBBLE   = _DARK["BOT_BUBBLE"]
BORDER_COLOR = _DARK["BORDER_COLOR"]
STEP_COLORS:        dict = _DARK["STEP_COLORS"]
STEP_BORDER_COLORS: dict = _DARK["STEP_BORDER_COLORS"]
STEP_LABEL_COLORS:  dict = _DARK["STEP_LABEL_COLORS"]


# ── Stylesheet builder ────────────────────────────────────────────────────────

def build_stylesheet(t: dict) -> str:
    """Build the application QSS stylesheet from a theme colour dictionary."""
    bg       = t["BG_DARK"]
    bg_med   = t["BG_MEDIUM"]
    bg_lt    = t["BG_LIGHT"]
    acc      = t["ACCENT"]
    acc_h    = t["ACCENT_HOVER"]
    txt      = t["TEXT_PRIMARY"]
    muted    = t["TEXT_MUTED"]
    border   = t["BORDER_COLOR"]
    scr_hdl  = t["SCROLLBAR_HANDLE"]
    is_dark  = t is _DARK
    focus_bg = "#12283c" if is_dark else "#e2efe7"
    hover_li = "#14253c" if is_dark else "#dde7f0"
    cb_bord  = "#44795c" if is_dark else "#5c9a75"
    btn_dis  = "#223640" if is_dark else "#c1cde2"
    btn_prs  = "#245d38" if is_dark else "#215734"
    sec_lbl  = "#6a86a9" if is_dark else "#53729a"
    tooltip_bg     = bg_lt   if is_dark else "#ffffff"
    tooltip_fg      = txt
    tooltip_border  = border  if is_dark else "#c3d2ea"
    return f"""
QMainWindow, QWidget {{
    background-color: {bg};
    color: {txt};
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}}
QLabel {{
    background-color: transparent;
}}
QToolTip {{
    background-color: {tooltip_bg};
    color: {tooltip_fg};
    border: 1px solid {tooltip_border};
    padding: 6px 8px;
    border-radius: 6px;
}}
QSplitter::handle {{
    background-color: {border};
    width: 2px;
}}
QSplitter::handle:hover {{
    background-color: {acc};
}}
QScrollBar:vertical {{
    background: {bg};
    width: 10px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: {scr_hdl};
    border-radius: 4px;
    min-height: 20px;
}}
QScrollBar::handle:vertical:hover {{
    background: {acc};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar:horizontal {{
    background: {bg};
    height: 10px;
}}
QScrollBar::handle:horizontal {{
    background: {scr_hdl};
    border-radius: 4px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}
QPushButton {{
    background-color: {acc};
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}}
QPushButton:hover {{
    background-color: {acc_h};
}}
QPushButton:pressed {{
    background-color: {btn_prs};
}}
QPushButton:disabled {{
    background-color: {btn_dis};
    color: {muted};
}}
QPushButton#flat_btn {{
    background-color: transparent;
    color: {acc};
    border: 1px solid {border};
    border-radius: 4px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 500;
}}
QPushButton#flat_btn:hover {{
    color: #ffffff;
    background-color: {acc};
    border-color: {acc};
}}
QPushButton#icon_btn {{
    background-color: transparent;
    color: {muted};
    border: 1px solid {border};
    border-radius: 4px;
    padding: 0px;
    font-size: 13px;
}}
QPushButton#icon_btn:hover {{
    color: {txt};
    background-color: {bg_lt};
    border-color: {acc};
}}
QPushButton#icon_btn_danger:hover {{
    color: #ef4444;
    background-color: rgba(239,68,68,0.12);
    border-color: #ef4444;
}}
QFrame#ws_group_frame {{
    border: 1px solid {border};
    border-radius: 12px;
    background-color: {bg_med};
}}
QPushButton#ws_pill_btn {{
    background-color: {bg_lt};
    color: {muted};
    border: 1px solid {border};
    border-radius: 999px;
    padding: 0 14px;
    font-size: 12px;
    font-weight: 600;
    text-align: left;
}}
QPushButton#ws_pill_btn:hover {{
    color: {txt};
    border-color: {acc_h};
}}
QPushButton#add_ws_btn {{
    background-color: transparent;
    color: {acc_h};
    border: 1px solid {border};
    border-radius: 8px;
    font-size: 18px;
    font-weight: 700;
    padding: 0;
    text-align: center;
}}
QPushButton#add_ws_btn:hover {{
    color: #ffffff;
    background-color: {acc};
    border-color: {acc};
}}
QPushButton#panel_expand_btn {{
    background-color: {bg_lt};
    color: {muted};
    border: 1px solid {border};
    border-radius: 4px;
    font-size: 10px;
    padding: 0;
}}
QPushButton#panel_expand_btn:hover {{
    color: {txt};
    background-color: {bg_med};
    border-color: {acc};
}}
QLabel#view_heading_title {{
    color: {txt};
    font-size: 15px;
    font-weight: 800;
    letter-spacing: 1px;
}}
QLabel#view_heading_subtitle {{
    color: {muted};
    font-size: 10px;
}}
QTextEdit, QLineEdit {{
    background-color: {bg_lt};
    border: 1px solid {border};
    border-radius: 10px;
    color: {txt};
    padding: 8px;
    selection-background-color: {acc};
}}
QTextEdit:focus, QLineEdit:focus {{
    border: 1px solid {acc};
    background-color: {focus_bg};
}}
QListWidget {{
    background-color: transparent;
    border: none;
    outline: none;
}}
QListWidget::item {{
    padding: 9px 12px;
    border-radius: 8px;
    margin: 3px 6px;
    color: {txt};
}}
QListWidget::item:selected {{
    background-color: {bg_lt};
    color: {txt};
    border: 1px solid {acc};
    padding-left: 11px;
}}
QListWidget::item:hover:!selected {{
    background-color: {hover_li};
}}
QCheckBox {{
    spacing: 6px;
    color: {muted};
}}
QCheckBox:checked {{
    color: {txt};
}}
QCheckBox::indicator {{
    width: 14px;
    height: 14px;
    border-radius: 3px;
    border: 1px solid {cb_bord};
    background: {bg_lt};
}}
QCheckBox::indicator:checked {{
    background: {acc};
    border-color: {acc_h};
    image: url('data:image/svg+xml;base64,{_CHK_B64}');
}}
QCheckBox::indicator:hover {{
    border-color: {acc_h};
}}
QFrame#sidebar {{
    background-color: {bg_med};
    border-right: 1px solid {border};
}}
QFrame#sidebar_header_card, QFrame#workspace_summary_card, QFrame#tools_card,
QFrame#chat_header, QFrame#composer_frame, QFrame#inspector_panel {{
    background-color: {bg_med};
    border: 1px solid {border};
    border-radius: 14px;
}}
QFrame#tab_bar_surface {{
    background-color: {bg_med};
    border-bottom: 1px solid {border};
    border-radius: 0;
}}
QFrame#workspace_summary_card {{
    background-color: {bg_lt};
}}
QFrame#inspector_panel {{
    background-color: {bg};
}}
QFrame#tool_detail_card {{
    background-color: {bg_lt};
    border: 1px solid {border};
    border-radius: 10px;
}}
QFrame#home_hero, QFrame#home_card {{
    background-color: {bg_med};
    border: 1px solid {border};
    border-radius: 16px;
}}
QFrame#home_hero {{
    background-color: {bg_lt};
}}
QLabel#home_title {{
    color: {txt};
    font-size: 26px;
    font-weight: 800;
}}
QLabel#home_subtitle {{
    color: {muted};
    font-size: 13px;
    line-height: 1.4;
}}
QLabel#home_card_title {{
    color: {acc_h};
    font-size: 14px;
    font-weight: 700;
}}
QLabel#home_card_body {{
    color: {txt};
    font-size: 12px;
}}
QLabel#tool_name {{
    color: {txt};
    font-size: 12px;
    font-weight: 600;
}}
QLabel#tool_desc {{
    color: {muted};
    font-size: 11px;
}}
QLabel#workspace_badge {{
    background-color: {bg_lt};
    color: {acc_h};
    border: 1px solid {border};
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 10px;
    font-weight: 700;
}}
QPushButton#workspace_tool_btn {{
    background-color: {bg};
    color: {muted};
    border: 1px solid {border};
    border-radius: 999px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
    text-align: left;
}}
QPushButton#workspace_tool_btn:hover {{
    background-color: {bg_lt};
    border-color: {acc};
    color: {acc_h};
}}
QPushButton#workspace_tool_btn[active="true"] {{
    background-color: {bg_lt};
    border-color: {acc};
    color: {acc_h};
}}
QPushButton#home_btn {{
    background-color: transparent;
    color: {acc_h};
    border: none;
    padding: 0;
    font-size: 15px;
    font-weight: 800;
    text-align: left;
}}
QPushButton#home_btn:hover {{
    color: {acc};
    background-color: transparent;
}}
QPushButton#home_btn:pressed {{
    color: {acc};
    background-color: transparent;
}}
QPushButton#new_chat_btn {{
    background-color: {acc};
    color: #ffffff;
    border: 1px solid transparent;
    border-radius: 10px;
    font-weight: 700;
}}
QPushButton#new_chat_btn:hover {{
    background-color: {acc_h};
}}
QPushButton#new_chat_btn:pressed {{
    background-color: {btn_prs};
}}
QFrame#chat_area {{
    background-color: {bg};
}}
QFrame#chat_canvas {{
    background-color: {bg};
}}
QTextEdit#chat_input {{
    background-color: {bg};
    border: 1px solid {border};
    border-radius: 12px;
    padding: 10px 12px;
}}
QTextEdit#chat_input:focus {{
    border-color: {acc};
    background-color: {focus_bg};
}}
QPushButton#send_btn {{
    background-color: {acc};
    border: 1px solid transparent;
    border-radius: 22px;
    color: #ffffff;
    font-size: 20px;
    font-weight: 700;
}}
QPushButton#send_btn:hover {{
    background-color: {acc_h};
}}
QPushButton#send_btn:disabled {{
    background-color: {btn_dis};
    color: {muted};
}}
QPushButton#prompt_pill {{
    background-color: {bg_lt};
    border: 1px solid {border};
    border-radius: 12px;
    color: {txt};
    font-size: 11px;
    padding: 3px 10px;
}}
QPushButton#prompt_pill:hover {{
    background-color: {acc};
    border-color: {acc};
    color: #ffffff;
}}
QPushButton#prompt_pill_global {{
    background-color: {bg_lt};
    border: 1px solid {acc};
    border-radius: 12px;
    color: {muted};
    font-size: 11px;
    padding: 3px 10px;
}}
QPushButton#prompt_pill_global:hover {{
    background-color: {acc};
    border-color: {acc};
    color: #ffffff;
}}
QPushButton#prompt_pill_add {{
    background-color: transparent;
    border: 1px dashed {border};
    border-radius: 14px;
    color: {muted};
    font-size: 14px;
    font-weight: 600;
}}
QPushButton#prompt_pill_add:hover {{
    border-color: {acc};
    color: {acc};
}}
QPushButton#kebab_btn {{
    background-color: transparent;
    border: none;
    border-radius: 6px;
    color: {muted};
    font-size: 18px;
    font-weight: 700;
    padding: 0;
}}
QPushButton#kebab_btn:hover {{
    background-color: {bg_lt};
    color: {txt};
}}
QPushButton#pill_caret_btn {{
    background-color: transparent;
    border: 1px solid {border};
    border-radius: 11px;
    color: {muted};
    font-size: 12px;
    padding: 0;
}}
QPushButton#pill_caret_btn:hover {{
    border-color: {acc};
    color: {acc};
}}
QLabel#section_label {{
    color: {sec_lbl};
    font-size: 10px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 1.8px;
    padding: 4px 0;
}}
QFrame#step_frame {{
    border-radius: 10px;
    border: 1px solid {border};
    margin: 3px 0;
}}
QToolButton {{
    background: transparent;
    border: none;
    color: {muted};
}}
QToolButton:hover {{
    color: {txt};
}}
QMenu {{
    background-color: {bg_med};
    border: 1px solid {border};
    border-radius: 10px;
    color: {txt};
    padding: 6px;
}}
QMenu::item {{
    padding: 6px 20px 6px 12px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background-color: {bg_lt};
    color: {txt};
}}
QDialog {{
    background-color: {bg};
}}
QRadioButton {{
    spacing: 6px;
    color: {muted};
}}
QRadioButton:checked {{
    color: {txt};
}}
QRadioButton::indicator {{
    width: 14px;
    height: 14px;
    border-radius: 7px;
    border: 2px solid {cb_bord};
    background: {bg_lt};
}}
QRadioButton::indicator:checked {{
    background: {acc};
    border-color: {acc_h};
}}
QRadioButton::indicator:hover {{
    border-color: {acc_h};
}}
QTabWidget::pane {{
    border: 1px solid {border};
    border-top: none;
    background: {bg_med};
    border-radius: 0 0 8px 8px;
}}
QTabBar::tab {{
    background: {bg_lt};
    color: {muted};
    border: 1px solid {border};
    border-bottom: none;
    border-radius: 6px 6px 0 0;
    padding: 6px 16px;
    margin-right: 2px;
    font-size: 12px;
}}
QTabBar::tab:selected {{
    background: {bg_med};
    color: {txt};
    border-color: {acc};
    font-weight: 600;
}}
QTabBar::tab:hover:!selected {{
    color: {txt};
    background: {bg_med};
}}
QSpinBox {{
    background: {bg_lt};
    border: 1px solid {border};
    border-radius: 6px;
    color: {txt};
    padding: 4px 4px;
}}
QSpinBox:focus {{
    border-color: {acc};
}}
QSpinBox::up-button, QSpinBox::down-button {{
    background: {bg_med};
    border: none;
    width: 18px;
    border-radius: 0;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
    background: {acc};
}}
QComboBox {{
    background: {bg_lt};
    border: 1px solid {border};
    border-radius: 6px;
    color: {txt};
    padding: 4px 8px;
}}
QComboBox:focus {{
    border-color: {acc};
}}
QComboBox::drop-down {{
    border: none;
    width: 20px;
}}
QComboBox QAbstractItemView {{
    background: {bg_med};
    border: 1px solid {border};
    color: {txt};
    selection-background-color: {acc};
    selection-color: #ffffff;
    outline: none;
}}
"""


STYLESHEET: str = build_stylesheet(_DARK)


# ── Runtime theme switcher ────────────────────────────────────────────────────

def apply_theme(dark: bool) -> None:
    """
    Switch the application theme at runtime and persist the choice to the database.

    Updates all module-level colour globals and re-applies the QSS stylesheet.
    Widgets created *after* this call automatically receive the new colours.
    """
    global BG_DARK, BG_MEDIUM, BG_LIGHT, ACCENT, ACCENT_HOVER
    global TEXT_PRIMARY, TEXT_MUTED, USER_BUBBLE, BOT_BUBBLE, BORDER_COLOR
    global STEP_COLORS, STEP_BORDER_COLORS, STEP_LABEL_COLORS, STYLESHEET

    t = _DARK if dark else _LIGHT
    BG_DARK      = t["BG_DARK"]
    BG_MEDIUM    = t["BG_MEDIUM"]
    BG_LIGHT     = t["BG_LIGHT"]
    ACCENT       = t["ACCENT"]
    ACCENT_HOVER = t["ACCENT_HOVER"]
    TEXT_PRIMARY = t["TEXT_PRIMARY"]
    TEXT_MUTED   = t["TEXT_MUTED"]
    USER_BUBBLE  = t["USER_BUBBLE"]
    BOT_BUBBLE   = t["BOT_BUBBLE"]
    BORDER_COLOR = t["BORDER_COLOR"]
    STEP_COLORS        = t["STEP_COLORS"]
    STEP_BORDER_COLORS = t["STEP_BORDER_COLORS"]
    STEP_LABEL_COLORS  = t["STEP_LABEL_COLORS"]
    STYLESHEET = build_stylesheet(t)

    app = QApplication.instance()
    if app:
        app.setStyleSheet(STYLESHEET)
        palette = QPalette()
        palette.setColor(QPalette.Window,          QColor(BG_DARK))
        palette.setColor(QPalette.WindowText,      QColor(TEXT_PRIMARY))
        palette.setColor(QPalette.Base,            QColor(BG_LIGHT))
        palette.setColor(QPalette.AlternateBase,   QColor(BG_MEDIUM))
        palette.setColor(QPalette.ToolTipBase,     QColor(BG_LIGHT))
        palette.setColor(QPalette.ToolTipText,     QColor(TEXT_PRIMARY))
        palette.setColor(QPalette.Text,            QColor(TEXT_PRIMARY))
        palette.setColor(QPalette.Button,          QColor(BG_MEDIUM))
        palette.setColor(QPalette.ButtonText,      QColor(TEXT_PRIMARY))
        palette.setColor(QPalette.Highlight,       QColor(ACCENT))
        palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
        app.setPalette(palette)

    emitter.theme_changed.emit(dark)
