"""Several videos at the same time, one process per video.

Why processes: the analysis of one video is Python + NumPy + FFmpeg; inside
a video the reading is already overlapped with the analysis (a prefetch
thread, see :class:`slosh.video.Prefetcher`). More throughput comes from
analysing several frequencies at once, each in its own process.

How it is organised:

* :func:`plan_jobs` chooses how many videos run at once (``jobs``) and how
  many decoder threads each one gets, from what the computer offers
  (:mod:`slosh.resources`): one video per physical core (the performance
  cores on Apple Silicon) but :data:`CORES_LEFT` core left to the interface and
  the parent, and the free memory (:data:`MEMORY_PER_JOB_MB` per video).
  ``jobs`` can also be given (``slosh run --jobs N``, ``[processing] jobs``,
  the interface).
* Threads are budgeted: every process gets ``cores / jobs`` threads for the
  decoder, OpenCV and the BLAS of NumPy, so N processes do not each start
  one thread per core (oversubscription makes everything slower).
* Processes are started with ``spawn`` on every system (the default of
  Windows and macOS; on Linux ``fork`` with Qt or threads running can hang).
  The child only receives plain data (configuration, calibration, run) and
  imports no Qt.
* Writing: each child writes the files of ITS video (``cm_x_<f>.dat``…,
  distinct names); the response files and figures are written only by the
  parent, after each video, so two processes never write the same file.
* The dot anchor that V12 passes from one video to the next is not passed
  between parallel videos: each one starts from the rest position of the
  calibration. It only seeds the search on the first frame (the anchor is
  then refined from the video itself).

The parent receives events through one queue (``i`` = position of the
video in the queue): ``("log", i, text)``, ``("progress", i, dict)`` with the
frame counters and the CM samples since the last one, and, with a replay
folder, ``("frame", i, n, overlay, nbytes)`` per frame written (see
:class:`slosh.gui.frames.RecordingWriter`).
"""

from __future__ import annotations

import os
import queue as _queue
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from contextlib import contextmanager
from pathlib import Path
from dataclasses import dataclass, field

from .resources import Resources, detect

# `slosh bench` on a 4-core / 8-thread Windows laptop, IRPHE 4K videos (frames/s):
#   1 → 17.9, 2 → 27.3, 3 → 29.9, 4 → 30.5   and   1 → 13.5, 2 → 15.5, 3 → 19.2, 4 → 20.8
# Hyper-Threading lets a video use more than its share of a core, so one per physical
# core still gains; one core is left to the interface (animation) and the parent.
CORES_LEFT = 1
MEMORY_PER_JOB_MB = 550      # measured peak of one child: ~290 MB (300 frames), ~480 MB (a whole 4K video)
MEMORY_RESERVE_MB = 500      # left free on top: "available" memory on Windows/Linux already
                             # counts the file cache, which the system gives back
PROGRESS_INTERVAL_S = 0.25   # progress events of a child: at most 4 per second
THREAD_ENV = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
              "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS")


@dataclass
class JobPlan:
    jobs: int                     # videos at the same time
    threads: int                  # threads per video (decoder, OpenCV, BLAS); 0 = no limit (one video)
    reasons: list[str] = field(default_factory=list)
    resources: Resources | None = None

    def describe(self) -> str:
        what = "1 video at a time" if self.jobs == 1 else f"{self.jobs} videos at the same time"
        thr = f", {self.threads} threads each" if self.threads else ""
        why = f" ({'; '.join(self.reasons)})" if self.reasons else ""
        return what + thr + why


def plan_jobs(n_videos: int, requested="auto", res: Resources | None = None,
              mem_per_job: int = MEMORY_PER_JOB_MB) -> JobPlan:
    """How many videos to process at once on this computer."""
    res = res or detect()
    n_videos = max(1, int(n_videos))
    reasons: list[str] = []
    if requested not in (None, "auto"):
        jobs = max(1, min(int(requested), n_videos))
        reasons.append("set by the user" + (f", limited to {n_videos} videos" if int(requested) > n_videos else ""))
    else:
        cores = res.performance if res.efficiency else res.physical
        jobs = max(1, cores - CORES_LEFT)
        reasons.append(f"{cores} {'performance' if res.efficiency else 'physical'} cores, "
                       f"{CORES_LEFT} left to the interface")
        if res.memory_available_mb:
            by_mem = max(1, (res.memory_available_mb - MEMORY_RESERVE_MB) // mem_per_job)
            if by_mem < jobs:
                jobs = int(by_mem)
                reasons.append(f"memory: {res.memory_available_mb / 1024:.1f} GB free, ~{mem_per_job} MB per video "
                               f"+ {MEMORY_RESERVE_MB} MB kept free — close other programs to process more")
        if n_videos < jobs:
            jobs = n_videos
            reasons.append(f"{n_videos} video(s) to process")
    threads = 0 if jobs == 1 else max(1, res.logical // jobs)
    return JobPlan(jobs, threads, reasons, res)


@contextmanager
def thread_budget(n: int):
    """Thread limits for the child processes started inside this block (the
    environment is copied when a process is spawned); restored afterwards."""
    if n <= 0:
        yield
        return
    old = {k: os.environ.get(k) for k in THREAD_ENV}
    for k in THREAD_ENV:
        os.environ[k] = str(n)
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# =========================================================================
# child process
# =========================================================================
class Stopped(Exception):
    """Raised inside a child when the user stops the processing."""


_child: dict = {}


def _init_child(events, stop, pause, threads):
    _child.update(events=events, stop=stop, pause=pause, threads=threads)
    if threads > 0:
        try:
            import cv2
            cv2.setNumThreads(threads)
        except Exception:  # noqa: BLE001
            pass


@dataclass
class VideoTask:
    index: int                    # position in the queue (order of the configuration)
    cfg: object                   # slosh.config.Config
    cal: object                   # slosh.calibration.Calibration
    run: object                   # slosh.config.Run
    max_frames: int | None = None
    recording: str | None = None  # folder for the animation frames (interface replay), or None


def _run_video(task: VideoTask):
    """Analysis + per-video files of ONE video, in a child process.
    Returns ("done" | "stopped", index, VideoResult without the η matrix).
    Whatever happens, the last event it sends is ("end", index): the events
    travel through a pipe and may arrive after the result, so the parent
    waits for it before closing the video."""
    try:
        return _run_video_body(task)
    finally:
        _child["events"].put(("end", task.index))


def _run_video_body(task: VideoTask):
    ev, stop, pause = _child["events"], _child["stop"], _child["pause"]
    i = task.index
    if stop.is_set():                    # Stop pressed while this process was starting
        return ("stopped", i, None)
    import numpy as np

    from .pipeline import analyze_video, save_video_result
    from .quality import Quality
    buf = {"t": [], "x": [], "y": [], "tank": [], "angle": [], "last": 0.0, "t0": time.perf_counter(),
           "paused": 0.0}
    quality = Quality()

    def log(text):
        ev.put(("log", i, str(text)))

    def progress(k, fs, fe, fps, cm_x, cm_y, tank_mm=float("nan"), angle_deg=float("nan"), flags=0):
        if pause.is_set():
            t = time.perf_counter()
            while pause.is_set() and not stop.is_set():
                time.sleep(0.05)
            buf["paused"] += time.perf_counter() - t
        if stop.is_set():
            raise Stopped()
        buf["t"].append(k / fps)
        buf["x"].append(float(cm_x))
        buf["y"].append(float(cm_y))
        buf["tank"].append(float(tank_mm))
        buf["angle"].append(float(angle_deg))
        quality.add(int(flags))
        now = time.perf_counter()
        if now - buf["last"] >= PROGRESS_INTERVAL_S or k >= fe:
            buf["last"] = now
            elapsed = max(1e-9, now - buf["t0"] - buf["paused"])
            ev.put(("progress", i, {"k": k, "frame_start": fs, "frame_end": fe, "fps_video": fps,
                                    "done": k - fs + 1, "total": fe - fs + 1,
                                    "speed": (k - fs + 1) / elapsed, "elapsed": elapsed,
                                    "t": buf["t"], "cm_x": buf["x"], "cm_y": buf["y"], "tank": buf["tank"],
                                    "angle": buf["angle"], "quality": quality.as_dict()}))
            buf["t"], buf["x"], buf["y"], buf["tank"], buf["angle"] = [], [], [], [], []

    def checkpoint():                    # before and after opening the video (seconds for a 4K file)
        if stop.is_set():
            raise Stopped()

    viewer = None
    if task.recording:
        from .gui.frames import RecordingWriter        # Qt-free
        viewer = RecordingWriter(task.recording, i, task.cfg, ev)
    try:
        r = analyze_video(task.cfg, task.cal, task.run, None, max_frames=task.max_frames, log=log,
                          viewer=viewer, progress=progress, decoder_threads=_child["threads"],
                          checkpoint=checkpoint)
    except Stopped:
        return ("stopped", i, None)
    save_video_result(task.cfg, r)
    from .resources import peak_memory_mb
    log(f"  Process memory peak: {peak_memory_mb()} MB")
    r.eta = np.empty((0, 0))                           # already saved; not sent back
    return ("done", i, r)


# =========================================================================
# parent side
# =========================================================================
class ParallelRun:
    """Runs videos in ``plan.jobs`` processes.

    ``next_task()`` gives the next :class:`VideoTask` (None = nothing more for
    now); it is asked whenever a process is free, so a queue can change while
    it runs. ``on_event(event)`` and ``on_done(task, status, result, error)``
    ("done" | "stopped" | "failed") are called in the thread that calls
    :meth:`run`.
    """

    def __init__(self, next_task, plan: JobPlan, on_event=None, on_done=None, on_tick=None):
        import multiprocessing as mp
        if isinstance(next_task, (list, tuple)):
            it = iter(next_task)
            next_task = lambda: next(it, None)  # noqa: E731
        self.next_task, self.plan = next_task, plan
        self.on_event, self.on_done = on_event or (lambda e: None), on_done or (lambda *a: None)
        self.on_tick = on_tick or (lambda: None)        # ~10 times per second (e.g. to pass Stop / Pause on)
        self.ctx = mp.get_context("spawn")
        self.events = self.ctx.Queue()
        self.stop_ev, self.pause_ev = self.ctx.Event(), self.ctx.Event()
        self._ended: set = set()                        # videos whose last event arrived

    def stop(self):
        self.stop_ev.set()

    def pause(self, on: bool):
        (self.pause_ev.set if on else self.pause_ev.clear)()

    def _drain(self, timeout: float):
        try:
            e = self.events.get(timeout=timeout) if timeout else self.events.get_nowait()
        except _queue.Empty:
            return
        while True:
            if e[0] == "end":
                self._ended.add(e[1])
            else:
                self.on_event(e)
            try:
                e = self.events.get_nowait()
            except _queue.Empty:
                return

    def _wait_end(self, index: int, timeout: float = 10.0):
        """Every event of a finished video (up to its "end" marker)."""
        t0 = time.perf_counter()
        while index not in self._ended and time.perf_counter() - t0 < timeout:
            self._drain(0.05)
        self._ended.discard(index)

    def run(self) -> None:
        with thread_budget(self.plan.threads), ProcessPoolExecutor(
                max_workers=self.plan.jobs, mp_context=self.ctx, initializer=_init_child,
                initargs=(self.events, self.stop_ev, self.pause_ev, self.plan.threads)) as pool:
            pending: dict = {}
            broken = []                                 # the pool cannot take more videos

            def fill():
                while len(pending) < self.plan.jobs and not self.stop_ev.is_set() and not broken:
                    t = self.next_task()
                    if t is None:
                        return
                    try:
                        pending[pool.submit(_run_video, t)] = t
                    except Exception as e:  # noqa: BLE001 — e.g. BrokenProcessPool: a child died
                        broken.append(e)
                        self.on_done(t, "failed", None, e)   # this video was already taken

            fill()
            while pending:
                self._drain(0.1)
                self.on_tick()
                done, _ = wait(list(pending), timeout=0, return_when=FIRST_COMPLETED)
                for fut in done:
                    task = pending.pop(fut)
                    self._wait_end(task.index)          # its last events first
                    exc = fut.exception()
                    if exc is not None:
                        self.on_done(task, "failed", None, exc)
                    else:
                        status, _i, r = fut.result()
                        self.on_done(task, status, r, None)
                fill()
            self._drain(0)


def run_batch_parallel(cfg, cal, runs, plan: JobPlan, max_frames=None, log=print):
    """``slosh run`` with several videos at once. Same files as the sequential
    run: per-video files from the children, then the response files and the
    figures of every finished video (in the order of the configuration)."""
    from .pipeline import merge_summary, save_figures
    results: dict[int, object] = {}
    tasks = [VideoTask(i, cfg, cal, run, max_frames) for i, run in enumerate(runs)]
    t0 = time.perf_counter()

    def on_event(e):
        if e[0] == "log":
            for line in str(e[2]).splitlines():
                log(f"[{runs[e[1]].freq}] {line}")

    def on_done(task, status, r, err):
        if status == "failed":
            log(f"[{task.run.freq}] FAILED: {type(err).__name__}: {err}")
            return
        if status != "done":
            return
        results[task.index] = r
        ordered = [results[i] for i in sorted(results)]
        merge_summary(cfg, [r], log=lambda m: log(f"[{task.run.freq}] {m}"))
        if cfg.save_figures:
            save_figures(cfg, r, ordered, lambda m: log(f"[{task.run.freq}] {m}"))
        log(f"[{task.run.freq}] done — {len(results)}/{len(tasks)} videos finished "
            f"({time.perf_counter() - t0:.0f} s)")

    ParallelRun(tasks, plan, on_event, on_done).run()
    return [results[i] for i in sorted(results)]


# =========================================================================
# benchmark: how many videos at once is best on THIS computer
# =========================================================================
def benchmark(cfg, cal, runs, frames: int = 300, jobs_list=None, log=print) -> list[tuple[int, float]]:
    """Processes ``frames`` frames of 1, 2, … videos at once and measures the
    total throughput (frames per second of wall time, process start-up
    included). Results go to a temporary folder that is deleted afterwards.
    Returns [(jobs, frames per second)]."""
    import copy
    import shutil
    import tempfile

    res = detect()
    if jobs_list is None:
        top = max(2, min(len(runs), (res.performance if res.efficiency else res.physical)))
        jobs_list = list(range(1, top + 1))
    out = []
    tmp = Path(tempfile.mkdtemp(prefix="slosh-bench-"))
    try:
        for jobs in jobs_list:
            if jobs > len(runs):
                break
            c = copy.deepcopy(cfg)
            c.set_output_folder(tmp / f"j{jobs}")
            c.save_figures = False
            c.save_eta = False
            plan = plan_jobs(jobs, jobs, res)
            done = []
            t0 = time.perf_counter()
            tasks = [VideoTask(i, c, cal, run, frames) for i, run in enumerate(runs[:jobs])]
            ParallelRun(tasks, plan, on_done=lambda t, s, r, e: done.append((s, r, e))).run()
            wall = time.perf_counter() - t0
            bad = [e for s, _r, e in done if s != "done"]
            if bad:
                log(f"  {jobs} at once: failed ({bad[0]})")
                break
            n = sum(r.timings["frames"] for _s, r, _e in done)
            out.append((jobs, n / wall))
            log(f"  {jobs} video{'s' if jobs > 1 else ''} at once: {n} frames in {wall:.1f} s "
                f"-> {n / wall:.1f} frames/s")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out
