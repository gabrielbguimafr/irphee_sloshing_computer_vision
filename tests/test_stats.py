"""Error bars and per-cycle peaks (stats.py, MATLAB findpeaks, phase error)."""

import numpy as np
import pytest

from slosh.config import _error_type
from slosh.matlab_compat import fillmissing_linear_interior, findpeaks
from slosh.physics import phase_fit, phase_segment_deviations, semi_amplitude_samples
from slosh.stats import error_bar, peaks_per_cycle


def test_error_bar_std_and_sem():
    x = np.array([1.0, 2.0, 3.0, 4.0, np.nan])
    s = np.std([1, 2, 3, 4], ddof=1)
    assert error_bar(x, "std") == pytest.approx(s)
    assert error_bar(x, "sem") == pytest.approx(s / 2)          # n_eff = 4 valid samples
    assert error_bar(x, "SEM", n_eff=16) == pytest.approx(s / 4)
    assert np.isnan(error_bar([1.0, np.nan], "std"))
    with pytest.raises(ValueError):
        error_bar(x, "var")


def test_error_type_in_config():
    assert _error_type("SEM") == "sem"
    with pytest.raises(ValueError):
        _error_type("mad")


def test_findpeaks_plateau_and_ends():
    # plateau at [2,3] -> first index; the ends (indices 0 and 6) are never peaks
    pks, locs = findpeaks(np.array([5, 1, 3, 3, 1, 2, 9.0]))
    assert locs.tolist() == [2]
    assert pks.tolist() == [3]


def test_findpeaks_inclusive_distance_like_matlab():
    # peaks at 2 (height 5) and 5 (height 4): distance 3.
    y = np.array([0, 1, 5, 1, 2, 4, 0, 0.0])
    assert findpeaks(y, 2)[1].tolist() == [2, 5]
    assert findpeaks(y, 3)[1].tolist() == [2]   # MATLAB drops distances <= d


def test_fillmissing_linear_interior():
    x = np.array([np.nan, 1.0, np.nan, 3.0, np.nan])
    out = fillmissing_linear_interior(x)
    assert np.isnan(out[0]) and np.isnan(out[-1])
    assert out[2] == pytest.approx(2.0)


def test_peaks_per_cycle_one_per_period():
    fps, f = 30.0, 1.2
    t = np.arange(0, 20, 1 / fps)
    # crest alternating between the walls: strong 2f content
    series = 10 + 3 * np.cos(2 * np.pi * f * t) + 2 * np.cos(4 * np.pi * f * t)
    series[50:53] = np.nan                           # interior gap
    amp, peaks = peaks_per_cycle(series, fps, f)
    assert abs(peaks.size - 20 * f) <= 1            # ~1 peak per cycle
    assert amp == pytest.approx(15, abs=0.1)


def test_peaks_per_cycle_invalid():
    amp, peaks = peaks_per_cycle(np.full(10, np.nan), 30, 1)
    assert np.isnan(amp) and peaks.size == 0


def test_semi_amplitude_samples():
    t = np.arange(0, 10, 1 / 60)
    v, s = semi_amplitude_samples(3 * np.sin(2 * np.pi * t))
    assert v == pytest.approx(3, abs=0.01)
    assert s.size == 20                              # 10 peaks + 10 troughs


def test_phase_segment_deviations_without_noise():
    fps, f = 30.0, 1.2
    om = 2 * np.pi * f
    t = np.arange(0, 20, 1 / fps)
    tank = 5 * np.cos(om * t + 0.3)
    cm = 2 * np.cos(om * t + 0.3 - 2.0)
    d, *_ = phase_fit(t, tank, cm, om)
    dev = phase_segment_deviations(t, tank, cm, om, f, fps, np.radians(d))
    assert dev.size == 11                            # floor((20 - 1/30)/(2/1.2)) full segments
    # Even without noise ~1° remains: the linear detrend on segments of only
    # 2 periods removes part of the cosine itself (method bias, same in V12).
    assert np.max(np.abs(dev)) < 2.0
    assert error_bar(dev, "std") < 1.0

    rng = np.random.default_rng(0)
    dev_noise = phase_segment_deviations(t, tank, cm + rng.normal(0, 0.5, t.size), om, f, fps, np.radians(d))
    assert error_bar(dev_noise, "std") > error_bar(dev, "std")
