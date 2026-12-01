"""Tank rotation (stage 2): the CM, η, the walls and the centre line in the tank frame.

A synthetic tank (walls and dots) turns about a pivot 300 px below the dots and
may also translate; the water surface is a straight line through the centre of
the tank, horizontal in the laboratory (or tilted by β, like a sloshing mode).
In the tank frame the surface then makes the angle β − θ with the bottom, and
the horizontal CM is exactly tan(β − θ)·⟨ξ²⟩ / H (⟨ξ²⟩ over the columns between
the walls, H the still-water depth)."""

import math

import cv2
import numpy as np
import pytest

from slosh.calibrate import CalibrationResult, VideoFrames, WallPicks, calibrate_rest, calibrate_walls
from slosh.calibration import load_for_config
from slosh.config import load_config
from slosh.physics import semi_amplitude_samples
from slosh.pipeline import analyze_video
from slosh.tankframe import EDGE_HOLD_PX, TankPose, profile_in_tank

H_IMG, W_IMG = 300, 480
SURFACE = 120                               # still-water row (global)
WALLS = (80, 400)                           # inner edges (global x)
DOTS = [(140.0, 215.0), (340.0, 215.0)]
PIVOT = (240.0, 515.0)                      # 300 px below the mid-point of the dots
FPS, F_HZ, N = 30.0, 1.5, 90
DEPTH_MM = 100.0

CONFIG = f"""
name = "tank frame"
[paths]
video = "videos/exp_{{freq}}.avi"
output_data = "out"
[roi]
y_min = 41
y_max = 240
x_min = 21
x_max = 460
[roi_dots]
y_min = 176
y_max = 255
x_min = 21
x_max = 460
[detection]
y_max_search = 150
search_window = 200
wall_margin_px = 2
[tank]
width_mm = 320
water_depth_mm = {DEPTH_MM}
[runs]
freq = ["0900", "0950", "1000", "1050"]
t_start = [0.1, 0.1, 0.1, 0.1]
t_end = [1.9, 2.9, 2.9, 2.9]
[reading]
decoder = "opencv"
[output]
save_figures = false
"""

# θ (deg, counter-clockwise in the image), horizontal translation X (px), surface angle β (rad)
W = 2 * math.pi * F_HZ
MOTIONS = {
    "0950": lambda t: (4.0 * math.sin(W * t), 0.0, 0.0),                               # about the pivot
    "1000": lambda t: (3.0 * math.sin(W * t), 6.0 * math.sin(W * t + 0.7), 0.0),       # + translation
    "1050": lambda t: (0.0, 8.0 * math.sin(W * t), 0.04 * math.sin(W * t + 1.0)),      # translation, sloshing
}


def tank_scene(theta_deg=0.0, x_shift=0.0, beta=0.0) -> np.ndarray:
    """RGB frame of the tank turned by θ about PIVOT and moved by x_shift."""
    phi = -math.radians(theta_deg)          # image axes (y down)
    c, s = math.cos(phi), math.sin(phi)
    pv = (PIVOT[0] + x_shift, PIVOT[1])
    yy, xx = np.mgrid[0:H_IMG, 0:W_IMG].astype(float)
    dx, dy = xx - pv[0], yy - pv[1]
    xr = PIVOT[0] + c * dx + s * dy         # where each pixel was on the tank at rest
    yr = PIVOT[1] - s * dx + c * dy
    # centre of the tank at the still-water row, now: the water line goes through it
    cx0, cy0 = (WALLS[0] + WALLS[1]) / 2 - PIVOT[0], SURFACE - PIVOT[1]
    cx, cy = pv[0] + c * cx0 - s * cy0, pv[1] + s * cx0 + c * cy0
    f = np.empty((H_IMG, W_IMG, 3), np.uint8)
    f[:] = (220, 200, 150)
    f[yy >= cy - math.tan(beta) * (xx - cx)] = (120, 140, 100)
    f[(xr < WALLS[0] - 0.5) | (xr > WALLS[1] + 0.5)] = (60, 60, 60)
    for dcx, dcy in DOTS:
        r = np.hypot(xr - dcx, yr - dcy)
        v = np.clip(15 + 9 * r, 0, 255)
        edge = np.clip(6.5 - r, 0, 1)
        f[:] = (f * (1 - edge[..., None]) + v[..., None] * edge[..., None]).astype(np.uint8)
    return f


def _video(path, motion, n=N):
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), FPS, (W_IMG, H_IMG))
    for k in range(n):
        w.write(tank_scene(*motion(k / FPS))[..., ::-1].copy())
    w.release()


@pytest.fixture(scope="module")
def experiment(tmp_path_factory):
    root = tmp_path_factory.mktemp("tankframe")
    (root / "videos").mkdir()
    _video(root / "videos" / "exp_0900.avi", lambda t: (0.0, 0.0, 0.0), 60)
    for freq, motion in MOTIONS.items():
        _video(root / "videos" / f"exp_{freq}.avi", motion)
    (root / "c.toml").write_text(CONFIG, encoding="utf-8")
    cfg = load_config(root / "c.toml")
    cfg.calib.rest_frames = 10
    picks = WallPicks.from_clicks([(WALLS[1] - 0.4, 60), (WALLS[0] + 0.3, 60), DOTS[1], DOTS[0]])
    walls = calibrate_walls(tank_scene(), cfg, picks, log=lambda *_: None)
    rest = calibrate_rest(VideoFrames(root / "videos" / "exp_0900.avi"), cfg, walls, log=lambda *_: None)
    CalibrationResult(cfg, walls, rest).save(cfg.calibration)
    return root


def _analyse(experiment, tmp_path, freq, rotation):
    text = CONFIG.replace('name = "tank frame"', f'name = "tank frame"\n[analysis]\nrotation = {str(rotation).lower()}')
    p = experiment / f"c_{int(rotation)}.toml"
    p.write_text(text, encoding="utf-8")
    cfg = load_config(p)
    cal = load_for_config(cfg, log=lambda *_: None)
    cfg.set_output_folder(tmp_path / "out")
    lines = []
    r = analyze_video(cfg, cal, next(x for x in cfg.runs if x.freq == freq), log=lines.append)
    return r, cfg, cal, "\n".join(lines)


def _truth(r, cfg, cal, freq):
    """CM of the tank frame frame by frame (mm, DC removed in the window) and its semi-amplitude."""
    px = cal.px_to_mm
    mid = cal.rest_center_x - cfg.roi.x0
    mi = round(mid)
    cols = np.arange(mi + cal.offset_l + cfg.wall_margin_px, mi + cal.offset_r - cfg.wall_margin_px + 1)
    s2 = np.mean((cols - mid) ** 2)
    t = np.arange(r.n_frames) / FPS
    ang = np.array([math.radians(MOTIONS[freq](tk)[0]) for tk in t])
    beta = np.array([MOTIONS[freq](tk)[2] for tk in t])
    cm = np.tan(beta - ang) * s2 / (DEPTH_MM / px) * px
    win = slice(r.frame_start - 1, r.frame_end)
    cm = cm - cm[win].mean()
    return cm, win


# ---------------------------------------------------------------- the map itself
def test_the_pose_maps_back_and_forth():
    pose = TankPose(200.0, 215.0)
    pose.update(207.0, 213.5, math.radians(-3.0))
    x, y = pose.to_image(120.0, 80.0)
    assert pose.to_rest(x, y) == pytest.approx((120.0, 80.0))
    # the mid-point of the dots is where it is now; a point to its right turned with the tank
    assert pose.to_image(200.0, 215.0) == pytest.approx((207.0, 213.5))
    x, y = pose.to_image(300.0, 215.0)
    assert (x - 207.0, y - 213.5) == pytest.approx((100 * math.cos(math.radians(3)), -100 * math.sin(math.radians(3))))


def test_a_surface_horizontal_in_the_image_is_tilted_in_the_tank():
    pose = TankPose(200.0, 200.0)
    pose.update(200.0, 200.0, math.radians(-2.0))       # tank 2° counter-clockwise
    profile = np.full(300, np.nan)
    profile[20:281] = 80.0                              # flat in the image (ROI at (50, 40))
    surf = profile_in_tank(profile, pose, 50, 40, 30, 270)
    cols = np.arange(30, 271)
    slope = np.polyfit(cols, surf[cols], 1)[0]
    assert slope == pytest.approx(math.tan(math.radians(2.0)), abs=1e-6)   # rows go down to the right: lower
    assert np.isnan(surf[:30]).all() and np.isnan(surf[271:]).all()
    far = profile_in_tank(profile, pose, 50, 40, 0, 299)                    # beyond the detected part
    first = pose.to_rest(50 + 20, 40 + 80.0)[0] - 50                        # first detected column, at rest
    held = np.isfinite(far[:60])
    assert np.nonzero(held)[0][0] == math.ceil(first - EDGE_HOLD_PX)
    assert far[math.ceil(first - EDGE_HOLD_PX)] == pytest.approx(far[math.ceil(first)], abs=0.05)


# ---------------------------------------------------------------- processing
@pytest.mark.parametrize("freq", ["0950", "1000"])
def test_the_cm_is_that_of_the_tank_frame(experiment, tmp_path, freq):
    r, cfg, cal, log = _analyse(experiment, tmp_path, freq, rotation=True)
    truth, win = _truth(r, cfg, cal, freq)
    err = r.cm_x[win] - truth[win]
    ok = np.isfinite(err)
    assert ok.sum() > 0.9 * err.size
    amp = np.max(np.abs(truth[win]))
    assert np.sqrt(np.mean(err[ok] ** 2)) < 0.02 * amp                  # frame by frame
    x_hat = semi_amplitude_samples(truth[win])[0] / 320 * 100            # same estimator as X̂
    assert r.x_hat_pct == pytest.approx(x_hat, rel=0.02)
    assert "Tank frame (rotation analysis)" in log


def test_without_the_tank_frame_the_rotation_is_missed(experiment, tmp_path):
    on, cfg, cal, _ = _analyse(experiment, tmp_path, "0950", rotation=True)
    off, *_ = _analyse(experiment, tmp_path, "0950", rotation=False)
    truth, win = _truth(on, cfg, cal, "0950")
    rms = lambda x: float(np.sqrt(np.nanmean((x[win] - truth[win]) ** 2)))   # noqa: E731
    assert rms(off.cm_x) > 5 * rms(on.cm_x)


def test_eta_is_tilted_in_the_tank_frame(experiment, tmp_path):
    r, cfg, cal, _ = _analyse(experiment, tmp_path, "0950", rotation=True)
    k = round(FPS / F_HZ / 4)                      # θ = +4° (quarter period)
    j = k - (r.frame_start - 1)
    e = r.eta[:, j]
    ok = np.isfinite(e)
    slope = np.polyfit(r.xi_mm[ok], e[ok], 1)[0]
    assert slope == pytest.approx(-math.tan(math.radians(4.0)), abs=0.006)


def test_translation_only_gives_the_same_with_and_without_the_tank_frame(experiment, tmp_path):
    on, cfg, cal, _ = _analyse(experiment, tmp_path, "1050", rotation=True)
    off, *_ = _analyse(experiment, tmp_path, "1050", rotation=False)
    truth, win = _truth(on, cfg, cal, "1050")
    amp = np.max(np.abs(truth[win]))
    # the MJPG blocks flatten the staircase of a tilted edge in this scene (~20 % less
    # slope, in the image already): the truth only loosely, the two frames strictly
    assert on.x_hat_pct == pytest.approx(amp / 320 * 100, rel=0.3)
    assert on.x_hat_pct == pytest.approx(off.x_hat_pct, rel=0.01)
    w = slice(on.frame_start - 1, on.frame_end)
    assert np.nanmax(np.abs(on.cm_x[w] - off.cm_x[w])) < 0.05 * amp


def test_a_far_pivot_does_not_break_the_tracking(experiment, tmp_path):
    # at 4° the dots move 300·sin 4° = 21 px sideways: beyond the 20 px jump gate of V12
    r, *_ , log = _analyse(experiment, tmp_path, "0950", rotation=True)
    a = r.angle_deg[r.frame_start - 1: r.frame_end]
    assert np.isfinite(a).mean() > 0.95
    assert "reconstruction: L=0% R=0%" in log


# ---------------------------------------------------------------- what the animation gets (stage 3)
class _Viewer:
    active = True

    def __init__(self):
        self.frames = []

    def new_video(self):
        pass

    def show(self, **kw):
        self.frames.append({k: v for k, v in kw.items() if k not in ("roi_rgb", "profile")})


def _true_image(freq, k, xr, yr):
    """Where the point (xr, yr) of the tank at rest is in frame k of the synthetic video (global px)."""
    th, x_shift, _beta = MOTIONS[freq]((k - 1) / FPS)
    phi = -math.radians(th)
    c, s = math.cos(phi), math.sin(phi)
    dx, dy = xr - PIVOT[0], yr - PIVOT[1]
    return PIVOT[0] + x_shift + c * dx - s * dy, PIVOT[1] + s * dx + c * dy, phi


@pytest.mark.parametrize("freq", ["0950", "1000"])
def test_the_animation_draws_the_tank_where_it_is(experiment, tmp_path, freq):
    text = CONFIG.replace('name = "tank frame"', 'name = "tank frame"\n[analysis]\nrotation = true')
    p = experiment / "c_anim.toml"
    p.write_text(text, encoding="utf-8")
    cfg = load_config(p)
    cal = load_for_config(cfg, log=lambda *_: None)
    cfg.set_output_folder(tmp_path / "out")
    view, angles = _Viewer(), []
    run = next(x for x in cfg.runs if x.freq == freq)
    r = analyze_video(cfg, cal, run, log=lambda *_: None, viewer=view,
                      progress=lambda *a: angles.append(a[7]))
    x0, y0 = cfg.roi.x0, cfg.roi.y0
    mid = round(cal.rest_center_x - x0)
    for f in view.frames:
        k = f["k"]
        assert f["dots_line"]
        if np.isfinite(f["angle_deg"]):                 # measured in this frame: the lines lean by it
            assert f["tilt"] == pytest.approx(-math.radians(f["angle_deg"]))
        # the left wall and the centre: the points of the tank at rest, carried by the true motion
        for key, col in (("wall_l", mid + cal.offset_l), ("mid", cal.rest_center_x - x0)):
            gx, gy, phi = _true_image(freq, k, x0 + col, y0 + cal.y_ref)
            want = gx - x0 - math.tan(phi) * (f["line_row"] - (gy - y0))
            assert f[key] == pytest.approx(want, abs=0.35), (key, k)
        assert f["tilt"] == pytest.approx(_true_image(freq, k, 0, 0)[2], abs=math.radians(0.05))
        # the still-water line of the calibration turned with the tank
        assert math.atan(f["y_ref_slope"]) == pytest.approx(_true_image(freq, k, 0, 0)[2], abs=math.radians(0.05))
    # the angle of the traces is the angle of the file
    a = np.asarray(angles)
    np.testing.assert_array_equal(a, r.angle_deg[r.frame_start - 1: r.frame_end])


def test_the_frames_with_a_dot_rebuilt_are_counted(experiment, tmp_path):
    """Quality flags (slosh.quality): a dot hidden in 30 frames is rebuilt from the other in those
    frames; the flags given to progress() add up to VideoResult.quality, and the video is warned."""
    from slosh.config import Run
    from slosh.quality import DOT_REBUILT, warnings_of

    path = tmp_path / "hidden.avi"
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), FPS, (W_IMG, H_IMG))
    for k in range(N):
        f = tank_scene()
        if 30 <= k < 60:                                  # the right dot is covered (a wave, a hand…)
            x, y = DOTS[1]
            f[int(y) - 10:int(y) + 11, int(x) - 10:int(x) + 11] = (120, 140, 100)
        w.write(f[..., ::-1].copy())
    w.release()
    cfg = load_config(experiment / "c.toml")
    cal = load_for_config(cfg, log=lambda *_: None)
    flags = []
    r = analyze_video(cfg, cal, Run("0950", 0.1, 2.9, path), log=lambda *_: None,
                      progress=lambda *a: flags.append(a[8]))
    q = r.quality
    assert q["frames"] == len(flags) == r.frame_end - r.frame_start + 1
    assert sum(bool(f & DOT_REBUILT) for f in flags) == q["dot_rebuilt"]
    assert 28 <= q["dot_rebuilt"] <= 32 and q["position_held"] == 0
    assert any(w.startswith("a dot rebuilt from the other") for w in warnings_of(q))

    clean, *_ = _analyse(experiment, tmp_path, "0950", True)
    assert clean.quality["frames"] > 0 and warnings_of(clean.quality) == []
