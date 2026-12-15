"""Interface themes: dark, light or follow the system.

The palette is defined explicitly (it does not depend on what the system
reports) and the style sheet (QSS) is derived from it, so every widget and
highlight changes together. With Qt >= 6.8 the colour scheme is also passed to
the system, which makes the Windows title bar dark in the dark theme.
"""

from __future__ import annotations

from ..i18n import N_

from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

THEMES = {"dark": N_("Dark"), "light": N_("Light"), "system": N_("Follow the system")}
# PNG (not SVG): the SVG image plugin is not part of every PySide6 install.
# check@2x.png next to it is picked automatically on high-DPI screens.
CHECK_ICON = (Path(__file__).parent / "icons" / "check.png").as_posix()
DEFAULT_THEME = "dark"
_LEGACY_THEMES = {"escuro": "dark", "claro": "light", "sistema": "system"}  # earlier versions


# =========================================================================
# saved preference
# =========================================================================
def _settings() -> QSettings:
    return QSettings("slosh", "slosh-gui")


def saved_theme() -> str:
    s = _settings()
    t = s.value("theme")
    if t is None:
        t = _LEGACY_THEMES.get(str(s.value("tema", "")), DEFAULT_THEME)  # earlier key/values
    t = str(t)
    return t if t in THEMES else DEFAULT_THEME


def save_theme(theme: str) -> None:
    _settings().setValue("theme", theme)


# =========================================================================
# palettes
# =========================================================================
def _palette(colors: dict, disabled: QColor) -> QPalette:
    p = QPalette()
    for role, color in colors.items():
        p.setColor(role, QColor(color))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, disabled)
    p.setColor(QPalette.Disabled, QPalette.Highlight, QColor(colors[QPalette.Mid]))
    p.setColor(QPalette.Disabled, QPalette.HighlightedText, disabled)
    return p


def dark_palette() -> QPalette:
    return _palette({
        QPalette.Window: "#1f2023",
        QPalette.WindowText: "#e4e6eb",
        QPalette.Base: "#17181b",
        QPalette.AlternateBase: "#222428",
        QPalette.Text: "#e4e6eb",
        QPalette.PlaceholderText: "#8a8e95",
        QPalette.Button: "#2b2d32",
        QPalette.ButtonText: "#e4e6eb",
        QPalette.BrightText: "#ff6b6b",
        QPalette.Highlight: "#3d8fd9",
        QPalette.HighlightedText: "#ffffff",
        QPalette.Link: "#6eaaff",
        QPalette.LinkVisited: "#b48cff",
        QPalette.ToolTipBase: "#2b2d32",
        QPalette.ToolTipText: "#e4e6eb",
        QPalette.Light: "#3a3d43",
        QPalette.Midlight: "#30333a",
        QPalette.Mid: "#3a3d43",
        QPalette.Dark: "#121315",
        QPalette.Shadow: "#000000",
    }, QColor("#73777e"))


def light_palette() -> QPalette:
    return _palette({
        QPalette.Window: "#efeff1",
        QPalette.WindowText: "#1d1f23",
        QPalette.Base: "#ffffff",
        QPalette.AlternateBase: "#f5f6f8",
        QPalette.Text: "#1d1f23",
        QPalette.PlaceholderText: "#7a7e85",
        QPalette.Button: "#f5f5f7",
        QPalette.ButtonText: "#1d1f23",
        QPalette.BrightText: "#c62828",
        QPalette.Highlight: "#2f7fc8",
        QPalette.HighlightedText: "#ffffff",
        QPalette.Link: "#1a5fb4",
        QPalette.LinkVisited: "#6a3fb4",
        QPalette.ToolTipBase: "#ffffe1",
        QPalette.ToolTipText: "#1d1f23",
        QPalette.Light: "#ffffff",
        QPalette.Midlight: "#e3e4e8",
        QPalette.Mid: "#b8bbc2",
        QPalette.Dark: "#8c9099",
        QPalette.Shadow: "#5a5d63",
    }, QColor("#9a9da4"))


def _system_is_dark(app: QApplication) -> bool:
    hints = app.styleHints()
    if hasattr(hints, "colorScheme"):
        return hints.colorScheme() == Qt.ColorScheme.Dark
    return app.style().standardPalette().color(QPalette.Window).lightness() < 128


# =========================================================================
# style sheet derived from the palette
# =========================================================================
def _rgba(c: QColor, alpha: float) -> str:
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


def stylesheet(pal: QPalette) -> str:
    """QSS derived from the palette: works with the light and the dark theme."""
    text = pal.color(QPalette.WindowText)
    window = pal.color(QPalette.Window)
    accent = pal.color(QPalette.Highlight)
    dark = window.lightness() < 128
    ok, warn, err = ("#6cc070", "#e0a030", "#ff7b72") if dark else ("#1e7d32", "#9a6400", "#c62828")
    muted = _rgba(text, 0.62)
    return f"""
    #sidebarPanel {{ background: {_rgba(text, 0.045)}; border-right: 1px solid {_rgba(text, 0.10)}; }}
    #brand {{ font-size: 18pt; font-weight: 700; padding: 0 20px 10px 20px; }}
    #sidebar {{ background: transparent; border: none; outline: 0; font-size: 10.5pt; }}
    #sidebar::item {{ padding: 9px 14px; margin: 1px 10px; border-radius: 6px; }}
    #sidebar::item:selected {{ background: {accent.name()}; color: {pal.color(QPalette.HighlightedText).name()}; }}
    #sidebar::item:disabled {{ color: {_rgba(text, 0.38)}; }}
    #sidebarPanel QLabel#mutedText {{ padding: 0 20px; }}

    #bigTitle {{ font-size: 30pt; font-weight: 700; }}
    #section {{ font-weight: 600; margin-top: 4px; }}
    #mutedText, #previewSubtitle {{ color: {muted}; }}
    #errorText {{ color: {err}; }}
    #previewTitle {{ font-size: 12pt; font-weight: 600; }}
    #pathLabel {{ font-size: 10.5pt; padding: 0 6px; }}

    QPushButton#primary {{
        background: {accent.name()}; color: {pal.color(QPalette.HighlightedText).name()};
        border: none; border-radius: 6px; padding: 9px 22px; font-size: 11pt; font-weight: 600;
    }}
    QPushButton#primary:hover {{ background: {accent.lighter(115).name()}; }}
    QPushButton#primary:disabled {{ background: {_rgba(text, 0.10)}; color: {_rgba(text, 0.38)}; }}

    /* "?" of the menu bar: the manual at the section of the page shown */
    QToolButton#pageHelp {{ min-height: 20px; max-height: 20px; padding: 0 10px;
        margin: 2px 10px 2px 4px; border: 1.5px solid {accent.name()}; border-radius: 11px;
        color: {accent.name()}; font-weight: 700; font-size: 10pt; }}
    QToolButton#pageHelp:hover {{ background: {accent.name()}; color: {pal.color(QPalette.HighlightedText).name()}; }}

    /* set-up guide: the bar above the pages, its steps, the part of the form it points at */
    #plotChooser {{ background: {_rgba(accent, 0.08)}; border: 1px solid {_rgba(accent, 0.45)};
        border-radius: 6px; }}
    QPushButton#plotGroup {{ border: 1px solid {_rgba(text, 0.25)}; border-radius: 11px; padding: 3px 12px; }}
    QPushButton#plotGroup:hover {{ border-color: {accent.name()}; }}
    QPushButton#plotGroup:checked {{ background: {accent.name()}; color: {pal.color(QPalette.HighlightedText).name()};
        border-color: {accent.name()}; }}
    QPushButton#plotGroup:disabled {{ color: {_rgba(text, 0.30)}; border-color: {_rgba(text, 0.12)}; }}
    QComboBox#plotBox {{ font-weight: 600; }}
    #guideBar {{ background: {_rgba(accent, 0.10)}; border-bottom: 1px solid {_rgba(accent, 0.45)}; }}
    #guideTitle {{ font-weight: 700; }}
    QPushButton#guideStep {{ border: 1px solid {_rgba(text, 0.25)}; border-radius: 11px; padding: 3px 10px;
                             background: transparent; }}
    QPushButton#guideStep[state="done"] {{ color: {ok}; border-color: {ok}; }}
    QPushButton#guideStep[state="current"] {{ background: {accent.name()};
        color: {pal.color(QPalette.HighlightedText).name()}; border-color: {accent.name()}; font-weight: 600; }}
    QPushButton#guideStep[state="todo"] {{ color: {_rgba(text, 0.50)}; }}
    QPushButton#guideStep:disabled {{ color: {_rgba(text, 0.30)}; border-color: {_rgba(text, 0.12)}; }}
    /* Home: progress of the experiment (Configuration → … → Duffing) */
    QPushButton#progressStep {{ border: 1px solid {_rgba(text, 0.25)}; border-radius: 11px; padding: 3px 11px;
                                min-height: 16px; background: transparent; }}  /* < 2 × radius: square corners */
    QPushButton#progressStep:hover {{ border-color: {accent.name()}; }}
    QPushButton#progressStep[state="done"] {{ color: {ok}; border-color: {ok}; }}
    QPushButton#progressStep[state="partial"] {{ color: {warn}; border-color: {warn}; font-weight: 600; }}
    QPushButton#progressStep[state="todo"] {{ color: {accent.name()}; border-color: {accent.name()}; }}
    QPushButton#progressStep[state="off"] {{ color: {_rgba(text, 0.38)}; border-color: {_rgba(text, 0.12)}; }}
    QLabel#progressArrow {{ color: {_rgba(text, 0.40)}; }}
    #guideProblem {{ color: {warn}; }}
    #guideDone {{ color: {ok}; }}
    QGroupBox[guide="true"] {{ border: 2px solid {accent.name()}; border-radius: 6px; margin-top: 1.4em;
                               padding-top: 6px; }}
    QGroupBox[guide="true"]::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px;
                                      color: {accent.name()}; font-weight: 700; }}
    #notReady {{ color: {warn}; font-weight: 600; }}

    /* tick boxes drawn explicitly: the default ones vanish on dark rows */
    QCheckBox::indicator, QTreeView::indicator, QListView::indicator {{
        width: 14px; height: 14px; border: 1px solid {_rgba(text, 0.50)}; border-radius: 3px;
        background: {pal.color(QPalette.Base).name()};
    }}
    QCheckBox::indicator:hover, QTreeView::indicator:hover, QListView::indicator:hover {{
        border-color: {accent.name()}; }}
    QCheckBox::indicator:checked, QTreeView::indicator:checked, QListView::indicator:checked {{
        background: {accent.name()}; border-color: {accent.name()}; image: url("{CHECK_ICON}");
    }}
    QCheckBox::indicator:disabled, QTreeView::indicator:disabled, QListView::indicator:disabled {{
        border-color: {_rgba(text, 0.20)}; }}

    QListWidget#recentList {{ border: 1px solid {_rgba(text, 0.12)}; border-radius: 6px; }}
    QListWidget#recentList::item {{ padding: 7px 6px; }}

    QLabel#chip {{
        border: 1px solid {_rgba(text, 0.18)}; border-radius: 11px;
        padding: 3px 11px; background: {_rgba(text, 0.04)};
    }}
    QLabel#chip[state="ok"]   {{ color: {ok};   border-color: {ok}; }}
    QLabel#chip[state="warn"] {{ color: {warn}; border-color: {warn}; }}

    /* Processing page */
    #bottomBar {{ border-top: 1px solid {_rgba(text, 0.12)}; }}
    #barSeparator {{ color: {_rgba(text, 0.18)}; }}
    #infoBox {{ border: 1px solid {_rgba(text, 0.12)}; border-radius: 6px; background: {_rgba(text, 0.03)}; }}
    QFrame#errorRow {{ border: 1px solid {warn}; border-radius: 6px; background: {_rgba(text, 0.03)}; }}
    #infoStrong {{ font-weight: 600; }}
    QDockWidget {{ font-weight: 600; }}
    QDockWidget > QWidget {{ font-weight: normal; }}
    QDockWidget::title {{ background: {_rgba(text, 0.06)}; padding: 4px 8px; border-radius: 4px; }}
    QMainWindow::separator {{ background: {_rgba(text, 0.06)}; width: 6px; height: 6px; }}
    QMainWindow::separator:hover {{ background: {_rgba(accent, 0.55)}; }}
    QTabBar::tab {{ padding: 4px 12px; }}

    /* ⓘ panels of the Configuration page */
    QFrame#infoPopup {{ background: {pal.color(QPalette.ToolTipBase).name()};
                        border: 1px solid {_rgba(text, 0.30)}; border-radius: 8px; }}
    QFrame#infoPopup QScrollArea, QFrame#infoPopup QScrollArea > QWidget > QWidget {{ background: transparent; }}
    #infoPopupTitle {{ font-weight: 700; font-size: 11pt; color: {pal.color(QPalette.ToolTipText).name()}; }}
    #infoPopupText {{ color: {pal.color(QPalette.ToolTipText).name()}; }}
    #frameCaption {{ color: {muted}; font-family: Consolas, "DejaVu Sans Mono", monospace; font-size: 8.5pt; }}
    QPushButton#linkButton {{ border: none; background: transparent; color: {pal.color(QPalette.Link).name()};
                              padding: 3px 6px; text-decoration: underline; }}
    QProgressBar {{ border: 1px solid {_rgba(text, 0.18)}; border-radius: 4px; text-align: center;
                    background: {_rgba(text, 0.05)}; min-height: 16px; }}
    QProgressBar::chunk {{ background: {_rgba(accent, 0.75)}; border-radius: 3px; }}
    QTreeWidget {{ border: 1px solid {_rgba(text, 0.12)}; }}
    QTreeWidget::item {{ padding: 3px 2px; }}
    QPlainTextEdit {{ border: 1px solid {_rgba(text, 0.12)}; }}

    QTableView {{ border: 1px solid {_rgba(text, 0.12)}; }}
    QTableView::item {{ padding: 3px 6px; }}
    QToolTip {{ color: {pal.color(QPalette.ToolTipText).name()};
                background: {pal.color(QPalette.ToolTipBase).name()};
                border: 1px solid {_rgba(text, 0.25)}; padding: 4px; }}
    """


# =========================================================================
# applying a theme
# =========================================================================
def apply_theme(app: QApplication, theme: str) -> str:
    """Applies ``'dark'``, ``'light'`` or ``'system'``. Returns the effective theme."""
    if theme not in THEMES:
        theme = DEFAULT_THEME
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme"):   # Qt >= 6.8: the Windows title bar follows
        scheme = {"dark": Qt.ColorScheme.Dark, "light": Qt.ColorScheme.Light,
                  "system": Qt.ColorScheme.Unknown}[theme]
        hints.setColorScheme(scheme)

    effective = theme
    if theme == "system":
        effective = "dark" if _system_is_dark(app) else "light"
    pal = dark_palette() if effective == "dark" else light_palette()
    app.setPalette(pal)
    app.setStyleSheet(stylesheet(pal))
    return effective
