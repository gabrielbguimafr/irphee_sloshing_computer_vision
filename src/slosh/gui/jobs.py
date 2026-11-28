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

import threading
from dataclasses import dataclass

from ..config import Run

STATES = ("idle", "waiting", "running", "done", "failed", "stopped", "missing")
RUNNABLE = ("waiting", "stopped")


@dataclass
class Job:
    run: Run
    state: str = "idle"
    message: str = ""        # result summary, error text…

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
                    j.state, j.message = "running", ""
                    return i
            return None

    def finish(self, i: int, state: str, message: str = "") -> None:
        if state not in STATES:
            raise ValueError(state)
        with self._lock:
            self.jobs[i].state, self.jobs[i].message = state, message
            if state != "stopped":
                self.finished_this_session += 1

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
