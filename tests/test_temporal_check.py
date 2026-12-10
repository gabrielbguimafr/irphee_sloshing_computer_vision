"""PART 3: profile filter and temporal check, V12 and robust."""

from pathlib import Path

import numpy as np
import pytest

from slosh.config import load_config
from slosh.matlab_compat import fillmissing_pchip, filloutliers_linear_movmedian, movmedian
from slosh.surface import (
    MAX_HOLD_FRAMES,
    TemporalCheck,
    filter_profile,
    is_jump,
    postprocess_profile,
)

W, CL, CR = 220, 10, 209


def _v12_reference(profile, prev, col_l, col_r, jump=300.0):
    """PART 3 as it was written before the robust mode (= V12)."""
    p = movmedian(fillmissing_pchip(filloutliers_linear_movmedian(profile, 25)), 21)
    if prev is not None:
        d = np.abs(p - prev)
        if np.any(~np.isnan(d)) and np.nanmax(d) > jump:
            p = prev.copy()
    p = p.copy()
    p[:col_l] = np.nan
    p[col_r + 1:] = np.nan
    return p


def _flat(row=600.0):
    p = np.full(W, np.nan)
    p[CL:CR + 1] = row + 5 * np.sin(np.arange(CR - CL + 1) / 15)
    return p


# Detection of 0955 of 064_4000, frame 4728, last 60 columns before the right
# wall (ROI 1201 columns, wall at 1169): the meniscus pulls the last columns
# down (724, 793), the very last one follows the reflection up the wall (402).
WALL_4728 = [627, 635, 635, 635, 628, 629, 629, 629, 629] + [630] * 24 + [
    631, 632, 632, 633, 633, 634, 635, 636, 636, 633, 630, 627, 611, 634, 634, 599, 604, 603, 596, 585,
    573, 551, 535, 511, 724, 793, 402]


def _wall_climb():
    p = np.full(1201, np.nan)
    p[1110:1170] = WALL_4728
    return p, 1110, 1169


def test_v12_mode_is_unchanged():
    rng = np.random.default_rng(1)
    prev = None
    for _ in range(6):
        raw = _flat() + rng.normal(0, 30, W)
        raw[rng.integers(CL, CR, 5)] = np.nan
        assert np.array_equal(postprocess_profile(raw, prev, CL, CR), _v12_reference(raw, prev, CL, CR),
                              equal_nan=True)
        prev = _v12_reference(raw, prev, CL, CR)


def test_v12_extrapolates_past_the_wall_robust_does_not():
    raw, cl, cr = _wall_climb()
    v12 = filter_profile(raw, cl, cr, "v12")
    rob = filter_profile(raw, cl, cr, "robust")
    assert np.nanmax(v12) > 1100                                  # 1150 px: far below the surface
    assert np.nanmax(rob) < 650                                   # stays on the surface (≈ 630)
    assert np.isnan(rob[:cl]).all() and np.isnan(rob[cr + 1:]).all()


def test_one_column_is_a_jump_for_v12_only():
    ref = _flat()
    p = ref.copy()
    p[CR] += 500
    assert is_jump(p, ref, "v12")
    assert not is_jump(p, ref, "robust")
    p[CL:CR + 1] += 500                                           # the whole surface: a jump for both
    assert is_jump(p, ref, "robust")
    assert not is_jump(p, None, "robust")


def test_v12_locks_on_a_bad_kept_profile_robust_does_not():
    bad = _flat()
    bad[CR] = 1150.0                                              # kept profile with a runaway edge
    v12, rob = TemporalCheck("v12"), TemporalCheck("robust")
    v12.kept = rob.kept = rob.candidate = bad
    for i in range(30):                                           # the wave keeps moving
        good = _flat(600 - 3 * i)
        assert np.array_equal(v12(good, CL, CR), bad, equal_nan=True)
        assert np.array_equal(rob(good, CL, CR), good, equal_nan=True)
    assert v12.n_held == 30 and rob.n_held == 0


def test_robust_rejects_a_one_frame_spike_and_follows_a_real_change():
    tc = TemporalCheck("robust")
    a = _flat(600)
    tc(a, CL, CR)
    spike = a + 400
    assert np.array_equal(tc(spike, CL, CR), a, equal_nan=True)        # one frame off: rejected
    assert np.array_equal(tc(a + 2, CL, CR), a + 2, equal_nan=True)    # back to normal
    moved = a - 350
    assert np.array_equal(tc(moved, CL, CR), a + 2, equal_nan=True)    # first frame of a real change
    assert np.array_equal(tc(moved - 1, CL, CR), moved - 1, equal_nan=True)  # confirmed by the next one
    assert tc.n_held == 2


def test_robust_never_holds_more_than_max_frames():
    tc = TemporalCheck("robust")
    tc(_flat(600), CL, CR)
    held = 0
    for i in range(MAX_HOLD_FRAMES + 3):                          # every frame disagrees with every other
        p = _flat(600 + (400 if i % 2 else -400) * (1 + i))
        if np.array_equal(tc(p, CL, CR), p, equal_nan=True):
            break
        held += 1
    assert held == MAX_HOLD_FRAMES


def test_config_option(tmp_path):
    base = (Path(__file__).parents[1] / "tests" / "fixtures" / "config_example.toml").read_text(encoding="utf-8")
    p = tmp_path / "c.toml"
    p.write_text(base, encoding="utf-8")
    assert load_config(p).temporal_check == "robust"                          # default
    p.write_text(base.replace("[detection]\n", '[detection]\ntemporal_check = "v12"\n', 1), encoding="utf-8")
    assert load_config(p).temporal_check == "v12"
    p.write_text(base.replace("[detection]\n", '[detection]\ntemporal_check = "loose"\n', 1), encoding="utf-8")
    with pytest.raises(ValueError, match="temporal_check"):
        load_config(p)
