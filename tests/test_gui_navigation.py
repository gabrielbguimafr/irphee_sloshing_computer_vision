"""Navigation (items 56–59): command palette, sidebar with the steps, where the user left off,
the list of keyboard shortcuts."""

import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from test_gui_progress import _dat, _folder  # noqa: E402

from slosh.gui.commands import Command, norm, search  # noqa: E402


@pytest.fixture(scope="module")
def app():
    QSettings.setDefaultFormat(QSettings.IniFormat)
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def make_window(app, tmp_path, monkeypatch):
    path = str(tmp_path / "cfg.ini")
    f = lambda: QSettings(path, QSettings.IniFormat)  # noqa: E731
    for mod in ("home", "theme", "processing", "main_window", "figure_export"):
        monkeypatch.setattr(f"slosh.gui.{mod}._settings", f)
    monkeypatch.setenv("SLOSH_HOME", str(tmp_path / "ws"))
    from slosh.gui.main_window import MainWindow
    made = []

    def make():
        w = MainWindow()
        made.append(w)
        return w
    yield make
    for w in made:
        w.close()


# ------------------------------------------------------------------ palette (no Qt)
def test_search_ignores_accents_and_ranks_the_start_first():
    cmds = [Command("Go to Calibration", lambda: None, "Page", "calibrar calibracao"),
            Command("Go to Damping", lambda: None, "Page", "amortecimento"),
            Command("0960 · Ω 0.960 — CM X series", lambda: None, "Video", "0960 0.960"),
            Command("Tick the outdated videos", lambda: None, "Processing", enabled=False)]
    assert norm("Calibração") == "calibracao"
    assert [c.label for c in search(cmds, "calibração")] == ["Go to Calibration"]
    assert search(cmds, "amortec")[0].label == "Go to Damping"
    assert search(cmds, "0960 cm")[0].label.startswith("0960")
    assert search(cmds, "outdated") == []                    # not possible now: not offered
    assert len(search(cmds, "")) == 3


# ------------------------------------------------------------------ the window
def test_the_palette_goes_to_a_page_and_to_a_video(make_window, tmp_path, monkeypatch):
    w = make_window()
    v, cfg = _folder(tmp_path)
    w.home.open_folder(v)
    w.processing.load_config(cfg)
    labels = [c.label for c in w.commands()]
    assert "Go to Damping" in labels and "Keyboard shortcuts" in labels and "Quit" in labels
    assert "0950 · Ω 0.950 — in the queue" in labels
    chosen = []

    def run(dlg, text):
        dlg.edit.setText(text)
        dlg.run_current()
        chosen.append(dlg.chosen.label if dlg.chosen else None)
        return 1
    monkeypatch.setattr(w, "_exec_palette", lambda dlg: run(dlg, "amortecimento"))
    w.show_palette()
    assert chosen[-1] == "Go to Damping" and w.current_page_key() == "damping"
    monkeypatch.setattr(w, "_exec_palette", lambda dlg: run(dlg, "0950 queue"))
    w.show_palette()
    assert w.current_page_key() == "processing"
    t = w.processing.tree
    assert w.processing.queue.jobs[t.currentItem().data(0, 0x0100)].freq == "0950"
    _dat(tmp_path / "out" / "data" / "cm_x_0900.dat", [(t / 60, 0.0) for t in range(1, 61)])
    monkeypatch.setattr(w, "_exec_palette", lambda dlg: run(dlg, "0900 cm x"))
    w.show_palette()
    assert w.current_page_key() == "results" and w.results.current_view().key == "s_cm_x"
    assert w.results.selected_items() == ["0900"]


def test_the_sidebar_shows_the_steps_of_the_folder(make_window, tmp_path):
    w = make_window()
    other = tmp_path / "other"
    other.mkdir()
    (other / "x_0900.mp4").write_bytes(b"0")
    w.home.open_folder(other)                                          # no configuration for these videos
    assert w.sidebar.item(1).text() == "Configuration  ○" and w.sidebar_state("Calibration") == "off"
    assert "Needs a configuration first" in w.sidebar.item(2).toolTip()
    v, _cfg = _folder(tmp_path)
    w.home.open_folder(v)
    assert w.sidebar_state("Configuration") == "done" and w.sidebar.item(1).text() == "Configuration  ✓"


def test_shortcuts_listed_are_the_ones_defined(make_window):
    from PySide6.QtGui import QKeySequence

    from slosh.gui.shortcuts import SHORTCUTS, ShortcutsDialog
    w = make_window()
    defined = {a.shortcut().toString(QKeySequence.PortableText) for a in w.findChildren(QAction)}
    defined |= {a.shortcut().toString() for a in w.findChildren(QAction)}
    for where, keys, _what in SHORTCUTS:
        if where == "Anywhere" and "…" not in keys:
            assert keys in defined, keys
    assert {f"Ctrl+{i}" for i in range(1, 8)} <= defined
    assert w.configuration.save_button.shortcut().toString() == "Ctrl+S"
    assert w.processing.focus_action.shortcut().toString() == "F11"
    d = ShortcutsDialog(w)
    assert d.rows() == len(SHORTCUTS)
    d.filter.setText("undo")
    assert d.rows() == 2                                              # Configuration and Calibration
    d.filter.setText("zzzz")
    assert d.rows() == 0


def test_the_next_session_starts_where_this_one_left_off(make_window, tmp_path):
    v, cfg = _folder(tmp_path)
    _dat(tmp_path / "out" / "data" / "cm_x_0900.dat", [(t / 60, 0.0) for t in range(1, 61)])
    w = make_window()
    w.remember_session = True
    w.home.open_folder(v)
    w.results.add_folder(tmp_path / "out" / "data", "my results")
    w.results.select_view("s_cm_x")
    w.results.legend_box.setChecked(False)
    w.show_step("Results")
    w.close()                                                         # saved when the window closes
    again = make_window()
    assert again.restore_session() == []
    assert again.home.current == v and again.current_page_key() == "results"
    r = again.results
    assert [s.label for s in r.sets] == ["my results"] and r.current_view().key == "s_cm_x"
    assert not r.legend_box.isChecked() and r.selected_items() == ["0900"]
    import shutil
    shutil.rmtree(tmp_path / "out")
    third = make_window()
    missing = third.restore_session()
    assert any("data" in m for m in missing) and third.results.sets == []
