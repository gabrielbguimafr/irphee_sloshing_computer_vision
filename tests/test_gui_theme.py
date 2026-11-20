"""Interface themes (Qt offscreen)."""

import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtGui import QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    a.setStyle("Fusion")
    yield a


@pytest.fixture
def ini(tmp_path, monkeypatch):
    path = str(tmp_path / "cfg.ini")
    f = lambda: QSettings(path, QSettings.IniFormat)  # noqa: E731
    monkeypatch.setattr("slosh.gui.theme._settings", f)
    monkeypatch.setattr("slosh.gui.home._settings", f)
    return f


def _is_dark(app):
    return app.palette().color(QPalette.Window).lightness() < 128


def test_palettes_and_stylesheet(app):
    from slosh.gui.theme import apply_theme

    assert apply_theme(app, "dark") == "dark" and _is_dark(app)
    assert "#6cc070" in app.styleSheet()          # green of the dark theme
    assert apply_theme(app, "light") == "light" and not _is_dark(app)
    assert "#1e7d32" in app.styleSheet()          # green of the light theme
    assert apply_theme(app, "system") in ("dark", "light")
    assert apply_theme(app, "nonexistent") == "dark"   # falls back to the default


def test_default_is_dark_and_choice_is_remembered(app, ini):
    from slosh.gui.theme import save_theme, saved_theme

    assert saved_theme() == "dark"
    save_theme("light")
    assert saved_theme() == "light"


def test_theme_saved_by_earlier_versions_is_kept(app, ini):
    from slosh.gui.theme import saved_theme

    ini().setValue("tema", "claro")   # key/value written by earlier (Portuguese) versions
    assert saved_theme() == "light"


def test_menu_switches_theme(app, ini):
    from slosh.gui.main_window import MainWindow
    from slosh.gui.theme import apply_theme, saved_theme

    apply_theme(app, saved_theme())
    w = MainWindow()
    checked = next(a for a in w._theme_group.actions() if a.isChecked())
    assert checked.data() == "dark" and _is_dark(app)

    w.set_theme("light")
    assert saved_theme() == "light" and not _is_dark(app)
    # switching from "system" to "dark" must not be undone by the system notification
    w.set_theme("system")
    w.set_theme("dark")
    w._system_theme_changed()
    assert saved_theme() == "dark" and _is_dark(app)
    w.close()
