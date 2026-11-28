"""The manual (PDF) can be opened from Home and from Help → Manual (F1)."""

import os
from pathlib import Path

import pytest

from slosh import manual as M

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


# ---------------------------------------------------------------- where (no Qt)
def test_the_pdf_is_looked_for_next_to_the_tex_and_in_the_package(monkeypatch):
    monkeypatch.delenv(M.ENV_MANUAL, raising=False)
    where = M.expected_locations()
    assert where[-1].parts[-3:] == ("slosh", "docs", "slosh_manual.pdf")          # package data
    if M.source_root() is not None:                                              # running from the folder
        assert where[0] == M.source_root() / "docs" / "manual" / "slosh_manual.pdf"
        assert M.manual_source() is not None and M.manual_source().name == "slosh_manual.tex"


def test_env_variable_wins_and_missing_files_give_none(tmp_path, monkeypatch):
    pdf = tmp_path / "shared" / "manual.pdf"
    monkeypatch.setenv(M.ENV_MANUAL, str(pdf))
    monkeypatch.setattr(M, "source_root", lambda: tmp_path / "no_slosh_here")
    monkeypatch.setattr(M, "__file__", str(tmp_path / "pkg" / "manual.py"))
    assert M.expected_locations()[0] == pdf
    assert M.find_manual() is None                                               # not compiled yet
    pdf.parent.mkdir()
    pdf.write_bytes(b"%PDF-1.5")
    assert M.find_manual() == pdf


# ---------------------------------------------------------------- interface
@pytest.fixture(scope="module")
def app():
    QSettings.setDefaultFormat(QSettings.IniFormat)
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    path = str(tmp_path / "cfg.ini")
    f = lambda: QSettings(path, QSettings.IniFormat)  # noqa: E731
    for mod in ("home", "theme", "processing"):
        monkeypatch.setattr(f"slosh.gui.{mod}._settings", f)
    from slosh.gui.main_window import MainWindow
    w = MainWindow()
    yield w
    w.close()


@pytest.fixture
def opened(monkeypatch):
    """URLs handed to the system viewer, and the 'not found' messages shown."""
    import slosh.gui.manual as GM
    urls, boxes = [], []
    monkeypatch.setattr(GM.QDesktopServices, "openUrl", lambda url: urls.append(str(Path(url.toLocalFile()))) or True)
    monkeypatch.setattr(GM.QMessageBox, "exec", lambda self: boxes.append(self.text()) or 0)
    return urls, boxes


def test_help_manual_has_f1_and_opens_the_pdf(window, opened, tmp_path, monkeypatch):
    urls, boxes = opened
    pdf = tmp_path / "slosh_manual.pdf"
    pdf.write_bytes(b"%PDF-1.5")
    monkeypatch.setattr("slosh.gui.manual.find_manual", lambda: pdf)
    a = window.manual_action
    assert a.shortcut().toString() == "F1"
    help_menu = next(m.menu() for m in window.menuBar().actions() if m.text() == "&Help")
    assert a in help_menu.actions()
    a.trigger()
    assert urls == [str(pdf)] and not boxes


def test_home_buttons_open_the_manual(window, opened, tmp_path, monkeypatch):
    urls, _ = opened
    pdf = tmp_path / "slosh_manual.pdf"
    pdf.write_bytes(b"%PDF-1.5")
    monkeypatch.setattr("slosh.gui.manual.find_manual", lambda: pdf)
    window.home.welcome_manual_button.click()          # welcome card
    window.home.manual_button.click()                  # bar of an open folder
    assert urls == [str(pdf), str(pdf)]


def test_no_pdf_yet_explains_where_it_goes(window, opened, monkeypatch):
    urls, boxes = opened
    monkeypatch.setattr("slosh.gui.manual.find_manual", lambda: None)
    window.manual_action.trigger()
    assert not urls and len(boxes) == 1
    assert "not on this computer yet" in boxes[0] and "slosh_manual.pdf" in boxes[0]
