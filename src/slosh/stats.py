"""Error bars and per-cycle peaks (port of erro_media.m and picos_por_ciclo.m).

Every point of the response curves is a MEAN over the steady-state window;
its error bar measures the variation around that mean:

* ``'std'``: standard deviation of the samples (cycle-to-cycle spread);
* ``'sem'``: standard error of the mean, ``std / sqrt(n_eff)``, with
  ``n_eff`` = number of independent CYCLES (not frames, which are correlated).
"""

from __future__ import annotations

import math

import numpy as np

from .matlab_compat import fillmissing_linear_interior, findpeaks

ERROR_TYPES = ("std", "sem")


def error_bar(x, kind: str = "std", n_eff: float | None = None) -> float:
    """Error bar of the mean of ``x`` (``erro_media.m``).

    NaNs are ignored; returns NaN when there are fewer than 2 valid samples.
    ``n_eff`` (only for ``'sem'``) defaults to the number of valid samples.
    """
    x = np.asarray(x, dtype=float).ravel()
    x = x[~np.isnan(x)]
    if x.size < 2:
        return float("nan")
    s = float(np.std(x, ddof=1))  # MATLAB std normalises by N-1
    kind = kind.lower()
    if kind == "std":
        return s
    if kind == "sem":
        if n_eff is None or not np.isfinite(n_eff):
            n_eff = x.size
        return s / math.sqrt(max(n_eff, 1))
    raise ValueError(f"error type must be one of {ERROR_TYPES} (got: {kind!r})")


def peaks_per_cycle(series, fps: float, f_exc: float) -> tuple[float, np.ndarray]:
    """One peak per forcing cycle (``picos_por_ciclo.m``).

    Returns ``(mean of the peaks, peaks)``. Interior gaps are interpolated and
    NaN ends dropped; peaks are kept more than ``floor(0.75·fps/f_exc)``
    samples apart (at most one per period). For troughs, pass ``-series``.
    """
    x = np.asarray(series, dtype=float).ravel()
    if np.all(np.isnan(x)):
        return float("nan"), np.empty(0)
    x = fillmissing_linear_interior(x)
    x = x[~np.isnan(x)]
    if x.size < 3:
        return float("nan"), np.empty(0)

    dist = float("nan")
    if np.isfinite(f_exc) and f_exc > 0 and np.isfinite(fps) and fps > 0:
        dist = math.floor(0.75 * fps / f_exc)

    if np.isfinite(dist) and 1 <= dist < x.size - 1:
        peaks, _ = findpeaks(x, int(dist))
    else:
        peaks, _ = findpeaks(x)
    if peaks.size == 0:
        peaks = np.array([x.max()])  # monotonic/short series: use the extreme
    return float(peaks.mean()), peaks
