"""Quality of a video's processing (slosh.quality) and the time left of the queue (gui.jobs)."""

import math

from slosh.config import Run
from slosh.gui.jobs import JobQueue, queue_time_left, window_frames
from slosh.quality import DOT_REBUILT, POSITION_HELD, SURFACE_HELD, SURFACE_LOST, Quality, frame_flags, warnings_of


def test_flags_are_counted_and_warned_above_their_limits():
    assert frame_flags(True, False, True, False) == DOT_REBUILT | SURFACE_LOST
    q = Quality()
    for k in range(200):
        q.add((DOT_REBUILT if k < 12 else 0)            # 6 %   > 5 %
              | (POSITION_HELD if k < 2 else 0)         # 1 %   = limit: no warning
              | (SURFACE_LOST if k < 10 else 0)         # 5 %   = limit
              | (SURFACE_HELD if k < 30 else 0))        # 15 %
    d = q.as_dict()
    assert d == {"frames": 200, "dot_rebuilt": 12, "position_held": 2, "surface_lost": 10, "surface_held": 30}
    w = warnings_of(d)
    assert w == ["a dot rebuilt from the other in 6.0 % of the frames (limit 5 %)",
                 "previous profile kept (temporal check) in 15.0 % of the frames (limit 5 %)"]


def test_no_warning_on_the_first_frames():
    q = Quality()
    for _ in range(20):
        q.add(DOT_REBUILT)                              # 100 %, but only 20 frames
    assert warnings_of(q.as_dict()) == [] and warnings_of(None) == []
    assert warnings_of(q.as_dict(), min_frames=10) != []


def _queue(tmp_path, n=3):
    runs = []
    for k in range(n):
        v = tmp_path / f"exp_{900 + 50 * k:04d}.mp4"
        v.write_bytes(b"0")
        runs.append(Run(f"{900 + 50 * k:04d}", 1.0, 31.0, v))     # 30 s window
    q = JobQueue(runs)
    q.check_where(lambda j: True)
    return q


def test_window_frames_as_the_pipeline_counts_them(tmp_path):
    j = _queue(tmp_path).jobs[0]
    assert window_frames(j, 60.0) == 1801              # frames 60–1860
    assert window_frames(j, 60.0, max_frames=500) == 500
    assert window_frames(j, float("nan")) == 0


def test_time_left_of_the_whole_queue(tmp_path):
    q = _queue(tmp_path)
    i = q.take_next()
    # one at a time: 801 frames left of this one + 2 × 1801 waiting, at 100 frames/s
    left = queue_time_left({i: (1000, 1801, 100.0)}, [j for j in q.jobs if j.state == "waiting"], 60.0)
    assert left == (801 + 2 * 1801) / 100.0
    # two at once: the speeds add up
    k = q.take_next()
    left = queue_time_left({i: (1000, 1801, 50.0), k: (0, 1801, 50.0)},
                           [j for j in q.jobs if j.state == "waiting"], 60.0)
    assert left == (801 + 1801 + 1801) / 100.0
    assert math.isnan(queue_time_left({i: (0, 1801, 0.0)}, [], 60.0))   # no speed yet


def test_the_session_keeps_the_results_and_warnings_in_order(tmp_path):
    q = _queue(tmp_path)
    a, b = q.take_next(), q.take_next()
    q.finish(b, "done", "ok", result={"x_hat_pct": 1.0}, warnings=["w"])
    q.finish(a, "failed", "boom")
    assert q.session == [b, a] and q.jobs[b].result == {"x_hat_pct": 1.0} and q.jobs[b].warnings == ["w"]
    q.set_checked(b, True)                             # redo it: the old numbers go when it runs again
    q.new_session()
    assert q.session == [] and q.finished_this_session == 0
    while (i := q.take_next()) is not None and i != b:
        pass
    assert q.jobs[b].result is None and q.jobs[b].warnings == []
