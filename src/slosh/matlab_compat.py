"""NumPy/SciPy equivalents of the MATLAB functions used by V12.

Each function documents the MATLAB semantics it reproduces. They exist so
that the port reproduces the V12 results before any "improvement": algorithm
changes must come afterwards, once the validation against MATLAB passes.
"""

from __future__ import annotations

import warnings

import numpy as np
from scipy.interpolate import PchipInterpolator

# c = -1/(sqrt(2)*erfcinv(3/2)) — MATLAB scaled-MAD factor (isoutlier)
_MAD_SCALE = 1.482602218505602


def round_half_away(x):
    """MATLAB ``round`` (halves are rounded away from zero).

    ``np.round`` rounds halves to even (0.5 -> 0), which changes columns on
    ties — this is why ``np.round`` is never used for indices.
    """
    x = np.asarray(x, dtype=float)
    out = np.sign(x) * np.floor(np.abs(x) + 0.5)
    return out.astype(int) if out.ndim else int(out)


def _window_halves(k: int) -> tuple[int, int]:
    """Half-windows (before, after) used by MATLAB movmean/movmedian."""
    if k % 2:
        return (k - 1) // 2, (k - 1) // 2
    return k // 2, k // 2 - 1


def movmean_axis0(a: np.ndarray, k: int) -> np.ndarray:
    """``movmean(a, k)`` along rows (MATLAB dim 1), 'shrink' endpoints."""
    a = np.asarray(a, dtype=float)
    n = a.shape[0]
    kb, kf = _window_halves(k)
    c = np.concatenate([np.zeros((1,) + a.shape[1:]), np.cumsum(a, axis=0)], axis=0)
    i = np.arange(n)
    lo = np.maximum(0, i - kb)
    hi = np.minimum(n, i + kf + 1)
    cnt = (hi - lo).reshape((-1,) + (1,) * (a.ndim - 1))
    return (c[hi] - c[lo]) / cnt


def _sliding(x: np.ndarray, k: int) -> np.ndarray:
    """Sliding windows (n, k) padded with NaN = 'shrink' endpoints + omitnan."""
    kb, kf = _window_halves(k)
    xp = np.concatenate([np.full(kb, np.nan), x, np.full(kf, np.nan)])
    return np.lib.stride_tricks.sliding_window_view(xp, k)


def movmedian(x: np.ndarray, k: int) -> np.ndarray:
    """``movmedian(x, k)`` (vector). Ignores NaN (same as MATLAB when there is none)."""
    x = np.asarray(x, dtype=float)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmedian(_sliding(x, k), axis=1)


def isoutlier_movmedian(x: np.ndarray, k: int, threshold: float = 3.0) -> np.ndarray:
    """``isoutlier(x, 'movmedian', k, 'ThresholdFactor', threshold)``.

    Outlier = more than ``threshold`` scaled MADs from the local median. NaN
    is never an outlier and is ignored in the local statistics.
    """
    x = np.asarray(x, dtype=float)
    w = _sliding(x, k)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        med = np.nanmedian(w, axis=1)
        mad = _MAD_SCALE * np.nanmedian(np.abs(w - med[:, None]), axis=1)
    with np.errstate(invalid="ignore"):
        tf = np.abs(x - med) > threshold * mad
    tf &= ~np.isnan(x)
    return tf


def _interp_linear_extrap(xk, yk, xq):
    """Linear interpolation with linear extrapolation at the ends (EndValues='extrap')."""
    yq = np.interp(xq, xk, yk)
    if len(xk) >= 2:
        lo = xq < xk[0]
        hi = xq > xk[-1]
        if lo.any():
            s = (yk[1] - yk[0]) / (xk[1] - xk[0])
            yq[lo] = yk[0] + s * (xq[lo] - xk[0])
        if hi.any():
            s = (yk[-1] - yk[-2]) / (xk[-1] - xk[-2])
            yq[hi] = yk[-1] + s * (xq[hi] - xk[-1])
    return yq


def filloutliers_linear_movmedian(x: np.ndarray, k: int, threshold: float = 3.0,
                                  end_values: str = "extrap") -> np.ndarray:
    """``filloutliers(x, 'linear', 'movmedian', k[, 'ThresholdFactor', t])``.

    ``end_values="nearest"``: outliers before the first / after the last
    inlier take that inlier's value instead of the linear extrapolation.
    """
    x = np.asarray(x, dtype=float).copy()
    tf = isoutlier_movmedian(x, k, threshold)
    if not tf.any():
        return x
    idx = np.arange(x.size)
    known = ~tf & ~np.isnan(x)
    if known.sum() < 2:
        return x
    q = idx[tf].astype(float)
    x[tf] = (np.interp(q, idx[known], x[known]) if end_values == "nearest"
             else _interp_linear_extrap(idx[known], x[known], q))
    return x


def fillmissing_pchip(x: np.ndarray, end_values: str = "extrap") -> np.ndarray:
    """``fillmissing(x, 'pchip')`` with extrapolation at the ends (MATLAB default);
    ``end_values="nearest"``: ``fillmissing(x, 'pchip', 'EndValues', 'nearest')``."""
    x = np.asarray(x, dtype=float)
    nan = np.isnan(x)
    if not nan.any() or (~nan).sum() < 2:
        return x.copy()
    idx = np.arange(x.size)
    out = x.copy()
    p = PchipInterpolator(idx[~nan], x[~nan], extrapolate=True)
    out[nan] = p(idx[nan])
    if end_values == "nearest":
        good = np.flatnonzero(~nan)
        out[: good[0]] = x[good[0]]
        out[good[-1] + 1 :] = x[good[-1]]
    return out


def fillmissing_linear_interior(x: np.ndarray) -> np.ndarray:
    """``fillmissing(x, 'linear', 'EndValues', 'none')``: interior gaps only.

    NaNs before the first and after the last valid value stay NaN.
    """
    x = np.asarray(x, dtype=float).copy()
    ok = ~np.isnan(x)
    if ok.sum() < 2:
        return x
    idx = np.arange(x.size)
    i0, i1 = idx[ok][0], idx[ok][-1]
    gap = ~ok & (idx > i0) & (idx < i1)
    x[gap] = np.interp(idx[gap], idx[ok], x[ok])
    return x


def _local_maxima_matlab(y: np.ndarray) -> np.ndarray:
    """Local-maximum indices as computed by ``findLocalMaxima`` inside ``findpeaks``.

    Plateaus count once, at their FIRST index; the end points are never peaks.
    """
    yt = np.concatenate([[np.nan], np.asarray(y, dtype=float), [np.nan]])
    it = np.arange(yt.size)
    fin = ~np.isnan(yt)
    with np.errstate(invalid="ignore"):
        neq = (yt[:-1] != yt[1:]) & (fin[:-1] | fin[1:])
    it = it[np.concatenate([[0], 1 + np.nonzero(neq)[0]])]
    with np.errstate(invalid="ignore"):
        s = np.sign(np.diff(yt[it]))
        imax = 1 + np.nonzero(np.diff(s) < 0)[0]
    return it[imax] - 1


def findpeaks(x: np.ndarray, min_peak_distance: int | None = None) -> tuple[np.ndarray, np.ndarray]:
    """``[pks, locs] = findpeaks(x)`` or ``findpeaks(x, 'MinPeakDistance', d)``.

    ``locs`` is 0-based. With a distance: peaks are sorted from highest to
    lowest (stable sort, like ``sort(...,'descend')``) and every peak at a
    distance ``<= d`` from a higher kept peak is dropped — exactly like MATLAB
    (SciPy's ``distance`` uses ``< d``, which is why it is not used here).
    """
    y = np.asarray(x, dtype=float)
    locs = _local_maxima_matlab(y)
    if locs.size and min_peak_distance:
        order = np.argsort(-y[locs], kind="stable")
        lt = locs[order]
        drop = np.zeros(lt.size, dtype=bool)
        for i in range(lt.size):
            if not drop[i]:
                drop |= (lt >= lt[i] - min_peak_distance) & (lt <= lt[i] + min_peak_distance)
                drop[i] = False
        locs = np.sort(lt[~drop])
    return y[locs], locs


def prctile(x: np.ndarray, p: float) -> float:
    """MATLAB ``prctile`` = NumPy's 'hazen' method."""
    return float(np.percentile(x, p, method="hazen"))


def nan_argmax_abs(x: np.ndarray) -> int | None:
    """``[~, idx] = max(abs(x))`` ignoring NaN; ``None`` if everything is NaN."""
    a = np.abs(x)
    if np.all(np.isnan(a)):
        return None
    return int(np.nanargmax(a))


def save_ascii(path, data) -> None:
    """``save(path, 'var', '-ascii')`` — same text format as MATLAB.

    Keeps the files loadable by MATLAB scripts (``load``) and by
    ``numpy.loadtxt``. Format: '   %.7e' per value, NaN written as 'NaN'.
    """
    data = np.atleast_1d(np.asarray(data, dtype=float))
    if data.ndim == 1:
        data = data[:, None]
    with open(path, "w", newline="\n") as fh:
        for row in data:
            fh.write("".join("   NaN" if np.isnan(v) else f"   {v:.7e}" for v in row) + "\n")
