"""Processing queue shared by the interface and the worker thread.

Pure Python (no Qt) so it can be tested on its own. Every access goes through
one lock: the interface ticks/unticks videos while the worker thread takes
the next one.

States of a job::

    idle      not selected (unticked)
    waiting   ticked, will be processed
    running   being processed now
    done      processed and saved (unticked automatically; tick again to redo)
    failed    stopped by an error (unticked; tick again to retry)
    stopped   interrupted by the Stop button (stays ticked: Start processes it
              again from its beginning; nothing of the interrupted run is kept)
    missing   the video file does not exist (cannot be ticked)
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field

from ..config import Run

STATES = ("idle", "waiting", "running", "done", "failed", "stopped", "missing")
RUNNABLE = ("waiting", "stopped")


@dataclass
class Job:
    run: Run
    state: str = "idle"
    message: str = ""        # result summary, error text…
    result: dict | None = None    # numbers of the last run that finished (worker.job_result)
    warnings: list = field(default_factory=list)   # quality warnings (slosh.quality), live and at the end
    decoder: str | None = None    # another decoder for this video only (a video the configured one cannot read)

    @property
    def name(self) -> str:
        return self.run.video.name

    @property
    def freq(self) -> str:
        return self.run.freq

    @property
    def checked(self) -> bool:
        return self.state in ("waiting", "running", "stopped")


class JobQueue:
    def __init__(self, runs: list[Run] = ()):
        self._lock = threading.Lock()
        self.jobs: list[Job] = [Job(r, "idle" if r.video.is_file() else "missing") for r in runs]
        self.finished_this_session = 0   # jobs finished (any outcome) since the last Start
        self.session: list[int] = []      # their indices, in the order they finished

    def new_session(self) -> None:
        """Start pressed: the counts and the summary start over."""
        with self._lock:
            self.finished_this_session = 0
            self.session = []

    def __len__(self):
        return len(self.jobs)

    # ------------------------------------------------------------- selection
    def set_checked(self, i: int, on: bool) -> bool:
        """Ticks/unticks job ``i``. Returns False when it cannot change
        (missing video, or the job is running)."""
        with self._lock:
            j = self.jobs[i]
            if j.state in ("missing", "running"):
                return False
            if on and j.state not in RUNNABLE:
                j.state, j.message = "waiting", ""
            elif not on and j.state in RUNNABLE:
                j.state = "idle"
            return True

    def check_where(self, predicate) -> None:
        """Ticks the jobs for which ``predicate(job)`` is true and unticks the others."""
        for i, j in enumerate(self.jobs):
            if j.state not in ("missing", "running"):
                self.set_checked(i, bool(predicate(j)))

    # ------------------------------------------------------------- worker side
    def take_next(self) -> int | None:
        """Index of the next ticked job (marked ``running``), or None."""
        with self._lock:
            for i, j in enumerate(self.jobs):
                if j.state in RUNNABLE:
                    j.state, j.message, j.result, j.warnings = "running", "", None, []
                    return i
            return None

    def finish(self, i: int, state: str, message: str = "", result: dict | None = None,
               warnings: list | tuple | None = None) -> None:
        if state not in STATES:
            raise ValueError(state)
        with self._lock:
            j = self.jobs[i]
            j.state, j.message = state, message
            if result is not None:
                j.result = result
            if warnings is not None:
                j.warnings = list(warnings)
            if state != "stopped":
                self.finished_this_session += 1
            if state in ("done", "failed", "stopped") and i not in self.session:
                self.session.append(i)

    def release_running(self, state: str, message: str = "") -> list[int]:
        """Puts every job still ``running`` into ``state`` (when the processing
        ended without finishing them: an error outside a video, a broken process
        pool…). Returns their indices, so nothing is left "Running" for ever."""
        with self._lock:
            idx = [i for i, j in enumerate(self.jobs) if j.state == "running"]
        for i in idx:
            self.finish(i, state, message)
        return idx

    # ------------------------------------------------------------- counts
    def count(self, *states: str) -> int:
        with self._lock:
            return sum(j.state in states for j in self.jobs)

    def remaining(self) -> int:
        """Ticked jobs still to run (the running one not included)."""
        return self.count(*RUNNABLE)

    def running_index(self) -> int | None:
        with self._lock:
            return next((i for i, j in enumerate(self.jobs) if j.state == "running"), None)


# ----------------------------------------------------------------- time left
def window_frames(job: Job, fps: float, max_frames: int | None = None) -> int:
    """Frames of the time window of a job at ``fps`` (as analyze_video counts them, without
    knowing the length of the file), limited to ``max_frames``."""
    if not fps or fps <= 0 or not math.isfinite(fps):
        return 0
    fs = max(1, round(job.run.t_start * fps))
    n = max(0, round(job.run.t_end * fps) - fs + 1)
    return min(n, max_frames) if max_frames else n


def queue_time_left(running: dict, waiting: list[Job], fps: float, max_frames: int | None = None) -> float:
    """Seconds until the queue ends (NaN when there is no speed yet).

    ``running``: index -> (frames done, frames of the window, frames/s) of each video being
    processed. All the frames still to do (the rest of the running videos and the windows of
    the waiting ones, at the frame rate of the videos seen) are divided by the frames per
    second of the whole processing: the sum of the speeds of the running videos (several at
    once in parallel mode)."""
    speed = sum(s for _d, _t, s in running.values() if s and s > 0 and math.isfinite(s))
    if speed <= 0:
        return float("nan")
    left = sum(max(0, t - d) for d, t, _s in running.values())
    left += sum(window_frames(j, fps, max_frames) for j in waiting)
    return left / speed
