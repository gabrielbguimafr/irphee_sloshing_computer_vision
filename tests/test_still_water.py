"""Still water as one row (flat, V12) or as an inclined line (tilted)."""

import json
from pathlib import Path

import numpy as np
import pytest

from slosh.calibration import Calibration, calibration_from_dict, fit_still_water_line
from slosh.physics import frame_metrics
from slosh.surface import SurfaceParams, detect_surface

W = 400
ROI_X0 = 100
CENTRE = 300.0                         # global x of the tank centre at rest
SLOPE = 17.0 / 360                     # rows per column (the 064_4000 setup: 17 px across the tank)
ROW_C = 480.0


def rest_profile(noise=0.3, seed=0):
    """Median rest profile of an inclined still surface, with a meniscus at
    each wall and two wrong columns."""
    rng = np.random.default_rng(seed)
    x = ROI_X0 + np.arange(W)
    p = ROW_C + SLOPE * (x - CENTRE) + rng.normal(0, noise, W)
    p[:20] = np.nan                    # outside the walls
    p[-20:] = np.nan
    p[20:26] -= 8                      # meniscus run-up at the walls
    p[-26:-20] -= 8
    p[150] += 40                       # wrong columns
    p[260] -= 35
    return p


def test_line_fit_is_robust():
    row, slope = fit_still_water_line(rest_profile(), 20, W - 21, ROI_X0, CENTRE)
    assert slope == pytest.approx(SLOPE, abs=0.002) and row == pytest.approx(ROW_C, abs=0.3)
    row, slope = fit_still_water_line(rest_profile(), 20, W - 21, ROI_X0, CENTRE, level=470.0)
    assert row == 470.0 and slope == pytest.approx(SLOPE, abs=0.002)        # level marked by hand
    assert fit_still_water_line(np.full(W, np.nan), 20, W - 21, ROI_X0, CENTRE) is None


def _cal(line=(ROW_C, SLOPE)):
    return Calibration(y_ref=480.0, rest_center_x=CENTRE, px_to_mm=0.43, rest=(0, 0, 0, 0), tpl_l=None,
                       tpl_r=None, offset_l=-180, offset_r=180, still_water_line=line)


def test_rows_flat_and_tilted():
    x = ROI_X0 + np.arange(W)
    assert _cal().y_ref_rows(x, "flat") == 480.0
    rows = _cal().y_ref_rows(x, "tilted")
    assert rows.shape == (W,) and rows[CENTRE.__int__() - ROI_X0] == pytest.approx(ROW_C)
    assert rows[-1] - rows[0] == pytest.approx(SLOPE * (W - 1))
    with pytest.raises(ValueError, match="rest profile"):
        _cal(None).y_ref_rows(x, "tilted")                                    # MATLAB calibration


def test_still_inclined_surface_gives_zero_with_tilted_only():
    """The still water itself, as the camera sees it."""
    x = ROI_X0 + np.arange(W)
    profile = ROW_C + SLOPE * (x - CENTRE)
    mid, cl, cr, depth, px = 200, 23, 377, 920.0, 0.43          # symmetric around the centre
    flat = frame_metrics(profile, 480.0, mid, cl, cr, depth, px)
    tilt = frame_metrics(profile, _cal().y_ref_rows(x, "tilted"), mid, cl, cr, depth, px)
    # flat: a false crest at the left wall (rows above 480) and a false trough at the right
    assert flat.crest_px > 7 and flat.trough_px < -7
    assert flat.amp_left_mm > 3 and flat.amp_right_mm < -3
    # tilted: still water is still
    assert abs(tilt.crest_px) < 1e-9 and abs(tilt.trough_px) < 1e-9
    assert abs(tilt.amp_left_mm) < 1e-9 and abs(tilt.amp_right_mm) < 1e-9
    assert abs(tilt.cm_x_mm) < 1e-9 and abs(tilt.cm_y_mm) < 1e-9


def test_flat_mode_is_unchanged():
    """A number for y_ref gives exactly what V12 gives (no array path)."""
    rng = np.random.default_rng(3)
    profile = 480 + rng.normal(0, 5, W)
    a = frame_metrics(profile, 480.0, 200, 22, 377, 920.0, 0.43)
    b = frame_metrics(profile, np.float64(480.0), 200, 22, 377, 920.0, 0.43)
    assert (a.cm_x_mm, a.cm_y_mm, a.crest_px) == (b.cm_x_mm, b.cm_y_mm, b.crest_px)


def test_detection_window_follows_the_tilted_rows():
    """Without a previous profile, the search window is centred on each column's own row."""
    h = 900
    img = np.full((h, W, 3), 230, np.uint8)
    x = ROI_X0 + np.arange(W)
    surf = (ROW_C + 3 * SLOPE * (x - CENTRE)).round().astype(int)      # strongly inclined surface
    for c in range(W):
        img[surf[c]:, c] = 60
    rows = ROW_C + 3 * SLOPE * (x - CENTRE)
    p = detect_surface(img, 20, W - 21, np.full(W, np.nan), rows, h - 10, SurfaceParams(search_window=12))
    d = p[20:W - 21] - surf[20:W - 21]
    assert np.isfinite(d).all() and np.ptp(d) <= 1                       # the same edge offset in every column
    p = detect_surface(img, 20, W - 21, np.full(W, np.nan), ROW_C, h - 10, SurfaceParams(search_window=12))
    assert np.isnan(p[25])             # flat window misses the wall ends of a strongly inclined surface


def test_old_calibration_files_get_the_line(tmp_path):
    prof = rest_profile()
    d = {"setup": {"roi": [1, 900, ROI_X0 + 1, ROI_X0 + W], "roi_dots": [1, 10, 1, 10], "dot_enhance": False},
         "walls": {"offset_left_px": -180, "offset_right_px": 180},
         "templates": {"left": None, "right": None},
         "rest": {"y_ref_roi": 480, "center_x_global": CENTRE, "px_to_mm": 0.43,
                  "dot_left_dots": [1, 1], "dot_right_dots": [2, 2],
                  "mean_profile_roi": [None if np.isnan(v) else float(v) for v in prof],
                  "columns_roi": [20, W - 21]}}
    cal = calibration_from_dict(json.loads(json.dumps(d)))
    assert cal.still_water_line[1] == pytest.approx(SLOPE, abs=0.002)
    d["rest"]["still_water_line"] = [470.0, 0.01]                          # written by new calibrations
    assert calibration_from_dict(d).still_water_line == (470.0, 0.01)


def test_config_option(tmp_path):
    from slosh.config import load_config
    base = (Path(__file__).parents[1] / "tests" / "fixtures" / "config_example.toml").read_text(encoding="utf-8")
    assert "y_ref_mode" not in base
    p = tmp_path / "c.toml"
    p.write_text(base.replace("[detection]\n", '[detection]\ny_ref_mode = "tilted"\n', 1), encoding="utf-8")
    assert load_config(p).y_ref_mode == "tilted"
    p.write_text(base.replace("[detection]\n", '[detection]\ny_ref_mode = "curved"\n', 1), encoding="utf-8")
    with pytest.raises(ValueError, match="y_ref_mode"):
        load_config(p)
