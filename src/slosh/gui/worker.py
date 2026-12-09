"""Background thread that processes the queue with the normal pipeline.

The worker calls exactly the same functions as ``slosh run``
(``analyze_video`` and ``save_video_result``), so the files it writes are the
same. Two differences, both for processing only part of a series:

- the response curves are MERGED into the existing files
  (:func:`slosh.pipeline.merge_summary`): reprocessing one frequency does not
  erase the others;
- the response figures are redrawn from those merged files.

The interface talks to the worker only through Qt signals (worker -> UI) and
plain flags (UI -> worker: stop, pause, step, animation on/off), which are
read once per frame.
"""

from __future__ import annotations

from ..i18n import tr

import time
import traceback

import numpy as np
from PySide6.QtCore import QThread, Signal

from ..calibration import load_for_config
from ..config import Config
from ..physics import natural_frequency
from ..pipeline import analyze_video, merge_summary, omega_nondim, save_video_result
from ..quality import Quality, warnings_of
from .frames import DISPLAY_MAX_WIDTH, FramePayload  # noqa: F401 (re-exported)
from .jobs import JobQueue

PROGRESS_INTERVAL_S = 0.1     # progress updates sent to the UI: 10 per second at most
FRAME_INTERVAL_S = 1 / 30     # animation frames sent to the UI: 30 per second at most
STOPPED_MSG = tr("interrupted — Start processes it again from the beginning (nothing of this run was saved)")


def mark_partial(rec, why: str) -> None:
    """Replay: the recording of a video that did not finish says so in its name."""
    if rec is not None and not getattr(rec, "partial", False):
        rec.partial = True
        rec.label = f"{rec.label} · {why}"


def job_result(r) -> dict:
    """The numbers of a finished video kept with its job (summary at the end of the queue)."""
    keys = ("x_hat_pct", "err_x_hat_pct", "y_hat_pct", "err_y_hat_pct", "phase_deg", "err_phase_deg",
            "crest_pct", "theta_hat_deg", "err_theta_hat_deg")
    out = {k: float(getattr(r, k, np.nan)) for k in keys}
    out["time_s"] = float(r.timings.get("total_s", np.nan))
    out["analyses"] = tuple(r.analyses)
    out["quality"] = dict(getattr(r, "quality", {}) or {})
    return out


class Stopped(Exception):
    """Raised inside the frame loop when the user presses Stop."""


def _pm(name: str, value: float, err: float, unit: str, nd: int) -> str:
    """'Δφ = -87.3° ± 1.2°' (the error part is left out when it is not available)."""
    if not np.isfinite(value):
        return f"{name} = —"
    s = f"{name} = {value:.{nd}f}{unit}"
    return s + (f" ± {err:.{nd}f}{unit}" if np.isfinite(err) else "")


class FrameSink:
    """Replaces ``slosh.viewer.FrameViewer`` inside the interface.

    Same interface for the pipeline (``active``, ``new_video()``,
    ``show(**kw)``), but instead of drawing it hands the frame to the UI
    thread. Frames are dropped when the UI is still drawing the previous one
    or when they come faster than ``FRAME_INTERVAL_S``, so the animation
    barely slows the processing down.
    """

    def __init__(self, emit, filter_mode: str, alpha: float = 0.55, liquid_rgb=None):
        self._emit = emit
        self._build = FramePayload(filter_mode, alpha, liquid_rgb)
        self.color, self.mode, self.alpha = self._build.color, filter_mode, alpha
        self.enabled = True      # set by the UI (Frame animation tick box)
        self.busy = False        # True while the UI has not drawn the last frame
        self.recorder = None     # replay.Recording of the current video (every frame), or None
        self._last_sent = 0.0
        self._last_kw = None

    @property
    def active(self) -> bool:
        return self.enabled or self.recorder is not None

    def new_video(self):
        self._last_kw = None
        self.busy = False

    def show(self, **kw):
        self._last_kw = kw
        now = time.perf_counter()
        send = self.enabled and not self.busy and now - self._last_sent >= FRAME_INTERVAL_S
        if not send and self.recorder is None:
            return
        f = self._payload(kw)
        if self.recorder is not None:      # every frame goes to the replay cache
            if not self.recorder.count:
                self.recorder.fps = float(kw["fps"])
            self.recorder.add(f)
            f["rec_index"] = self.recorder.count - 1
        if send:
            self._last_sent = now
            self.busy = True
            self._emit(f)

    def flush(self):
        """Sends the latest frame even if it was dropped (used when pausing)."""
        if self.enabled and self._last_kw is not None:
            f = self._payload(self._last_kw)
            if self.recorder is not None and self.recorder.count:
                f["rec_index"] = self.recorder.count - 1
            self._last_sent = time.perf_counter()
            self.busy = True
            self._emit(f)

    def _payload(self, kw) -> dict:
        return self._build(kw)


class ProcessingWorker(QThread):
    log = Signal(str)
    job_started = Signal(int)            # queue index
    progress = Signal(dict)              # see _on_frame
    frame = Signal(dict)                 # see FrameSink._send
    job_finished = Signal(int, str, str)  # index, state, message
    recording = Signal(object)           # replay.Recording of the video that starts
    setup_failed = Signal(str)

    def __init__(self, cfg: Config, queue: JobQueue, max_frames: int | None = None,
                 animation: bool = True, cache=None, parent=None, jobs="auto", keep_recordings: bool = True):
        super().__init__(parent)
        self.cfg = cfg
        self.queue = queue
        self.max_frames = max_frames or None
        self.sink = FrameSink(self.frame.emit, cfg.filter_mode, liquid_rgb=cfg.liquid_rgb)
        self.sink.enabled = animation
        self.cache = cache            # replay.SessionCache (None = no recording at all)
        self.keep_recordings = keep_recordings   # False: recordings only feed the animation, then deleted
        self.jobs = jobs              # videos at the same time: "auto" or a number
        self.plan = None              # parallel.JobPlan once started
        self.followed: int | None = None   # queue index of the video the animation / traces show
        self._recs: dict = {}         # queue index -> replay.Recording (parallel mode)
        # flags written by the UI thread, read once per frame
        self.stop_requested = False
        self.paused = False
        self.step_requested = False
        self.stop_reason = ""

    # ----------------------------------------------------------------- UI side
    def request_stop(self):
        self.stop_requested = True

    def set_paused(self, on: bool):
        self.paused = on

    def request_step(self):
        self.step_requested = True

    # ----------------------------------------------------------------- thread
    def run(self):
        """Whatever happens (end of the queue, Stop, an error outside a video,
        a process pool that breaks), no video is left "running": the ones not
        finished are put back as stopped, or as failed with the error, which is
        also written in the log."""
        error = None
        try:
            self._run_queue()
        except Exception as e:  # noqa: BLE001 — reported in the log and on the videos
            error = e
            self.log.emit(f"ERROR: the processing ended unexpectedly:\n{traceback.format_exc()}")
        finally:
            for rec in self._recs.values():          # parallel videos that never ended
                if rec is not None:
                    mark_partial(rec, tr("stopped (partial)") if error is None else tr("failed (partial)"))
                    rec.finished = True
            self._recs.clear()
            if self.sink.recorder is not None:
                self.sink.recorder.finished = True
                self.sink.recorder = None
            if error is None:
                state, msg = "stopped", STOPPED_MSG
            else:
                state, msg = "failed", tr("not finished: {name__}: {error}").format(name__=type(error).__name__, error=error)
            for i in self.queue.release_running(state, msg):
                self.log.emit(f"Video {self.queue.jobs[i].freq}: {msg}")
                self.job_finished.emit(i, state, msg)
            if self.stop_requested:
                self.stop_reason = "stopped"
            elif error is not None:
                self.stop_reason = "error"

    def cfg_for(self, job):
        """The configuration of one video: the decoder chosen for it after a failure, else the series'."""
        if not getattr(job, "decoder", None) or job.decoder == self.cfg.decoder:
            return self.cfg
        import copy
        c = copy.copy(self.cfg)
        c.decoder = job.decoder
        return c

    def _record_failure(self, i: int, err):
        """The processing history (slosh.runlog) keeps the failures too."""
        try:
            from ..runlog import record_failed
            job = self.queue.jobs[i]
            record_failed(self.cfg_for(job), job.freq, err)
        except Exception as e:  # noqa: BLE001 — never hides the error itself
            self.log.emit(f"  (processing history not written: {e})")

    def _checkpoint(self):
        """Called by analyze_video before and after opening the video."""
        if self.stop_requested:
            raise Stopped

    def _run_queue(self):
        cfg = self.cfg
        try:
            cal = load_for_config(cfg, log=self.log.emit)
        except Exception as e:  # noqa: BLE001 — shown to the user, nothing was processed
            self.setup_failed.emit(f"Calibration could not be used: {e}")
            return
        self.log.emit(f"Calibration: y_ref = {cal.y_ref + 1:.0f} px (1-based) | centre = "
                      f"{cal.rest_center_x + 1:.1f} px | px_to_mm = {cal.px_to_mm:.6f}")
        f1_hz, _ = natural_frequency(cfg.tank_width_mm, cfg.water_depth_mm)

        from ..parallel import plan_jobs
        self.plan = plan_jobs(self.queue.remaining(), self.jobs)
        # always said, also one video at a time: why the videos do (not) run together
        self.log.emit(f"{'Parallel' if self.plan.jobs > 1 else 'One after the other'}: {self.plan.describe()}  —  "
                      f"{self.plan.resources.describe()}")
        if self.plan.jobs > 1:
            self._run_parallel(cal, f1_hz)
            return
        if self.cache is not None and not self.keep_recordings:
            self.cache = None            # one video at a time: the animation needs no recording

        anchor = None
        while not self.stop_requested:
            i = self.queue.take_next()
            if i is None:
                break
            job = self.queue.jobs[i]
            self._start_job(job.freq, f1_hz, i)
            self.followed = i
            self.job_started.emit(i)
            self._start_recording(job)
            cfg_job = self.cfg_for(job)
            if cfg_job is not cfg:
                self.log.emit(f"  {job.freq}: decoder {cfg_job.decoder} for this video (chosen after a failure)")
            try:
                r = analyze_video(cfg_job, cal, job.run, anchor, max_frames=self.max_frames,
                                  log=self.log.emit, viewer=self.sink, progress=self._on_frame,
                                  checkpoint=self._checkpoint)
            except Stopped:
                mark_partial(self.sink.recorder, tr("stopped (partial)"))
                self.queue.finish(i, "stopped", STOPPED_MSG)
                self.job_finished.emit(i, "stopped", self.queue.jobs[i].message)
                self.log.emit(f"Video {job.freq}: stopped by the user (nothing saved for it).")
                break
            except Exception as e:  # noqa: BLE001 — one bad video does not stop the queue
                mark_partial(self.sink.recorder, tr("failed (partial)"))
                self.log.emit(f"ERROR in {job.name}:\n{traceback.format_exc()}")
                self._record_failure(i, e)
                self.queue.finish(i, "failed", f"{type(e).__name__}: {e}")
                self.job_finished.emit(i, "failed", self.queue.jobs[i].message)
                continue

            self._flush_progress(final=True)
            anchor = r.prev_anchor   # as in run_batch: the dot anchor goes on to the next video
            self._video_done(i, r, f1_hz, save_series=True)

    def _video_done(self, i: int, r, f1_hz: float, save_series: bool):
        """Files, response curves (merged), figures and the queue state of a finished video."""
        job = self.queue.jobs[i]
        cfg = self.cfg_for(job)
        try:
            if save_series:                      # (parallel mode: written by the child process)
                save_video_result(cfg, r)
            merge_summary(cfg, [r], log=self.log.emit)
        except Exception as e:  # noqa: BLE001
            self.log.emit(f"ERROR saving {job.freq}:\n{traceback.format_exc()}")
            self.queue.finish(i, "failed", f"could not save the results: {e}")
            self.job_finished.emit(i, "failed", self.queue.jobs[i].message)
            return
        if cfg.save_figures:
            self._figures(r, f1_hz)
        warn = warnings_of(r.quality)
        for w in warn:
            self.log.emit(f"  WARNING ({job.freq}): {w}")
        msg = "  ·  ".join([
            _pm("Δφ", r.phase_deg, r.err_phase_deg, "°", 1),
            _pm("X̂", r.x_hat_pct, r.err_x_hat_pct, " %", 2),
            _pm("Ŷ", r.y_hat_pct, r.err_y_hat_pct, " %", 2),
            _pm("crest", r.crest_pct, r.err_crest_pct, " %", 2),
            *([_pm("θ̂", r.theta_hat_deg, r.err_theta_hat_deg, "°", 3)] if "rotation" in r.analyses else []),
            f"{r.timings['total_s']:.0f} s",
        ])
        self.queue.finish(i, "done", msg, result=job_result(r), warnings=warn)
        self.job_finished.emit(i, "done", msg)

    # ----------------------------------------------------------------- parallel mode
    @property
    def parallel(self) -> bool:
        return self.plan is not None and self.plan.jobs > 1

    def current_recording(self):
        """Recording of the video the animation follows (None when idle)."""
        if self.parallel:
            return self._recs.get(self.followed)
        return self.sink.recorder

    def follow(self, i: int):
        """UI: show this running video in the animation and the CM traces."""
        if not self.parallel or i in self._recs:
            self.followed = i

    def _new_recording(self, job):
        if self.cache is None or not (self.keep_recordings or self.sink.enabled):
            return None
        try:
            rec = self.cache.new_recording(f"{self.cfg.name} · {job.freq}")
            self.cache.enforce_limit(keep=rec)
        except OSError as e:          # no space / no temp folder: process anyway, no replay
            self.log.emit(f"  ({job.freq}: replay cache unavailable: {e})")
            return None
        if self.keep_recordings:
            self.recording.emit(rec)
        return rec

    def _run_parallel(self, cal, f1_hz: float):
        from ..parallel import ParallelRun, VideoTask
        cfg = self.cfg
        state: dict = {}                       # queue index -> per-video info for the progress events
        last_frame = [0.0]

        def next_task():
            if self.stop_requested:
                return None
            i = self.queue.take_next()
            if i is None:
                return None
            job = self.queue.jobs[i]
            rec = self._new_recording(job)
            self._recs[i] = rec
            state[i] = {"freq": job.freq, "f_exc": omega_nondim(job.freq) * f1_hz}
            if self.followed is None or self.followed not in self._recs:
                self.followed = i
            self.job_started.emit(i)
            return VideoTask(i, self.cfg_for(job), cal, job.run, self.max_frames,
                             str(rec.folder) if rec is not None else None)

        def on_event(e):
            kind, i = e[0], e[1]
            if kind == "log":
                for line in str(e[2]).splitlines():
                    self.log.emit(f"[{state.get(i, {}).get('freq', i)}] {line}")
            elif kind == "progress":
                p = dict(e[2])
                p.update(index=i, freq=state[i]["freq"], f_exc=state[i]["f_exc"], paused=self.paused,
                         final=False)
                self.progress.emit(p)
            elif kind == "frame":
                _k, i, _n, overlay, nbytes = e
                rec = self._recs.get(i)
                if rec is None:
                    return
                rec.register(overlay, nbytes)
                now = time.perf_counter()
                if (i == self.followed and self.sink.enabled and not self.sink.busy
                        and now - last_frame[0] >= FRAME_INTERVAL_S):
                    f = rec.frame(rec.count - 1)            # the JPEG the child just wrote
                    if f is not None:
                        f["rec_index"], f["index"] = rec.count - 1, i
                        last_frame[0] = now
                        self.sink.busy = True
                        self.frame.emit(f)

        def on_done(task, status, r, err):
            i = task.index
            rec = self._recs.pop(i, None)
            if rec is not None:
                if status != "done":
                    mark_partial(rec, tr("{status} (partial)").format(status=status))
                rec.finished = True
                if not self.keep_recordings and self.cache is not None:
                    self.cache.remove(rec)               # it only fed the animation
            if self.followed == i:
                self.followed = next(iter(self._recs), None)
            if status == "done":
                self._video_done(i, r, f1_hz, save_series=False)
            elif status == "stopped":
                self.queue.finish(i, "stopped", STOPPED_MSG)
                self.job_finished.emit(i, "stopped", self.queue.jobs[i].message)
                self.log.emit(f"Video {task.run.freq}: stopped by the user (nothing saved for it).")
            else:                       # the traceback of the child process comes with the error
                tb = "".join(traceback.format_exception(err)).rstrip()
                self.log.emit(f"ERROR in {self.queue.jobs[i].name}:\n{tb}")
                msg = f"{type(err).__name__}: {err}"
                if type(err).__name__ == "BrokenProcessPool":
                    msg += tr(" — a process ended abruptly (often too little free memory: try fewer videos at the same time)")
                self._record_failure(i, msg)
                self.queue.finish(i, "failed", msg)
                self.job_finished.emit(i, "failed", self.queue.jobs[i].message)

        def on_tick():
            if self.stop_requested:
                run.stop()
            run.pause(self.paused)

        run = ParallelRun(next_task, self.plan, on_event, on_done, on_tick)
        run.run()

    def _start_recording(self, job):
        rec = self.sink.recorder
        if rec is not None:
            rec.finished = True
        self.sink.recorder = None
        if self.cache is None:
            return
        try:
            rec = self.cache.new_recording(f"{self.cfg.name} · {job.freq}")
            self.cache.enforce_limit(keep=rec)
        except OSError as e:          # no space / no temp folder: process anyway, no replay
            self.log.emit(f"  (replay cache unavailable: {e})")
            return
        self.sink.recorder = rec
        self.recording.emit(rec)

    def _figures(self, r, f1_hz):
        from .. import plots  # Matplotlib only when figures are saved
        cfg = self.cfg
        try:
            plots.video_figures(
                cfg.output_figures, r.freq, r.time, r.cm_x, r.cm_y, r.tank_mm,
                r.amp_left, r.amp_right, r.crest_series_pct, r.trough_series_pct, prefix=cfg.figure_prefix,
            )
            plots.response_figures_from_files(cfg.output_data, cfg.output_figures, f1_hz)
            self.log.emit(f"  Figures saved in: {cfg.output_figures}")
        except Exception as e:  # noqa: BLE001 — as in the pipeline, a figure never stops the queue
            self.log.emit(f"  WARNING: figures failed ({e}) — continuing.")

    # ----------------------------------------------------------------- per frame
    def _start_job(self, freq: str, f1_hz: float, index: int | None = None):
        self._freq = freq
        self._index = index
        self._f_exc = omega_nondim(freq) * f1_hz
        self._t_job = time.perf_counter()
        self._paused_s = 0.0
        self._last_progress = 0.0
        self._buf_t, self._buf_x, self._buf_y, self._buf_tank, self._buf_angle = [], [], [], [], []
        self._last = None
        self._quality = Quality()

    def _on_frame(self, k, fs, fe, fps, cm_x_mm, cm_y_mm, tank_mm=np.nan, angle_deg=np.nan, flags=0):
        if self.stop_requested:
            raise Stopped
        self._buf_t.append(k / fps)
        self._buf_x.append(float(cm_x_mm))
        self._buf_y.append(float(cm_y_mm))
        self._buf_tank.append(float(tank_mm))
        self._buf_angle.append(float(angle_deg))
        self._quality.add(int(flags))
        self._last = (k, fs, fe, fps)
        now = time.perf_counter()
        if now - self._last_progress >= PROGRESS_INTERVAL_S:
            self._flush_progress()

        if self.paused:
            self.sink.flush()             # show exactly the frame where it stopped
            self._flush_progress(paused=True)
            t_pause = time.perf_counter()
            while self.paused and not self.stop_requested and not self.step_requested:
                time.sleep(0.03)
            self.step_requested = False   # one frame forward, then pause again
            self._paused_s += time.perf_counter() - t_pause
            if self.stop_requested:
                raise Stopped

    def _flush_progress(self, paused: bool = False, final: bool = False):
        if self._last is None:
            return
        k, fs, fe, fps = self._last
        done = k - fs + 1
        elapsed = max(1e-9, time.perf_counter() - self._t_job - self._paused_s)
        self._last_progress = time.perf_counter()
        self.progress.emit({
            "freq": self._freq, "index": self._index, "k": k, "frame_start": fs, "frame_end": fe, "fps_video": fps,
            "done": done, "total": fe - fs + 1, "speed": done / elapsed, "elapsed": elapsed,
            "f_exc": self._f_exc, "paused": paused, "final": final,
            "t": self._buf_t, "cm_x": self._buf_x, "cm_y": self._buf_y, "tank": self._buf_tank,
            "angle": self._buf_angle, "quality": self._quality.as_dict(),
        })
        self._buf_t, self._buf_x, self._buf_y, self._buf_tank, self._buf_angle = [], [], [], [], []
