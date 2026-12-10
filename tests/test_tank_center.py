"""Tank centre for the CM: mid-point of the dots (V12) or of the walls."""

from pathlib import Path

import numpy as np
import pytest

from slosh.calibration import Calibration
from slosh.config import load_config
from slosh.physics import frame_metrics


def _cal(offset_l=-574, offset_r=582):
    return Calibration(y_ref=100.0, rest_center_x=500.0, px_to_mm=0.5, rest=(0, 0, 0, 0), tpl_l=None, tpl_r=None,
                       offset_l=offset_l, offset_r=offset_r)


def test_shift():
    assert _cal().center_shift("dots") == 0.0
    assert _cal().center_shift("walls") == 4.0
    assert _cal(-574, 581).center_shift("walls") == 3.5


def test_still_water_gives_zero_cm_only_from_the_walls_centre():
    cal, w, mid = _cal(), 1300, 600                      # mid = dots mid-point (ROI column)
    cl, cr = mid + cal.offset_l, mid + cal.offset_r      # walls asymmetric about the dots
    profile = np.full(w, np.nan)
    profile[cl:cr + 1] = 100.0                           # still water
    dots = frame_metrics(profile, 100.0, mid, cl, cr, 800.0, cal.px_to_mm)
    walls = frame_metrics(profile, 100.0, mid + cal.center_shift("walls"), cl, cr, 800.0, cal.px_to_mm)
    assert dots.cm_x_mm == pytest.approx(4.0 * cal.px_to_mm)
    assert walls.cm_x_mm == pytest.approx(0.0, abs=1e-12)


def test_fractional_centre_splits_the_amplitudes():
    w = 100
    profile = np.full(w, 100.0)
    profile[50] = 90.0                                   # crest in column 50
    left = frame_metrics(profile, 100.0, 50.5, 0, w - 1, 400.0, 1.0)
    right = frame_metrics(profile, 100.0, 49.5, 0, w - 1, 400.0, 1.0)
    assert left.amp_left_mm == 10.0 and left.amp_right_mm == 0.0      # split after column 50
    assert right.amp_right_mm == 10.0 and right.amp_left_mm == 0.0    # split after column 49


def test_config_option(tmp_path):
    base = (Path(__file__).parents[1] / "tests" / "fixtures" / "config_example.toml").read_text(encoding="utf-8")
    p = tmp_path / "c.toml"
    p.write_text(base, encoding="utf-8")
    assert load_config(p).calib.tank_center == "dots"                  # default: V12
    p.write_text(base.replace("[calibration]", '[calibration]\ntank_center = "walls"', 1), encoding="utf-8")
    assert load_config(p).calib.tank_center == "walls"
    p.write_text(base.replace("[calibration]", '[calibration]\ntank_center = "middle"', 1), encoding="utf-8")
    with pytest.raises(ValueError, match="tank_center"):
        load_config(p)
