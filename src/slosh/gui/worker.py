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

import time
import traceback

import numpy as np
from PySide6.QtCore import QThread, Signal

from ..calibration import load_for_config
from ..config import Config
from ..physics import natural_frequency
from ..pipeline import analyze_video, merge_summary, omega_nondim, save_video_result
from ..viewer import liquid_color
from .jobs import JobQueue

PROGRESS_INTERVAL_S = 0.1     # progress updates sent to the UI: 10 per second at most
FRAME_INTERVAL_S = 1 / 30     # animation frames sent to the UI: 30 per second at most
DISPLAY_MAX_WIDTH = 900       # wider ROIs are shown at half resolution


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
        self.color = liquid_color(filter_mode, liquid_rgb)
        self.mode = filter_mode
        self.alpha = alpha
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
        roi = kw["roi_rgb"]
        # Only a reduced copy of the ROI is made here (the liquid layer is drawn
        # by the UI with QPainter): the worker spends < 1 ms per shown frame.
        step = 2 if roi.shape[1] > DISPLAY_MAX_WIDTH else 1
        cm_x_mm, cm_y_mm = kw["cm_mm"]
        return {
            "k": kw["k"], "fps": float(kw["fps"]), "cm_mm": (float(cm_x_mm), float(cm_y_mm)),
            "image": np.ascontiguousarray(roi[::step, ::step]),
            "scale": 1.0 / step,                       # image px per ROI px
            "liquid_color": self.color, "liquid_alpha": self.alpha,
            "profile": np.array(kw["profile"], float),
            "y_ref": float(kw["y_ref"]), "y_ref_slope": float(kw.get("y_ref_slope", 0.0)),
            "y_max": int(kw["y_max"]),
            "mid": kw["mid"], "col_l": kw["col_l"], "col_r": kw["col_r"],
            "wall_l": kw["wall_l"], "wall_r": kw["wall_r"], "rest_center": kw["rest_center"],
            "dots": list(kw["dots_xy"]), "cm": tuple(kw["cm_xy"]),
            # caption with 1-based values, as on the MATLAB screen
            "caption": (f"{kw['freq']}  |  frame {kw['k']}  |  t = {kw['k'] / kw['fps']:.2f} s  |  "
                        f"y_ref = {kw['y_ref'] + 1:.0f}  |  L = {kw['col_l'] + 1}  R = {kw['col_r'] + 1}  |  "
                        f"{self.mode}  |  CM x = {cm_x_mm:+.2f} mm  y = {cm_y_mm:+.2f} mm"),
        }


class ProcessingWorker(QThread):
    log = Signal(str)
    job_started = Signal(int)            # queue index
    progress = Signal(dict)              # see _on_frame
    frame = Signal(dict)                 # see FrameSink._send
    job_finished = Signal(int, str, str)  # index, state, message
    recording = Signal(object)           # replay.Recording of the video that starts
    setup_failed = Signal(str)

    def __init__(self, cfg: Config, queue: JobQueue, max_frames: int | None = None,
                 animation: bool = True, cache=None, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.queue = queue
        self.max_frames = max_frames or None
        self.sink = FrameSink(self.frame.emit, cfg.filter_mode, liquid_rgb=cfg.liquid_rgb)
        self.sink.enabled = animation
        self.cache = cache            # replay.SessionCache: every frame is recorded (None = off)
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
        cfg = self.cfg
        try:
            cal = load_for_config(cfg, log=self.log.emit)
        except Exception as e:  # noqa: BLE001 — shown to the user, nothing was processed
            self.setup_failed.emit(f"Calibration could not be used: {e}")
            return
        self.log.emit(f"Calibration: y_ref = {cal.y_ref + 1:.0f} px (1-based) | centre = "
                      f"{cal.rest_center_x + 1:.1f} px | px_to_mm = {cal.px_to_mm:.6f}")
        f1_hz, _ = natural_frequency(cfg.tank_width_mm, cfg.water_depth_mm)

        anchor = None
        while not self.stop_requested:
            i = self.queue.take_next()
            if i is None:
                break
            job = self.queue.jobs[i]
            self._start_job(job.freq, f1_hz)
            self.job_started.emit(i)
            self._start_recording(job)
            try:
                r = analyze_video(cfg, cal, job.run, anchor, max_frames=self.max_frames,
                                  log=self.log.emit, viewer=self.sink, progress=self._on_frame)
            except Stopped:
                self.queue.finish(i, "stopped", "interrupted — Start resumes from the beginning of this video")
                self.job_finished.emit(i, "stopped", self.queue.jobs[i].message)
                self.log.emit(f"Video {job.freq}: stopped by the user (nothing saved for it).")
                break
            except Exception as e:  # noqa: BLE001 — one bad video does not stop the queue
                self.log.emit(f"ERROR in {job.name}:\n{traceback.format_exc()}")
                self.queue.finish(i, "failed", f"{type(e).__name__}: {e}")
                self.job_finished.emit(i, "failed", self.queue.jobs[i].message)
                continue

            self._flush_progress(final=True)
            anchor = r.prev_anchor   # as in run_batch: the dot anchor goes on to the next video
            try:
                save_video_result(cfg, r)
                merge_summary(cfg, [r], log=self.log.emit)
            except Exception as e:  # noqa: BLE001
                self.log.emit(f"ERROR saving {job.freq}:\n{traceback.format_exc()}")
                self.queue.finish(i, "failed", f"could not save the results: {e}")
                self.job_finished.emit(i, "failed", self.queue.jobs[i].message)
                continue
            if cfg.save_figures:
                self._figures(r, f1_hz)
            msg = "  ·  ".join([
                _pm("Δφ", r.phase_deg, r.err_phase_deg, "°", 1),
                _pm("X̂", r.x_hat_pct, r.err_x_hat_pct, " %", 2),
                _pm("Ŷ", r.y_hat_pct, r.err_y_hat_pct, " %", 2),
                _pm("crest", r.crest_pct, r.err_crest_pct, " %", 2),
                f"{r.timings['total_s']:.0f} s",
            ])
            self.queue.finish(i, "done", msg)
            self.job_finished.emit(i, "done", msg)
        if self.sink.recorder is not None:
            self.sink.recorder.finished = True
            self.sink.recorder = None
        if self.stop_requested:
            self.stop_reason = "stopped"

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
    def _start_job(self, freq: str, f1_hz: float):
        self._freq = freq
        self._f_exc = omega_nondim(freq) * f1_hz
        self._t_job = time.perf_counter()
        self._paused_s = 0.0
        self._last_progress = 0.0
        self._buf_t, self._buf_x, self._buf_y = [], [], []
        self._last = None

    def _on_frame(self, k, fs, fe, fps, cm_x_mm, cm_y_mm):
        if self.stop_requested:
            raise Stopped
        self._buf_t.append(k / fps)
        self._buf_x.append(float(cm_x_mm))
        self._buf_y.append(float(cm_y_mm))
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
            "freq": self._freq, "k": k, "frame_start": fs, "frame_end": fe, "fps_video": fps,
            "done": done, "total": fe - fs + 1, "speed": done / elapsed, "elapsed": elapsed,
            "f_exc": self._f_exc, "paused": paused, "final": final,
            "t": self._buf_t, "cm_x": self._buf_x, "cm_y": self._buf_y,
        })
        self._buf_t, self._buf_x, self._buf_y = [], [], []
