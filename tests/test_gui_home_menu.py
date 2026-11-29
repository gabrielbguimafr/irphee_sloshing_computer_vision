"""Home: right-click menu of the rows (Process, Show in Results, file explorer, Copy path)."""

import os
from pathlib import Path

import numpy as np
import pytest

from slosh.gui.reveal import reveal_command

CONFIG = """
name = "t"
[paths]
video = "videos/exp_{freq}.mp4"
output_data = "out/data"
output_figures = "out/figures"
[tank]
width_mm = 500
water_depth_mm = 400
[roi]
y_min = 1
y_max = 40
x_min = 1
x_max = 60
[roi_dots]
y_min = 41
y_max = 50
x_min = 1
x_max = 60
[runs]
freq    = ["0900", "0950"]
t_start = [1, 1]
t_end   = [2, 2]
"""


def test_reveal_command_of_each_system(tmp_path):
    f = tmp_path / "a b" / "exp_0900.mp4"
    assert reveal_command(f, "win32") == ("explorer.exe", [], f'/select,"{f}"')
    assert reveal_command(f, "darwin") == ("open", ["-R", str(f)], "")
    assert reveal_command(f, "linux") is None                    # the folder is opened instead


pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module")
def app():
    QSettings.setDefaultFormat(QSettings.IniFormat)
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def home(app, tmp_path, monkeypatch):
    path = str(tmp_path / "cfg.ini")
    f = lambda: QSettings(path, QSettings.IniFormat)  # noqa: E731
    for mod in ("home", "processing"):
        monkeypatch.setattr(f"slosh.gui.{mod}._settings", f)
    monkeypatch.setenv("SLOSH_HOME", str(tmp_path / "ws"))
    v = tmp_path / "videos"
    v.mkdir()
    for name in ("exp_0900.mp4", "exp_0950.mp4", "exp_1000d.mp4"):
        (v / name).write_bytes(b"0")
    (tmp_path / "t.toml").write_text(CONFIG, encoding="utf-8")
    data = tmp_path / "out" / "data"
    data.mkdir(parents=True)
    np.savetxt(data / "cm_x_0900.dat", [[0.0, 1.0]])
    np.savetxt(v / "notes.dat", [[0.0, 1.0]])
    from slosh.gui.home import HomePage
    h = HomePage()
    h.resize(1200, 700)
    h.show()
    h.open_folder(v)
    yield h
    h.close()


def _select(home, *names):
    sm = home.table.selectionModel()
    sm.clearSelection()
    for r in range(home.proxy.rowCount()):
        i = home.proxy.index(r, 0)
        if i.data(home_role()).name in names:
            sm.select(i, sm.SelectionFlag.Select | sm.SelectionFlag.Rows)
            sm.setCurrentIndex(i, sm.SelectionFlag.NoUpdate)


def home_role():
    from slosh.gui.home import ROLE_ENTRY
    return ROLE_ENTRY


def _entry(home, name):
    return next(e for e in home._items if e.name == name)


def _actions(menu):
    return {a.text(): a for a in menu.actions() if not a.isSeparator()}


def test_menu_of_a_processed_video(home):
    _select(home, "exp_0900.mp4")
    m = _actions(home.row_menu(_entry(home, "exp_0900.mp4")))
    assert list(m) == ["Process exp_0900.mp4", "Show in Results", "Open in file explorer", "Copy path"]
    assert all(a.isEnabled() for a in m.values())
    sent, asked = [], []
    home.show_in_results.connect(sent.append)
    home.process_requested.connect(lambda folder, codes: asked.append((folder, codes)))
    m["Show in Results"].trigger()
    assert sent == [home.current.parent / "out" / "data"]         # the data folder of its result
    m["Process exp_0900.mp4"].trigger()
    assert asked == [(home.current, ["0900"])]


def test_several_rows_and_copy_paths(home):
    _select(home, "exp_0900.mp4", "exp_0950.mp4")
    m = _actions(home.row_menu(_entry(home, "exp_0950.mp4")))
    assert "Process 2 selected videos" in m and "Copy 2 paths" in m
    m["Copy 2 paths"].trigger()
    v = home.current
    assert QApplication.clipboard().text() == f"{v / 'exp_0900.mp4'}\n{v / 'exp_0950.mp4'}"


def test_show_in_results_only_where_there_is_something_to_plot(home):
    _select(home, "exp_0950.mp4")                                  # not processed yet
    assert not _actions(home.row_menu(_entry(home, "exp_0950.mp4")))["Show in Results"].isEnabled()
    _select(home, "notes.dat")
    m = _actions(home.row_menu(_entry(home, "notes.dat")))
    assert m["Show in Results"].isEnabled() and not m["Process"].isEnabled()
    _select(home, "exp_1000d.mp4")                                 # free decay: to the Damping page
    assert "Process exp_1000d.mp4 in Damping" in _actions(home.row_menu(_entry(home, "exp_1000d.mp4")))


def test_open_in_file_explorer_reveals_the_row_clicked(home, monkeypatch):
    shown = []
    monkeypatch.setattr("slosh.gui.reveal.reveal", lambda p: shown.append(Path(p)) or True)
    _select(home, "exp_0950.mp4")
    _actions(home.row_menu(_entry(home, "exp_0950.mp4")))["Open in file explorer"].trigger()
    assert shown == [home.current / "exp_0950.mp4"]


def test_right_click_outside_the_selection_selects_that_row(home, monkeypatch):
    opened = []
    monkeypatch.setattr(home, "_exec_menu", lambda menu, _where: opened.append([x.text() for x in menu.actions()]))
    _select(home, "exp_0900.mp4", "exp_0950.mp4")
    row = next(r for r in range(home.proxy.rowCount())
               if home.proxy.index(r, 0).data(home_role()).name == "exp_1000d.mp4")
    pos = home.table.visualRect(home.proxy.index(row, 0)).center()
    home._row_menu(pos)
    assert [e.name for e in home.selected_entries()] == ["exp_1000d.mp4"]
    assert opened and "Copy path" in opened[0]
    _select(home, "exp_0900.mp4", "exp_0950.mp4")                  # inside the selection: kept
    row = next(r for r in range(home.proxy.rowCount())
               if home.proxy.index(r, 0).data(home_role()).name == "exp_0950.mp4")
    home._row_menu(home.table.visualRect(home.proxy.index(row, 0)).center())
    assert len(home.selected_entries()) == 2 and "Copy 2 paths" in opened[-1]
