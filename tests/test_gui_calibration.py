"""Calibration page (Qt offscreen) on the synthetic scene of test_calibrate."""

import os
import time

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("tomlkit")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from test_calibrate import CONFIG, DOTS, SURFACE_ROW, WALLS, Frames, scene  # noqa: E402

from slosh.calibration import load_calibration  # noqa: E402
from slosh.config import load_config  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def slot_errors(monkeypatch):
    """An exception inside a Qt slot is only printed: make it fail the test."""
    import sys
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *e: errors.append(e))
    yield
    assert not errors, errors[0][1]


@pytest.fixture
def page(app, tmp_path):
    from slosh.gui.calibration_page import CalibrationPage
    cfg_path = tmp_path / "c.toml"
    cfg_path.write_text(CONFIG.replace('t_end = [0.5]', 't_end = [0.5]\n\n[calibration]\nrest_frames = 10\n'),
                        encoding="utf-8")
    p = CalibrationPage()
    p._schedule_frame = lambda *a: None            # no video file: the frame is given below
    assert p.load_config(cfg_path)
    cfg = load_config(cfg_path)
    p.set_frame(scene(), cfg.runs[0].video, 5)
    p.decay_source = Frames()
    p.show()
    yield p
    p.hide()


def _wait(app, page, timeout=30):
    t0 = time.time()
    while page._running() and time.time() - t0 < timeout:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def _mark(page, surface=None):
    # the tools advance by themselves: left wall, right wall, left dot, right dot (+ surface)
    assert page.active_tool() == "left_wall"
    page._clicked(WALLS[0] + 0.3, 60)
    page._clicked(WALLS[1] - 0.4, 60)
    page._clicked(DOTS[0][0] + 4, DOTS[0][1] - 3)      # off-centre: snapped to the dot
    page._clicked(DOTS[1][0] - 3, DOTS[1][1] + 2)
    if surface is not None:
        assert page.active_tool() == "surface"
        page._clicked(200, surface)
    assert page.active_tool() is None


def test_mark_run_and_save(app, page, tmp_path):
    _mark(page)
    assert page.points["left_dot"] == pytest.approx(DOTS[0], abs=0.6)
    d = (WALLS[1] - 0.4) - (WALLS[0] + 0.3)
    assert "Walls 319.3 px apart" in page.scale_label.text()
    assert page.scale_mode() == "walls"

    page.run()
    _wait(app, page)
    r = page.result
    assert r is not None, page.result_label.text()
    assert r.rest.scale_from == "walls" and r.rest.px_to_mm == pytest.approx(320 / d)
    assert abs(r.rest.y_ref - (SURFACE_ROW - 40)) <= 4 and r.rest.y_ref_source == "detected"
    assert r.rest.center_x == pytest.approx(200.0, abs=0.6)
    assert page.save_button.isEnabled() and "new" in page.result_label.text()

    saved = []
    page.calibration_saved.connect(lambda c, p: saved.append(p))
    page.save()
    cal = load_calibration(tmp_path / "out" / "calibration.json")
    assert cal.px_to_mm == pytest.approx(320 / d) and saved
    assert (tmp_path / "out" / "calibration_check.png").is_file()
    text = (tmp_path / "c.toml").read_text(encoding="utf-8")
    assert 'scale_from = "walls"' in text and 'wall_video = "0900"' in text      # settings written back
    assert load_config(tmp_path / "c.toml").calib.scale_from == "walls"
    assert page.state_label.text() == "Calibration in use: ok"      # checked on the frame shown (item 52)
    assert page.check is not None and page.check.status == "ok" and page.check.with_frame


def test_still_water_marked_by_hand(app, page):
    page.water_manual.setChecked(True)
    row = 40 + SURFACE_ROW - 40 + 6                  # 6 px below the real surface (full-frame row)
    _mark(page, surface=row)
    page.run()
    _wait(app, page)
    rest = page.result.rest
    assert rest.y_ref_source == "manual" and rest.y_ref == SURFACE_ROW - 40 + 6
    assert rest.y_ref_detected != rest.y_ref
    assert "by hand" in page.result_label.text()


def test_changing_a_point_invalidates_the_result(app, page):
    _mark(page)
    page.run()
    _wait(app, page)
    assert page.result is not None
    page.set_point("right_wall", (WALLS[1] - 2, 60))
    assert page.result is None and not page.save_button.isEnabled()


def test_missing_points_are_reported(app, page, monkeypatch):
    shown = []
    monkeypatch.setattr("slosh.gui.calibration_page.QMessageBox.information", lambda *a: shown.append(a[2]))
    page.run()
    assert shown and "Left wall" in shown[0] and page.result is None


def test_previous_calibration_points_are_reloaded(app, page, tmp_path):
    _mark(page)
    page.run()
    _wait(app, page)
    page.save()
    from slosh.gui.calibration_page import CalibrationPage
    again = CalibrationPage()
    again._schedule_frame = lambda *a: None
    again.load_config(tmp_path / "c.toml")
    assert again.points["left_wall"] == pytest.approx((WALLS[0] + 0.3, 60))
    assert again.points["right_dot"] == pytest.approx(DOTS[1], abs=0.6)
    assert again.current is not None and again.scale_walls.isChecked()
    assert np.isfinite(again.current.y_ref)


def test_tank_centre_choice_is_saved_without_a_new_calibration(app, page, tmp_path):
    _mark(page)
    shift = (WALLS[0] + 0.3 + WALLS[1] - 0.4) / 2 - page.points["left_dot"][0] / 2 - page.points["right_dot"][0] / 2
    assert page.centre_mode() == "dots" and not page.centre_save.isEnabled()
    assert f"{shift:+.1f} px" in page.centre_label.text()
    page.centre_walls.setChecked(True)
    assert page.centre_mode() == "walls" and page.centre_save.isEnabled()
    assert "save the choice" in page.centre_label.text()
    page.centre_save.click()
    assert 'tank_center = "walls"' in (tmp_path / "c.toml").read_text(encoding="utf-8")
    assert load_config(tmp_path / "c.toml").calib.tank_center == "walls"
    assert not page.centre_save.isEnabled() and "save the choice" not in page.centre_label.text()
    assert page.run_config().calib.tank_center == "walls"


def test_the_calibration_in_use_is_checked_on_the_frame(app, page):
    """Item 52: ok on the frame it was made on; suspect when the camera moved or zoomed."""
    from test_calibrate import scene as make_scene
    _mark(page)
    page.run()
    _wait(app, page)
    page.save()
    chk = page.check
    assert chk.status == "ok" and chk.with_frame and page.check_label.isVisibleTo(page)
    assert "Calibration in use: ok" in page.check_label.text()
    assert all(x is not None for x in chk.walls_seen) and all(p is not None for p in chk.dots_seen)
    assert page.canvas._items["in_use"]                               # drawn over the frame
    page.show_in_use.setChecked(False)
    assert page.canvas._items["in_use"] == []
    page.show_in_use.setChecked(True)

    img = make_scene()
    down = np.roll(img, 12, axis=0)                                    # the camera moved: 12 px lower
    page.set_frame(down, page.frame_source[0], 5)
    assert page.check.status == "suspect" and page.state_label.text() == "Calibration in use: suspect"
    assert any("still water" in w for w in page.check.warnings())

    H, W = img.shape[:2]                                               # zoomed in by 5 % about the centre
    import cv2
    zoom = cv2.resize(img, None, fx=1.05, fy=1.05, interpolation=cv2.INTER_LINEAR)
    y0, x0 = (zoom.shape[0] - H) // 2, (zoom.shape[1] - W) // 2
    page.set_frame(np.ascontiguousarray(zoom[y0:y0 + H, x0:x0 + W]), page.frame_source[0], 5)
    assert page.check.status == "suspect"
    assert any("apart" in w or "wall" in w for w in page.check.warnings())


def test_the_files_alone_say_when_the_walls_came_from_matlab(page):
    from slosh.calcheck import check_calibration
    from slosh.calibration import Calibration
    cfg = page.cfg
    cal = Calibration(y_ref=60.0, rest_center_x=200.0, px_to_mm=0.95, rest=(np.nan,) * 4, tpl_l=None, tpl_r=None,
                      offset_l=-160, offset_r=160)
    doc = {"walls": {"source": "MATLAB offsets_paredes.mat"}, "rest": {"px_to_mm_source": "fixed value"}}
    chk = check_calibration(cfg, cal, doc)
    w = chk.warnings()
    assert chk.status == "suspect" and not chk.with_frame
    assert any("MATLAB" in x for x in w) and any("fixed scale" in x for x in w)       # 0.95 vs 320/320 = 1.0


def test_undo_and_redo_the_points_and_choices(app, page):
    """Item 53 on the Calibration page: each click is one step; the choices too."""
    assert not page.undo_button.isEnabled()
    _mark(page)
    assert page.history.can_undo()
    page.undo()                                                        # the right dot goes
    assert page.points["right_dot"] is None and page.points["left_dot"] is not None
    assert page.active_tool() == "right_dot"                           # ready to click it again
    page.redo()
    assert page.points["right_dot"] is not None
    page.scale_dots.setChecked(True)
    page._record_timer.stop()
    page._record()
    assert page.scale_mode() == "dots"
    assert "scale" in page.undo_button.toolTip()
    page.undo()
    assert page.scale_mode() == "walls" and page.points["right_dot"] is not None
    for _ in range(4):
        page.undo()
    assert all(page.points[k] is None for k in ("left_wall", "right_wall", "left_dot", "right_dot"))
    assert not page.undo_button.isEnabled() and page.redo_button.isEnabled()


def _saved(app, page):
    _mark(page)
    page.run()
    _wait(app, page)
    page.save()


def test_clear_calibration(app, page, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    _saved(app, page)
    out = tmp_path / "out"
    files = [out / "calibration.json", out / "calibration_check.png"]
    assert all(f.is_file() for f in files) and page.clear_button.isEnabled()
    asked, trashed = [], []
    monkeypatch.setattr("slosh.gui.calibration_page.QMessageBox.question",
                        lambda *a: asked.append(a[2]) or QMessageBox.No)
    assert not page.clear_calibration()                                   # "No": nothing changes
    assert all(f.is_file() for f in files) and "recycle bin" in asked[0] and "history/" in asked[0]

    def to_trash(p):                                                      # not the real recycle bin
        trashed.append(p)
        os.remove(p)
        return True
    monkeypatch.setattr("slosh.gui.calibration_page.QFile.moveToTrash", to_trash)
    monkeypatch.setattr("slosh.gui.calibration_page.QMessageBox.question", lambda *a: QMessageBox.Yes)
    cleared = []
    page.calibration_cleared.connect(cleared.append)
    assert page.clear_calibration()
    assert sorted(trashed) == sorted(str(f) for f in files) and not any(f.exists() for f in files)
    assert cleared == [tmp_path / "c.toml"]
    assert all(v is None for v in page.points.values()) and page.active_tool() == "left_wall"
    assert page.current is None and page.result is None and not page.save_button.isEnabled()
    assert page.state_label.text() == "No calibration yet" and not page.clear_button.isEnabled()
    assert 'scale_from = "walls"' in (tmp_path / "c.toml").read_text(encoding="utf-8")   # the settings stay
    _mark(page)                                                           # and it is made again
    page.run()
    _wait(app, page)
    page.save()
    assert (out / "calibration.json").is_file()


def test_clear_calibration_without_recycle_bin(app, page, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    _saved(app, page)
    cal = tmp_path / "out" / "calibration.json"
    monkeypatch.setattr("slosh.gui.calibration_page.QFile.moveToTrash", lambda p: False)
    answers = iter([QMessageBox.Yes, QMessageBox.No])                     # clear: yes; delete for good: no
    monkeypatch.setattr("slosh.gui.calibration_page.QMessageBox.question", lambda *a: next(answers))
    assert not page.clear_calibration() and cal.is_file()
    assert page.current is not None                                       # still the calibration in use
    answers = iter([QMessageBox.Yes, QMessageBox.Yes])
    assert page.clear_calibration() and not cal.exists()
