"""Drag and drop a folder (or a file of it) on the window to open it on Home (item 39)."""

import os

import pytest

from slosh.gui.scan import drop_target


def _videos(tmp_path):
    v = tmp_path / "videos"
    v.mkdir()
    for name in ("exp_0900.mp4", "exp_0950.mp4"):
        (v / name).write_bytes(b"0")
    return v


def test_what_a_drop_opens(tmp_path):
    v = _videos(tmp_path)
    assert drop_target([v]) == (v, None)
    assert drop_target([v / "exp_0950.mp4"]) == (v, "exp_0950.mp4")          # a file: its folder, selected
    assert drop_target([v / "exp_0900.mp4", tmp_path]) == (tmp_path, None)    # a folder wins over files
    assert drop_target([tmp_path / "gone", v / "exp_0900.mp4"]) == (v, "exp_0900.mp4")
    assert drop_target([tmp_path / "gone"]) is None and drop_target([]) is None


pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPoint, QPointF, QSettings, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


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
    monkeypatch.setenv("SLOSH_HOME", str(tmp_path / "ws"))
    from slosh.gui.main_window import MainWindow
    w = MainWindow()
    yield w
    w.close()


_KEEP = []          # the events do not own their QMimeData: keep it alive


def _mime(*paths):
    m = QMimeData()
    _KEEP.append(m)
    m.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    return m


@pytest.mark.filterwarnings("ignore::DeprecationWarning")      # QDragEnterEvent has only that constructor
def test_the_window_accepts_folders_and_files(window, tmp_path):
    v = _videos(tmp_path)
    assert window.acceptDrops()
    ev = QDragEnterEvent(QPoint(10, 10), Qt.CopyAction, _mime(v), Qt.LeftButton, Qt.NoModifier)
    window.dragEnterEvent(ev)
    assert ev.isAccepted() and str(v) in window.statusBar().currentMessage()
    ev = QDragEnterEvent(QPoint(10, 10), Qt.CopyAction, _mime(tmp_path / "gone"), Qt.LeftButton, Qt.NoModifier)
    ev.ignore()
    window.dragEnterEvent(ev)
    assert not ev.isAccepted()                                     # nothing on disk: the cursor says no


def test_a_dropped_folder_opens_on_home(window, tmp_path):
    v = _videos(tmp_path)
    window.show_step("Processing")
    window.dropEvent(QDropEvent(QPointF(10, 10), Qt.CopyAction, _mime(v), Qt.LeftButton, Qt.NoModifier))
    assert window.home.current == v and window.pages.currentWidget() is window.home
    assert window.home.stack.currentIndex() == 1                   # the browser, not the welcome card


def test_a_dropped_file_opens_its_folder_with_it_selected(window, tmp_path):
    v = _videos(tmp_path)
    assert window.open_dropped([v / "exp_0950.mp4"])
    assert window.home.current == v and window.home._current_entry().name == "exp_0950.mp4"


def test_a_drop_of_nothing_on_disk_changes_nothing(window, tmp_path):
    v = _videos(tmp_path)
    window.home.open_folder(v)
    assert not window.open_dropped([tmp_path / "gone"])
    assert window.home.current == v and "Nothing to open" in window.statusBar().currentMessage()


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_a_drag_over_any_page_reaches_the_window(window, tmp_path):
    v = _videos(tmp_path)
    window.home.open_folder(v)
    window.show()
    seen = []
    window.dragEnterEvent = lambda ev: (seen.append("window"), ev.acceptProposedAction())
    ev = QDragEnterEvent(QPoint(5, 5), Qt.CopyAction, _mime(v), Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(window.home.table.viewport(), ev)       # the table does not take drops itself
    assert seen == ["window"] and ev.isAccepted()
    window.show_step("Results")
    ev = QDragEnterEvent(QPoint(5, 5), Qt.CopyAction, _mime(v), Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(window.results, ev)                     # Results keeps its drops (data to plot)
    assert seen == ["window"] and ev.isAccepted()
