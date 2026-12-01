"""The free surface η(x, t) of one video, for the space-time plot of the Results page.

No Qt: tested on its own. The profile is read from the ``result_<f>.npz`` of
the video when there is one (fast: float32, with the position ξ in mm and the
time of every frame of the window), otherwise from ``eta_profile_<f>.dat`` /
MATLAB's ``dados_eta_perfil_<f>.dat`` (a text matrix, rows = position,
columns = frames, without axes: ξ is then given as a fraction of the tank
width and t as the frame of the window, or the time of the CM series when its
window has as many frames).

What is drawn is ζ = η − h: the surface relative to its mean level h (the
still-water depth, since the volume of water does not change).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..filenames import find_series

_CACHE: dict[tuple[Path, float], "EtaField"] = {}


@dataclass
class EtaField:
    xi: np.ndarray            # position along the tank (mm, or fraction of the width)
    t: np.ndarray             # time of every frame (s, or frame number)
    zeta: np.ndarray          # (len(t), len(xi)): η − h (mm), NaN where not detected
    h_mm: float               # mean level (≈ still-water depth)
    xi_mm: bool               # xi in mm (False: fraction of the width)
    t_s: bool                 # t in seconds (False: frame of the window)
    source: Path

    @property
    def xlabel(self) -> str:
        return "Position ξ along the tank (mm)" if self.xi_mm else "Position ξ / tank width"

    @property
    def tlabel(self) -> str:
        return "Time (s)" if self.t_s else "Frame of the window"

    def value_at(self, x: float, t: float) -> tuple[int, int, float] | None:
        """(row, column, ζ) of the sample nearest to (x, t), or None outside."""
        if not (self.xi.size and self.t.size):
            return None
        if not (min(self.xi[0], self.xi[-1]) <= x <= max(self.xi[0], self.xi[-1])
                and min(self.t[0], self.t[-1]) <= t <= max(self.t[0], self.t[-1])):
            return None
        j = int(np.abs(self.xi - x).argmin())
        i = int(np.abs(self.t - t).argmin())
        return i, j, float(self.zeta[i, j])

    def profile(self, t: float) -> tuple[float, np.ndarray]:
        """(time of the nearest frame, ζ(ξ) at that frame)."""
        i = int(np.abs(self.t - t).argmin())
        return float(self.t[i]), self.zeta[i]


def eta_files(folder: Path, freq: str) -> tuple[Path | None, Path | None]:
    """(npz, dat) of a video in a result folder (each None when missing)."""
    return find_series(folder, "result", freq), find_series(folder, "eta", freq)


def has_eta(folder: Path, freq: str) -> bool:
    npz, dat = eta_files(folder, freq)
    if dat is not None:
        return True
    if npz is None:
        return False
    try:
        with np.load(npz) as z:
            return "eta" in z.files and z["eta"].size > 0
    except Exception:  # noqa: BLE001 — an unreadable file simply has no η
        return False


def _from_npz(p: Path) -> EtaField | None:
    with np.load(p) as z:
        if "eta" not in z.files or z["eta"].size == 0:
            return None
        eta = np.asarray(z["eta"], float)                       # (N_x, frames of the window)
        n = eta.shape[1]
        xi = np.asarray(z["xi_mm"], float) if "xi_mm" in z.files else None
        t = None
        if "time" in z.files and "frame_start" in z.files:
            time, fs = np.asarray(z["time"], float), int(z["frame_start"])
            if fs >= 1 and fs - 1 + n <= time.size:
                t = time[fs - 1: fs - 1 + n]
    return _field(eta, xi, t, p)


def _from_dat(p: Path, folder: Path, freq: str) -> EtaField:
    eta = np.loadtxt(p, ndmin=2)
    t = None
    cm = find_series(folder, "cm_x", freq)                # its window has the same frames
    if cm is not None:
        try:
            a = np.loadtxt(cm, ndmin=2)
            ok = np.flatnonzero(np.isfinite(a[:, 1]))
            if ok.size and ok[-1] - ok[0] + 1 == eta.shape[1]:
                t = a[ok[0]: ok[-1] + 1, 0]
        except Exception:  # noqa: BLE001
            t = None
    return _field(eta, None, t, p)


def _field(eta: np.ndarray, xi, t, p: Path) -> EtaField:
    n_x, n_t = eta.shape
    h = float(np.nanmean(eta)) if np.isfinite(eta).any() else np.nan
    xi_mm = xi is not None and len(xi) == n_x
    t_s = t is not None and len(t) == n_t
    return EtaField(
        xi=np.asarray(xi, float) if xi_mm else np.linspace(0.0, 1.0, n_x),
        t=np.asarray(t, float) if t_s else np.arange(1, n_t + 1, dtype=float),
        zeta=(eta - h).T, h_mm=h, xi_mm=xi_mm, t_s=t_s, source=p)


def load_eta(folder: Path, freq: str) -> EtaField | None:
    """η(x, t) of video ``freq`` in the result ``folder`` (None when it was not saved)."""
    folder = Path(folder)
    npz, dat = eta_files(folder, freq)
    for p in (npz, dat):
        if p is None:
            continue
        key = (p, p.stat().st_mtime)
        if key in _CACHE:
            return _CACHE[key]
        f = _from_npz(p) if p.suffix == ".npz" else _from_dat(p, folder, freq)
        if f is not None:
            _CACHE.clear()                     # one field at a time: they are large
            _CACHE[key] = f
            return f
    return None


def color_limit(zeta: np.ndarray) -> float:
    """Symmetric colour scale: the 99th percentile of |ζ| (a few bad pixels do not flatten it)."""
    a = np.abs(zeta[np.isfinite(zeta)])
    if not a.size:
        return 1.0
    v = float(np.percentile(a, 99))
    return v if v > 0 else 1.0
