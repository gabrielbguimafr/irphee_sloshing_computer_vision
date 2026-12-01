"""Tank rotation (stage 1): [analysis] switches, the angle of the line of the dots,
its files, and the surface skipped when only the rotation is asked."""

import math
import os

import cv2
import numpy as np
import pytest

from test_calibrate import CONFIG, DOTS, H, SURFACE_ROW, W, WALLS

from slosh.calibrate import CalibrationResult, VideoFrames, WallPicks, calibrate_rest, calibrate_walls
from slosh.calibration import load_for_config
from slosh.config import ConfigError, load_config
from slosh.dots import DotTracker
from slosh.filenames import classify_name, find_processed, find_response, processed_freqs, series_name
from slosh.pipeline import analyze_video, merge_summary, save_video_result

AMP_DEG = 2.0          # rotation of the synthetic tank
# the dots go ±3.5 px up and down at 2°: a dot ROI taller than the 30 px of test_calibrate
TALL = CONFIG.replace("[roi_dots]\ny_min = 201\ny_max = 230", "[roi_dots]\ny_min = 176\ny_max = 255")
assert TALL != CONFIG
MID = ((DOTS[0][0] + DOTS[1][0]) / 2, (DOTS[0][1] + DOTS[1][1]) / 2)


def rot_scene(theta_deg=0.0) -> np.ndarray:
    """The scene of test_calibrate with the two dots turned by θ (counter-clockwise
    as seen in the image) around their mid-point, drawn with sub-pixel centres."""
    f = np.empty((H, W, 3), np.uint8)
    f[:] = (220, 200, 150)
    f[SURFACE_ROW:] = (120, 140, 100)
    f[:, : WALLS[0]] = (60, 60, 60)
    f[:, WALLS[1] + 1:] = (60, 60, 60)
    yy, xx = np.mgrid[0:H, 0:W]
    t = math.radians(theta_deg)
    for cx, cy in DOTS:
        dx, dy = cx - MID[0], cy - MID[1]
        x = MID[0] + dx * math.cos(t) + dy * math.sin(t)          # image y points down
        y = MID[1] - dx * math.sin(t) + dy * math.cos(t)
        r = np.hypot(xx - x, yy - y)
        v = np.clip(15 + 9 * r, 0, 255)
        edge = np.clip(6.5 - r, 0, 1)                             # anti-aliased rim: sub-pixel centre
        f[:] = (f * (1 - edge[..., None]) + v[..., None] * edge[..., None]).astype(np.uint8)
    return f


def _video(path, thetas):
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 30.0, (W, H))
    for th in thetas:
        w.write(rot_scene(th)[..., ::-1].copy())
    w.release()


@pytest.fixture(scope="module")
def experiment(tmp_path_factory):
    """0900: at rest (calibration); 0950: θ = 2° sin(2π · 1.5 Hz · t)."""
    root = tmp_path_factory.mktemp("rot")
    (root / "videos").mkdir()
    _video(root / "videos" / "exp_0900.avi", [0.0] * 60)
    _video(root / "videos" / "exp_0950.avi", [AMP_DEG * math.sin(2 * math.pi * 1.5 * k / 30) for k in range(90)])
    text = (TALL.replace('freq = ["0900"]', 'freq = ["0900", "0950"]')
            .replace("t_start = [0.1]", "t_start = [0.1, 0.1]").replace("t_end = [0.5]", "t_end = [1.9, 2.9]"))
    (root / "c.toml").write_text(text + '\n[reading]\ndecoder = "opencv"\n[output]\nsave_figures = false\n',
                                 encoding="utf-8")
    cfg = load_config(root / "c.toml")
    cfg.calib.rest_frames = 10
    picks = WallPicks.from_clicks([(WALLS[1] - 0.4, 60), (WALLS[0] + 0.3, 60), DOTS[1], DOTS[0]])
    walls = calibrate_walls(rot_scene(), cfg, picks, log=lambda *_: None)
    rest = calibrate_rest(VideoFrames(root / "videos" / "exp_0900.avi"), cfg, walls, log=lambda *_: None)
    CalibrationResult(cfg, walls, rest).save(cfg.calibration)
    return root


def _cfg(experiment, tmp_path, **analysis):
    text = (experiment / "c.toml").read_text(encoding="utf-8")
    if analysis:
        text = text.replace('name = "synthetic"', 'name = "synthetic"\n[analysis]\n' + "\n".join(
            f"{k} = {str(v).lower()}" for k, v in analysis.items()) + "\n", 1)
    p = experiment / f"c_{'_'.join(f'{k}{int(v)}' for k, v in analysis.items()) or 'default'}.toml"
    p.write_text(text, encoding="utf-8")
    cfg = load_config(p)
    cal = load_for_config(cfg, log=lambda *_: None)
    cfg.set_output_folder(tmp_path / "out")
    return cfg, cal


def _run(cfg, cal, freq="0950"):
    lines = []
    run = next(r for r in cfg.runs if r.freq == freq)
    r = analyze_video(cfg, cal, run, log=lines.append)
    save_video_result(cfg, r)
    merge_summary(cfg, [r], log=lines.append)
    return r, "\n".join(lines)


# ---------------------------------------------------------------- configuration
def test_analysis_switches_in_the_configuration(tmp_path):
    base = CONFIG
    p = tmp_path / "c.toml"
    p.write_text(base, encoding="utf-8")
    cfg = load_config(p)
    assert cfg.analyses == ("x_hat", "y_hat") and cfg.detect_surface          # today's results by default
    p.write_text(base.replace('name = "synthetic"', 'name = "synthetic"\n[analysis]\nx_hat = false\ny_hat = false\n'
                                                     'rotation = true\n'), encoding="utf-8")
    cfg = load_config(p)
    assert cfg.analyses == ("rotation",) and not cfg.detect_surface
    for bad, msg in (("rotation = 1", "true or false"), ("x_hat = false\ny_hat = false", "at least one"),
                     ("tilt = true", "unknown: tilt")):
        p.write_text(base.replace('name = "synthetic"', f'name = "synthetic"\n[analysis]\n{bad}\n'), encoding="utf-8")
        with pytest.raises(ConfigError, match=msg):
            load_config(p)


def test_file_names_of_the_rotation():
    assert series_name("angle", "0950") == "angle_0950.dat"
    assert classify_name("angle_0950.dat") == ("series", "angle", "0950")
    assert classify_name("response_angle.dat") == ("response", "angle", None)
    assert classify_name("response_phase_angle.dat") == ("response", "phase_angle", None)


# ---------------------------------------------------------------- the angle of the line of the dots
def _dot_roi(theta_deg, hide_right=False):
    f = rot_scene(theta_deg)
    if hide_right:
        f[200:231, 250:350] = (120, 140, 100)                          # a wave over the right dot
    return f[175:255, 20:380].copy()                                    # the dot ROI of TALL (0-based)


def _tracker(rotation):
    rest_l, rest_r = (DOTS[0][0] - 20, DOTS[0][1] - 175), (DOTS[1][0] - 20, DOTS[1][1] - 175)
    roi = _dot_roi(0.0)
    from slosh.dots import extract_template
    g = roi.mean(axis=2).astype(np.uint8)
    tl = extract_template(g, *rest_l, log=lambda *_: None)
    tr = extract_template(g, *rest_r, log=lambda *_: None)
    return DotTracker(tl, tr, (*rest_l, *rest_r), (*rest_l, *rest_r), 5, log=lambda *_: None, rotation=rotation)


def test_the_angle_follows_the_dots_and_its_sign():
    t = _tracker(rotation=True)
    for th in (0.0, 0.5, 1.0, 1.5, 2.0, 1.0, 0.0, -1.0, -2.0):
        t.update(_dot_roi(th).mean(axis=2).astype(np.uint8))
        assert t.angle_deg == pytest.approx(th, abs=0.03)              # counter-clockwise = positive


def test_a_hidden_dot_is_rebuilt_along_the_turned_line():
    # at 2° counter-clockwise the right dot is 200·sin 2° = 7 px higher than the left one
    for rotation, expect_dy in ((True, -200 * math.sin(math.radians(2.0))), (False, 0.0)):
        t = _tracker(rotation)
        for th in (0.5, 1.0, 1.5, 2.0):
            t.update(_dot_roi(th).mean(axis=2).astype(np.uint8))
        cxL, cyL, cxR, cyR, okL, okR = t.update(_dot_roi(2.0, hide_right=True).mean(axis=2).astype(np.uint8))
        assert okR and math.isnan(t.angle_deg)                         # rebuilt: no angle for that frame
        assert cyR - cyL == pytest.approx(expect_dy, abs=0.3)          # without rotation: the rest offset (V12)


def test_a_dot_at_the_edge_of_its_roi_gives_no_angle():
    t = _tracker(rotation=True)
    short = lambda th: _dot_roi(th)[25:55].mean(axis=2).astype(np.uint8)   # 30 rows: the dots reach the edge
    t.last[1] -= 25                                                       # same dots, 25 rows higher in the ROI
    t.last[3] -= 25
    t.vid_anchor[1] -= 25
    t.vid_anchor[3] -= 25
    for th in (0.0, 1.0, 2.0):
        t.update(short(th))
    assert math.isnan(t.angle_deg) and t.stats()["edge"] >= 1


# ---------------------------------------------------------------- processing
def test_rotation_analysis_writes_the_angle_and_its_responses(experiment, tmp_path):
    cfg, cal = _cfg(experiment, tmp_path, rotation=True)
    r, log = _run(cfg, cal)
    data = cfg.output_data
    a = np.loadtxt(data / "angle_0950.dat")
    assert a.shape[1] == 2
    k = np.arange(1, 91)
    truth = AMP_DEG * np.sin(2 * np.pi * 1.5 * (k - 1) / 30)
    ok = np.isfinite(a[:, 1])
    assert ok.sum() > 50 and np.max(np.abs(a[ok, 1] - truth[ok])) < 0.08     # θ(t), sub-pixel dots
    assert r.theta_hat_deg == pytest.approx(AMP_DEG, abs=0.08)
    resp = np.loadtxt(find_response(data, "angle"), ndmin=2)
    assert resp[0, 0] == pytest.approx(0.95) and resp[0, 1] == pytest.approx(r.theta_hat_deg)
    assert find_response(data, "phase_angle") is not None                    # X̂ on: CM × θ
    assert (data / "cm_x_0950.dat").is_file() and "θ̂ =" in log


def test_rotation_only_skips_the_surface(experiment, tmp_path):
    cfg, cal = _cfg(experiment, tmp_path, x_hat=False, y_hat=False, rotation=True)
    r, log = _run(cfg, cal)
    data = cfg.output_data
    names = sorted(p.name for p in data.iterdir() if p.suffix == ".dat")
    assert names == ["angle_0950.dat", "response_angle.dat", "tank_0950.dat"]
    assert "Surface not analysed" in log and r.timings["surface_ms"] == 0
    assert find_processed(data, "0950") == data / "angle_0950.dat" and processed_freqs(data) == ["0950"]


def test_y_hat_only_writes_no_x_hat(experiment, tmp_path):
    cfg, cal = _cfg(experiment, tmp_path, x_hat=False)
    _r, log = _run(cfg, cal)
    data = cfg.output_data
    assert (data / "cm_y_0950.dat").is_file() and not (data / "cm_x_0950.dat").exists()
    assert find_response(data, "cm_y") is not None and find_response(data, "cm_x") is None
    assert find_response(data, "phase") is None and "X_hat" not in log
    assert find_processed(data, "0950") == data / "cm_y_0950.dat"


def test_rotation_off_only_checks_the_angle(experiment, tmp_path):
    cfg, cal = _cfg(experiment, tmp_path)
    r, log = _run(cfg, cal)
    data = cfg.output_data
    assert not (data / "angle_0950.dat").exists() and find_response(data, "angle") is None
    assert "Tank angle (rotation analysis off, not used)" in log
    assert "WARNING: the tank rotated" in log                               # 2°: more than the noise
    assert math.isnan(r.theta_hat_deg)
    r0, log0 = _run(cfg, cal, "0900")                                       # at rest: no warning
    assert "Tank angle (rotation analysis off" in log0 and "WARNING: the tank rotated" not in log0


# ---------------------------------------------------------------- interface
def test_configuration_page_has_the_analyses(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    ini = str(tmp_path / "cfg.ini")
    monkeypatch.setattr("slosh.gui.processing._settings", lambda: QSettings(ini, QSettings.IniFormat))
    from slosh.gui.configuration import ConfigurationPage
    p = tmp_path / "c.toml"
    p.write_text(CONFIG, encoding="utf-8")
    page = ConfigurationPage()
    assert page.open(p)
    boxes = page.analysis_boxes
    assert [b.isChecked() for b in boxes.values()] == [True, True, False]
    boxes["rotation"].setChecked(True)
    boxes["x_hat"].setChecked(False)
    boxes["y_hat"].setChecked(False)
    assert "Only the dots are tracked" in page.analysis_note.text()
    boxes["rotation"].setChecked(False)                                      # the last one stays on
    assert boxes["rotation"].isChecked()
    assert page.save()
    assert load_config(p).analyses == ("rotation",)
    assert "[analysis]" in p.read_text(encoding="utf-8")
    page._confirm_discard = lambda: True
