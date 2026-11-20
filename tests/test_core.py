"""Tests on synthetic data — they run without video: ``pytest``."""

import numpy as np
import pytest

from slosh.dots import match_template_local
from slosh.matlab_compat import (
    filloutliers_linear_movmedian,
    fillmissing_pchip,
    movmean_axis0,
    movmedian,
    prctile,
    round_half_away,
)
from slosh.physics import natural_frequency, phase_fit, semi_amplitude
from slosh.surface import SurfaceParams, detect_surface, postprocess_profile


def test_round_half_away():
    assert round_half_away(2.5) == 3
    assert round_half_away(-2.5) == -3
    assert round_half_away(0.4999) == 0


def test_movmean_shrink_endpoints():
    x = np.arange(1, 6, dtype=float)[:, None]
    # MATLAB: movmean(1:5, 3) = [1.5 2 3 4 4.5]
    np.testing.assert_allclose(movmean_axis0(x, 3).ravel(), [1.5, 2, 3, 4, 4.5])


def test_movmedian_shrink():
    # MATLAB: movmedian([4 1 3 9 2], 3) = [2.5 3 3 3 5.5]
    np.testing.assert_allclose(movmedian(np.array([4, 1, 3, 9, 2.0]), 3), [2.5, 3, 3, 3, 5.5])


def test_prctile_matches_matlab():
    # MATLAB: prctile(1:10, 99) = 10 ; prctile(1:10, 1) = 1 ; prctile(1:4, 50) = 2.5
    assert prctile(np.arange(1, 11), 99) == 10
    assert prctile(np.arange(1, 11), 1) == 1
    assert prctile(np.arange(1, 5), 50) == 2.5


def test_filloutliers_replaces_spike():
    x = np.linspace(0, 10, 101)
    x[50] = 100
    y = filloutliers_linear_movmedian(x, 25)
    assert abs(y[50] - 5.0) < 1e-9


def test_fillmissing_pchip_extrapolates():
    x = np.array([np.nan, 1.0, 2.0, np.nan, 4.0, np.nan])
    y = fillmissing_pchip(x)
    assert not np.isnan(y).any()
    assert y[3] == pytest.approx(3.0)


def _synthetic_frame(surface_rows, h=600, w=300):
    """Bright air above, dark water below (amber setup, V_drop)."""
    rows = np.arange(h)[:, None]
    img = (160 - 70 * np.tanh((rows - surface_rows[None, :]) / 3.0)).astype(np.uint8)
    return np.repeat(img[..., None], 3, axis=2)


def test_detect_surface_finds_step():
    w = 300
    surf = (300 + 40 * np.sin(np.linspace(0, 2 * np.pi, w))).astype(int)
    img = _synthetic_frame(surf, w=w)
    p = SurfaceParams(mode="V_drop", search_window=200)
    profile = detect_surface(img, 10, w - 11, np.full(w, np.nan), 300.0, 550, p)
    det = profile[10 : w - 10]
    assert np.nanmax(np.abs(det - surf[10 : w - 10])) <= 1.0
    out = postprocess_profile(profile, None, 10, w - 11)
    assert np.isnan(out[:10]).all() and np.isnan(out[w - 10 :]).all()


def test_template_subpixel():
    yy, xx = np.mgrid[0:60, 0:80]
    cx, cy = 37.3, 28.6
    img = 255 - 200 * np.exp(-((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * 3.0**2))
    ty, tx = np.mgrid[0:25, 0:25]
    tpl = 255 - 200 * np.exp(-((tx - 12) ** 2 + (ty - 12) ** 2) / (2 * 3.0**2))
    x, y, s, ok = match_template_local(img, tpl, np.nan, np.nan, 25, 20, 0.5)
    assert ok and s > 0.99
    assert abs(x - cx) < 0.15 and abs(y - cy) < 0.15


def test_natural_frequency():
    f1, _ = natural_frequency(500, 400)
    assert f1 == pytest.approx(1.24135, abs=1e-4)


def test_phase_fit_recovers_lag():
    t = np.arange(0, 20, 1 / 60)
    om = 2 * np.pi * 1.2
    tank = 5 * np.cos(om * t + 0.3)
    cm = 2 * np.cos(om * t + 0.3 - np.pi / 2)
    d, *_ = phase_fit(t, tank, cm, om)
    assert d == pytest.approx(-90, abs=0.5)


def test_semi_amplitude():
    t = np.arange(0, 20, 1 / 60)
    assert semi_amplitude(3 * np.sin(2 * np.pi * t)) == pytest.approx(3, abs=0.01)
