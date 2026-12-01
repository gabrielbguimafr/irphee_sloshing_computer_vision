"""DotTracker: template tracking, blob fallback and blob-only mode (synthetic dot band)."""

import numpy as np
import pytest

from slosh import dots
from slosh.dots import DotTracker, TrackerParams, extract_template

H, W = 40, 360
DOTS = [(80.0, 20.0), (280.0, 20.0)]        # rest position (x, y) in the dot ROI


def band(shift=0.0, visible=(True, True)) -> np.ndarray:
    """Dot ROI (one channel): bright background, two dark dots with a radial
    gradient, moved by ``shift`` px in x (the tank moves)."""
    img = np.full((H, W), 210.0)
    yy, xx = np.mgrid[0:H, 0:W]
    for (cx, cy), vis in zip(DOTS, visible):
        if vis:
            r = np.hypot(xx - cx - shift, yy - cy)
            m = r <= 6
            img[m] = 15 + 9 * r[m]
    return img.astype(np.uint8)


def shifts(n=60):
    return 5 * np.sin(np.arange(n) / 4)       # < 10 px per frame, < 20 px from rest


def tracker(templates=True, **params):
    rest = (*DOTS[0], *DOTS[1])
    tl = tr = None
    if templates:
        b = band()
        tl = extract_template(b, *DOTS[0], log=lambda *_: None)
        tr = extract_template(b, *DOTS[1], log=lambda *_: None)
    logs = []
    t = DotTracker(tl, tr, rest, rest, n_anchor_frames=10, p=TrackerParams(**params), log=logs.append)
    return t, logs


def run(t, s, fail=(), hide=()):
    out = []
    for k, d in enumerate(s):
        roi = band(d, visible=(False, False) if k in hide else (True, True))
        t._fail = k in fail
        out.append(t.update(roi, "test"))
    return np.array(out, float)


@pytest.fixture
def failing_template(monkeypatch):
    """The template "fails" (score below the threshold) on the frames where the
    tracker has ``_fail`` set: what a wave, a reflection or a light change does."""
    real = dots.match_template_local
    state = {"t": None}

    def fake(img, tpl, *a, **k):
        if state["t"] is not None and getattr(state["t"], "_fail", False):
            return np.nan, np.nan, 0.1, False
        return real(img, tpl, *a, **k)

    monkeypatch.setattr(dots, "match_template_local", fake)
    return state


def test_template_tracking_is_unchanged():
    t, _ = tracker()
    s = shifts()
    r = run(t, s)
    assert r[:, 4].all() and r[:, 5].all()
    assert r[:, 0] == pytest.approx(DOTS[0][0] + s, abs=0.3)
    assert r[:, 2] == pytest.approx(DOTS[1][0] + s, abs=0.3)
    assert t.stats() == {"frames": 60, "recon_l": 0, "recon_r": 0, "both_lost": 0,
                         "blob_l": 0, "blob_r": 0, "held": 0, "edge": 0, "rigid": 0}


def test_blob_fallback_when_both_templates_fail(failing_template):
    t, _ = tracker()
    failing_template["t"] = t
    s = shifts()
    lost = set(range(20, 26))
    r = run(t, s, fail=lost)
    assert r[:, 4].all() and r[:, 5].all()                       # never held
    k = sorted(lost)
    assert r[k, 0] == pytest.approx(DOTS[0][0] + s[k], abs=0.6)  # blob centroid follows the tank
    assert r[k, 2] == pytest.approx(DOTS[1][0] + s[k], abs=0.6)
    st = t.stats()
    assert st["both_lost"] == 6 and st["blob_l"] == 6 and st["blob_r"] == 6 and st["held"] == 0


def test_without_fallback_the_position_is_held(failing_template):
    t, _ = tracker(blob_fallback=False)
    failing_template["t"] = t
    s = shifts()
    r = run(t, s, fail=set(range(20, 26)))
    assert (r[20:26, 0] == r[19, 0]).all()                       # frozen at the last good frame
    assert t.stats()["held"] == 6 and t.stats()["blob_l"] == 0


def test_nothing_to_find_is_still_held(failing_template):
    t, _ = tracker()
    failing_template["t"] = t
    lost = set(range(20, 23))
    r = run(t, shifts(), fail=lost, hide=lost)                   # dots hidden: no blob either
    assert (r[20:23, 0] == r[19, 0]).all() and not r[20:23, 4].any()
    assert t.stats()["held"] == 3 and t.stats()["blob_l"] == 0


def test_a_blob_far_away_is_rejected_by_the_gates(failing_template):
    t, _ = tracker()
    failing_template["t"] = t
    s = shifts().copy()
    s[30] = s[29] + 15                                            # one frame jumps 15 px (> 10 px step)
    r = run(t, s, fail={30})
    assert not r[30, 4] and t.stats()["held"] == 1


def test_calibration_without_templates_tracks_by_blob():
    t, logs = tracker(templates=False)
    assert any("blob detection" in m for m in logs)
    s = shifts()
    r = run(t, s)
    assert r[:, 4].all() and r[:, 5].all()
    assert r[:, 0] == pytest.approx(DOTS[0][0] + s, abs=0.6)
    assert r[:, 2] == pytest.approx(DOTS[1][0] + s, abs=0.6)
    assert any("L blob@" in m for m in logs)                      # acquisition says how it found them


def test_one_side_without_template_mixes_both_methods():
    b = band()
    rest = (*DOTS[0], *DOTS[1])
    tl = extract_template(b, *DOTS[0], log=lambda *_: None)
    t = DotTracker(tl, None, rest, rest, n_anchor_frames=10, log=lambda *_: None)
    s = shifts()
    r = run(t, s)
    assert r[:, 4].all() and r[:, 5].all()
    assert r[:, 2] == pytest.approx(DOTS[1][0] + s, abs=0.6)
