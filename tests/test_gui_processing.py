"""Processing page: queue, worker thread, live feedback, Stop (Qt offscreen).

The video analysis itself is replaced by a fast fake (``analyze_video`` is
covered by the other tests); everything else is the real code: worker thread,
signals, queue states, saving and merging of the result files.
"""

import os
import time

import numpy as np
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from slosh.filenames import response_name, series_name  # noqa: E402
from slosh.pipeline import VideoResult  # noqa: E402

CONFIG = """
name = "test"
[paths]
video = "videos/exp_{freq}.mp4"
output_data = "out/data"
output_figures = "out/figures"
decay_calibration = "cal/calibracao_decaimento.mat"
wall_offsets = "cal/offsets_paredes.mat"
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
[output]
save_figures = false
[runs]
freq    = ["0900", "0950", "1000"]
t_start = [1, 1, 1]
t_end   = [2, 2, 2]
"""
N_FRAMES = 40


@pytest.fixture(scope="module")
def app():
    QSettings.setDefaultFormat(QSettings.IniFormat)
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def page(app, tmp_path, monkeypatch):
    path = str(tmp_path / "cfg.ini")
    monkeypatch.setattr("slosh.gui.processing._settings", lambda: QSettings(path, QSettings.IniFormat))
    monkeypatch.setattr("slosh.gui.worker.load_for_config", lambda *a, **k: _FakeCal())
    monkeypatch.setattr("slosh.readiness.check", lambda *a, **k: [])   # fake calibration (test_readiness.py)
    monkeypatch.setattr("slosh.gui.worker.analyze_video", _fake_analyze)
    monkeypatch.setattr("slosh.gui.worker.FRAME_INTERVAL_S", 0.0)

    (tmp_path / "videos").mkdir()
    for f in ("0900", "0950"):                     # 1000 has no video
        (tmp_path / "videos" / f"exp_{f}.mp4").write_bytes(b"0")
    (tmp_path / "test.toml").write_text(CONFIG, encoding="utf-8")

    from slosh.gui.processing import ProcessingPage

    from slosh.gui.replay import SessionCache

    p = ProcessingPage()
    p.cache = SessionCache(root=tmp_path / "replay")     # not the real temporary folder
    p.jobs_override = 1                                  # one after the other (parallel: test_parallel.py)
    p.load_config(tmp_path / "test.toml")
    yield p
    p.stop_and_wait(5000)
    p.shutdown()


class _FakeCal:
    y_ref = 10.0
    rest_center_x = 30.0
    px_to_mm = 0.5


SLOW = {"sleep": 0.0}


def _fake_analyze(cfg, cal, run, prev_anchor=None, max_frames=None, log=print, viewer=None, progress=None,
                  checkpoint=None):
    if checkpoint is not None:
        checkpoint()
    n = min(N_FRAMES, max_frames or N_FRAMES)
    if viewer is not None:
        viewer.new_video()
    for k in range(1, n + 1):
        if viewer is not None and viewer.active:
            viewer.show(freq=run.freq, k=k, fps=60.0, roi_rgb=np.zeros((40, 60, 3), np.uint8),
                        profile=np.full(60, 10.0), y_max=35, y_ref=10.0, mid=30, col_l=5, col_r=55,
                        wall_l=3, wall_r=57, rest_center=30.0, dots_xy=[(10.0, 45.0)],
                        cm_xy=(30.0, 20.0), cm_mm=(np.sin(k / 5), 0.1 * np.cos(k / 5)),
                        tank_mm=3.0 * np.sin(k / 7))
        progress(k, 1, n, 60.0, np.sin(k / 5), 0.1 * np.cos(k / 5), 3.0 * np.sin(k / 7))
        time.sleep(SLOW["sleep"])
    t = np.arange(1, n + 1) / 60.0
    z = np.zeros(n)
    om = float(run.freq) / 1000
    return VideoResult(run.freq, 60.0, n, 1, n, t, z, z, z, z, z, z, z, np.zeros((3, n)), np.zeros(3),
                       phase_deg=-100 * om, err_phase_deg=1.0, x_hat_pct=om, timings={"total_s": 0.1},
                       prev_anchor=(1.0, 2.0, 3.0, 4.0))


def _wait(app, page, timeout=10.0):
    # page.worker becomes None in the slot of QThread.finished (after the last signals)
    t0 = time.time()
    while page.worker is not None and time.time() - t0 < timeout:
        app.processEvents()
        time.sleep(0.01)
    assert page.worker is None, "the worker did not finish"


def test_queue_runs_saves_and_reports(app, page, tmp_path):
    q = page.queue
    assert [j.state for j in q.jobs] == ["idle", "idle", "missing"]
    assert not page.start_button.isEnabled()
    page.all_button.click()
    assert q.remaining() == 2 and page.start_button.text() == "Start (2)"

    page.start()
    assert page.is_running()
    _wait(app, page)
    assert [j.state for j in q.jobs] == ["done", "done", "missing"]
    assert "Queue finished: 2 done" in page.info["state"].text()
    assert "Δφ = -95.0° ± 1.0°" in page.info["last"].text()
    assert page.frame_view.has_frame()                    # the animation received frames
    assert len(page.trace_x.t) > 0                        # and the CM traces their samples

    data = tmp_path / "out" / "data"
    assert (data / series_name("cm_x", "0900")).is_file()
    ph = np.loadtxt(data / response_name("phase"), ndmin=2)
    np.testing.assert_allclose(ph[:, :2], [[0.90, -90.0], [0.95, -95.0]])

    # redo only 0900: the 0950 row of the response files is kept
    page.new_button.click()                               # nothing left without results
    assert q.remaining() == 0
    page.queue.set_checked(0, True)
    page.start()
    _wait(app, page)
    ph = np.loadtxt(data / response_name("phase"), ndmin=2)
    assert ph.shape[0] == 2


def test_stop_interrupts_and_start_resumes(app, page):
    SLOW["sleep"] = 0.01
    try:
        page.queue.set_checked(0, True)
        page.queue.set_checked(1, True)
        page.show_anim.setChecked(False)                 # animation can be off
        page.start()
        t0 = time.time()
        while page._job_info.get("progress") is None and time.time() - t0 < 5:
            app.processEvents()
            time.sleep(0.01)
        page.stop()
        _wait(app, page)
        assert page.queue.jobs[0].state == "stopped"
        assert page.queue.jobs[1].state == "waiting"     # untouched
        assert "Stopped" in page.info["state"].text()
        assert not page.frame_view.has_frame()
        assert "again from the beginning" in page.queue.jobs[0].message
        page._replay_refresh()
        stopped = [page.rec_box.itemText(i) for i in range(page.rec_box.count())]
        assert stopped and stopped[-1].endswith("stopped (partial)")   # the replay says it is incomplete
    finally:
        SLOW["sleep"] = 0.0
    page.start()
    _wait(app, page)
    assert [j.state for j in page.queue.jobs[:2]] == ["done", "done"]
    page._replay_refresh()
    labels = [page.rec_box.itemText(i) for i in range(page.rec_box.count())]
    assert sum("partial" in t for t in labels) == 1                    # the complete runs are not marked


def test_an_error_outside_a_video_leaves_nothing_running(app, page, monkeypatch):
    """Before: an exception that escaped the worker left the video "Running 0 %"
    for ever (it could neither be unticked nor started) and was not in the log."""
    from slosh.gui.worker import ProcessingWorker

    def boom(self, *a, **k):
        raise RuntimeError("the disk went away")

    monkeypatch.setattr(ProcessingWorker, "_video_done", boom)
    page.all_button.click()
    page.start()
    _wait(app, page)
    q = page.queue
    assert q.count("running") == 0
    assert q.jobs[0].state == "failed" and "the disk went away" in q.jobs[0].message
    assert q.jobs[1].state == "waiting"                                 # not started: still ticked
    assert "ended unexpectedly" in page.log_view.toPlainText()
    assert "ended with an error" in page.info["state"].text()
    assert page.start_button.isEnabled()


def test_pause_and_step(app, page):
    SLOW["sleep"] = 0.005
    try:
        page.queue.set_checked(0, True)
        page.start()
        page.pause_button.setChecked(True)
        t0 = time.time()
        while not page.info["state"].text().startswith("Paused at") and time.time() - t0 < 5:
            app.processEvents()
            time.sleep(0.01)
        k = page._job_info["progress"]["k"]
        assert page.step_button.isEnabled()
        page.step_button.click()
        t0 = time.time()
        while page._job_info["progress"]["k"] == k and time.time() - t0 < 5:
            app.processEvents()
            time.sleep(0.01)
        assert page._job_info["progress"]["k"] == k + 1   # exactly one frame forward
        assert page.is_running()
    finally:
        SLOW["sleep"] = 0.0
        page.pause_button.setChecked(False)
    _wait(app, page)
    assert page.queue.jobs[0].state == "done"


def test_bad_config_is_reported(app, page, tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text("this is not toml = = =", encoding="utf-8")
    page.load_config(bad)
    assert page.cfg is None and len(page.queue) == 0
    assert not page.start_button.isEnabled()


# ---------------------------------------------------------------- panels
def test_panels_close_reopen_and_follow_the_tick_boxes(page):
    page.resize(1300, 800)
    page.show()
    QApplication.processEvents()
    d = page.docks
    assert set(d) == {"queue", "log", "cm_x", "tank", "angle", "cm_y", "info"}
    # CM Y off by default, Tank on; the angle only with the rotation analysis
    assert [k for k, x in d.items() if x.isHidden()] == ["angle", "cm_y"]
    assert not page.show_angle.isEnabled()
    assert page.show_tank.isChecked() and not page.show_y.isChecked()

    d["log"].close()                                   # the × of the panel
    assert d["log"].isHidden() and not d["log"].toggleViewAction().isChecked()
    d["log"].toggleViewAction().trigger()              # Panels menu: back again
    assert not d["log"].isHidden()

    page.show_x.setChecked(False)                      # bottom bar -> panel
    assert d["cm_x"].isHidden()
    d["cm_x"].toggleViewAction().trigger()             # panel -> bottom bar
    assert page.show_x.isChecked()
    d["cm_y"].toggleViewAction().trigger()             # panel -> bottom bar
    assert page.show_y.isChecked()
    d["cm_y"].close()
    assert not page.show_y.isChecked()
    d["tank"].close()
    assert not page.show_tank.isChecked()
    page.hide()


def test_animation_only_hides_and_restores_the_same_panels(page):
    page.resize(1300, 800)
    page.show()
    QApplication.processEvents()
    d = page.docks
    d["info"].close()
    w0 = page.frame_view.width()
    page.frame_view.double_clicked.emit()              # double-click on the animation
    QApplication.processEvents()
    assert all(x.isHidden() for x in d.values()) and page.focus_action.isChecked()
    assert page.frame_view.width() > w0                # the animation got the space
    assert page.show_x.isChecked()                     # the tick boxes keep the user's choice
    page.toggle_focus()
    assert [k for k, x in d.items() if x.isHidden()] == ["angle", "cm_y", "info"]
    assert not page.focus_action.isChecked()
    page.hide()


def test_layout_is_remembered_and_can_be_reset(page, monkeypatch):
    from slosh.gui.processing import ProcessingPage

    page.resize(1300, 800)
    page.show()
    QApplication.processEvents()
    page.docks["queue"].close()
    page.toggle_focus()                                # saved as it was BEFORE "animation only"
    page.save_layout()
    page.hide()

    again = ProcessingPage()                           # same settings file (fixture)
    again.resize(1300, 800)
    again.show()
    QApplication.processEvents()
    assert again.docks["queue"].isHidden() and not again.docks["log"].isHidden()
    again.reset_layout()
    assert all(not x.isHidden() for k, x in again.docks.items() if k != "angle")
    assert again.docks["angle"].isHidden()                 # no rotation analysis in this configuration
    again.hide()


def test_animation_only_survives_the_layout_autosave(page):
    """Regression: the autosave showed the hidden panels for a moment, which ended
    "animation only" and stored a layout with no panel at all."""
    from slosh.gui.processing import ProcessingPage

    page.resize(1300, 800)
    page.show()
    QApplication.processEvents()
    page.focus_action.trigger()
    page.save_layout()                                 # what the 400 ms timer does
    assert page.focus_action.isChecked() and page._focus_saved
    assert all(d.isHidden() for d in page.docks.values())
    page.focus_action.trigger()                        # again: the panels come back
    assert not page.focus_action.isChecked()
    assert not page.docks["queue"].isHidden() and not page.docks["cm_x"].isHidden()

    for d in page.docks.values():                      # a layout stored with every panel closed
        d.hide()
    page.save_layout()
    page.hide()
    again = ProcessingPage()
    again.resize(1300, 800)
    again.show()
    QApplication.processEvents()
    assert not again.docks["queue"].isHidden()         # starts over with the default layout
    again.hide()


# ---------------------------------------------------------------- replay
def test_every_frame_is_recorded_and_can_be_replayed(app, page, tmp_path):
    page.record_box.setChecked(True)
    page.show_anim.setChecked(True)
    page.all_button.click()
    page.start()
    _wait(app, page)
    page._replay_refresh()
    recs = page.cache.recordings
    assert [r.label for r in recs] == ["test · 0900", "test · 0950"]
    assert all(r.count == N_FRAMES and r.finished for r in recs)   # every frame, not only the shown ones
    assert page.rec_box.count() == 2 and page.replay_slider.isEnabled()
    assert not page.live_button.isEnabled()                         # nothing is being processed

    page.rec_box.setCurrentIndex(0)
    page._replay_choose(0)
    page.replay_slider.setValue(4)                                  # the user drags the slider
    assert page.caption.text().startswith("REPLAY") and "frame 5" in page.caption.text()
    assert page.replay_label.text().startswith("5/40")
    rec = recs[0]
    assert page.trace_x.replaying and page.trace_x._replay[2] == pytest.approx(rec.t[4])  # CM follows the slider
    page._replay_step(10)
    assert page.replay_slider.value() == 14
    t, v, tc = page.trace_y._replay
    assert tc == pytest.approx(15 / 60) and v[np.argmin(abs(t - tc))] == pytest.approx(0.1 * np.cos(15 / 5))
    page.trace_x.seek_requested.emit(30 / 60)                       # click on the CM X plot at t = 0.5 s
    assert page.replay_slider.value() == 29 and "frame 30" in page.caption.text()
    page.frame_view.step_requested.emit(-1)                         # ← on the animation
    assert page.replay_slider.value() == 28
    assert page.trace_x._replay[2] == pytest.approx(29 / 60)        # the traces moved with it

    page.speed_box.setCurrentIndex(page.speed_box.findData(4.0))
    page.play_button.click()
    t0 = time.time()
    while page.play_button.isChecked() and time.time() - t0 < 5:
        app.processEvents()
        time.sleep(0.01)
    assert page.replay_slider.value() == N_FRAMES - 1               # played to the end and stopped

    folder = page.cache.folder
    assert folder is not None and folder.is_dir()
    page._replay_clear()                                            # trash button
    assert page.rec_box.count() == 0 and not any(folder.glob("*/*.jpg"))
    page.shutdown()                                                 # program closing
    assert not folder.exists()


def test_replay_can_be_switched_off(app, page):
    page.record_box.setChecked(False)
    page.show_anim.setChecked(False)
    page.all_button.click()
    page.start()
    _wait(app, page)
    assert page.cache.recordings == [] and page.cache.folder is None
    assert page.worker is None


# ---------------------------------------------------------------- output folder
def test_output_folder_chosen_in_the_interface(app, page, tmp_path):
    from slosh.gui.processing import output_override

    other = tmp_path / "my results"
    page._set_output(other)                                         # "Change…" -> "Choose a folder…"
    assert output_override(page.cfg_path) == other
    assert page.cfg.output_data == other / "data" and page.cfg.output_figures == other / "figures"
    assert page.output_button is not None and page.output_button.isEnabled()

    page.all_button.click()
    page.start()
    _wait(app, page)
    assert (other / "data" / series_name("cm_x", "0900")).is_file()
    assert not (tmp_path / "out" / "data").exists()                 # nothing in the folders of the .toml

    page.load_config(page.cfg_path)                                 # remembered for this config
    assert page.cfg.output_data == other / "data"
    page._set_output(None)                                          # "Use the folders of the configuration file"
    assert output_override(page.cfg_path) is None and page.cfg.output_data == tmp_path / "out" / "data"


def test_cm_y_takes_its_room_from_the_other_traces(page):
    """Turning CM Y on: CM X, Tank and CM Y share the height the traces had
    (the animation keeps its size); off: CM X and Tank get it back."""
    page.resize(1300, 860)
    page.show()
    for _ in range(5):
        QApplication.processEvents()
    d = page.docks
    total = page._trace_height()
    anim = page.frame_view.height()
    page.show_y.setChecked(True)
    for _ in range(5):
        QApplication.processEvents()
    from slosh.gui.processing import MIN_TRACE_DOCK
    hs = [d[k].height() for k in ("cm_x", "tank", "cm_y")]
    room = max(total, 3 * MIN_TRACE_DOCK)          # the same room, unless that would make them unreadable
    assert abs(sum(hs) - room) <= 12 and max(hs) - min(hs) <= 12          # equal shares
    assert min(hs) >= MIN_TRACE_DOCK - 6
    assert abs(page.frame_view.height() - (anim - (room - total))) <= 12   # the animation gives only the rest
    page.show_y.setChecked(False)
    for _ in range(5):
        QApplication.processEvents()
    assert abs(page._trace_height() - total) <= 12                          # back as it was
    assert abs(page.frame_view.height() - anim) <= 12
    page.hide()


def test_tank_trace_follows_live_and_replay(app, page):
    page.record_box.setChecked(True)
    page.all_button.click()
    page.start()
    _wait(app, page)
    assert len(page.trace_tank.t) > 0                                       # live samples arrived
    rec = page.cache.recordings[0]
    assert len(rec.tank) == rec.count and np.isfinite(rec.tank).all()
    page.rec_box.setCurrentIndex(0)
    page._replay_choose(0)
    page.replay_slider.setValue(10)
    t, v, tc = page.trace_tank._replay
    w = page.trace_x.window_s
    t2, _x, _y, tank = rec.trace_window(10, 0.6 * w, 0.4 * w)
    assert page.trace_tank.replaying and tc == pytest.approx(rec.t[10])
    np.testing.assert_allclose(t, t2)
    np.testing.assert_allclose(v, tank)                                    # the tank of the replayed instant
    assert np.allclose(tank, 3.0 * np.sin(np.asarray(rec.k)[:len(tank)] / 7))   # what the pipeline sent


def _fake_rotation(cfg, cal, run, prev_anchor=None, max_frames=None, log=print, viewer=None, progress=None,
                   checkpoint=None):
    """Like _fake_analyze, with the tank turning: θ and the leaning lines of the tank."""
    n = min(N_FRAMES, max_frames or N_FRAMES)
    if viewer is not None:
        viewer.new_video()
    for k in range(1, n + 1):
        th = 2.0 * np.sin(k / 6)
        a = np.nan if k == 5 else th                   # frame 5: a dot rebuilt, no angle
        if viewer is not None and viewer.active:
            viewer.show(freq=run.freq, k=k, fps=60.0, roi_rgb=np.zeros((40, 60, 3), np.uint8),
                        profile=np.full(60, 10.0), y_max=35, y_ref=10.0, mid=30, col_l=5, col_r=55,
                        wall_l=3, wall_r=57, rest_center=30.0, dots_xy=[(10.0, 45.0), (50.0, 44.0)],
                        cm_xy=(30.0, 20.0), cm_mm=(0.0, 0.0), tank_mm=0.0,
                        tilt=-np.radians(th), line_row=10.0, angle_deg=a, dots_line=True)
        progress(k, 1, n, 60.0, 0.0, 0.0, 0.0, a)
    t = np.arange(1, n + 1) / 60.0
    z = np.zeros(n)
    return VideoResult(run.freq, 60.0, n, 1, n, t, z, z, z, z, z, z, z, np.zeros((3, n)), np.zeros(3),
                       timings={"total_s": 0.1}, prev_anchor=(1.0, 2.0, 3.0, 4.0), theta_hat_deg=2.0,
                       angle_deg=2.0 * np.sin(np.arange(1, n + 1) / 6),
                       analyses=("x_hat", "y_hat", "rotation"))


def test_the_angle_trace_and_the_leaning_lines_come_with_the_rotation(app, page, tmp_path, monkeypatch):
    monkeypatch.setattr("slosh.gui.worker.analyze_video", _fake_rotation)
    page.resize(1300, 860)
    page.show()
    QApplication.processEvents()
    assert page.docks["angle"].isHidden()
    rot = tmp_path / "rot.toml"
    rot.write_text(CONFIG.replace('name = "test"', 'name = "test"\n[analysis]\nrotation = true'), encoding="utf-8")
    page.load_config(rot)
    assert page.jobs_override is None                    # another configuration: its own parallel setting
    page.jobs_override = 1
    QApplication.processEvents()
    assert page.show_angle.isEnabled() and not page.docks["angle"].isHidden()
    page.record_box.setChecked(True)
    page.all_button.click()
    page.start()
    _wait(app, page)
    t = np.asarray(page.trace_angle.t)
    v = np.asarray(page.trace_angle.v)
    assert t.size > 0 and np.isnan(v).sum() >= 1                       # the frame without an angle stays a gap
    ok = np.isfinite(v)
    assert np.allclose(v[ok], 2.0 * np.sin(np.round(t[ok] * 60) / 6))
    rec = page.cache.recordings[0]
    f = rec.frame(10)
    assert f["tilt"] == pytest.approx(-np.radians(2.0 * np.sin(rec.k[10] / 6)))
    assert f["dots_line"] and "θ = " in f["caption"]
    assert "θ = — (a dot rebuilt)" in rec.frame(rec.index_of_k(5))["caption"]
    page.rec_box.setCurrentIndex(0)
    page._replay_choose(0)
    page.replay_slider.setValue(10)
    assert page.trace_angle.replaying
    assert "θ̂ = 2.000°" in page.queue.jobs[0].message
    page.show_angle.setChecked(False)                                   # the user can hide it
    assert page.docks["angle"].isHidden()
    page.show_angle.setChecked(True)
    page.load_config(tmp_path / "test.toml")                            # no rotation: hidden, box kept
    assert page.docks["angle"].isHidden() and page.show_angle.isChecked() and not page.show_angle.isEnabled()
    page.hide()


def test_the_overlay_leans_the_lines_of_the_tank(app):
    """The walls lean by the angle of the tank (θ = +5°: counter-clockwise, their top goes left);
    the centre at rest (a line of the laboratory) stays vertical."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter

    from slosh.gui.frames import FramePayload
    from slosh.gui.live import frame_qimage, paint_frame
    kw = dict(freq="0950", k=3, fps=30.0, roi_rgb=np.full((100, 200, 3), 255, np.uint8), profile=np.full(200, np.nan),
              y_max=90, y_ref=50.0, mid=100.0, col_l=60, col_r=140, wall_l=30.0, wall_r=170.0, rest_center=100.0,
              dots_xy=[(40.0, 80.0), (160.0, 76.0)], cm_xy=(np.nan, np.nan), cm_mm=(np.nan, np.nan), tank_mm=0.0,
              tilt=np.radians(-5.0), line_row=50.0, angle_deg=5.0, dots_line=True)
    f = FramePayload("V_drop")(kw)
    assert "θ = +5.00°" in f["caption"] and f["tilt"] == pytest.approx(np.radians(-5.0))
    img = QImage(200, 100, QImage.Format_RGB32)
    img.fill(0xFFFFFF)
    p = QPainter(img)
    paint_frame(p, QRectF(0, 0, 200, 100), frame_qimage(f), f)
    p.end()

    def wall_x(row):                                   # the left wall: light blue (80, 180, 255)
        xs = [x for x in range(10, 55) if (lambda c: c.blue() > 200 and c.red() < 160 and c.green() < 215)(
            QColor(img.pixel(x, row)))]
        return np.mean(xs)
    lean = np.tan(np.radians(5.0))                     # x(y) = 30 + tan 5° · (y − 50)
    assert wall_x(5) == pytest.approx(30 + lean * (5 - 50) + 0.5, abs=1.0)
    assert wall_x(95) == pytest.approx(30 + lean * (95 - 50) + 0.5, abs=1.0)


def _fake_with_quality(cfg, cal, run, prev_anchor=None, max_frames=None, log=print, viewer=None, progress=None,
                       checkpoint=None):
    """80 frames; in 0950 a dot is rebuilt in every frame (quality warning), 0900 is clean."""
    from slosh.quality import DOT_REBUILT, Quality
    n, q = 80, Quality()
    bad = run.freq == "0950"
    for k in range(1, n + 1):
        f = DOT_REBUILT if bad else 0
        q.add(f)
        progress(k, 1, n, 60.0, 0.0, 0.0, 0.0, np.nan, f)
        time.sleep(SLOW["sleep"])
    t = np.arange(1, n + 1) / 60.0
    z = np.zeros(n)
    return VideoResult(run.freq, 60.0, n, 1, n, t, z, z, z, z, z, z, z, np.zeros((3, n)), np.zeros(3),
                       phase_deg=-90.0, x_hat_pct=1.5, err_x_hat_pct=0.1, timings={"total_s": 1.3},
                       prev_anchor=(1.0, 2.0, 3.0, 4.0), quality=q.as_dict())


def test_the_end_of_the_queue_warns_notifies_and_sums_up(app, page, monkeypatch):
    """Items 44–47: time left of the queue, ⚠ on a video with bad frames (live and at the end),
    a notification, the taskbar progress and the summary of the run."""
    monkeypatch.setattr("slosh.gui.worker.analyze_video", _fake_with_quality)
    told = []
    monkeypatch.setattr(page, "_notify", lambda title, text, failed=False: told.append((title, text, failed)))
    page.all_button.click()
    SLOW["sleep"] = 0.004
    seen = {"left": False, "warn_live": False, "taskbar": False, "quality": set()}
    try:
        page.start()
        t0 = time.time()
        while page.worker is not None and time.time() - t0 < 20:
            app.processEvents()
            seen["left"] |= " left" in page.count_label.text() and " left" in page.info["queue"].text()
            seen["taskbar"] |= page.taskbar.value is not None and page.taskbar.value > 0
            seen["quality"].add(page.info["quality"].text())
            it = page.tree.topLevelItem(1)
            seen["warn_live"] |= it.text(2).startswith("Running") and "⚠" in it.text(2)
            time.sleep(0.005)
    finally:
        SLOW["sleep"] = 0.0
    assert page.worker is None
    assert seen["left"] and seen["taskbar"] and seen["warn_live"]
    assert "ok so far" in seen["quality"] and any(s.startswith("⚠ a dot rebuilt") for s in seen["quality"])
    q = page.queue
    assert page.tree.topLevelItem(0).text(2) == "Done"
    assert page.tree.topLevelItem(1).text(2) == "Done  ⚠"
    assert "a dot rebuilt from the other in 100.0 %" in page.tree.topLevelItem(1).toolTip(2)
    assert q.jobs[1].result["x_hat_pct"] == 1.5 and q.session == [0, 1]
    assert page.taskbar.value is None                          # cleared at the end
    assert told == [("slosh — queue finished", "2 videos processed · 1 with quality warnings", False)]

    d = page.summary_dialog
    assert d is not None and d.isVisible() and page.summary_button.isEnabled()
    rows = d.rows
    assert [r["freq"] for r in rows] == ["0900", "0950"]
    assert rows[0]["notes"] == [] and rows[1]["notes"][0].startswith("a dot rebuilt")
    assert rows[1]["x_hat"] == "1.50 ± 0.10" and rows[1]["time"] == "1"
    assert d.tree.isColumnHidden(6)                             # no θ̂ without the rotation analysis
    text = d.table_text().splitlines()
    assert text[0].startswith("Video\tΩ\tStatus\tX̂ (%)") and "θ̂" not in text[0] and len(text) == 3
    shown = []
    d.show_results.connect(lambda: shown.append(1))
    page.show_results_requested.connect(lambda: shown.append(2))
    d.again.setChecked(False)                                   # not again at the end of the next queue
    d.results_button.click()
    assert sorted(shown) == [1, 2] and not d.isVisible()

    page.queue.set_checked(0, True)
    page.start()
    _wait(app, page)
    assert not page.summary_dialog.isVisible() and len(told) == 2     # notified, summary not shown
    page.show_summary()                                         # the Summary button still opens it
    assert page.summary_dialog.isVisible() and [r["freq"] for r in page.summary_dialog.rows] == ["0900"]
    page.summary_dialog.close()

    page.notify_box.setChecked(False)
    page.queue.set_checked(0, True)
    page.start()
    _wait(app, page)
    assert len(told) == 2


def test_a_stopped_queue_does_not_pop_up_the_summary(app, page, monkeypatch):
    told = []
    monkeypatch.setattr(page, "_notify", lambda *a, **k: told.append(a))
    SLOW["sleep"] = 0.01
    try:
        page.queue.set_checked(0, True)
        page.start()
        t0 = time.time()
        while page.queue.jobs[0].state != "running" and time.time() - t0 < 5:
            app.processEvents()
        page.stop()
        _wait(app, page)
    finally:
        SLOW["sleep"] = 0.0
    assert page.summary_dialog is None
    assert told and "stopped" in told[0][0]
    assert page.summary_button.isEnabled()                      # the stopped video is in it


def test_results_find_the_replay_and_the_video_of_a_frequency(app, page, tmp_path):
    """Item 48: a point of a response curve in Results -> the recording / video of that frequency."""
    data = tmp_path / "out" / "data"
    page.record_box.setChecked(True)
    page.queue.set_checked(0, True)
    page.start()
    _wait(app, page)
    assert page.replay_index(data, "0900") is not None
    assert page.replay_index(data, "0950") is None                        # not processed in this session
    assert page.replay_index(tmp_path / "elsewhere", "0900") is None      # results of another folder
    assert page.show_replay(data, "0900") and page.replay_slider.value() == 0 and not page._live
    assert page.video_of(data, "0900") == tmp_path / "videos" / "exp_0900.mp4"
    assert page.video_of(data, "1000") is None                            # the file does not exist


def test_videos_processed_with_other_settings_are_outdated(app, page, tmp_path):
    """Item 54: after the surface ROI changes, the videos processed before are marked outdated."""
    page.all_button.click()
    page.start()
    _wait(app, page)
    assert not page._outdated and not page.outdated_button.isEnabled()
    (tmp_path / "test.toml").write_text(CONFIG.replace("y_min = 1\ny_max = 40", "y_min = 2\ny_max = 40", 1),
                                        encoding="utf-8")
    page.load_config(tmp_path / "test.toml")
    assert sorted(page._outdated) == ["0900", "0950"] and page._outdated["0900"] == ["surface ROI"]
    assert page.outdated_button.text() == "Outdated (2)" and page.outdated_button.isEnabled()
    assert page.tree.topLevelItem(0).text(2) == "Not selected · outdated  ⚠"
    assert "processed with other settings (surface ROI)" in page.tree.topLevelItem(0).toolTip(2)
    chips = [w.text() for w in page.findChildren(type(page.outdated_button)) if "outdated" in w.text()]
    assert "2 videos outdated — tick them" in chips
    page.none_button.click()
    page.tick_outdated()
    assert [j.state for j in page.queue.jobs] == ["waiting", "waiting", "missing"]
    assert page.tree.topLevelItem(0).text(2) == "Waiting  #1 · outdated  ⚠"
    page.queue.set_checked(1, False)
    page.start()                                                  # 0900 again: no longer outdated
    _wait(app, page)
    assert list(page._outdated) == ["0950"] and page.outdated_button.text() == "Outdated (1)"
    page.load_config(tmp_path / "test.toml")
    assert list(page._outdated) == ["0950"]



def _fake_unreadable(cfg, cal, run, prev_anchor=None, max_frames=None, log=print, viewer=None, progress=None,
                     checkpoint=None):
    if run.freq == "0950" and cfg.decoder == "opencv":
        raise FileNotFoundError(f"Could not open the video: {run.video}")
    return _fake_analyze(cfg, cal, run, prev_anchor, max_frames, log, viewer, progress, checkpoint)


def test_a_failure_is_explained_and_another_decoder_fixes_it(app, page, tmp_path, monkeypatch):
    """Items 60 and 61: the error of 0950, explained with its buttons; another decoder for that video
    only; both runs in the processing history."""
    from slosh import runlog
    monkeypatch.setattr("slosh.gui.worker.analyze_video", _fake_unreadable)
    monkeypatch.setattr(page, "_notify", lambda *a, **k: None)
    monkeypatch.setattr(page, "_summary_wanted", lambda: False)
    page.all_button.click()
    page.start()
    _wait(app, page)
    assert [j.state for j in page.queue.jobs[:2]] == ["done", "failed"]
    row, adv = page.error_panel.rows["0950"]
    assert page.error_panel.isVisibleTo(page) and adv.title == "The video could not be read"   # the file is there
    assert set(row.buttons) >= {"reveal", "decoder", "skip", "log", "copy"}
    assert "→ exp_0950.mp4: The video could not be read" in page.log_view.toPlainText()
    fixes = []
    page.fix_requested.connect(lambda p, step: fixes.append(step))
    page._error_action("runs", "0950")
    assert fixes == ["runs"]
    page._error_action("decoder", "0950", "auto")
    assert page.queue.jobs[1].decoder == "auto" and page.queue.jobs[1].state == "waiting"
    assert "0950" not in page.error_panel.rows
    assert "Decoder auto for this video" in page.tree.topLevelItem(1).toolTip(2)
    page.start()
    _wait(app, page)
    assert page.queue.jobs[1].state == "done" and not page.error_panel.isVisibleTo(page)
    h = runlog.read(tmp_path / "out" / "data")
    assert [(e["freq"], e["state"]) for e in h] == [("0900", "done"), ("0950", "failed"), ("0950", "done")]
    assert h[1]["settings"]["decoder"] == "opencv" and h[2]["settings"]["decoder"] == "auto"
    from slosh.gui.history_dialog import HistoryDialog
    d = HistoryDialog(tmp_path / "out" / "data", "test", page)
    assert d.rows() == 3 and d.tree.topLevelItem(0).text(3) == "0950" and d.tree.topLevelItem(0).text(4) == "done"
    d.filter.setText("failed")
    assert d.rows() == 1
    assert d.table_text().splitlines()[0].startswith("When\tWho\tComputer\tVideo\tState")


def test_a_set_up_that_fails_is_explained(app, page, monkeypatch):
    def no_calibration(*a, **k):
        raise FileNotFoundError("No calibration found: out/data/calibration.json does not exist")
    monkeypatch.setattr("slosh.gui.worker.load_for_config", no_calibration)
    page.queue.set_checked(0, True)
    page.start()
    _wait(app, page)
    _row, adv = page.error_panel.rows["setup"]
    assert adv.title == "The calibration cannot be used" and adv.actions[0] == "calibration"


def test_one_video_at_a_time_is_for_this_session_only(app, page, tmp_path):
    from slosh.config import load_config
    assert not hasattr(page, "jobs_spin")                                 # the box is on the Configuration page
    page.jobs_override = None
    page._error_action("one_at_a_time", "0900")
    assert page.jobs_override == 1 and page.queue.jobs[0].state == "waiting"
    chips = " ".join(w.text() for w in page.findChildren(type(page.count_label)))
    assert "parallel 1 at once (this session)" in chips
    (tmp_path / "test.toml").write_text(CONFIG.replace("[output]", "[processing]\njobs = 2\n\n[output]"),
                                        encoding="utf-8")
    assert load_config(tmp_path / "test.toml").jobs == 2
    page.load_config(tmp_path / "test.toml")                              # Parallel videos changed in the file
    assert page.jobs_override is None
    chips = " ".join(w.text() for w in page.findChildren(type(page.count_label)))
    assert "parallel 2 at once" in chips


def test_the_bottom_bar_wraps_instead_of_cutting_its_texts(app, page):
    """1920 × 1080 at 125 % leaves ~1300 px for the bar: the view options and the buttons go on two
    lines, and no check box or button is squeezed below its text."""
    bar = page.bottom_bar
    page.resize(bar.one_row_width() + 400, 700)
    page.show()
    app.processEvents()
    if bar.width() >= bar.one_row_width():
        assert bar.two_rows is False
    page.resize(1300, 700)
    app.processEvents()
    assert bar.two_rows is True
    for w in (page.show_x, page.show_tank, page.show_angle, page.show_y, page.show_anim, page.max_frames,
              page.record_box, page.notify_box, page.start_button, page.step_button, page.stop_button,
              page.results_button):
        assert w.width() >= w.sizeHint().width(), w
    page.hide()
