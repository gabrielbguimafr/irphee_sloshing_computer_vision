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
    p.jobs_spin.setValue(1)                              # one after the other (parallel: test_parallel.py)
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
    assert set(d) == {"queue", "log", "cm_x", "tank", "cm_y", "info"}
    assert [k for k, x in d.items() if x.isHidden()] == ["cm_y"]      # CM Y off by default, Tank on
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
    assert [k for k, x in d.items() if x.isHidden()] == ["cm_y", "info"]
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
    assert all(not x.isHidden() for x in again.docks.values())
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
