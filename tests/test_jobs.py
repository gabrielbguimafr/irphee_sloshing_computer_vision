"""Processing queue (pure Python, shared by the interface and the worker)."""

from pathlib import Path

from slosh.config import Run
from slosh.gui.jobs import JobQueue


def _queue(tmp_path, freqs=("0900", "0950", "1000"), missing=("1000",)):
    runs = []
    for f in freqs:
        v = tmp_path / f"exp_{f}.mp4"
        if f not in missing:
            v.write_bytes(b"0")
        runs.append(Run(f, 10.0, 20.0, v))
    return JobQueue(runs)


def test_missing_videos_cannot_be_queued(tmp_path):
    q = _queue(tmp_path)
    assert [j.state for j in q.jobs] == ["idle", "idle", "missing"]
    assert q.set_checked(2, True) is False
    q.check_where(lambda j: True)
    assert [j.state for j in q.jobs] == ["waiting", "waiting", "missing"]
    assert q.remaining() == 2


def test_take_next_follows_the_order_and_skips_unticked(tmp_path):
    q = _queue(tmp_path, missing=())
    q.check_where(lambda j: j.freq != "0950")
    i = q.take_next()
    assert i == 0 and q.jobs[0].state == "running"
    assert q.set_checked(0, False) is False          # the running job cannot be unticked
    q.finish(0, "done", "ok")
    assert q.jobs[0].checked is False                 # done: leaves the queue
    assert q.take_next() == 2
    q.finish(2, "failed", "boom")
    assert q.take_next() is None
    assert q.finished_this_session == 2


def test_stopped_job_resumes_and_done_job_can_be_redone(tmp_path):
    q = _queue(tmp_path, missing=())
    q.set_checked(1, True)
    i = q.take_next()
    q.finish(i, "stopped")
    assert q.jobs[1].checked and q.remaining() == 1   # Start resumes it
    assert q.finished_this_session == 0
    assert q.take_next() == 1
    q.finish(1, "done", "Δφ = -90°")
    assert q.jobs[1].message
    q.set_checked(1, True)                            # tick again: redo
    assert q.jobs[1].state == "waiting" and q.jobs[1].message == ""


def test_jobs_added_while_running_are_taken(tmp_path):
    q = _queue(tmp_path, missing=())
    q.set_checked(0, True)
    assert q.take_next() == 0
    q.set_checked(2, True)                            # ticked during the run
    q.finish(0, "done")
    assert q.take_next() == 2
    assert Path(q.jobs[2].run.video).name == "exp_1000.mp4"
