"""Is a configuration complete enough to process? (slosh.readiness) and the motion of a video (slosh.motion)."""

from pathlib import Path

import numpy as np
import pytest

from slosh import readiness as R
from slosh.config import Roi, load_config

CONFIG = """
name = "t"
[paths]
video = "videos/exp_{freq}.mp4"
output_data = "out/data"
output_figures = "out/figures"
[tank]
width_mm = WIDTH
water_depth_mm = DEPTH
[roi]
y_min = Y0
y_max = 40
x_min = 1
x_max = 60
[roi_dots]
y_min = 41
y_max = 50
x_min = 1
x_max = 60
[runs]
freq    = ["0900"]
t_start = [1]
t_end   = [2]
"""


def _cfg(tmp_path, width=500, depth=400, y0=1, video=True):
    (tmp_path / "videos").mkdir(exist_ok=True)
    if video:
        (tmp_path / "videos" / "exp_0900.mp4").write_bytes(b"0")
    text = CONFIG.replace("WIDTH", str(width)).replace("DEPTH", str(depth)).replace("Y0", str(y0))
    if y0 == 1 and width == 0:                       # the template of a new configuration
        text = text.replace("y_max = 40\nx_min = 1\nx_max = 60", "y_max = 100\nx_min = 1\nx_max = 100")
    p = tmp_path / "t.toml"
    p.write_text(text, encoding="utf-8")
    return load_config(p)


def test_a_new_configuration_is_not_ready(tmp_path):
    probs = R.check(_cfg(tmp_path, width=0, depth=0))
    steps = [p.step for p in probs]
    assert "tank" in steps and "rois" in steps and steps[-1] == "calibration"
    assert any("water depth" in p.text for p in probs) and any("surface ROI is not drawn" in p.text for p in probs)
    assert "possible once" in probs[-1].text                       # no calibration attempt before the tank / ROIs
    assert R.summary(probs).endswith(f"(+{len(probs) - 1} more)")


def test_missing_calibration_and_videos(tmp_path, monkeypatch):
    probs = R.check(_cfg(tmp_path))
    assert [p.step for p in probs] == ["calibration"] and "No calibration yet" in probs[0].text
    assert "No calibration found" in probs[0].detail
    monkeypatch.setattr("slosh.calibration.load_for_config", lambda *a, **k: object())
    assert R.check(_cfg(tmp_path)) == [] and R.summary([]) == "Ready to process"
    (tmp_path / "videos" / "exp_0900.mp4").unlink()
    assert [p.step for p in R.check(_cfg(tmp_path, video=False))] == ["videos"]


def test_roi_outside_the_frame(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "video_size", lambda p: (50, 45))          # narrower than x_max = 60
    probs = R.check(_cfg(tmp_path), calibration=False)
    assert [p.step for p in probs] == ["rois", "rois"] and "beyond the frame (50 × 45 px)" in probs[0].text
    assert R.roi_problem("surface ROI", Roi.from_matlab(1, 40, 1, 40), (50, 45)) is None
    assert R.roi_problem("surface ROI", R.PLACEHOLDER_ROI, None) == "the surface ROI is not drawn yet"


def _video(path: Path, moving=(2.0, 4.0), fps=30, seconds=6, size=(64, 48)):
    cv2 = pytest.importorskip("cv2")
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
    if not w.isOpened():
        pytest.skip("no mp4v encoder")
    rng = np.random.default_rng(0)
    for k in range(fps * seconds):
        t = k / fps
        img = np.full((size[1], size[0], 3), 40, np.uint8) + rng.integers(0, 3, (size[1], size[0], 3), dtype=np.uint8)
        x = 10 + (int(20 * (1 + np.sin(2 * np.pi * 2 * t))) if moving[0] <= t < moving[1] else 0)
        img[10:30, x:x + 12] = 220
        w.write(img)
    w.release()
    return path


def test_motion_profile_finds_the_moving_part(tmp_path):
    from slosh import motion
    v = _video(tmp_path / "m.mp4")
    calls = []
    prof = motion.profile(v, progress=lambda d, n: calls.append((d, n)))
    assert prof.t.size >= 5 and calls and calls[-1][0] == calls[-1][1]
    assert prof.duration == pytest.approx(6, abs=0.3) and prof.fps == pytest.approx(30, rel=0.01)
    inside = prof.liquid[(prof.t >= 2.2) & (prof.t < 3.8)]
    outside = prof.liquid[(prof.t < 1.8) | (prof.t > 4.2)]
    assert inside.size and outside.size and inside.mean() > 3 * outside.mean()
    # a ROI away from the moving block sees almost nothing
    still = motion.profile(v, roi=Roi.from_matlab(36, 48, 1, 64), roi_dots=Roi.from_matlab(1, 8, 1, 64))
    assert still.liquid.max() < inside.mean() / 3
    assert motion.profile(v, stop=lambda: True).t.size == 0           # stopped before the first sample


def test_slosh_run_refuses_an_incomplete_configuration(tmp_path, capsys):
    from slosh.cli import main
    _cfg(tmp_path, width=0, depth=0)
    assert main(["run", str(tmp_path / "t.toml")]) == 1
    out = capsys.readouterr().out
    assert "not complete, nothing was processed" in out and "water depth is not set" in out
    assert not (tmp_path / "out" / "data").exists()
