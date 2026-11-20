"""Temporary replay cache of the interface (slosh.gui.replay, no Qt)."""

import numpy as np
import pytest

from slosh.gui.replay import Recording, SessionCache, clean_abandoned


def _frame(k, value=100):
    img = np.full((30, 40, 3), value, np.uint8)
    img[:, :20, 0] = 250
    return {"k": k, "image": img, "scale": 0.5, "liquid_color": (255, 180, 0), "liquid_alpha": 0.5,
            "profile": np.r_[np.full(30, 12.5), np.full(10, np.nan)], "y_ref": 10.0, "y_max": 25, "mid": 20,
            "col_l": 2, "col_r": 37, "wall_l": 1, "wall_r": 38, "rest_center": 20.0,
            "dots": [(5.0, 6.0)], "cm": (20.0, 15.0), "caption": f"frame {k}"}


def test_recording_round_trip(tmp_path):
    rec = Recording(tmp_path / "r", "test · 0900")
    for k in (101, 102, 103):
        rec.add(_frame(k, 60 + k - 100))
    assert rec.count == 3 and rec.bytes > 0
    f = rec.frame(1)
    assert f["k"] == 102 and f["caption"] == "frame 102" and f["dots"] == [(5.0, 6.0)]
    d = np.abs(f["image"].astype(int) - _frame(102, 62)["image"])
    assert d.mean() < 2 and d[:, :16].max() <= 3 and d[:, 24:].max() <= 3      # JPEG (edge blurred), RGB kept
    assert f["profile"][0] == pytest.approx(12.5) and np.isnan(f["profile"][-1])
    assert rec.frame(3) is None and rec.frame(-1) is None
    assert rec.index_of_k(103) == 2 and rec.index_of_k(1000) == 2


def test_cm_series_follow_the_frames(tmp_path):
    rec = Recording(tmp_path / "r", "t", fps=10.0)
    for k in range(1, 101):                              # t = 0.1 … 10 s
        f = _frame(k)
        f["fps"], f["cm_mm"] = 10.0, (float(k), -float(k))
        rec.add(f)
    t, x, y = rec.cm_window(49, 2.0, 1.0)                # frame k = 50 (t = 5 s): 3–6 s
    assert t[0] == pytest.approx(3.0) and t[-1] == pytest.approx(6.0)
    assert np.array_equal(x, t * 10) and np.array_equal(y, -t * 10)
    assert rec.index_of_t(7.04) == 69 and rec.index_of_t(-5) == 0


def test_limit_drops_the_oldest_but_never_the_current(tmp_path):
    cache = SessionCache(root=tmp_path, max_bytes=1)
    a = cache.new_recording("a")
    a.add(_frame(1))
    b = cache.new_recording("b")
    b.add(_frame(1))
    dropped = cache.enforce_limit(keep=b)
    assert dropped == [a] and a.deleted and not a.folder.exists()
    assert cache.recordings == [b] and b.frame(0) is not None


def test_clear_deletes_the_session_folder(tmp_path):
    cache = SessionCache(root=tmp_path)
    assert cache.folder is None                         # nothing is created before recording
    cache.new_recording("x").add(_frame(1))
    folder = cache.folder
    assert folder.is_dir() and folder.parent == tmp_path
    cache.clear()
    assert not folder.exists() and cache.recordings == []


def test_folders_of_crashed_sessions_are_cleaned_but_not_live_ones(tmp_path):
    live = SessionCache(root=tmp_path)
    live.new_recording("x").add(_frame(1))
    dead = tmp_path / "session-999-dead"
    (dead / "001_x").mkdir(parents=True)
    (dead / "session.lock").write_bytes(b"")           # lock file not held by anybody
    assert clean_abandoned(tmp_path) == 1
    assert not dead.exists() and live.folder.is_dir()
    live.clear()
