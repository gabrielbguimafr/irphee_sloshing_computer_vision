"""Offline error bars from the saved series (port of calcular_barras_erro_alturas.m).

Recomputes, for every frequency of a results folder, the values and their
error bars with the SAME logic as V12 (BLOCKS 4.6–4.8), without the videos.
The steady-state window is the non-NaN part of each series. Works on folders
written by slosh and on legacy MATLAB folders (``dados_*.dat``).

Output columns, same order as MATLAB's ``dados_barras_erro_<type>.dat``::

    Ω, crest, e_crest, trough, e_trough, X̂, e_X̂, Ŷ, e_Ŷ, phase, e_phase

(crest/trough/X̂ in % of the tank width; Ŷ in % of the water depth; phase in degrees).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..filenames import find_series, series_freqs
from ..matlab_compat import round_half_away
from ..physics import amplitude_samples, natural_frequency, phase_fit, phase_segment_deviations
from ..stats import error_bar, peaks_per_cycle

COLUMNS = ("omega", "crest", "e_crest", "trough", "e_trough", "x_hat", "e_x_hat",
           "y_hat", "e_y_hat", "phase", "e_phase")


def _load(p: Path | None):
    return np.loadtxt(p, ndmin=2) if p is not None else None


def available_frequencies(folder: Path) -> list[str]:
    """Frequency codes with a horizontal-CM series (free-decay videos, e.g. '1030d', excluded)."""
    return series_freqs(folder, "cm_x")


def _amp_and_error(series, norm_mm, kind, method="peaks", fps=np.nan, fexc=np.nan):
    x = np.asarray(series, dtype=float)
    ok = np.flatnonzero(np.isfinite(x))
    x = x[ok[0]: ok[-1] + 1] if ok.size else x          # the steady-state window
    v, s = amplitude_samples(x, method, fps, fexc)
    return v / norm_mm * 100, error_bar(s, kind, s.size) / norm_mm * 100


def offline_error_bars(folder, water_depth_mm: float, tank_width_mm: float = 500.0,
                       kind: str = "std", method: str = "peaks") -> np.ndarray:
    """(n_freq × 11) matrix with the columns of ``COLUMNS``. ``method``: how X̂ and Ŷ are
    measured ([output] amplitude_method: "peaks" as V12, "rms" or "harmonic") — the methods
    can be compared on saved results without processing the videos again."""
    folder = Path(folder)
    f1_hz, _ = natural_frequency(tank_width_mm, water_depth_mm)
    rows = []
    for f in available_frequencies(folder):
        r = dict.fromkeys(COLUMNS, np.nan)
        om = int(f) / 1000
        r["omega"] = om
        fexc = om * f1_hz
        omega = 2 * np.pi * fexc

        dcm = _load(find_series(folder, "cm_x", f))
        time, cm = dcm[:, 0], dcm[:, 1]
        fps = 1 / np.median(np.diff(time))
        r["x_hat"], r["e_x_hat"] = _amp_and_error(cm, tank_width_mm, kind, method, fps, fexc)

        dy = _load(find_series(folder, "cm_y", f))
        if dy is not None:
            r["y_hat"], r["e_y_hat"] = _amp_and_error(dy[:, 1], water_depth_mm, kind, method, fps, fexc)

        dct = _load(find_series(folder, "crests_troughs", f))
        if dct is not None:
            r["crest"], pc = peaks_per_cycle(dct[:, 1], fps, fexc)
            r["trough"], pt = peaks_per_cycle(-dct[:, 2], fps, fexc)
            r["e_crest"] = error_bar(pc, kind, pc.size)
            r["e_trough"] = error_bar(pt, kind, pt.size)

        tk = _load(find_series(folder, "tank", f))
        if tk is not None:
            tk = tk[:, -1]
            n = min(tk.size, cm.size)
            vidx = np.nonzero(~np.isnan(cm[:n]) & ~np.isnan(tk[:n]))[0]
            if vidx.size > round_half_away(2 * fps):
                t = (vidx - vidx[0]) / fps
                d, *_ = phase_fit(t, tk[vidx], cm[vidx], omega)
                dev = phase_segment_deviations(t, tk[vidx], cm[vidx], omega, fexc, fps, np.radians(d))
                r["phase"] = d
                r["e_phase"] = error_bar(dev, kind, dev.size)
        rows.append([r[c] for c in COLUMNS])
    return np.array(rows, dtype=float).reshape(-1, len(COLUMNS))
