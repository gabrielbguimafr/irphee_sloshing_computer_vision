"""No video is processed without a complete configuration: Processing with no configuration,
Start blocked with a "Fix" step, the set-up guide (new and completed configurations) and the
videos selected on Home (Qt offscreen)."""

import os
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox, QPushButton  # noqa: E402

CONFIG = """
name = "mine"
[paths]
video = "exp_{freq}.mp4"
output_data = "out/data"
output_figures = "out/figures"
[tank]
width_mm = 500
water_depth_mm = 120
[roi]
y_min = Y0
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


@pytest.fixture(scope="module")
def app():
    QSettings.setDefaultFormat(QSettings.IniFormat)
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def ini(tmp_path, monkeypatch):
    path = str(tmp_path / "cfg.ini")
    f = lambda: QSettings(path, QSettings.IniFormat)  # noqa: E731
    for mod in ("home", "theme", "processing"):
        monkeypatch.setattr(f"slosh.gui.{mod}._settings", f)
    monkeypatch.setattr("slosh.gui.configuration.results_dir", lambda: tmp_path / "results")
    return f


@pytest.fixture
def window(app, ini):
    from slosh.gui.main_window import MainWindow
    w = MainWindow()
    w.show()
    yield w
    w.close()


def _videos(folder: Path, codes):
    folder.mkdir(parents=True, exist_ok=True)
    for c in codes:
        (folder / f"exp_{c}.mp4").write_bytes(b"0")


def _buttons(page):
    lay = page.config_info
    return [lay.itemAt(i).widget() for i in range(lay.count())
            if isinstance(lay.itemAt(i).widget(), QPushButton)]


def test_processing_never_loads_a_configuration_of_other_videos(app, window, tmp_path):
    p = window.processing
    assert p.cfg is None and p.cfg_path is None                       # fresh start: no example loaded
    assert "no configuration loaded" in p.config_box.itemText(0)
    assert any(b.text() == "Create a configuration…" for b in _buttons(p))
    assert not p.start_button.isEnabled()
    other = tmp_path / "other"
    _videos(other, ["0900"])
    (other / "mine.toml").write_text(CONFIG.replace("Y0", "1"), encoding="utf-8")
    window.home.open_folder(other)
    assert p.cfg_path == other / "mine.toml"                          # its own configuration
    new = tmp_path / "new"
    _videos(new, ["0900", "0950"])
    window.home.open_folder(new)                                      # videos no configuration uses
    assert p.cfg is None and len(p.queue) == 0
    assert any("No configuration uses the videos of new" in (w.text() if hasattr(w, "text") else "")
               for w in (p.config_info.itemAt(i).widget() for i in range(p.config_info.count())) if w)
    results = tmp_path / "results_only"
    results.mkdir()
    window.home.open_folder(other)
    window.home.open_folder(results)                                  # no videos: the configuration stays
    assert p.cfg_path == other / "mine.toml"


def test_start_is_blocked_until_the_configuration_is_complete(app, window, tmp_path, monkeypatch):
    p = window.processing
    exp = tmp_path / "exp"
    _videos(exp, ["0900", "0950"])
    path = exp / "mine.toml"
    path.write_text(CONFIG.replace("Y0", "1").replace("y_max = 40\nx_min = 1\nx_max = 60",
                                                      "y_max = 100\nx_min = 1\nx_max = 100"), encoding="utf-8")
    p.load_config(path)
    p.all_button.click()
    assert p.queue.remaining() == 2 and not p.start_button.isEnabled()
    assert "surface ROI is not drawn" in p.start_button.toolTip()
    p.start()
    assert not p.is_running()
    fix = next(b for b in _buttons(p) if b.text().startswith("Fix:"))
    assert "Regions" in fix.text()
    fix.click()
    app.processEvents()
    assert window.guide.isVisible() and window.guide.current == "rois"
    assert window.pages.currentWidget() is window.configuration


def test_guide_makes_a_configuration_then_opens_processing(app, window, tmp_path, monkeypatch):
    exp = tmp_path / "series"
    _videos(exp, ["0900", "0950", "1000"])
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (k.get("text", ""), True))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(exp / "series.toml"), ""))
    window.home.open_folder(exp)
    window.home.process_button.click()
    app.processEvents()
    g, c = window.guide, window.configuration
    assert g.isVisible() and g.current == "tank"
    g.refresh()
    assert g.status["videos"] is None and "tank width and the water depth" in g.status["tank"]
    assert "not drawn" in g.status["rois"] and "missing" in g.status["runs"]
    assert not g.next_button.isEnabled() and not g.buttons["rois"].isEnabled()   # no skipping ahead
    assert c.width_spin.specialValueText() == "not set" and c.width_spin.value() == 0

    c.width_spin.setValue(500)
    c.depth_spin.setValue(115)
    for key, (y0, y1) in (("roi", (1, 40)), ("roi_dots", (41, 50))):
        for k, v in (("y_min", y0), ("y_max", y1), ("x_min", 1), ("x_max", 60)):
            c.roi_spins[key][k].setValue(v)
    for r in range(c.runs.rowCount()):
        c.runs.item(r, 2).setText("1")
        c.runs.item(r, 3).setText("2")
    g.refresh()
    assert [g.status[k] for k in ("videos", "tank", "rois", "runs", "results")] == [None] * 5
    assert g.status["save"] and "Save the configuration first" in g.status["calibration"]
    g.go("save")
    assert g.next_button.text() == "Save"
    g.next_button.click()                                             # Save (the dialog is replaced)
    app.processEvents()
    g.refresh()
    assert (exp / "series.toml").is_file() and g.status["save"] is None
    assert "No calibration yet" in g.status["calibration"] and g.first_todo() == "calibration"
    p = window.processing
    assert p.cfg_path == exp / "series.toml" and not p.start_button.isEnabled()   # saved, not calibrated

    monkeypatch.setattr("slosh.readiness.check", lambda *a, **k: [])  # as if calibrated
    g.refresh()
    g.go("process")
    assert g.current == "process" and g.next_button.text() == "Open in Processing" and g.next_button.isEnabled()
    g.next_button.click()
    app.processEvents()
    assert not g.isVisible() and window.pages.currentWidget() is p
    assert sorted(j.freq for j in p.queue.jobs if j.checked) == ["0900", "0950", "1000"]
    assert p.start_button.isEnabled()


def test_a_selected_video_the_configuration_does_not_list_is_added(app, window, tmp_path, monkeypatch):
    exp = tmp_path / "with_config"
    _videos(exp, ["0900", "0950", "1020"])
    (exp / "mine.toml").write_text(CONFIG.replace("Y0", "1"), encoding="utf-8")
    monkeypatch.setattr("slosh.readiness.check", lambda *a, **k: [])
    h = window.home
    h.open_folder(exp)
    h._select_name("exp_1020.mp4")
    assert h.selected_codes() == ["1020"] and h.process_button.text().startswith("Process exp_1020.mp4")
    seen = {}

    def run_dialog(dlg):
        seen["missing"], seen["info"] = list(dlg.missing), dlg.videos_info.text()
        seen["ok_visible"] = dlg.ok_button.isVisible() or not dlg.ok_button.isHidden()
        dlg._add()
        return 1

    monkeypatch.setattr(type(window), "_exec_process_dialog", staticmethod(run_dialog))
    h.process_button.click()
    app.processEvents()
    assert seen["missing"] == ["1020"] and "Not in this configuration: 1020" in seen["info"]
    assert not seen["ok_visible"]                                     # nothing to open without it
    g, c = window.guide, window.configuration
    assert g.isVisible() and g.current == "runs" and "1020" in c.run_codes()
    g.refresh()
    assert "1020" in g.status["runs"]
    r = c.run_codes().index("1020")
    c.runs.item(r, 2).setText("3")
    c.runs.item(r, 3).setText("9")
    g.refresh()
    assert g.status["runs"] is None and g.status["save"]
    assert c.save()                                                   # the existing file
    g.refresh()
    assert g.first_todo() == "process"
    g.go("process")
    g.next_button.click()
    app.processEvents()
    p = window.processing
    assert [j.freq for j in p.queue.jobs if j.checked] == ["1020"]    # only the selected video
    assert "1020" in (exp / "mine.toml").read_text(encoding="utf-8")


def test_whole_folder_lists_the_videos_not_in_the_configuration(app, window, tmp_path, monkeypatch):
    exp = tmp_path / "folder"
    _videos(exp, ["0900", "0950", "1020"])
    (exp / "mine.toml").write_text(CONFIG.replace("Y0", "1"), encoding="utf-8")
    seen = {}

    def run_dialog(dlg):
        seen["missing"], seen["info"] = list(dlg.missing), dlg.videos_info.text()
        seen["add"] = not dlg.add_button.isHidden()
        return 1                                                      # Open in Processing

    monkeypatch.setattr(type(window), "_exec_process_dialog", staticmethod(run_dialog))
    window.home.open_folder(exp)
    window.home.process_button.click()
    app.processEvents()
    assert seen["missing"] == ["1020"] and seen["add"] and "Not in it: 1020" in seen["info"]
    assert window.processing.cfg_path == exp / "mine.toml" and not window.guide.isVisible()


def test_several_videos_selected_on_home(app, window, tmp_path, monkeypatch):
    from PySide6.QtCore import QItemSelectionModel
    exp = tmp_path / "multi"
    _videos(exp, ["0900", "0950", "1000"])
    (exp / "notes.txt").write_text("x", encoding="utf-8")
    cfg = CONFIG.replace("Y0", "1").replace('freq    = ["0900", "0950"]', 'freq    = ["0900", "0950", "1000"]')
    (exp / "mine.toml").write_text(cfg.replace("t_start = [1, 1]", "t_start = [1, 1, 1]")
                                   .replace("t_end   = [2, 2]", "t_end   = [2, 2, 2]"), encoding="utf-8")
    monkeypatch.setattr("slosh.readiness.check", lambda *a, **k: [])
    h = window.home
    h.open_folder(exp)
    assert h.process_button.text().startswith("Process all videos of the folder")
    sm = h.table.selectionModel()
    rows = {h.proxy.index(r, 0).data(): r for r in range(h.proxy.rowCount())}
    h._select_name("exp_0900.mp4")
    sm.select(h.proxy.index(rows["exp_1000.mp4"], 0),
              QItemSelectionModel.Select | QItemSelectionModel.Rows)       # Ctrl+click
    assert sorted(h.selected_codes()) == ["0900", "1000"]
    assert h.process_button.text().startswith("Process 2 selected videos")
    seen = {}

    def run_dialog(dlg):
        seen["queued"], seen["info"] = list(dlg.queued), dlg.videos_info.text()
        return 1

    monkeypatch.setattr(type(window), "_exec_process_dialog", staticmethod(run_dialog))
    h.process_button.click()
    app.processEvents()
    assert sorted(seen["queued"]) == ["0900", "1000"] and "Ticked in the queue: 2 videos" in seen["info"]
    p = window.processing
    assert sorted(j.freq for j in p.queue.jobs if j.checked) == ["0900", "1000"]
    window.show_step("Home")
    h.table.selectAll()                                               # Ctrl+A: folders and other files ignored
    assert sorted(h.selected_codes()) == ["0900", "0950", "1000"]
    assert h.process_button.text().startswith("Process 3 selected videos")
    h.table.clearSelection()
    assert h.selected_codes() == [] and h.process_button.text().startswith("Process all videos of the folder")


def test_whole_folder_ticks_every_video_and_says_which_have_results(app, window, tmp_path, monkeypatch):
    import numpy as np
    exp = tmp_path / "whole"
    _videos(exp, ["0900", "0950"])
    (exp / "mine.toml").write_text(CONFIG.replace("Y0", "1"), encoding="utf-8")
    (exp / "out" / "data").mkdir(parents=True)
    np.savetxt(exp / "out" / "data" / "cm_x_0900.dat", np.zeros((3, 2)))      # 0900 already processed
    monkeypatch.setattr("slosh.readiness.check", lambda *a, **k: [])
    seen = {}

    def run_dialog(dlg):
        seen["queued"], seen["redo"], seen["info"] = list(dlg.queued), list(dlg.redo), dlg.videos_info.text()
        return 1

    monkeypatch.setattr(type(window), "_exec_process_dialog", staticmethod(run_dialog))
    window.home.open_folder(exp)
    window.home.process_button.click()
    app.processEvents()
    assert seen["queued"] == ["0900", "0950"] and seen["redo"] == ["0900"]
    assert "Ticked in the queue: 2 videos" in seen["info"] and "1 already has results there (0900)" in seen["info"]
    p = window.processing
    assert sorted(j.freq for j in p.queue.jobs if j.checked) == ["0900", "0950"]   # also the processed one
    assert p.start_button.isEnabled() and p.start_button.text() == "Start (2)"


def test_free_decay_videos_go_to_the_damping_page(app, window, tmp_path, monkeypatch):
    from PySide6.QtCore import QItemSelectionModel
    exp = tmp_path / "decay"
    _videos(exp, ["0900", "0950", "1000d"])
    (exp / "mine.toml").write_text(CONFIG.replace("Y0", "1"), encoding="utf-8")
    monkeypatch.setattr("slosh.readiness.check", lambda *a, **k: [])
    h = window.home
    h.open_folder(exp)
    h._select_name("exp_1000d.mp4")
    assert h.selected_codes() == [] and h.process_button.text() == "Process exp_1000d.mp4 in Damping  →"
    h.process_button.click()
    app.processEvents()
    d = window.damping
    assert window.pages.currentWidget() is d and window.processing.cfg_path == exp / "mine.toml"
    assert d.video_box.currentData()[0] == "1000d"                   # chosen, not started
    assert d.run_thread is None and "press Process" in window.statusBar().currentMessage()

    window.show_step("Home")                                          # with frequency videos: a note, not queued
    h._select_name("exp_0900.mp4")
    rows = {h.proxy.index(r, 0).data(): r for r in range(h.proxy.rowCount())}
    h.table.selectionModel().select(h.proxy.index(rows["exp_1000d.mp4"], 0),
                                    QItemSelectionModel.Select | QItemSelectionModel.Rows)
    assert h.process_button.text().startswith("Process exp_0900.mp4") and "Damping" in h.process_button.toolTip()
    seen = {}

    def run_dialog(dlg):
        seen["info"], seen["queued"] = dlg.videos_info.text(), list(dlg.queued)
        return 1

    monkeypatch.setattr(type(window), "_exec_process_dialog", staticmethod(run_dialog))
    h.process_button.click()
    app.processEvents()
    assert seen["queued"] == ["0900"] and "exp_1000d.mp4: not in this queue" in seen["info"]


def test_a_folder_with_only_a_decay_video(app, window, tmp_path, monkeypatch):
    exp = tmp_path / "only_decay"
    _videos(exp, ["1000d"])
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.Cancel)
    window.home.open_folder(exp)
    b = window.home.process_button
    assert b.isEnabled() and b.text() == "Process exp_1000d.mp4 in Damping  →"
    b.click()
    app.processEvents()
    assert asked and "free-decay video" in asked[0] and "No configuration uses the videos" in asked[0]
