"""The window opens, lists the folder, filters, navigates and previews (Qt offscreen)."""

import os

import numpy as np
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, QThreadPool  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module")
def app():
    QSettings.setDefaultFormat(QSettings.IniFormat)
    a = QApplication.instance() or QApplication([])
    yield a


@pytest.fixture
def ini(tmp_path, monkeypatch):
    # never touch the user's real recent folders / theme
    path = str(tmp_path / "cfg.ini")
    f = lambda: QSettings(path, QSettings.IniFormat)  # noqa: E731
    monkeypatch.setattr("slosh.gui.home._settings", f)
    monkeypatch.setattr("slosh.gui.theme._settings", f)
    monkeypatch.setattr("slosh.gui.processing._settings", f)
    return f


@pytest.fixture
def window(app, ini):
    from slosh.gui.main_window import MainWindow

    w = MainWindow()
    yield w
    w.close()


def _wait_preview(app):
    QThreadPool.globalInstance().waitForDone(5000)
    app.processEvents()


def test_open_folder_filter_and_navigate(app, window, tmp_path):
    exp = tmp_path / "experiment"
    (exp / "dados_brutos").mkdir(parents=True)
    for n in ["064_4000_0900.mp4", "064_4000_0950.mp4", "notes.txt"]:
        (exp / n).write_bytes(b"0")
    np.savetxt(exp / "dados_brutos" / "dados_fase.dat", [[0.9, -5.0], [0.95, -140.0]])

    h = window.home
    h.open_folder(exp)
    assert h.stack.currentIndex() == 1
    assert h.model.rowCount() == 4                      # folder + 3 files
    assert h.proxy.index(0, 0).data() == "dados_brutos"  # folders first
    assert "slosh" in window.windowTitle() and "experiment" in window.windowTitle()

    # category filter and search
    h.category_box.setCurrentIndex(h.category_box.findData("Videos"))
    assert h.proxy.rowCount() == 2
    h.search_edit.setText("0950")
    assert h.proxy.rowCount() == 1
    h.search_edit.clear()
    h.category_box.setCurrentIndex(0)

    # open the sub-folder, preview the legacy .dat and go back up
    h.navigate(exp / "dados_brutos")
    assert h.model.rowCount() == 1
    h.table.setCurrentIndex(h.proxy.index(0, 0))
    _wait_preview(app)
    assert h.preview.title.text() == "dados_fase.dat"
    assert h.preview.stack.currentIndex() == 1
    assert "-1.4" in h.preview.text.toPlainText()   # np.savetxt writes -1.4e+02
    h.go_up()
    assert h.current == exp

    # the opened folder goes to the recent list
    from slosh.gui.home import recent_folders
    assert recent_folders()[0] == str(exp)


def test_recent_folders_from_earlier_versions_are_kept(app, ini, tmp_path):
    from slosh.gui.home import recent_folders

    ini().setValue("recentes", [str(tmp_path)])   # key written by earlier versions
    assert recent_folders() == [str(tmp_path)]


def test_invalid_video_preview_does_not_crash(app, window, tmp_path):
    (tmp_path / "v").mkdir()
    (tmp_path / "v" / "064_1_0900.mp4").write_bytes(b"this is not a video")
    h = window.home
    h.open_folder(tmp_path / "v")
    h.table.setCurrentIndex(h.proxy.index(0, 0))
    _wait_preview(app)
    assert h.preview.stack.currentIndex() == 1  # shows the error message, no exception
