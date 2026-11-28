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


def _videos(folder, codes=("0900", "0950")):
    folder.mkdir(parents=True, exist_ok=True)
    for c in codes:
        (folder / f"064_4000_{c}.mp4").write_bytes(b"0")


def test_process_these_videos_uses_the_configuration_of_the_folder(app, window, tmp_path, monkeypatch):
    from pathlib import Path
    exp = tmp_path / "with_config"
    _videos(exp)
    src = Path(__file__).parents[1] / "configs" / "example_064_4000.toml"
    text = src.read_text(encoding="utf-8").replace('"../../0_64_por_cento/4000/064_4000_{freq}.mp4"',
                                                    f'"{(exp / "064_4000_{freq}.mp4").as_posix()}"')
    (exp / "mine.toml").write_text(text, encoding="utf-8")
    window.home.open_folder(exp)
    assert window.home.process_button.isEnabled()
    window.processing.load_config(src)                           # another configuration is open
    seen = {}
    out = tmp_path / "elsewhere"

    def run_dialog(dlg):                                         # the dialog shows where the results go
        seen["configs"] = list(dlg.configs)
        seen["data"] = dlg.data_label.text()
        dlg._set_output(out)                                     # "Results folder…" in the dialog
        seen["data_after"], seen["source"] = dlg.data_label.text(), dlg.source_label.text()
        return 1                                                 # accepted

    monkeypatch.setattr(type(window), "_exec_process_dialog", staticmethod(run_dialog))
    window.home.process_button.click()
    app.processEvents()
    assert seen["configs"] == [exp / "mine.toml"]
    assert "results" in seen["data"] and seen["data"] != seen["data_after"]
    assert str(out / "data") in seen["data_after"] and "Chosen in the interface" in seen["source"]
    assert Path(window.processing.cfg_path) == exp / "mine.toml"
    assert window.processing.cfg.output_data == out / "data"        # Processing uses the folder chosen there
    assert window.pages.currentWidget() is window.processing


def test_process_these_videos_offers_a_new_configuration(app, window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QInputDialog, QMessageBox
    exp = tmp_path / "064_1234"
    _videos(exp, ("0900", "0950", "1000"))
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.Yes)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (k.get("text", ""), True))
    window.home.open_folder(exp)
    window.home.process_button.click()
    app.processEvents()
    c = window.configuration
    assert asked and "No configuration uses the videos of 064_1234" in asked[0]
    assert window.pages.currentWidget() is c
    assert c.name_edit.text() == "064_1234" and c.video_edit.text() == (exp / "064_4000_{freq}.mp4").as_posix()
    assert c.runs.rowCount() == 3 and c.runs.item(0, 0).text() == "0900"
    empty = tmp_path / "empty"
    empty.mkdir()
    window.home.open_folder(empty)
    assert not window.home.process_button.isEnabled()


def test_closing_asks_first_then_waits_for_the_processing(window, app, monkeypatch):
    """The questions come before anything is stopped (a "No" or "Cancel" leaves the
    processing running), and the window closes only once the work really ended,
    without blocking the interface meanwhile."""
    import time

    from PySide6.QtWidgets import QMessageBox

    import slosh.gui.main_window as MW

    w = window
    busy, stopped, asked = {"on": True}, [], []
    answer = {"v": QMessageBox.No}

    class Box:
        Yes, No = QMessageBox.Yes, QMessageBox.No

        @staticmethod
        def question(parent, title, *a, **k):
            asked.append(title)
            return answer["v"]

    monkeypatch.setattr(MW, "QMessageBox", Box)
    monkeypatch.setattr(w.processing, "is_running", lambda: busy["on"])
    monkeypatch.setattr(w.processing, "request_stop", lambda: stopped.append("processing"))
    w.show()

    w.close()                                                     # "No": keep processing
    assert w.isVisible() and asked == ["Processing is running"] and not stopped

    answer["v"] = QMessageBox.Yes                                 # "Yes", but the configuration
    monkeypatch.setattr(w.configuration, "_confirm_discard", lambda: False)   # has unsaved changes: Cancel
    w.close()
    assert w.isVisible() and not stopped

    monkeypatch.setattr(w.configuration, "_confirm_discard", lambda: True)
    w.close()
    assert stopped == ["processing"] and w.isVisible() and not w.pages.isEnabled()   # waiting
    n = len(asked)
    w.close()                                                     # closing again while waiting: no new question
    assert len(asked) == n and w.isVisible()

    busy["on"] = False                                            # the worker ended
    t0 = time.time()
    while w.isVisible() and time.time() - t0 < 3:
        app.processEvents()
        time.sleep(0.02)
    assert not w.isVisible()
