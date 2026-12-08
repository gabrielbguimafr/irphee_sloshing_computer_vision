"""Physical quantities: natural frequency, centre of mass, phase and amplitudes
(port of PART 4 of the frame loop and BLOCKS 4.5–4.8 of V12)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.signal import detrend, find_peaks

from .matlab_compat import filloutliers_linear_movmedian, nan_argmax_abs, prctile, round_half_away


def natural_frequency(tank_width_mm: float, water_depth_mm: float, g: float = 9.81) -> tuple[float, float]:
    """First sloshing mode of a rectangular tank: returns (f1 [Hz], omega1 [rad/s])."""
    w = tank_width_mm / 1000
    h = water_depth_mm / 1000
    omega1 = np.sqrt(g * (np.pi / w) * np.tanh(np.pi * h / w))
    return omega1 / (2 * np.pi), omega1


@dataclass
class FrameMetrics:
    cm_x_mm: float = np.nan
    cm_y_mm: float = np.nan
    amp_left_mm: float = np.nan
    amp_right_mm: float = np.nan
    crest_px: float = np.nan
    trough_px: float = np.nan
    y_cm_row: float = np.nan


def frame_metrics(profile, y_ref, mid_col, col_l, col_r, rest_depth_px, px_to_mm,
                  crest_exclude_pct: float = 1.0) -> FrameMetrics:
    """Horizontal CM (eq. 7.1 of Bäuerlein & Avila 2021), vertical CM and amplitudes.

    ``profile`` is the surface row per column (0-based, NaN outside the
    walls); ``rest_depth_px`` is the still-water depth in pixels; ``y_ref``
    is the still-water row, one number (V12) or one per column (tilted mode:
    each column is then measured from its own still-water row). ``mid_col``
    is the tank centre (ROI column, may be fractional): origin of the
    horizontal CM and limit between the left and right wall amplitudes.
    """
    m = FrameMetrics()
    w = profile.size
    delta_h = y_ref - profile  # ζ in px (+ = crest)

    x_rel = np.arange(w) - mid_col
    column = np.fmax(0.0, rest_depth_px + delta_h)  # fmax ignores NaN, like MATLAB max
    valid = ~np.isnan(column)
    valid[:col_l] = False
    valid[col_r + 1 :] = False
    if valid.any():
        n = valid.sum()
        m.cm_x_mm = float(np.sum(x_rel[valid] * column[valid]) / (n * rest_depth_px) * px_to_mm)
        bottom = y_ref + rest_depth_px
        yc = bottom - column / 2
        area = column[valid].sum()
        if area > 0:
            ycm = np.sum(column[valid] * yc[valid]) / area
            # still-water centroid row: y_ref + depth/2 (per column in tilted mode,
            # then averaged with the same weights, so a still surface gives 0)
            ref = y_ref if np.ndim(y_ref) == 0 else np.sum(column[valid] * y_ref[valid]) / area
            m.cm_y_mm = float(((ref + rest_depth_px / 2) - ycm) * px_to_mm)
            m.y_cm_row = float(ycm)

    split = int(np.floor(mid_col))
    if 0 < split < w - 1:
        left = delta_h[: split + 1]
        right = delta_h[split + 1 :]
        i = nan_argmax_abs(left)
        if i is not None:
            m.amp_left_mm = float(left[i] * px_to_mm)
        i = nan_argmax_abs(right)
        if i is not None:
            m.amp_right_mm = float(right[i] * px_to_mm)

    # Crest / trough of the frame: percentiles (100 − p) and p of ζ over the
    # columns instead of max / min, so that p % of the columns at each end
    # (run-up on the meniscus, an isolated wrong column) is left out. V12: p = 1.
    # p = 0 gives the plain max / min.
    dh = delta_h[~np.isnan(delta_h)]
    if dh.size > 10:
        p = float(crest_exclude_pct)
        m.crest_px = float(np.max(dh)) if p <= 0 else prctile(dh, 100.0 - p)
        m.trough_px = float(np.min(dh)) if p <= 0 else prctile(dh, p)
    return m


def phase_fit(t, tank, cm, omega):
    """Joint cos/sin fit (BLOCK 4.6).

    Returns (Δφ [deg], φ_tank [deg], tank amplitude, φ_cm [deg], CM amplitude).
    """
    C = np.column_stack([np.cos(omega * t), np.sin(omega * t)])
    (At, Bt), *_ = np.linalg.lstsq(C, detrend(tank), rcond=None)
    (Ac, Bc), *_ = np.linalg.lstsq(C, detrend(cm), rcond=None)
    phi_t = np.arctan2(-Bt, At)
    phi_c = np.arctan2(-Bc, Ac)
    d = np.mod(phi_c - phi_t + np.pi, 2 * np.pi) - np.pi
    return np.degrees(d), np.degrees(phi_t), np.hypot(At, Bt), np.degrees(phi_c), np.hypot(Ac, Bc)


def semi_amplitude_samples(x: np.ndarray) -> tuple[float, np.ndarray]:
    """Mean semi-amplitude from peaks and troughs (BLOCK 4.7, findpeaks + MinPeakProminence).

    Returns ``(semi-amplitude, samples)``: the samples are the peaks and the
    trough depths (each one is the semi-amplitude of a half cycle) and feed
    the X̂/Ŷ error bars.
    """
    x = x[~np.isnan(x)]
    if x.size <= 10:
        return np.nan, np.empty(0)
    est = (x.max() - x.min()) / 2
    prom = max(0.05, 0.10 * est)
    pk, _ = find_peaks(x, prominence=prom)
    tr, _ = find_peaks(-x, prominence=prom)
    pks = x[pk] if pk.size else np.array([x.max()])
    trs = -x[tr] if tr.size else np.array([-x.min()])
    return float((pks.mean() + trs.mean()) / 2), np.concatenate([pks, trs])


def semi_amplitude(x: np.ndarray) -> float:
    """Just the value of ``semi_amplitude_samples``."""
    return semi_amplitude_samples(x)[0]


# How X̂, Ŷ and θ̂ are measured on the steady-state window ([output] amplitude_method)
AMPLITUDE_METHODS = ("peaks", "rms", "harmonic")
AMPLITUDE_TEXT = {
    "peaks": "mean of the peaks and troughs (semi-amplitudes)",
    "rms": "√2 × RMS",
    "harmonic": "first harmonic at the forcing frequency",
}
MIN_VALID = 0.8          # a cycle / segment with fewer valid samples than this fraction is left out


def _segments(n: int, length: float) -> list[slice]:
    """Consecutive whole segments of ``length`` samples (not rounded cumulatively) in ``n`` samples."""
    if not (np.isfinite(length) and length >= 2):
        return []
    k = int(n // length)
    edges = [round_half_away(i * length) for i in range(k + 1)]
    return [slice(a, b) for a, b in zip(edges[:-1], edges[1:]) if b - a >= 2]


def _harmonic_fit(t: np.ndarray, x: np.ndarray, omega: float) -> float:
    """Amplitude of A cos ωt + B sin ωt fitted together with a straight line (slow drift)."""
    C = np.column_stack([np.ones_like(t), t - t.mean(), np.cos(omega * t), np.sin(omega * t)])
    coef, *_ = np.linalg.lstsq(C, x, rcond=None)
    return float(np.hypot(coef[2], coef[3]))


def amplitude_samples(x: np.ndarray, method: str = "peaks", fps: float = np.nan,
                      f_exc_hz: float = np.nan) -> tuple[float, np.ndarray]:
    """Amplitude of an oscillation on its steady-state window, and the samples its error bar is
    computed from (their spread; for 'sem' their number is the number of independent samples).

    * ``peaks`` — mean of the peaks and of the trough depths (:func:`semi_amplitude_samples`, V12);
      samples: every peak and trough.
    * ``rms`` — √2 · RMS of the signal around its mean (the amplitude of a sine with the same
      energy: harmonics and noise count too); samples: the same over each forcing period.
    * ``harmonic`` — amplitude of the component at the forcing frequency (least-squares
      A cos ωt + B sin ωt with a straight line, as the phase lag): harmonics and noise left out;
      samples: the same fit on segments of two periods.

    ``rms`` and ``harmonic`` need ``fps`` and the forcing frequency ``f_exc_hz`` (``rms`` only for
    its samples); a cycle or segment with less than 80 % valid samples is left out."""
    if method == "peaks":
        return semi_amplitude_samples(np.asarray(x, float))
    if method not in AMPLITUDE_METHODS:
        raise ValueError(f"amplitude method must be one of {AMPLITUDE_METHODS} (got {method!r})")
    x = np.asarray(x, float).ravel()
    ok = np.isfinite(x)
    empty = np.empty(0)
    if ok.sum() <= 10:
        return np.nan, empty
    period = fps / f_exc_hz if (np.isfinite(fps) and fps > 0 and np.isfinite(f_exc_hz) and f_exc_hz > 0) \
        else np.nan
    if method == "rms":
        m = float(np.mean(x[ok]))
        a = float(np.sqrt(2.0 * np.mean((x[ok] - m) ** 2)))
        samples = []
        for s in _segments(x.size, period):
            v = x[s]
            good = np.isfinite(v)
            if good.mean() >= MIN_VALID:
                samples.append(np.sqrt(2.0 * np.mean((v[good] - m) ** 2)))
        return a, np.asarray(samples, float)
    # harmonic
    if not np.isfinite(period):
        return np.nan, empty
    omega = 2 * np.pi * f_exc_hz
    t = np.arange(x.size) / fps
    a = _harmonic_fit(t[ok], x[ok], omega)
    samples = []
    for s in _segments(x.size, 2 * period):
        v, ts = x[s], t[s]
        good = np.isfinite(v)
        if good.mean() >= MIN_VALID:
            samples.append(_harmonic_fit(ts[good], v[good], omega))
    return a, np.asarray(samples, float)


def phase_segment_deviations(t, tank, cm, omega, f_exc_hz, fps, delta_phi_rad, n_per_seg=2):
    """Per-segment Δφ deviations (BLOCK 4.6, phase error bar), in DEGREES.

    Repeats the joint fit of ``phase_fit`` on segments of ``n_per_seg``
    periods and returns, for every segment, Δφ_seg − Δφ_global wrapped to
    (−180°, 180°]. ``t`` is the local window time (s, starting at 0).
    """
    T = n_per_seg / f_exc_hz if f_exc_hz else np.nan
    if not (np.isfinite(T) and T > 0) or t.size == 0:
        return np.empty(0)
    n_min = max(round_half_away(0.8 * T * fps), 4)
    C = np.column_stack([np.cos(omega * t), np.sin(omega * t)])
    stop = t[-1] - T
    n_seg = int(np.floor(stop / T + 1e-10)) + 1 if stop >= 0 else 0
    dev = []
    for i in range(n_seg):
        t0 = i * T
        m = (t >= t0) & (t < t0 + T)
        if m.sum() < n_min:
            continue
        (As, Bs), *_ = np.linalg.lstsq(C[m], detrend(tank[m]), rcond=None)
        (Ac, Bc), *_ = np.linalg.lstsq(C[m], detrend(cm[m]), rcond=None)
        d = np.arctan2(-Bc, Ac) - np.arctan2(-Bs, As)
        dev.append(np.mod(d - delta_phi_rad + np.pi, 2 * np.pi) - np.pi)
    return np.degrees(np.array(dev))


def clean_crest_series(series_mm: np.ndarray) -> np.ndarray:
    """Temporal filloutliers (movmedian 5, 3σ) of the crest/trough series."""
    return filloutliers_linear_movmedian(series_mm, 5, 3.0)
