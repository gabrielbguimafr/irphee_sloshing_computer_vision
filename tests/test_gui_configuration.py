"""Configuration page (Qt offscreen): open, edit, save, ROIs drawn on the frame."""

import os
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("tomlkit")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from slosh.config import load_config  # noqa: E402

EXAMPLE = Path(__file__).parents[1] / "configs" / "example_064_4000.toml"


@pytest.fixture(scope="module")
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def page(app, tmp_path, monkeypatch):
    ini = str(tmp_path / "cfg.ini")
    monkeypatch.setattr("slosh.gui.processing._settings", lambda: QSettings(ini, QSettings.IniFormat))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.Ok)
    from slosh.gui.configuration import ConfigurationPage
    p = ConfigurationPage()
    yield p
    p._confirm_discard = lambda: True


def _series(tmp_path):
    (tmp_path / "videos").mkdir()
    for f in ("0900", "0950", "1000", "1000d"):
        (tmp_path / "videos" / f"t_{f}.mp4").write_bytes(b"0")
    cfg = tmp_path / "configs" / "t.toml"
    cfg.parent.mkdir()
    text = EXAMPLE.read_text(encoding="utf-8").replace(
        'video = "../../0_64_por_cento/4000/064_4000_{freq}.mp4"', 'video = "../videos/t_{freq}.mp4"')
    cfg.write_text(text, encoding="utf-8")
    return cfg


def test_open_edit_and_save_keeps_the_file_tidy(page, tmp_path):
    cfg = _series(tmp_path)
    saved = []
    page.config_saved.connect(saved.append)
    assert page.open(cfg)
    assert page.name_edit.text() == "064_4000" and page.filter_mode() == "V_drop"
    assert page.runs.rowCount() == 18 and not page.dirty
    assert page.runs.item(0, 7).text().startswith("✓")              # t_0900.mp4 exists
    assert "not found" in page.runs.item(1, 7).text()               # 0905 does not

    page.depth_spin.setValue(410)
    assert page.dirty and page.save_button.text() == "Save •"
    page._select(page.channel_box, "Lab_b")
    page._select(page.direction_box, "rise")
    page.runs.item(0, 2).setText("95")
    page.runs.item(0, 4).setText("700")                              # y_max_search for 0900
    page._choose_results_folder = None
    page._set_results_folder(tmp_path / "out")                       # "Choose results folder…"
    assert page.save()
    assert saved == [cfg] and not page.dirty

    c = load_config(cfg)
    assert c.water_depth_mm == 410 and c.filter_mode == "Lab_b_rise" and c.runs[0].t_start == 95
    assert c.y_max_for("0900") == 700
    assert c.output_data == tmp_path / "out" / "data" and c.output_figures == tmp_path / "out" / "figures"
    text = cfg.read_text(encoding="utf-8")
    assert 'output_data = "../out/data"' in text                     # written relative to the .toml
    assert "# window containing the free surface" in text            # comments kept


def test_invalid_runs_are_not_saved(page, tmp_path):
    cfg = _series(tmp_path)
    page.open(cfg)
    before = cfg.read_text(encoding="utf-8")
    page.runs.item(2, 3).setText("10")                               # t end before t start
    assert not page.save()
    assert "t end" in page.status.text() and cfg.read_text(encoding="utf-8") == before
    page.runs.item(2, 3).setText("110")
    page.runs.item(3, 0).setText("0900")                             # duplicate frequency
    assert not page.save() and "twice" in page.status.text()


def test_find_videos_and_drawn_roi(page, tmp_path):
    cfg = _series(tmp_path)
    page.open(cfg)
    page.runs.setRowCount(0)
    page._find_videos()
    assert [page.runs.item(r, 0).text() for r in range(page.runs.rowCount())] == ["0900", "0950", "1000"]
    assert page.preview_video.count() == 4                           # + the free-decay video

    page.preview.set_image(np.zeros((2160, 3840, 3), np.uint8))      # a frame was read
    page.draw_buttons["roi_dots"].setChecked(True)
    page.preview.roi_drawn.emit("roi_dots", (1800, 1950, 400, 1500))
    assert [s.value() for s in page.roi_spins["roi_dots"].values()] == [1800, 1950, 400, 1500]
    assert not page.draw_buttons["roi_dots"].isChecked() and page.dirty
    assert page.preview.rois["roi_dots"] == (1800, 1950, 400, 1500)


def test_override_of_processing_is_shown_and_can_be_removed(page, tmp_path):
    from slosh.gui.processing import output_override, set_output_override
    cfg = _series(tmp_path)
    set_output_override(cfg, tmp_path / "elsewhere")
    page.open(cfg)
    assert not page.override_note.isHidden() and "elsewhere" in page.override_note.text()
    page._clear_override()
    assert output_override(cfg) is None and page.override_note.isHidden()


def test_new_configuration(page, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QInputDialog
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("my test", True))
    page.new()
    assert page.name_edit.text() == "my_test" and page.data_edit.text().endswith("results/my_test/data")
    (tmp_path / "videos").mkdir()
    (tmp_path / "videos" / "x_0900.mp4").write_bytes(b"0")
    page.video_edit.setText((tmp_path / "videos" / "x_{freq}.mp4").as_posix())
    page._find_videos()
    page.runs.item(0, 2).setText("40")
    page.runs.item(0, 3).setText("90")
    target = tmp_path / "cfgs" / "my_test.toml"
    target.parent.mkdir()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    assert page.save()
    c = load_config(target)
    assert c.name == "my_test" and c.runs[0].freq == "0900" and c.runs[0].video.is_file()
    assert 'video = "../videos/x_{freq}.mp4"' in target.read_text(encoding="utf-8")


def test_info_buttons_explain_filters_and_decoders(page, tmp_path):
    from slosh.gui import help_texts
    from slosh.gui.info import InfoButton

    page.open(_series(tmp_path))
    buttons = {b.key: b for b in page.findChildren(InfoButton)}
    assert {"filter", "direction", "threshold", "colors", "search_window", "y_max_search", "wall_margin",
            "dot_enhance", "decoder", "read_mode", "error_type", "files"} <= set(buttons)
    for key, b in buttons.items():                                   # every text renders
        assert help_texts.summary(key) in b.toolTip() and len(b.html()) > 100

    page._select(page.decoder_box, "auto")
    b = buttons["decoder"]
    b.open_panel()
    assert b.popup.isVisible() and "BT.709" in b.popup.text.text()
    assert "rgba(80,140,255" in b.html().split("<b>auto</b>")[0][-120:]   # the selected decoder is highlighted
    b.popup.close()

    page._select(page.channel_box, "Lab_b")
    assert "rgba(80,140,255" in buttons["filter"].html().split("<b>Lab_b</b>")[0][-80:]
    assert all(ch in buttons["filter"].html() for ch in ("Lab_a", "color", "M zero"))


# ---------------------------------------------------------------- ROI view
def _tank_frame(h=2160, w=3840, surface=1300):
    """Bright air above row `surface` (global), amber liquid below, two dark dots."""
    f = np.empty((h, w, 3), np.uint8)
    f[:] = (250, 248, 200)
    f[surface:] = (240, 170, 10)
    yy, xx = np.mgrid[0:h, 0:w]
    for cx in (620, 1340):
        m = np.hypot(xx - cx, yy - 1900) <= 6
        f[m] = (20, 20, 20)
    return f


def test_detection_on_one_frame_without_calibration(tmp_path):
    from slosh.gui.roi_view import detect_one_frame
    cfg = load_config(_series(tmp_path))
    res = detect_one_frame(_tank_frame(), cfg, None, "0960", 3200, 60.0)
    assert res.coverage == 1.0 and any("no calibration" in n for n in res.notes)
    prof = res.frame["profile"]
    assert np.nanmedian(prof) == pytest.approx(1300 - 990, abs=6)     # row in the ROI (0-based)
    assert np.isnan(res.frame["y_ref"]) and "surface in 100 %" in res.frame["caption"]
    ch = detect_one_frame(_tank_frame(), cfg, None, "0960", 3200, 60.0, show_channel=True)
    img = ch.frame["image"]
    assert img.ndim == 3 and np.all(img[..., 0] == img[..., 1])         # grey levels of the channel


def test_roi_view_tab_follows_the_form(page, tmp_path):
    page.open(_series(tmp_path))
    page.preview_tabs.setCurrentIndex(1)
    page._preview_img, page._preview_fps = _tank_frame(), 60.0
    page._update_roi_view()
    assert page.roi_view.has_frame() and "Surface found in 100 %" in page.roi_info.text()
    assert "V_drop" in page.roi_caption.text()
    page._select(page.direction_box, "rise")                          # V_rise: wrong direction here
    page._update_roi_view()
    assert "V_rise" in page.roi_caption.text() and "try another filter" in page.roi_info.text()
    assert not page.dirty or page.save_button.text() == "Save •"      # nothing saved by the preview


def test_crest_exclusion_field(page, tmp_path):
    cfg = _series(tmp_path)
    page.open(cfg)
    assert page.crest_pct_spin.value() == 1.0
    page.crest_pct_spin.setValue(2.5)
    assert page.save()
    assert load_config(cfg).crest_exclude_pct == 2.5
    assert "crest_trough_exclude_pct = 2.5   # crest/trough per frame" in cfg.read_text(encoding="utf-8")


def test_undo_and_redo_the_form(app, page, tmp_path):
    """Item 53: every change is a step; undo goes back to the file as saved (not dirty any more)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    cfg = _series(tmp_path)
    assert page.open(cfg) and not page.undo_button.isEnabled()
    page.depth_spin.setValue(410)
    page._record_timer.stop()
    page._record()
    page.runs.item(0, 2).setText("12.5")                          # a cell of the run table
    assert page.undo_button.isEnabled()
    page.undo()                                                   # the pending change is recorded first
    assert page.runs.item(0, 2).text() != "12.5" and page.depth_spin.value() == 410 and page.dirty
    assert "water_depth_mm" in page.undo_button.toolTip()
    page.undo()
    assert page.depth_spin.value() == 400 and not page.dirty      # back to the saved file
    assert "Undone: tank.water_depth_mm" in page.status.text()
    page.redo()
    page.redo()
    assert page.depth_spin.value() == 410 and page.runs.item(0, 2).text() == "12.5" and page.dirty
    # Ctrl+Z in a field without typing of its own: the form is undone
    page.show()
    page.activateWindow()
    QTest.qWaitForWindowActive(page, 1000)
    page.width_spin.setFocus()
    app.processEvents()
    QTest.keyClick(page.width_spin.lineEdit(), Qt.Key_Z, Qt.ControlModifier)
    assert page.runs.item(0, 2).text() != "12.5"
    page.hide()


def test_a_new_series_from_one_set_up(app, page, tmp_path, monkeypatch):
    """Item 55: the settings of 064_4000 into a new configuration of other videos and depth."""
    from PySide6.QtWidgets import QInputDialog
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("064_1465", True))
    base = _series(tmp_path)
    d = tmp_path / "new"
    d.mkdir()
    for f in ("0900", "0960", "1110"):
        (d / f"064_1465_{f}.mp4").write_bytes(b"0")
    page.set_folder(d)
    assert page.new(d / "064_1465_{freq}.mp4")
    assert page.series_bar.isVisibleTo(page)
    i = page.series_bar.base_box.findData(str(base))
    if i < 0:                                                     # the base is offered from the library
        page.series_bar.set_candidates([base])
        i = 0
    page.series_bar.base_box.setCurrentIndex(i)
    assert page.series_bar.depth.value() == 400
    page.series_bar.depth.setValue(146.5)
    page.series_bar.copy_button.click()
    assert page.name_edit.text() == "064_1465" and page.depth_spin.value() == 146.5
    assert page.video_edit.text().endswith("064_1465_{freq}.mp4") and page.calib_edit.text() == ""
    assert page.run_codes() == ["0900", "0960", "1110"]
    assert page.runs.item(2, 2).text() == ""                      # 1110: a new window to fill in
    assert page.roi_spins["roi"]["y_min"].value() == load_config(base).roi.y0 + 1
    assert "Settings copied from 064_4000" in page.banner.text() and "1110" in page.banner.text()
    page.undo()                                                   # back to the empty new configuration
    assert page.depth_spin.value() != 146.5 or page.roi_spins["roi"]["y_min"].value() != load_config(base).roi.y0 + 1


def test_parallel_videos_are_a_setting_of_the_configuration(app, page, tmp_path):
    """[processing] jobs on the Configuration page (no longer a box of the Processing page)."""
    cfg = _series(tmp_path)
    assert page.open(cfg) and page.jobs_spin.value() == 0 and page.jobs_spin.text() == "auto"
    assert "[processing]" not in cfg.read_text(encoding="utf-8")
    page.jobs_spin.setValue(3)
    assert page.save()
    assert 'jobs = 3' in cfg.read_text(encoding="utf-8") and load_config(cfg).jobs == 3
    page.jobs_spin.setValue(0)
    assert page.save() and load_config(cfg).jobs == "auto"



def test_the_problems_are_in_a_window_that_can_be_closed(page, tmp_path):
    cfg = _series(tmp_path)
    page.open(cfg)
    for r in range(page.runs.rowCount()):                            # many bad rows: a long list
        page.runs.item(r, 3).setText("1")
    assert not page.save()
    dlg = page.problems_dialog
    assert dlg.isVisible() and not dlg.isModal()                     # floating: the form stays usable
    assert dlg.text.toPlainText().count("•") == 18                   # every problem, scrolling inside
    assert "\n" not in page.status.text() and page.status.text().startswith("Not saved: 18 problems")
    assert page.problems_button.isVisible() or not page.isVisible()
    dlg.close()
    assert not dlg.isVisible()
    page.problems_button.click()                                     # opened again
    assert dlg.isVisible()
    for r in range(page.runs.rowCount()):
        page.runs.item(r, 3).setText("120")
    assert page.save() and not dlg.isVisible() and page.problems_button.isHidden()


def _avi(path, seconds=2.0, fps=10.0):
    import cv2
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, (32, 24))
    for _ in range(int(seconds * fps)):
        vw.write(np.zeros((24, 32, 3), np.uint8))
    vw.release()


def test_runs_without_times_take_the_whole_video(page, tmp_path):
    cfg = _series(tmp_path)
    for f in ("0900", "0950"):
        _avi(tmp_path / "videos" / f"t_{f}.avi", seconds=2.5)
    page.open(cfg)
    page.video_edit.setText("../videos/t_{freq}.avi")
    page.runs.setRowCount(0)
    page._find_videos()                                              # added with the whole video
    rows = [[page.runs.item(r, c).text() for c in (0, 2, 3)] for r in range(page.runs.rowCount())]
    assert rows == [["0900", "0", "2.5"], ["0950", "0", "2.5"]]
    page.runs.item(1, 2).setText("")                                 # times left empty: the whole video on save
    page.runs.item(1, 3).setText("")
    assert page.save()
    c = load_config(cfg)
    assert [(r.freq, r.t_start, r.t_end) for r in c.runs] == [("0900", 0, 2.5), ("0950", 0, 2.5)]
    assert "whole video" in page.status.text() and "0950" in page.status.text()


def test_the_surface_roi_is_drawn_on_the_roi_view(page, tmp_path):
    """The ROI view fills the widget with the surface ROI: a rectangle and a row drawn there
    become the ROI and y_max_search in pixels of the video (finer than on the whole frame)."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    page.open(_series(tmp_path))
    page.preview_video.setCurrentIndex(-1)                        # no frequency of its own
    page.preview_tabs.setCurrentIndex(1)
    page._preview_img, page._preview_fps = _tank_frame(), 60.0
    page._update_roi_view()
    g = page._roi_view_geom
    assert g is not None and not g["own_x"]
    roi, s = g["roi"], page.roi_spins["roi"]
    assert (s["y_min"].value(), s["x_min"].value()) == (roi.y0 + 1, roi.x0 + 1)
    v = page.roi_view
    v.resize(900, 500)
    ymax0 = page.ymax_spin.value()

    def at(x, y):
        p = v.to_widget(x, y)
        return QPoint(round(p.x()), round(p.y()))

    page.roi_view_buttons["roi"].setChecked(True)
    assert v.draw_mode == "roi"
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, at(100.2, 20.2))
    QTest.mouseMove(v, at(700.2, 300.2))
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, at(700.2, 300.2))
    k = v._geom()[2]                                              # screen px per video px
    tol = int(np.ceil(1 / k)) + 1
    assert abs(s["y_min"].value() - (roi.y0 + 21)) <= tol and abs(s["x_min"].value() - (roi.x0 + 101)) <= tol
    assert abs(s["y_max"].value() - (roi.y0 + 300)) <= tol and abs(s["x_max"].value() - (roi.x0 + 700)) <= tol
    shift = s["y_min"].value() - (roi.y0 + 1)
    assert ymax0 >= roi.h or page.ymax_spin.value() == max(10, ymax0 - shift)   # same row of the video
    assert not page.roi_view_buttons["roi"].isChecked() and page.dirty
    assert "drawn on the ROI view" in page.status.text()

    page._update_roi_view()                                       # the smaller ROI fills the view now
    page.roi_view_buttons["ymax"].setChecked(True)
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, at(50, 120))
    assert abs(page.ymax_spin.value() - 120) <= int(np.ceil(1 / v._geom()[2])) + 1
    assert not page.roi_view_buttons["ymax"].isChecked()

    page.roi_view_buttons["roi"].setChecked(True)                 # Esc leaves the drawing
    v.draw_cancelled.emit()
    assert not page.roi_view_buttons["roi"].isChecked() and v.draw_mode is None

    page._roi_view_hover((10.5, 3.2))
    assert page.roi_cursor.text().startswith(f"x {page._roi_view_geom['roi'].x0 + 11}, ")


def test_the_x_range_of_a_frequency_is_drawn_in_its_row(page, tmp_path):
    page.open(_series(tmp_path))
    page.preview_tabs.setCurrentIndex(1)
    page._preview_img, page._preview_fps = _tank_frame(), 60.0
    r = page._run_row("0900")
    page._set_run_cell(r, 5, 1000)
    page._set_run_cell(r, 6, 2500)
    i = next(i for i in range(page.preview_video.count()) if page.preview_video.itemText(i).startswith("0900"))
    page.preview_video.setCurrentIndex(i)
    page._preview_img = _tank_frame()
    page._update_roi_view()
    g = page._roi_view_geom
    assert g["own_x"] and g["roi"].x0 == 999
    x_glob = page.roi_spins["roi"]["x_min"].value()
    page._roi_view_rect(100, 10, 1200, 200)
    assert page.runs.item(r, 5).text() == "1100" and page.runs.item(r, 6).text() == "2199"   # 1100 columns
    assert page.roi_spins["roi"]["x_min"].value() == x_glob          # the global ROI keeps its x
    assert "range of 0900 only" in page.status.text()


def test_y_max_search_keeps_its_row_when_the_roi_is_drawn_on_the_frame(page, tmp_path):
    """y_max_search counts rows from the top of the surface ROI: a ROI drawn with another top
    moves it (and those of the frequencies) so that the limit stays on the same row of the video."""
    page.open(_series(tmp_path))
    s = page.roi_spins["roi"]
    top, ymax = s["y_min"].value(), page.ymax_spin.value()
    page._set_run_cell(0, 4, 700)
    page._record_timer.stop()
    page._record()
    page.preview.set_image(np.zeros((2160, 3840, 3), np.uint8))
    page.draw_buttons["roi"].setChecked(True)
    page.preview.roi_drawn.emit("roi", (top + 50, 2000, 380, 1580))
    assert s["y_min"].value() == top + 50
    assert page.ymax_spin.value() == ymax - 50 and page.runs.item(0, 4).text() == "650"
    assert f"still row {top + ymax} of the video" in page.status.text()
    assert "1 frequency too" in page.status.text()
    page.undo()                                                   # one step undoes the ROI and the limits
    assert s["y_min"].value() == top and page.ymax_spin.value() == ymax and page.runs.item(0, 4).text() == "700"

    page.ymax_spin.setValue(5000)                                 # the whole ROI stays the whole ROI
    page.preview.roi_drawn.emit("roi", (top - 30, 2000, 380, 1580))
    assert page.ymax_spin.value() == 5000
    page.preview.roi_drawn.emit("roi_dots", (1700, 1950, 400, 1500))   # the dots ROI changes nothing
    assert page.ymax_spin.value() == 5000 and s["y_min"].value() == top - 30


def test_amplitude_method_field(page, tmp_path):
    cfg = _series(tmp_path)
    page.open(cfg)
    assert page.amplitude_box.currentData() == "peaks"            # not in the file: V12
    page.depth_spin.setValue(410)
    assert page.save()
    assert "amplitude_method" not in cfg.read_text(encoding="utf-8")   # the default is not added
    page._select(page.amplitude_box, "harmonic")
    assert page.dirty and page.save()
    assert load_config(cfg).amplitude_method == "harmonic"
    page.open(cfg)
    assert page.amplitude_box.currentData() == "harmonic"
