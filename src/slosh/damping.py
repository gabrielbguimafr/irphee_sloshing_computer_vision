"""Damping of the first sloshing mode (no Qt).

Two independent measures, as in Bäuerlein & Avila (2021) and the report on
amplitude-dependent damping:

**Free decay** (paper §3.3, figures 6 and 7). After the motor stops, the
centre of mass oscillates at ω₁ and decays::

    X(t) = C · exp(−δ₁ t) · cos(ω₁ t + φ₀)

The peaks and troughs of X after the motor stop (minus a short transient of
breaking waves) give ln|A_i| = ln C − δ₁ t_i: a straight-line fit. Peaks and
troughs are also fitted on their own (an asymmetric wave decays at slightly
different rates on each side). γ₁ = δ₁ / ω₁. The spectrum of the decay
peaks at ω₁ (figure 7b). One value per decay video — per excitation
frequency when the decay was recorded after each forced run.

**Effective damping of each forced run** (energy balance). In the steady
state the power the tank puts in equals the power dissipated. For the
oscillator of the paper (eq. 4.1) ẍ₁ + 2δ₁ẋ₁ + ω₁²x₁ = Ω² x_a cos Ωt, with
the liquid's CM X = c₁ x₁ (eq. 4.2), this gives, whatever the stiffness
(linear or Duffing)::

    γ_eff(Ω) = c₁ · Ω · (A / X̂) · sin φ / 2        A = x_a / w,  X̂ = CM amplitude / w

φ = −Δφ is the lag of the CM behind the tank (Δφ of response_phase.dat).
At resonance (φ = 90°, Ω = 1) it reduces to X̂ = c₁A / (2γ), the peak height
formula. (The linear formula tan φ = 2γΩ / (1 − Ω²) is not used: with a
softening or hardening mode the resonance moves away from Ω = 1 and it gives
negative or meaningless values next to it.)

**Keulegan (1959)**: laminar boundary layers on the wetted walls and bottom
(paper eq. 3.1) — the lower bound of the damping::

    ζ₁ = 2k √(ν / 2ω₁) · [ l w / 2 + l (sinh 2kh / 2k − h) + w sinh 2kh / 2k ] / (l w sinh 2kh)

k = π / w, l the breadth of the tank (perpendicular to the motion). For the
paper's tank (w = 0.5 m, h = 0.4 m, l = 0.05 m) ζ₁ = 5.57 × 10⁻³.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .filenames import find_response, find_series, series_freqs
from .physics import natural_frequency

NU_WATER = 1.0e-6          # m²/s, water at room temperature
G = 9.81


# =========================================================================
# theory
# =========================================================================
def participating_mass(width_mm: float, depth_mm: float, n: int = 1) -> float:
    """c_n = m_n / m of mode n (odd modes; eq. 4.2 of the paper)."""
    m = 2 * n - 1
    r = depth_mm / width_mm
    return 8 * math.tanh(m * math.pi * r) / (m**3 * math.pi**3 * r)


def keulegan(width_mm: float, depth_mm: float, breadth_mm: float, nu: float = NU_WATER) -> tuple[float, float]:
    """(ζ₁, δ₁ [1/s]) of the first mode from laminar boundary layers (Keulegan 1959)."""
    w, h, b = width_mm / 1000, depth_mm / 1000, breadth_mm / 1000
    k = math.pi / w
    omega = math.sqrt(G * k * math.tanh(k * h))
    s = math.sinh(2 * k * h)
    walls = b * w / 2 + b * (s / (2 * k) - h) + w * s / (2 * k)
    zeta = 2 * k * math.sqrt(nu / (2 * omega)) * walls / (b * w * s)
    return zeta, zeta * omega


# =========================================================================
# free decay
# =========================================================================
@dataclass
class DecayFit:
    code: str
    omega_drive: float = math.nan          # Ω of the forcing before the stop (NaN: unknown)
    omega1: float = math.nan               # rad/s
    t_off: float = math.nan                # s, motor stop (time of the video)
    t: np.ndarray = field(default_factory=lambda: np.empty(0))     # s since t_off
    x: np.ndarray = field(default_factory=lambda: np.empty(0))     # CM (mm), centred
    t_env: np.ndarray = field(default_factory=lambda: np.empty(0))  # peaks (+) and troughs (−), s since t_off
    a_env: np.ndarray = field(default_factory=lambda: np.empty(0))  # signed amplitude (mm)
    used: np.ndarray = field(default_factory=lambda: np.empty(0, bool))
    delta: float = math.nan                # 1/s, peaks and troughs together
    C: float = math.nan                    # mm
    r2: float = math.nan
    err_delta: float = math.nan            # standard error of the slope
    delta_pos: float = math.nan
    C_pos: float = math.nan
    delta_neg: float = math.nan
    C_neg: float = math.nan
    f_peak: float = math.nan               # Hz, peak of the spectrum of the decay
    spectrum: tuple = ()                   # (f [Hz], power)
    note: str = ""

    @property
    def gamma(self) -> float:
        return self.delta / self.omega1 if self.omega1 else math.nan

    @property
    def ok(self) -> bool:
        return math.isfinite(self.delta)


def detect_motor_off(t: np.ndarray, tank: np.ndarray, frac: float = 0.10, window_s: float = 1.0,
                     still_mm: float = 0.5, min_motion_s: float = 2.0) -> float:
    """Time when the tank stops: its moving peak-to-peak drops below ``frac``
    of the maximum and stays there. Only motion that lasts ``min_motion_s``
    counts: a jump of the dot tracking for a few frames (e.g. at the end of
    the recording) is not the motor. A tank that never moves (peak-to-peak
    below ``still_mm``: the video starts after the stop) gives the first
    time. NaN without a usable tank series, or when it moves until the end."""
    t, tank = np.asarray(t, float), np.asarray(tank, float)
    ok = np.isfinite(t) & np.isfinite(tank)
    if ok.sum() < 10:
        return math.nan
    t, tank = t[ok], tank[ok]
    fps = 1 / np.median(np.diff(t))
    n = max(3, int(round(window_s * fps)))
    from numpy.lib.stride_tricks import sliding_window_view
    if tank.size <= n:
        return float(t[0])
    win = sliding_window_view(tank, n)
    p2p = win.max(axis=1) - win.min(axis=1)
    if p2p.max() < still_mm:
        return float(t[0])
    moving = p2p >= frac * p2p.max()
    # runs of moving windows; the motor is the last run that lasts long enough
    d = np.diff(np.concatenate([[0], moving.astype(np.int8), [0]]))
    starts, ends = np.flatnonzero(d == 1), np.flatnonzero(d == -1)        # [start, end) of each run
    long_runs = [(a, b) for a, b in zip(starts, ends) if (b - a) / fps >= min_motion_s]
    if not long_runs:
        return float(t[0])                            # only short blips: no driven motion in this video
    last = long_runs[-1][1] - 1                       # the last window of the driven motion
    if last + 1 >= p2p.size:
        return math.nan                               # moving until the end: no stop in this video
    return float(t[min(last + n, t.size - 1)])


def _line_fit(t, y):
    A = np.column_stack([np.ones_like(t), t])
    coef, res, *_ = np.linalg.lstsq(A, y, rcond=None)
    pred = A @ coef
    ss_res = float(np.sum((y - pred) ** 2))
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else math.nan
    n = t.size
    se = math.sqrt(ss_res / (n - 2) / np.sum((t - t.mean()) ** 2)) if n > 2 else math.nan
    return coef[0], coef[1], r2, se


def fit_decay(code: str, t: np.ndarray, x: np.ndarray, tank: np.ndarray | None = None, *,
              omega1: float = math.nan, t_off: float | None = None, transient_s: float = 2.0,
              min_amp_mm: float = 0.3, prominence_mm: float = 0.3, omega_drive: float = math.nan) -> DecayFit:
    """Exponential envelope of the CM after the motor stop (see the module docstring).

    ``t``: s; ``x``: CM (mm); ``tank``: tank position (mm) to find the stop
    (or give ``t_off``). Peaks below ``min_amp_mm`` (noise) and those in the
    first ``transient_s`` after the stop are left out of the fit.
    """
    from scipy.signal import find_peaks

    out = DecayFit(code, omega_drive=omega_drive, omega1=omega1)
    t, x = np.asarray(t, float), np.asarray(x, float)
    ok = np.isfinite(t) & np.isfinite(x)
    if ok.sum() < 20:
        out.note = "no CM series"
        return out
    if t_off is None:
        t_off = detect_motor_off(t, tank) if tank is not None else math.nan
        if not math.isfinite(t_off):
            if tank is not None and np.isfinite(tank).sum() > 10:
                out.note = "the tank moves until the end: no free decay in this video"
                return out
            t_off = float(t[ok][0])
            out.note = "no tank series: the decay is taken from the first frame"
    out.t_off = float(t_off)
    m = ok & (t >= t_off)
    td, xd = t[m] - t_off, x[m]
    if td.size < 20:
        out.note = "too few frames after the motor stop"
        return out
    tail = xd[td >= 0.8 * td[-1]]
    xd = xd - (np.median(tail) if tail.size > 10 else 0.0)        # centre on the rest position
    out.t, out.x = td, xd

    fps = 1 / np.median(np.diff(td))
    k = max(1, int(round(0.1 * fps)))
    xs = np.convolve(xd, np.ones(k) / k, mode="same")              # light smoothing (0.1 s)
    p, _ = find_peaks(xs, prominence=prominence_mm)
    q, _ = find_peaks(-xs, prominence=prominence_mm)
    te = np.concatenate([td[p], td[q]])
    ae = np.concatenate([xs[p], xs[q]])
    order = np.argsort(te)
    out.t_env, out.a_env = te[order], ae[order]
    out.used = (out.t_env > transient_s) & (np.abs(out.a_env) >= min_amp_mm)
    use = out.used
    if use.sum() < 5:
        out.note = f"only {int(use.sum())} peaks above {min_amp_mm:g} mm after the transient: no fit"
        return out
    a, b, out.r2, out.err_delta = _line_fit(out.t_env[use], np.log(np.abs(out.a_env[use])))
    out.delta, out.C = -b, math.exp(a)
    for sign, attr in ((1, "pos"), (-1, "neg")):
        s = use & (np.sign(out.a_env) == sign)
        if s.sum() >= 4:
            a, b, *_ = _line_fit(out.t_env[s], np.log(np.abs(out.a_env[s])))
            setattr(out, f"delta_{attr}", -b)
            setattr(out, f"C_{attr}", math.exp(a))

    # spectrum of the decay (after the transient), Hann window, zero-padded
    s = xd[td > transient_s]
    if s.size > 32:
        nfft = 1 << int(math.ceil(math.log2(s.size * 8)))
        P = np.abs(np.fft.rfft((s - s.mean()) * np.hanning(s.size), nfft)) ** 2
        f = np.fft.rfftfreq(nfft, 1 / fps)
        out.spectrum = (f, P / P.max() if P.max() > 0 else P)
        out.f_peak = float(f[1 + int(np.argmax(P[1:]))])
    return out


# =========================================================================
# effective damping of the forced runs
# =========================================================================
@dataclass
class EffectivePoint:
    code: str
    omega: float               # Ω = f / f1
    gamma: float
    err_gamma: float
    delta: float               # 1/s
    err_delta: float
    x_hat_pct: float           # CM amplitude, % of w
    phase_deg: float           # Δφ (negative = lag)
    a_pct: float               # tank amplitude, % of w


def tank_amplitude_mm(t: np.ndarray, tank: np.ndarray, f_hz: float) -> float:
    """Amplitude of the tank motion at the forcing frequency (least squares)."""
    ok = np.isfinite(t) & np.isfinite(tank)
    if ok.sum() < 20 or not (f_hz > 0):
        return math.nan
    t, y = t[ok], tank[ok] - np.mean(tank[ok])
    w = 2 * math.pi * f_hz
    (a, b), *_ = np.linalg.lstsq(np.column_stack([np.cos(w * t), np.sin(w * t)]), y, rcond=None)
    return float(math.hypot(a, b))


def load_series(folder, code: str) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
    """(t [s], CM x [mm], tank [mm] or None) of one video, slosh or MATLAB names."""
    folder = Path(folder)
    p = find_series(folder, "result", code)
    if p is not None and p.suffix == ".npz":
        d = np.load(p)
        if "time" in d and "cm_x" in d:
            return d["time"], d["cm_x"], (d["tank_mm"] if "tank_mm" in d else None)
    pc = find_series(folder, "cm_x", code)
    if pc is None:
        raise FileNotFoundError(f"no CM series of {code} in {folder}")
    c = np.loadtxt(pc, ndmin=2)
    t, x = c[:, 0], c[:, 1]
    tank = None
    pt = find_series(folder, "tank", code)
    if pt is not None:
        a = np.loadtxt(pt, ndmin=2)
        col = a[:, -1]
        if col.size == t.size:
            tank = col
    return t, x, tank


def effective_damping(folder, width_mm: float, depth_mm: float, a_pct: float | None = None) -> list[EffectivePoint]:
    """γ_eff of every forced run of a result folder (response_phase + response_cm_x
    + the tank series for the forcing amplitude; ``a_pct`` overrides it)."""
    folder = Path(folder)
    pp, px = find_response(folder, "phase"), find_response(folder, "cm_x")
    if pp is None or px is None:
        return []
    ph = np.loadtxt(pp, ndmin=2)
    xh = np.loadtxt(px, ndmin=2)
    f1, omega1 = natural_frequency(width_mm, depth_mm)
    c1 = participating_mass(width_mm, depth_mm)
    xmap = {round(float(r[0]), 4): r for r in xh}
    out = []
    for r in ph:
        om = float(r[0])
        row = xmap.get(round(om, 4))
        if row is None:
            continue
        code = f"{int(round(om * 1000)):04d}"
        dphi, err_phi = float(r[1]), float(r[2]) if r.size > 2 else math.nan
        X, err_X = float(row[1]), float(row[2]) if row.size > 2 else math.nan
        A = a_pct
        if A is None:
            try:
                t, _x, tank = load_series(folder, code)
                A = tank_amplitude_mm(t, tank, om * f1) / width_mm * 100 if tank is not None else math.nan
            except (OSError, ValueError):
                A = math.nan
        phi = math.radians(-dphi)
        if not (X > 0 and math.isfinite(A)):
            continue
        g = c1 * om * (A / X) * math.sin(phi) / 2
        parts = []                                  # relative error: phase and amplitude (when given)
        if math.isfinite(err_phi) and math.sin(phi):
            parts.append(abs(math.cos(phi) / math.sin(phi)) * math.radians(err_phi))
        if math.isfinite(err_X):
            parts.append(err_X / X)
        rel = math.hypot(*parts) if parts else math.nan   # no error columns (older files): unknown
        out.append(EffectivePoint(code, om, g, abs(g) * rel, g * omega1, abs(g) * rel * omega1, X, dphi, A))
    return out


def decay_codes(folder) -> list[str]:
    """Codes of the decay videos (``…d``) that have a CM series in ``folder``."""
    try:
        return [c for c in series_freqs(folder, "cm_x", include_decay=True) if c.endswith("d")]
    except OSError:
        return []


def omega_of_code(code: str) -> float:
    """'1000d' -> 1.000 (the forcing before the stop)."""
    digits = code.rstrip("dD")
    return int(digits) / 1000 if digits.isdigit() else math.nan


# =========================================================================
# processing a decay video
# =========================================================================
def process_decay_video(cfg, cal, video: Path, code: str, log=print, progress=None):
    """CM and tank series of a free-decay video, over its whole length, saved
    in the data folder as ``cm_x_<code>.dat``, ``tank_<code>.dat``,
    ``result_<code>.npz`` (no response curve is touched). Returns the
    VideoResult."""
    import copy

    from .config import Run
    from .pipeline import analyze_video, save_video_result
    from .video import VideoSource
    with VideoSource(video, "opencv") as vs:
        duration = vs.n_frames / vs.fps
    c = copy.deepcopy(cfg)
    c.save_eta = False
    c.analysis_x_hat = True              # the damping is measured on the horizontal CM, whatever [analysis] says
    run = Run(code, 0.0, duration, Path(video))
    r = analyze_video(c, cal, run, log=log, progress=progress)
    save_video_result(c, r)
    return r


def save_tables(folder, decays: list[DecayFit], points: list[EffectivePoint]) -> list[Path]:
    """``damping_decay.dat`` (code Ω δ err C R² γ δ+ δ− f_peak) and
    ``damping_effective.dat`` (Ω γ err δ err X̂ Δφ A) in ``folder``."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    if decays:
        p = folder / "damping_decay.dat"
        rows = [[omega_of_code(d.code), d.delta, d.err_delta, d.C, d.r2, d.gamma, d.delta_pos, d.delta_neg,
                 d.f_peak, d.t_off] for d in decays if d.ok]
        np.savetxt(p, np.array(rows, float).reshape(-1, 10), fmt="%.7e",
                   header="Omega delta_1/s err_delta C_mm R2 gamma delta_peaks delta_troughs f_peak_Hz t_off_s")
        out.append(p)
    if points:
        p = folder / "damping_effective.dat"
        np.savetxt(p, np.array([[q.omega, q.gamma, q.err_gamma, q.delta, q.err_delta, q.x_hat_pct, q.phase_deg,
                                 q.a_pct] for q in points], float), fmt="%.7e",
                   header="Omega gamma_eff err_gamma delta_eff_1/s err_delta X_hat_pct dphi_deg A_pct")
        out.append(p)
    return out
