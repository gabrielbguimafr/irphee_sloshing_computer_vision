"""Calibration without MATLAB (slosh.calibrate) on synthetic scenes."""

import json
from pathlib import Path

import numpy as np
import pytest

from slosh.calibrate import (
    WallCalibration,
    WallPicks,
    calibrate_rest,
    calibrate_walls,
    load_picks,
    rest_frames,
    run_calibration,
)
from slosh.calibration import (
    export_matlab,
    load_calibration,
    load_for_config,
    load_matlab_calibration,
)
from slosh.config import load_config
from slosh.dots import BlobParams, detect_dots_blobs, extract_template
from slosh.surface import SurfaceParams, detect_surface

H, W = 300, 400
SURFACE_ROW = 120                       # global
DOTS = [(100.0, 215.0), (300.0, 215.0)]  # global (x, y)
WALLS = (40, 360)                       # inner edges (global x)

CONFIG = """
name = "synthetic"
[paths]
video = "videos/exp_{freq}.avi"
output_data = "out"
[roi]
y_min = 41
y_max = 240
x_min = 21
x_max = 380
[roi_dots]
y_min = 201
y_max = 230
x_min = 21
x_max = 380
[detection]
y_max_search = 150
search_window = 200
wall_margin_px = 2
[tank]
width_mm = 320
[runs]
freq = ["0900"]
t_start = [0.1]
t_end = [0.5]
"""


def scene(shift=0.0) -> np.ndarray:
    """RGB frame: bright air, darker water below SURFACE_ROW, dark walls, two
    dark dots with a radial gradient (so the 1 % threshold cuts their core)."""
    f = np.empty((H, W, 3), np.uint8)
    f[:] = (220, 200, 150)
    f[SURFACE_ROW:] = (120, 140, 100)
    f[:, : WALLS[0]] = (60, 60, 60)
    f[:, WALLS[1] + 1 :] = (60, 60, 60)
    yy, xx = np.mgrid[0:H, 0:W]
    for cx, cy in DOTS:
        r = np.hypot(xx - cx - shift, yy - cy)
        m = r <= 6
        f[m] = np.clip(15 + 9 * r[m], 0, 255).astype(np.uint8)[:, None]
    return f


class Frames:
    """In-memory frame source (BGR, like VideoSource)."""
    name, fps, n_frames = "synthetic", 30.0, 60

    def frames(self, first, last):
        for k in range(first, last + 1):
            yield k, scene()[..., ::-1].copy()


@pytest.fixture
def cfg(tmp_path):
    (tmp_path / "c.toml").write_text(CONFIG, encoding="utf-8")
    c = load_config(tmp_path / "c.toml")
    c.calib.rest_frames = 10
    return c


def _picks():
    return WallPicks.from_clicks([(WALLS[1] - 0.4, 60), (WALLS[0] + 0.3, 60), DOTS[1], DOTS[0]])


# ---------------------------------------------------------------- pieces
def test_template_is_symmetric_and_shrinks_near_the_border():
    img = np.arange(30 * 50, dtype=np.uint8).reshape(30, 50)
    t = extract_template(img, 25.4, 15.0, log=lambda *_: None)
    assert t.shape == (25, 25) and t[12, 12] == img[15, 25]
    t = extract_template(img, 25, 8, log=lambda *_: None)          # 8 rows above -> radius 8
    assert t.shape == (17, 17) and t[8, 8] == img[8, 25]
    assert extract_template(img, 25, 3, log=lambda *_: None) is None   # < 13×13
    assert extract_template(img, np.nan, 3, log=lambda *_: None) is None


def test_blob_detector_finds_dots_and_ignores_border_and_elongated_blobs():
    roi = scene()[200:230, 20:380, 0]
    (xl, yl, okl), (xr, yr, okr) = detect_dots_blobs(roi)
    assert okl and okr
    assert (xl, yl) == pytest.approx((DOTS[0][0] - 20, DOTS[0][1] - 200), abs=1e-9)
    assert (xr, yr) == pytest.approx((DOTS[1][0] - 20, DOTS[1][1] - 200), abs=1e-9)
    # prior far away from every blob -> failure (max_jump_px)
    (_, _, okl), _ = detect_dots_blobs(roi, last_cx_l=10.0)
    assert not okl
    # an elongated dark bar is rejected by the eccentricity filter
    bar = np.full((30, 180), 200, np.uint8)
    bar[14:17, 40:120] = 10
    (_, _, ok), _ = detect_dots_blobs(np.hstack([bar, bar]), p=BlobParams(threshold_method="fixed"))
    assert not ok


def test_nan_reference_searches_the_whole_band():
    roi = scene()[40:240, 20:380]
    p = detect_surface(roi, 30, 300, np.full(360, np.nan), np.nan, 150, SurfaceParams())
    assert np.nanmedian(p) == pytest.approx(SURFACE_ROW - 40, abs=4)


def test_rest_frames_clamped_to_the_end_of_the_video():
    assert rest_frames(5791, 60.0, 9999, 180) == (5611, 5790)       # value of the MATLAB reference
    assert rest_frames(5791, 60.0, 10.0, 180) == (601, 780)
    assert rest_frames(50, 30.0, 9999, 180) == (1, 50)


# ---------------------------------------------------------------- steps
def test_walls_from_four_clicks(cfg):
    w = calibrate_walls(scene(), cfg, _picks(), log=lambda *_: None)
    assert w.mid_col == 180                                 # (80 + 280) / 2 in the ROI
    assert (w.offset_l, w.offset_r) == (-160, 160)
    assert w.dot_l == pytest.approx((80.0, 15.0)) and w.dot_r == pytest.approx((280.0, 15.0))
    assert w.tpl_l.shape == (25, 25) and w.tpl_l[12, 12] == scene()[215, 100, 0]


@pytest.mark.parametrize("with_templates", [True, False])
def test_rest_state(cfg, with_templates):
    w = calibrate_walls(scene(), cfg, _picks(), log=lambda *_: None)
    if not with_templates:                                  # MATLAB morphological path
        w = WallCalibration(w.offset_l, w.offset_r, w.mid_col, (np.nan, np.nan), (np.nan, np.nan), None, None)
    r = calibrate_rest(Frames(), cfg, w, log=lambda *_: None)
    assert (r.frame_start, r.frame_end) == (50, 59)        # MATLAB: first = n_frames - n (5611 of 5791)
    assert r.dot_method == ("template" if with_templates else "blobs")
    assert r.n_both_dots == 10
    assert r.center_x == pytest.approx(200.0, abs=1e-6)
    assert r.dot_l == pytest.approx((80.0, 15.0), abs=1e-6)
    assert np.isnan(r.y_ref_bootstrap)                       # surface above the dots, as in the real setup
    assert abs(r.y_ref - (SURFACE_ROW - 40)) <= 4
    assert (r.col_l, r.col_r) == (22, 338)
    assert r.tpl_l is not None and r.tpl_r is not None
    from slosh.calibrate import wall_distance_px
    assert r.scale_from == "walls"                           # default: measured on the series, not V12's 0.431
    assert r.px_to_mm == pytest.approx(cfg.tank_width_mm / wall_distance_px(w))
    assert r.liquid_rgb == (120, 140, 100) and r.air_rgb == (220, 200, 150)   # colours of scene()


def test_scale_from_the_dot_distance(cfg):
    cfg.calib.scale_from = "auto"                           # auto + dot distance given -> dots
    cfg.calib.dots_distance_mm = 100.0
    w = calibrate_walls(scene(), cfg, _picks(), log=lambda *_: None)
    r = calibrate_rest(Frames(), cfg, w, log=lambda *_: None)
    assert r.px_to_mm == pytest.approx(100.0 / 200.0)
    assert r.scale_from == "dots"


def test_scale_from_the_wall_distance(cfg):
    cfg.calib.scale_from = "walls"
    w = calibrate_walls(scene(), cfg, _picks(), log=lambda *_: None)
    r = calibrate_rest(Frames(), cfg, w, log=lambda *_: None)
    d = (WALLS[1] - 0.4) - (WALLS[0] + 0.3)                  # sub-pixel clicks, not the rounded offsets
    assert r.px_to_mm == pytest.approx(cfg.tank_width_mm / d) and r.scale_from == "walls"
    assert "walls" in r.px_to_mm_source


def test_fixed_scale_and_auto(cfg):
    w = calibrate_walls(scene(), cfg, _picks(), log=lambda *_: None)
    from slosh.calibrate import scale_px_to_mm
    assert cfg.calib.scale_from == "walls"                                  # the default
    assert scale_px_to_mm(cfg, w, w.dot_l, w.dot_r)[2] == "walls"
    cfg.calib.scale_from = "auto"                                           # auto, no dot distance: walls,
    assert scale_px_to_mm(cfg, w, w.dot_l, w.dot_r)[2] == "walls"          # never V12's fixed value
    cfg.calib.scale_from = "fixed"                                          # the fixed value only when chosen
    assert scale_px_to_mm(cfg, w, w.dot_l, w.dot_r)[:3:2] == (cfg.calib.px_to_mm, "fixed")
    cfg.calib.scale_from = "dots"
    with pytest.raises(ValueError):                                         # no dots_distance_mm
        scale_px_to_mm(cfg, w, w.dot_l, w.dot_r)


def test_scale_from_in_the_config(tmp_path):
    (tmp_path / "c.toml").write_text(CONFIG + '\n[calibration]\nscale_from = "walls"\n', encoding="utf-8")
    assert load_config(tmp_path / "c.toml").calib.scale_from == "walls"
    (tmp_path / "d.toml").write_text(CONFIG + '\n[calibration]\nscale_from = "dots"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="dots_distance_mm"):
        load_config(tmp_path / "d.toml")
    (tmp_path / "e.toml").write_text(CONFIG + '\n[calibration]\nscale_from = "ruler"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="scale_from"):
        load_config(tmp_path / "e.toml")


def test_still_water_row_marked_by_hand(cfg):
    from slosh.calibrate import set_still_water_row
    w = calibrate_walls(scene(), cfg, _picks(), log=lambda *_: None)
    r = calibrate_rest(Frames(), cfg, w, log=lambda *_: None)
    detected = r.y_ref
    set_still_water_row(r, detected + 3.4, log=lambda *_: None)
    assert r.y_ref == detected + 3 and r.y_ref_source == "manual" and r.y_ref_detected == detected
    assert r.to_dict()["y_ref_source"] == "manual"
    set_still_water_row(r, None)
    assert r.y_ref == detected and r.y_ref_source == "detected"


def test_clicks_snap_to_the_dot_centre_and_the_wall_edge(cfg):
    from slosh.calibrate import refine_dot, refine_wall
    f = scene()
    x, y, ok = refine_dot(f, DOTS[0][0] + 7, DOTS[0][1] - 5, cfg)
    assert ok and (x, y) == pytest.approx(DOTS[0], abs=0.6)
    _, _, ok = refine_dot(f, 200, 100, cfg)                    # nothing dark near the click
    assert not ok
    x, ok = refine_wall(f, WALLS[0] + 6, 80)                   # dark wall | bright air at x = 40 / 41
    assert ok and abs(x - (WALLS[0] + 0.5)) <= 1.0
    x, ok = refine_wall(f, 200, 80)                            # flat region: the click is kept
    assert not ok and x == 200


# ---------------------------------------------------------------- files
def _result(cfg, monkeypatch):
    monkeypatch.setattr("slosh.calibrate.read_frame", lambda *_a: scene())
    monkeypatch.setattr("slosh.calibrate.VideoFrames", lambda *_a: Frames())
    monkeypatch.setattr(type(cfg), "decay_video", lambda self: Path("exp_1000d.avi"))
    return run_calibration(cfg, picks=_picks(), log=lambda *_: None)


def test_file_round_trip_and_config_precedence(cfg, monkeypatch, tmp_path):
    res = _result(cfg, monkeypatch)
    path = res.save(cfg.calibration)
    assert path == tmp_path / "out" / "calibration.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert doc["format"] == "slosh-calibration" and doc["walls"]["picks_global"]["left_dot"] == [100.0, 215.0]

    a, b = res.calibration(), load_calibration(path)
    for k in ("y_ref", "rest_center_x", "px_to_mm", "offset_l", "offset_r", "roi_dots_matlab", "roi_matlab"):
        assert getattr(a, k) == getattr(b, k), k
    assert b.rest == pytest.approx(a.rest)
    assert np.array_equal(a.tpl_l, b.tpl_l) and b.tpl_l.dtype == np.uint8

    assert load_for_config(cfg, log=lambda *_: None).source == str(path)     # the JSON is found by default
    cfg.roi = type(cfg.roi)(cfg.roi.y0 + 5, cfg.roi.y1, cfg.roi.x0, cfg.roi.x1)
    with pytest.raises(ValueError, match="y_min"):
        load_for_config(cfg, log=lambda *_: None)

    # decoder / filter recorded: a different one in the config only warns
    assert (b.decoder, b.filter_mode) == ("opencv", "V_drop")
    cfg.roi = type(cfg.roi)(cfg.roi.y0 - 5, cfg.roi.y1, cfg.roi.x0, cfg.roi.x1)
    cfg.decoder = "auto"
    msgs = []
    load_for_config(cfg, log=msgs.append)
    assert any("decoder" in m and "WARNING" in m for m in msgs)

    # the clicks of a calibration file can be reused
    assert load_picks(path) == _picks()


def test_matlab_export_reads_back(cfg, monkeypatch, tmp_path):
    res = _result(cfg, monkeypatch)
    a = res.calibration()
    p_decay, p_off = export_matlab(a, tmp_path / "mat", res.walls.to_dict())
    b = load_matlab_calibration(p_decay, p_off)
    assert (b.y_ref, b.offset_l, b.offset_r, b.roi_dots_matlab) == (a.y_ref, a.offset_l, a.offset_r, a.roi_dots_matlab)
    assert b.rest_center_x == pytest.approx(a.rest_center_x) and b.rest == pytest.approx(a.rest)
    assert np.array_equal(b.tpl_r, a.tpl_r)


def test_missing_calibration_says_what_to_do(cfg):
    with pytest.raises(FileNotFoundError, match="slosh calibrate"):
        load_for_config(cfg, log=lambda *_: None)


def test_matlab_files_are_never_used_to_process(cfg, monkeypatch, tmp_path):
    """Valid MATLAB files in [paths] decay_calibration / wall_offsets: still no
    calibration for the processing (they are only for comparison)."""
    a = _result(cfg, monkeypatch).calibration()
    cfg.decay_calibration, cfg.wall_offsets = export_matlab(a, tmp_path / "mat")
    assert load_matlab_calibration(cfg.decay_calibration, cfg.wall_offsets).y_ref == a.y_ref   # readable
    with pytest.raises(FileNotFoundError, match="only used for comparison"):
        load_for_config(cfg, log=lambda *_: None)


def test_check_image(cfg, monkeypatch, tmp_path):
    res = _result(cfg, monkeypatch)
    p = res.save_check_image(tmp_path / "check.png")
    assert p.stat().st_size > 10000


def test_click_window(cfg, monkeypatch):
    """The temporary picker of `slosh calibrate`: 4 clicks (one wrong click
    undone with the right button), then Enter -> full-frame points."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backend_bases import KeyEvent, MouseEvent

    from slosh.calibration_picker import pick_points

    roi = cfg.roi
    clicks = [(WALLS[0], 80), (WALLS[1], 80), (5, 5), DOTS[0], DOTS[1]]   # 3rd click is a mistake

    def fake_show():
        fig = plt.gcf()
        ax = fig.axes[0]
        for i, (x, y) in enumerate(clicks):
            px, py = ax.transData.transform((x - roi.x0, y - roi.y0))
            MouseEvent("button_press_event", fig.canvas, px, py, button=1)._process()
            if i == 2:
                MouseEvent("button_press_event", fig.canvas, px, py, button=3)._process()   # undo
        KeyEvent("key_press_event", fig.canvas, "enter")._process()

    monkeypatch.setattr(plt, "show", fake_show)
    pts = pick_points(scene(), roi, cfg.roi_dots)
    assert pts is not None and len(pts) == 4
    picks = WallPicks.from_clicks(pts)
    assert picks.left_wall[0] == pytest.approx(WALLS[0], abs=0.01)
    assert picks.right_dot == pytest.approx(DOTS[1], abs=0.01)


def test_decay_video_is_found_next_to_the_runs(cfg, tmp_path):
    (tmp_path / "videos").mkdir()
    for n in ("exp_0900.avi", "exp_1000d.avi", "notes.txt"):
        (tmp_path / "videos" / n).write_bytes(b"0")
    assert cfg.decay_video().name == "exp_1000d.avi"
    assert cfg.wall_video().name == "exp_0900.avi"
    (tmp_path / "videos" / "exp_1030d.avi").write_bytes(b"0")
    with pytest.raises(ValueError, match="decay_video"):
        cfg.decay_video()
    cfg.calib.decay_video = "1030d"
    assert cfg.decay_video().name == "exp_1030d.avi"


# ---------------------------------------------------------------- without a window (slosh calibrate --walls)
def test_picks_without_clicks_snap_walls_and_find_dots(cfg):
    from slosh.calibrate import picks_without_clicks
    log = []
    # 1-based, a few px off the inner edges: they go to the edges; the dots are found in [roi_dots]
    p = picks_without_clicks(scene(), cfg, (WALLS[0] + 5, WALLS[1] - 4), log=log.append)
    assert p.left_wall[0] == pytest.approx(WALLS[0] - 0.5, abs=0.6)
    assert p.right_wall[0] == pytest.approx(WALLS[1] + 0.5, abs=0.6)
    assert p.left_dot == pytest.approx(DOTS[0], abs=0.6) and p.right_dot == pytest.approx(DOTS[1], abs=0.6)
    w = calibrate_walls(scene(), cfg, p, log=lambda *_: None)
    assert w.mid_col == 180 and abs(w.offset_l + 160) <= 1 and abs(w.offset_r - 160) <= 1   # edge at 39.5 / 360.5
    assert any("Dots found" in m for m in log)


def test_picks_without_clicks_given_dots_and_no_snap(cfg):
    from slosh.calibrate import picks_without_clicks
    dots = [(DOTS[1][0] + 3, DOTS[1][1] + 1 + 2), (DOTS[0][0] + 1 - 2, DOTS[0][1] + 1)]   # any order, 1-based
    p = picks_without_clicks(scene(), cfg, (300.0, 50.0), dots, log=lambda *_: None)
    assert p.left_dot == pytest.approx(DOTS[0], abs=0.6) and p.right_dot == pytest.approx(DOTS[1], abs=0.6)
    raw = picks_without_clicks(scene(), cfg, (50.0, 300.0), dots, snap=False, log=lambda *_: None)
    assert raw.left_wall[0] == 49.0 and raw.left_dot == (DOTS[0][0] - 2, DOTS[0][1])
    with pytest.raises(ValueError, match="same edge"):
        picks_without_clicks(scene(), cfg, (WALLS[0] + 1, WALLS[0] + 3), log=lambda *_: None)


def test_picks_without_clicks_reports_missing_dots(cfg):
    from slosh.calibrate import picks_without_clicks
    blank = scene()
    blank[200:231] = (120, 140, 100)                           # no dot in the dot ROI
    with pytest.raises(ValueError, match="dot was not found"):
        picks_without_clicks(blank, cfg, (WALLS[0], WALLS[1]), log=lambda *_: None)


def test_cli_calibrate_without_a_window(tmp_path, capsys):
    import cv2

    from slosh.cli import main
    (tmp_path / "videos").mkdir()
    for code in ("0900", "1000d"):
        w = cv2.VideoWriter(str(tmp_path / "videos" / f"exp_{code}.avi"), cv2.VideoWriter_fourcc(*"MJPG"), 30, (W, H))
        for _ in range(40):
            w.write(scene()[..., ::-1].copy())
        w.release()
    toml = tmp_path / "c.toml"
    toml.write_text(CONFIG.replace("[tank]", "[calibration]\nrest_frames = 10\n\n[tank]"), encoding="utf-8")
    assert main(["calibrate", str(toml), "--frame"]) == 0
    assert (tmp_path / "c_calibration_frame.png").stat().st_size > 1000
    assert "--walls X_LEFT X_RIGHT" in capsys.readouterr().out
    assert main(["calibrate", str(toml), "--walls", str(WALLS[0] + 4), str(WALLS[1] - 3)]) == 0
    text = capsys.readouterr().out
    assert "without a window" in text and "Dots found" in text and "Calibration saved" in text
    cal = json.loads((tmp_path / "out" / "calibration.json").read_text(encoding="utf-8"))
    assert abs(cal["walls"]["offset_left_px"] + 160) <= 1 and abs(cal["walls"]["offset_right_px"] - 160) <= 1
    assert main(["calibrate", str(toml), "--walls", "40", "360", "--rest-only"]) == 1
    assert main(["calibrate", str(toml), "--dots", "100", "215", "300", "215"]) == 1
