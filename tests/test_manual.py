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
    monkeypatch.setattr("slosh.manual.find_manual", lambda: pdf)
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
    monkeypatch.setattr("slosh.manual.find_manual", lambda: pdf)
    window.home.welcome_manual_button.click()          # welcome card
    window.home.manual_button.click()                  # bar of an open folder
    assert urls == [str(pdf), str(pdf)]


def test_no_pdf_yet_explains_where_it_goes(window, opened, monkeypatch):
    urls, boxes = opened
    monkeypatch.setattr("slosh.manual.find_manual", lambda: None)
    window.manual_action.trigger()
    assert not urls and len(boxes) == 1
    assert "not on this computer yet" in boxes[0] and "slosh_manual.pdf" in boxes[0]


# ---------------------------------------------------------------- sections (item 35)
def test_every_page_has_a_section_label_that_exists_in_the_tex():
    tex = (Path(__file__).resolve().parents[1] / "docs" / "manual" / "slosh_manual.tex").read_text(encoding="utf-8")
    assert "destlabel=true" in tex                       # labels become named destinations of the PDF
    from slosh.gui.main_window import STEPS
    keys = {k for *_x, k in STEPS if k}
    assert keys <= set(M.SECTIONS)
    for label, _title in M.SECTIONS.values():
        assert "\\label{" + label + "}" in tex, label


@pytest.mark.parametrize("viewer, expect", [
    (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", ["{v}", "{uri}#nameddest=sec:gui-damping"]),
    ("/usr/bin/firefox", ["{v}", "{uri}#nameddest=sec:gui-damping"]),
    (r"C:\Program Files\Adobe\Acrobat DC\Acrobat\Acrobat.exe", ["{v}", "/A", "nameddest=sec:gui-damping", "{pdf}"]),
    (r"C:\Tools\SumatraPDF.exe", ["{v}", "-named-dest", "sec:gui-damping", "{pdf}"]),
    ("/usr/bin/evince", ["{v}", "--named-dest=sec:gui-damping", "{pdf}"]),
    ("/usr/bin/okular", ["{v}", "{pdf}#sec:gui-damping"]),
    ("/usr/bin/zathura", None),                          # unknown: the PDF is opened at its start
])
def test_command_that_opens_the_pdf_at_a_section(tmp_path, viewer, expect):
    pdf = (tmp_path / "slosh_manual.pdf").resolve()
    got = M.command_for(viewer, pdf, "sec:gui-damping")
    if expect is None:
        assert got is None
    else:
        assert got == [x.format(v=viewer, uri=pdf.as_uri(), pdf=pdf) for x in expect]


def test_the_question_mark_opens_the_section_of_the_page_shown(window, opened, tmp_path, monkeypatch):
    urls, boxes = opened
    pdf = tmp_path / "slosh_manual.pdf"
    pdf.write_bytes(b"%PDF-1.5")
    monkeypatch.setattr("slosh.manual.find_manual", lambda: pdf)
    monkeypatch.setattr("slosh.manual.default_pdf_viewer", lambda: r"C:\x\msedge.exe")
    launched = []
    monkeypatch.setattr("slosh.manual.launch", lambda cmd: launched.append(cmd) or True)
    assert window.menuBar().cornerWidget() is window.help_button and window.help_button.text() == "Manual"
    assert window.page_help_action.shortcut().toString() == "Shift+F1"
    for step, label in (("Home", "sec:gui-home"), ("Damping", "sec:gui-damping"), ("Results", "sec:gui-results")):
        window.show_step(step)
        assert step in window.help_button.toolTip()
        window.help_button.click()
        assert launched[-1][-1].endswith(f"#nameddest={label}")
    window.show_step("Calibration")
    window.page_help_action.trigger()
    assert launched[-1][-1].endswith("#nameddest=sec:gui-calibration") and not urls and not boxes


def test_a_viewer_that_cannot_jump_opens_the_pdf_and_names_the_section(window, opened, tmp_path, monkeypatch):
    urls, boxes = opened
    pdf = tmp_path / "slosh_manual.pdf"
    pdf.write_bytes(b"%PDF-1.5")
    monkeypatch.setattr("slosh.manual.find_manual", lambda: pdf)
    monkeypatch.setattr("slosh.manual.default_pdf_viewer", lambda: None)
    window.show_step("Duffing")
    window.help_button.click()
    assert urls == [str(pdf)] and not boxes
    assert "Duffing" in window.statusBar().currentMessage()


def test_library_dialog_has_its_question_mark(app, opened, tmp_path, monkeypatch):
    urls, _ = opened
    pdf = tmp_path / "slosh_manual.pdf"
    pdf.write_bytes(b"%PDF-1.5")
    monkeypatch.setattr("slosh.manual.find_manual", lambda: pdf)
    monkeypatch.setattr("slosh.manual.default_pdf_viewer", lambda: "/usr/bin/evince")
    launched = []
    monkeypatch.setattr("slosh.manual.launch", lambda cmd: launched.append(cmd) or True)
    monkeypatch.setenv("SLOSH_HOME", str(tmp_path / "ws"))
    from slosh.gui.library_dialog import LibraryDialog
    d = LibraryDialog(None)
    d.help_button.click()
    assert launched == [["/usr/bin/evince", "--named-dest=sec:gui-library", str(pdf)]]
    d.close()
