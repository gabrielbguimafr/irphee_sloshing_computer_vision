"""Parallel processing: planning, thread budget, prefetch, and real child
processes on a small synthetic experiment (results identical to the
sequential run, from the command line and from the interface)."""

import filecmp
import json
import os
import time

import cv2
import numpy as np
import pytest

from test_calibrate import CONFIG, DOTS, WALLS, scene  # noqa: E402

from slosh.calibrate import VideoFrames, WallPicks, calibrate_rest, calibrate_walls, CalibrationResult
from slosh.config import load_config
from slosh.parallel import THREAD_ENV, JobPlan, plan_jobs, thread_budget
from slosh.resources import Resources, detect
from slosh.video import Prefetcher

FREQS = ("0900", "0950", "1000")


# ---------------------------------------------------------------- planning
def _res(logical=8, physical=4, perf=None, eff=0, mem=(16000, 8000), system="Windows", machine="AMD64"):
    return Resources(system, machine, logical, physical, perf or physical, eff, *mem)


def test_plan_follows_the_cores_and_the_memory():
    assert plan_jobs(18, "auto", _res()).jobs == 3                         # 4 physical cores, 1 left
    assert plan_jobs(18, "auto", _res(16, 8, mem=(32000, 20000))).jobs == 7
    p = plan_jobs(18, "auto", _res(16, 8, mem=(8000, 1600)))                # little free memory
    assert p.jobs == 2 and any("memory" in r and "close other programs" in r for r in p.reasons)
    assert plan_jobs(18, "auto", _res(mem=(16000, 900))).jobs == 1          # almost nothing free
    assert plan_jobs(1, "auto", _res(16, 8, mem=(32000, 20000))).jobs == 1   # one video: one process
    assert plan_jobs(18, "auto", _res(2, 2)).jobs == 1                     # small computer


def test_a_busy_laptop_still_processes_in_parallel():
    # 4 cores / 8 threads, 16 GB with a browser open: 1.9 GB "available" (it gave 1 video before)
    p = plan_jobs(18, "auto", _res(8, 4, mem=(16167, 1995)))
    assert p.jobs == 2 and "1.9 GB free" in p.describe()


def test_apple_silicon_counts_the_performance_cores():
    m = _res(10, 10, perf=4, eff=6, system="Darwin", machine="arm64")      # e.g. M-series 4P + 6E
    assert m.apple_silicon
    p = plan_jobs(18, "auto", m)
    assert p.jobs == 3 and "performance" in p.reasons[0]                   # 4 performance cores, 1 left
    assert p.threads == 3                                                   # 10 logical / 3 videos


def test_requested_number_and_threads():
    p = plan_jobs(18, 3, _res())
    assert (p.jobs, p.threads) == (3, 2) and "user" in p.reasons[0]
    assert plan_jobs(2, 6, _res()).jobs == 2                                # no more than the videos
    assert plan_jobs(18, 1, _res()).threads == 0                            # one video: no limit
    assert "2 videos at the same time" in plan_jobs(18, 2, _res()).describe()


def test_detect_on_this_computer():
    r = detect()
    assert r.logical >= 1 and 1 <= r.physical <= r.logical and r.performance <= r.logical
    assert r.system in r.describe()


def test_thread_budget_is_restored():
    before = {k: os.environ.get(k) for k in THREAD_ENV}
    with thread_budget(3):
        assert all(os.environ[k] == "3" for k in THREAD_ENV)
    assert {k: os.environ.get(k) for k in THREAD_ENV} == before
    with thread_budget(0):                                                  # no limit: untouched
        assert {k: os.environ.get(k) for k in THREAD_ENV} == before


def test_jobs_in_the_config(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text(CONFIG + "\n[processing]\njobs = 3\n", encoding="utf-8")
    assert load_config(p).jobs == 3
    p.write_text(CONFIG, encoding="utf-8")
    assert load_config(p).jobs == "auto" and load_config(p).prefetch == 4
    p.write_text(CONFIG + '\n[processing]\njobs = "many"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="jobs"):
        load_config(p)


# ---------------------------------------------------------------- prefetch
def test_prefetch_keeps_order_and_errors():
    def frames(n, fail_at=None):
        for k in range(n):
            if k == fail_at:
                raise OSError("disk gone")
            time.sleep(0.001)
            yield k, np.full(3, k)
    assert [k for k, _ in Prefetcher(frames(50), 4)] == list(range(50))
    with pytest.raises(OSError, match="disk gone"):
        list(Prefetcher(frames(50, fail_at=10), 4))
    pf = Prefetcher(frames(1000), 2)                                        # the consumer stops early
    for k, _ in pf:
        if k == 5:
            break
    pf.close()
    assert not pf._t.is_alive()


# ---------------------------------------------------------------- real processes
@pytest.fixture(scope="module")
def experiment(tmp_path_factory):
    """Three short videos of the synthetic scene (the tank moves), a config and
    a calibration made from them."""
    root = tmp_path_factory.mktemp("par")
    (root / "videos").mkdir()
    for n, f in enumerate(FREQS):
        w = cv2.VideoWriter(str(root / "videos" / f"exp_{f}.avi"), cv2.VideoWriter_fourcc(*"MJPG"), 30.0,
                            (scene().shape[1], scene().shape[0]))
        for k in range(60):
            w.write(scene(shift=3 * np.sin(k / 4 + n))[..., ::-1].copy())
        w.release()
    cfg_text = (CONFIG.replace('freq = ["0900"]', f'freq = {list(FREQS)!r}'.replace("'", '"'))
                .replace("t_start = [0.1]", "t_start = [0.1, 0.1, 0.1]")
                .replace("t_end = [0.5]", "t_end = [1.8, 1.8, 1.8]"))
    (root / "c.toml").write_text(cfg_text + '\n[reading]\ndecoder = "opencv"\n[output]\nsave_figures = false\n',
                                 encoding="utf-8")
    cfg = load_config(root / "c.toml")
    cfg.calib.rest_frames = 10
    picks = WallPicks.from_clicks([(WALLS[1] - 0.4, 60), (WALLS[0] + 0.3, 60), DOTS[1], DOTS[0]])
    walls = calibrate_walls(scene(), cfg, picks, log=lambda *_: None)
    rest = calibrate_rest(VideoFrames(root / "videos" / "exp_0900.avi"), cfg, walls, log=lambda *_: None)
    CalibrationResult(cfg, walls, rest).save(cfg.calibration)
    return root


def _same_outputs(a, b):
    names = sorted(p.name for p in a.iterdir() if p.suffix in (".dat", ".npz"))
    assert names and names == sorted(p.name for p in b.iterdir() if p.suffix in (".dat", ".npz"))
    for n in names:
        if n.endswith(".npz"):
            x, y = np.load(a / n), np.load(b / n)
            for k in x.files:
                if k == "provenance":                 # the settings used: the same, saved at another time
                    px, py = json.loads(str(x[k])), json.loads(str(y[k]))
                    px.pop("when"), py.pop("when")
                    assert px == py, n
                    continue
                assert np.array_equal(x[k], y[k], equal_nan=x[k].dtype.kind == "f"), (n, k)
        else:
            assert filecmp.cmp(a / n, b / n, shallow=False), n


def test_parallel_run_gives_the_sequential_files(experiment, tmp_path):
    from slosh.calibration import load_for_config
    from slosh.parallel import run_batch_parallel
    from slosh.pipeline import run_batch
    outs = {}
    for name in ("seq", "par"):
        cfg = load_config(experiment / "c.toml")
        cal = load_for_config(cfg, log=lambda *_: None)
        cfg.set_output_folder(tmp_path / name)
        if name == "seq":
            run_batch(cfg, cal, log=lambda *_: None)
        else:
            lines = []
            res = run_batch_parallel(cfg, cal, cfg.runs, JobPlan(2, 1), log=lines.append)
            assert [r.freq for r in res] == list(FREQS)                     # order of the configuration
            assert any(line.startswith("[0950]") for line in lines)         # logs carry the frequency
        outs[name] = tmp_path / name / "data"
    _same_outputs(outs["seq"], outs["par"])


def test_interface_parallel_queue(experiment, tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr("slosh.gui.processing._settings",
                        lambda: QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    from slosh.gui.processing import ProcessingPage
    from slosh.gui.replay import SessionCache
    from slosh.gui.processing import set_output_override
    set_output_override(experiment / "c.toml", tmp_path / "gui")
    page = ProcessingPage()
    page.cache = SessionCache(root=tmp_path / "replay")
    page.jobs_spin.setValue(2)
    page.load_config(experiment / "c.toml")
    page.all_button.click()
    started = []
    page.worker = None
    page.start()
    page.worker.job_started.connect(started.append)
    t0 = time.time()
    seen_parallel = False
    while page.is_running() and time.time() - t0 < 120:
        app.processEvents()
        seen_parallel |= page.queue.count("running") == 2
        time.sleep(0.01)
    app.processEvents()
    assert page.queue.count("done") == 3, [j.message for j in page.queue.jobs]
    assert seen_parallel                                          # two videos really ran at once
    recs = page.cache.recordings
    assert len(recs) == 3 and all(r.count == 52 and r.finished for r in recs)   # every frame, from the children
    assert recs[0].frame(10) is not None and recs[0].k[0] == 3
    log = page.log_view.toPlainText()
    assert "Parallel: 2 videos at the same time" in log and "[0950]" in log
    # same files as the command line, sequential
    from slosh.calibration import load_for_config
    from slosh.pipeline import run_batch
    cfg = load_config(experiment / "c.toml")
    cfg.set_output_folder(tmp_path / "seq")
    run_batch(cfg, load_for_config(cfg, log=lambda *_: None), log=lambda *_: None)
    for f in FREQS:
        assert filecmp.cmp(tmp_path / "seq" / "data" / f"cm_x_{f}.dat", tmp_path / "gui" / "data" / f"cm_x_{f}.dat",
                           shallow=False)
    page.shutdown()


@pytest.mark.parametrize("jobs", ["1", "2"])
def test_cli_keeps_the_other_frequencies(experiment, tmp_path, jobs, capsys):
    """`slosh run --freq` merges the response files (sequential and parallel);
    --replace-summary starts them over."""
    from slosh.cli import main
    out = tmp_path / "out"
    rows = lambda: np.loadtxt(out / "data" / "response_phase.dat", ndmin=2)  # noqa: E731
    base = [str(experiment / "c.toml"), "--output", str(out), "--no-figures", "--jobs", jobs]
    assert main(["run", *base]) == 0
    said = capsys.readouterr().out                    # what was chosen is always said, also one at a time
    assert ("One after the other: 1 video at a time" if jobs == "1" else "Parallel: 2 videos at the same time") in said
    full = rows()
    assert full.shape[0] == 3
    assert main(["run", *base, "--freq", "0950"]) == 0
    again = rows()
    np.testing.assert_allclose(again[:, 0], [0.90, 0.95, 1.00])               # the other two kept
    np.testing.assert_array_equal(again, full)                                 # 0950 replaced by the same values
    assert main(["run", *base, "--freq", "0950", "--replace-summary"]) == 0
    np.testing.assert_allclose(rows()[:, 0], [0.95])


def test_first_frame_searches_the_whole_roi(experiment, monkeypatch):
    """No previous profile on the first frame: the band is the whole ROI height, not
    ±search_window around the still-water row (a high crest at the start was missed:
    064_4000/0960, frame 3000). From the second frame on, the usual band."""
    from slosh import pipeline as P
    from slosh.calibration import load_for_config
    cfg = load_config(experiment / "c.toml")
    cal = load_for_config(cfg, log=lambda *_: None)
    seen, orig = [], P.detect_surface

    def spy(roi_rgb, col_l, col_r, prev, y_ref, ymb, sp):
        seen.append((bool(np.isnan(prev).all()), sp.search_window, ymb))
        return orig(roi_rgb, col_l, col_r, prev, y_ref, ymb, sp)

    monkeypatch.setattr(P, "detect_surface", spy)
    P.analyze_video(cfg, cal, cfg.runs[0], max_frames=5, log=lambda *_: None)
    assert seen[0][0] and seen[0][1] >= seen[0][2]                       # first frame: whole height
    assert all(not first and w == cfg.search_window for first, w, _ in seen[1:])


def test_checkpoint_stops_before_the_first_frame(experiment, monkeypatch):
    """Stop pressed while a (4K) video is being opened: the analysis ends before
    the first frame instead of after it, and the file is closed."""
    from slosh import pipeline as P
    from slosh.calibration import load_for_config
    cfg = load_config(experiment / "c.toml")
    cal = load_for_config(cfg, log=lambda *_: None)
    calls, frames, closed = [], [], []

    class Halt(Exception):
        pass

    def checkpoint():
        calls.append(1)
        if len(calls) == 2:              # 1st: before opening; 2nd: once the video is open
            raise Halt

    orig = P.VideoSource.close
    monkeypatch.setattr(P.VideoSource, "close", lambda self: (closed.append(1), orig(self))[1])
    with pytest.raises(Halt):
        P.analyze_video(cfg, cal, cfg.runs[0], max_frames=5, log=lambda *_: None,
                        progress=lambda *a: frames.append(a), checkpoint=checkpoint)
    assert len(calls) == 2 and not frames and closed


def test_a_child_started_after_stop_does_nothing():
    import queue
    import threading

    from slosh import parallel as PP
    ev, stop = queue.Queue(), threading.Event()
    stop.set()
    PP._init_child(ev, stop, threading.Event(), 0)
    assert PP._run_video(PP.VideoTask(7, None, None, None)) == ("stopped", 7, None)
    assert ev.get_nowait() == ("end", 7)


def test_a_broken_pool_reports_the_video_it_already_took(monkeypatch):
    """A child process that dies breaks the pool: the next submit fails. The video
    taken for it is reported as failed (it was left "running" before) and no other
    video is taken."""
    from concurrent.futures.process import BrokenProcessPool

    from slosh import parallel as PP

    def broken(self, *a, **k):
        raise BrokenProcessPool("a child process died")

    monkeypatch.setattr(PP.ProcessPoolExecutor, "submit", broken)
    taken, done = [], []

    def next_task():
        taken.append(len(taken))
        return PP.VideoTask(taken[-1], None, None, None)

    PP.ParallelRun(next_task, JobPlan(2, 1), on_done=lambda t, s, r, e: done.append((t.index, s, type(e).__name__))).run()
    assert taken == [0] and done == [(0, "failed", "BrokenProcessPool")]
