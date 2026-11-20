"""Tests of the liquid mask used by the display window (no window is opened)."""

import numpy as np

from slosh.viewer import liquid_overlay


def test_overlay_paints_from_profile_to_y_max():
    img = np.zeros((10, 4, 3), np.uint8)
    profile = np.array([2.0, 5.4, np.nan, 9.6])
    out = liquid_overlay(img, profile, y_max=8, color=(200, 100, 0), alpha=0.5)
    painted = out[..., 0] > 0
    # column 0: rows 2..7 ; column 1: round(5.4)=5 -> 5..7
    assert painted[:, 0].tolist() == [False, False] + [True] * 6 + [False, False]
    assert painted[:, 1].tolist() == [False] * 5 + [True] * 3 + [False, False]
    # NaN profile paints nothing; a profile below y_max neither
    assert not painted[:, 2].any()
    assert not painted[:, 3].any()
    # alpha blend: 0.5*200 + 0.5*0
    assert out[3, 0, 0] == 100 and out[3, 0, 1] == 50


def test_overlay_does_not_modify_input():
    img = np.full((6, 3, 3), 40, np.uint8)
    liquid_overlay(img, np.zeros(3), y_max=6, color=(255, 0, 0))
    assert (img == 40).all()
