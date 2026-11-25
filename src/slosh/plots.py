"""V12 figures (the ``plot_*.m`` functions) with Matplotlib.

Every function reproduces the MATLAB figure of the same purpose (colours,
labels, limits) and can be called on its own with any arrays — for example
from the ``.dat``/``.npz`` files already saved, without reprocessing video.

Per video (one frequency):
    plot_amp_left_right   F2     left/right amplitude × time
    plot_crests_troughs   F3     crests and troughs ζ/w (%) × time
    plot_cm_x             F5     horizontal CM × time
    plot_cm_y             F5-Y   vertical CM × time
    plot_tank             F_tk   tank position × time
    plot_hysteresis       F8     CM × tank position

Response curves (all frequencies), with optional error bars:
    plot_surface_response F4     crests and troughs ζ/w (%) × Ω
    plot_phase_response   F9     CM–tank phase lag × Ω
    plot_cm_x_response    F10    X̂ (%) × Ω
    plot_cm_y_response    F10-Y  Ŷ (%) × Ω

Figures are built with ``matplotlib.figure.Figure`` (no ``pyplot``): no window
opens, figures do not pile up in memory and there is no clash with the
frame-by-frame display window.
"""

from __future__ import annotations

import functools
from pathlib import Path

import matplotlib as mpl
import numpy as np
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MultipleLocator

from .filenames import find_response, find_series

# Same PNG size as MATLAB saveas (560×420 px figure at 150 dpi = 875×656 px)
FIGSIZE = (560 / 96, 420 / 96)
DPI = 150

# MATLAB one-letter colours
B, R, G, M, K = (0, 0, 1), (1, 0, 0), (0, 1, 0), (1, 0, 1), (0, 0, 0)

# Default MATLAB axes appearance
MATLAB_STYLE = {
    # Arial (≈ MATLAB's Helvetica) with DejaVu Sans as fallback for ζ, Ω, ₁, X̂.
    # Do not list missing fonts: Matplotlib warns for every text.
    "font.family": ["Arial", "DejaVu Sans"],
    "font.size": 10,
    "axes.titlesize": 11,
    "axes.titleweight": "bold",
    "axes.labelsize": 11,
    "axes.linewidth": 0.5,
    "axes.edgecolor": (0.15, 0.15, 0.15),
    "axes.autolimit_mode": "round_numbers",  # limits aligned to ticks (e.g. 50–80, −20–40)
    "axes.xmargin": 0,
    "axes.ymargin": 0,
    "axes.unicode_minus": False,
    "grid.color": (0.15, 0.15, 0.15),
    "grid.alpha": 0.15,
    "grid.linewidth": 0.5,
    "xtick.direction": "in",
    "ytick.direction": "in",
    "xtick.top": True,       # box on: mirrored ticks
    "ytick.right": True,
    "xtick.color": (0.15, 0.15, 0.15),
    "ytick.color": (0.15, 0.15, 0.15),
    "legend.loc": "upper right",   # 'northeast', the MATLAB default
    "legend.fancybox": False,
    "legend.edgecolor": (0.15, 0.15, 0.15),
    "legend.framealpha": 1.0,
    "lines.linewidth": 0.5,
}

FREQ_LABEL = "Dimensionless frequency  Ω = f / f₁"


def _matlab_style(func):
    """Creates AND saves the figure inside the style (some settings only apply when drawing)."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        with mpl.rc_context(MATLAB_STYLE):
            return func(*args, **kwargs)

    return wrapper


# =========================================================================
# helpers
# =========================================================================
def _matlab_number(v, _pos=None) -> str:
    """Tick label like MATLAB: no trailing zeros (0.9, 1, −20)."""
    s = f"{v:.6g}"
    return "0" if s in ("-0", "-0.0") else s


def _fig(nrows: int = 1):
    fig = Figure(figsize=FIGSIZE, dpi=DPI)
    axes = [fig.add_subplot(nrows, 1, i + 1) for i in range(nrows)]
    for ax in axes:
        ax.xaxis.set_major_formatter(FuncFormatter(_matlab_number))
        ax.yaxis.set_major_formatter(FuncFormatter(_matlab_number))
    return fig, axes


def figure_name(base: str, prefix: str = "", freq: str = "") -> str:
    """``figure_name("cm_x", "064", "0960")`` -> ``cm_x_064_0960.png`` (empty parts skipped)."""
    return "_".join(p for p in (base, prefix, freq) if p) + ".png"


def _save(fig: Figure, folder, name: str) -> Path | None:
    if folder is None:
        return None
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    fig.tight_layout()
    fig.savefig(path)
    return path


def _time_axis(ax):
    """Ticks every 10 s, like ``xticks(0:10:max(tempo))`` in MATLAB."""
    ax.xaxis.set_major_locator(MultipleLocator(10))
    ax.set_xlabel("Time (s)")


def _arr(x):
    return None if x is None else np.asarray(x, dtype=float).ravel()


def _with_error(ax, x, y, err, fmt, color, **kw):
    """errorbar when there is an error, plain plot otherwise — like the plot_curva_*.m functions."""
    if err is not None and np.any(np.isfinite(err)):
        e = np.where(np.isfinite(err), err, 0.0)  # NaN = no bar
        return ax.errorbar(x, y, yerr=e, fmt=fmt, color=color, capsize=3, elinewidth=1.2, **kw)
    return ax.plot(x, y, fmt, color=color, **kw)


# =========================================================================
# per video
# =========================================================================
@_matlab_style
def plot_amp_left_right(time, amp_left, amp_right, folder=None, freq="", prefix="") -> Figure:
    """F2 — left/right amplitude vs time (``amp_left_right[_<prefix>]_<f>.png``)."""
    fig, (a1, a2) = _fig(2)
    a1.plot(time, amp_left, color=B)
    a1.set_ylabel("Amplitude (mm)"); a1.set_title("Left amplitude"); a1.grid(True)
    _time_axis(a1)
    a2.plot(time, amp_right, color=R)
    a2.set_ylabel("Amplitude (mm)"); a2.set_title("Right amplitude"); a2.grid(True)
    _time_axis(a2)
    _save(fig, folder, figure_name("amp_left_right", prefix, freq))
    return fig


@_matlab_style
def plot_crests_troughs(time, crests_pct, troughs_pct, folder=None, freq="", prefix="") -> Figure:
    """F3 — crests and troughs ζ/w (%) vs time (``crests_troughs[_<prefix>]_<f>.png``)."""
    fig, (ax,) = _fig()
    ax.plot(time, crests_pct, color=R, lw=1.2, label="Crests")
    ax.plot(time, troughs_pct, color=B, lw=1.2, label="Troughs")
    ax.axhline(0, color=K, ls="--", lw=0.8)
    _time_axis(ax)
    ax.set_ylabel("ζ/w (%)")
    ax.set_title(f"ζ/w — Crests and troughs | Freq: {freq}")
    ax.legend(); ax.grid(True)
    _save(fig, folder, figure_name("crests_troughs", prefix, freq))
    return fig


@_matlab_style
def plot_cm_x(time, cm_x, folder=None, freq="", prefix="") -> Figure:
    """F5 — horizontal CM, DC removed (``cm_x[_<prefix>]_<f>.png``)."""
    fig, (ax,) = _fig()
    ax.plot(time, cm_x, color=B, lw=1)
    _time_axis(ax)
    ax.set_ylabel("CM displacement (mm)")
    ax.set_title(f"CM oscillation (DC removed) | Freq: {freq}")
    ax.grid(True)
    _save(fig, folder, figure_name("cm_x", prefix, freq))
    return fig


@_matlab_style
def plot_cm_y(time, cm_y, folder=None, freq="", prefix="") -> Figure:
    """F5-Y — vertical CM, DC removed; + = above rest (``cm_y[_<prefix>]_<f>.png``)."""
    fig, (ax,) = _fig()
    ax.plot(time, cm_y, color=M, lw=1)
    _time_axis(ax)
    ax.set_ylabel("Vertical CM displacement (mm)")
    ax.set_title(f"Vertical CM oscillation (DC removed) | Freq: {freq}")
    ax.grid(True)
    _save(fig, folder, figure_name("cm_y", prefix, freq))
    return fig


@_matlab_style
def plot_tank(time, tank_mm, folder=None, freq="", prefix="") -> Figure:
    """F_tank — tank motion (``tank[_<prefix>]_<f>.png``)."""
    fig, (ax,) = _fig()
    ax.plot(time, tank_mm, color=K, lw=1.5)
    _time_axis(ax)
    ax.set_ylabel("Displacement (mm)")
    ax.set_title("Tank motion (forcing)")
    ax.grid(True)
    _save(fig, folder, figure_name("tank", prefix, freq))
    return fig


@_matlab_style
def plot_hysteresis(tank_mm, cm_x, folder=None, freq="", prefix="") -> Figure:
    """F8 — CM × tank loop, equal axis scales (``hysteresis[_<prefix>]_<f>.png``)."""
    fig, (ax,) = _fig()
    ax.plot(tank_mm, cm_x, color=B, lw=1.5)
    ax.set_xlabel("Tank position (mm)")
    ax.set_ylabel("CM position (mm)")
    ax.set_title(f"Hysteresis loop — Freq: {freq}")
    ax.grid(True)
    ax.set_aspect("equal", adjustable="datalim")  # axis equal
    _save(fig, folder, figure_name("hysteresis", prefix, freq))
    return fig


# =========================================================================
# response curves (x axis = Ω)
# =========================================================================
@_matlab_style
def plot_surface_response(omega, crest_pct, trough_pct, f1_hz, folder=None,
                          err_crest=None, err_trough=None) -> Figure:
    """F4 — crests and troughs ζ/w (%) × Ω (``response_surface.png``)."""
    om, cr, tr = _arr(omega), _arr(crest_pct), _arr(trough_pct)
    ec, et = _arr(err_crest), _arr(err_trough)
    fig, (ax,) = _fig()
    _with_error(ax, om, cr, ec, "-^", G, lw=1.5, mfc=G, ms=6, label="Crests")
    _with_error(ax, om, tr, et, "-v", M, lw=1.5, mfc=M, ms=6, label="Troughs")
    ax.set_xlabel(FREQ_LABEL)
    ax.set_ylabel("Amplitude  ζ/w  (%)")
    ax.set_title(f"Free-surface response curve  [f₁ = {f1_hz:.3f} Hz]")
    ax.legend(loc="upper left"); ax.grid(True)
    if np.any(np.isfinite(om)):
        ax.set_xlim(np.nanmin(om) * 0.98, np.nanmax(om) * 1.02)
    # the top includes the error bar (NaN error counts as 0), as in MATLAB
    upper = [cr + (np.nan_to_num(ec) if ec is not None else 0),
             tr + (np.nan_to_num(et) if et is not None else 0)]
    allv = np.concatenate(upper)
    top = np.nanmax(allv) if np.any(np.isfinite(allv)) else 1.0
    ax.set_ylim(0, top * 1.15 + 1)
    _save(fig, folder, "response_surface.png")
    return fig


@_matlab_style
def plot_phase_response(omega, phase_deg, folder=None, err_phase=None) -> Figure:
    """F9 — CM–tank phase lag × Ω (``response_phase.png``).

    Expected: ≈0° for Ω≪1, −90° at resonance, ≈−180° for Ω≫1.
    """
    om, ph, ep = _arr(omega), _arr(phase_deg), _arr(err_phase)
    fig, (ax,) = _fig()
    _with_error(ax, om, ph, ep, "-o", R, lw=1.5, mfc=R, ms=4)
    for y, txt in ((0, "0°"), (-90, "−90°"), (-180, "−180°")):
        ax.axhline(y, color=K, ls="--", lw=0.5)
        ax.annotate(txt, (0.01, y), xycoords=("axes fraction", "data"),
                    xytext=(0, 2), textcoords="offset points", va="bottom", fontsize=9)
    ax.set_xlabel(FREQ_LABEL)
    ax.set_ylabel("Phase lag (deg)")
    ax.set_title("Phase diagram: CM lag relative to the tank")
    ax.grid(True); ax.set_ylim(-200, 20)
    ax.yaxis.set_major_locator(MultipleLocator(20))  # ticks −200, −180, …, 20 as in MATLAB
    _save(fig, folder, "response_phase.png")
    return fig


@_matlab_style
def plot_cm_x_response(omega, x_hat_pct, f1_hz, folder=None, err=None) -> Figure:
    """F10 — X̂ (%) = CM semi-amplitude / tank width (``response_cm_x.png``)."""
    fig, (ax,) = _fig()
    _with_error(ax, _arr(omega), _arr(x_hat_pct), _arr(err), "o", B, lw=1.5, mfc=B, ms=6)
    ax.set_xlabel(FREQ_LABEL)
    ax.set_ylabel(r"Amplitude  $\hat{X}$  (%)")
    ax.set_title(f"CM oscillation — X̂ (%)  [f₁ = {f1_hz:.3f} Hz]")
    ax.grid(True)
    _save(fig, folder, "response_cm_x.png")
    return fig


@_matlab_style
def plot_cm_y_response(omega, y_hat_pct, f1_hz, folder=None, err=None) -> Figure:
    """F10-Y — Ŷ (%) = vertical CM semi-amplitude / water depth (``response_cm_y.png``)."""
    fig, (ax,) = _fig()
    _with_error(ax, _arr(omega), _arr(y_hat_pct), _arr(err), "o", M, lw=1.5, mfc=M, ms=6)
    ax.set_xlabel(FREQ_LABEL)
    ax.set_ylabel(r"Amplitude  $\hat{Y}$  (%)")
    ax.set_title(f"Vertical CM oscillation — Ŷ (%)  [f₁ = {f1_hz:.3f} Hz]")
    ax.grid(True)
    _save(fig, folder, "response_cm_y.png")
    return fig


# =========================================================================
# sets of figures (used by the pipeline and by `slosh plot`)
# =========================================================================
def video_figures(folder, freq, time, cm_x, cm_y, tank_mm, amp_left, amp_right,
                  crest_series_pct, trough_series_pct, prefix="") -> None:
    """The 6 per-video figures of BLOCK 4.9 of V12."""
    plot_amp_left_right(time, amp_left, amp_right, folder, freq, prefix)
    plot_crests_troughs(time, crest_series_pct, trough_series_pct, folder, freq, prefix)
    plot_cm_x(time, cm_x, folder, freq, prefix)
    plot_cm_y(time, cm_y, folder, freq, prefix)
    plot_tank(time, tank_mm, folder, freq, prefix)
    plot_hysteresis(tank_mm, cm_x, folder, freq, prefix)


def response_figures(folder, f1_hz, omega, crest_pct, trough_pct, phase_deg, x_hat_pct, y_hat_pct,
                     err_crest=None, err_trough=None, err_phase=None, err_x=None, err_y=None) -> None:
    """The 4 response curves (F4, F9, F10, F10-Y), sorted by Ω.

    A curve whose data is missing (``None`` or all NaN) is skipped.
    """
    om = _arr(omega)
    o = np.argsort(om)
    s = lambda v: None if v is None else _arr(v)[o]  # noqa: E731

    def has(v):
        return v is not None and np.any(np.isfinite(_arr(v)))

    if has(crest_pct) or has(trough_pct):
        nan = np.full(om.size, np.nan)
        plot_surface_response(om[o], s(crest_pct if crest_pct is not None else nan),
                              s(trough_pct if trough_pct is not None else nan),
                              f1_hz, folder, s(err_crest), s(err_trough))
    if has(phase_deg):
        plot_phase_response(om[o], s(phase_deg), folder, s(err_phase))
    if has(x_hat_pct):
        plot_cm_x_response(om[o], s(x_hat_pct), f1_hz, folder, s(err_x))
    if has(y_hat_pct):
        plot_cm_y_response(om[o], s(y_hat_pct), f1_hz, folder, s(err_y))


def _read_dat(path: Path | None):
    if path is None:
        return None
    # ndmin=2: a one-row file (a single frequency) stays one row, a
    # one-column file stays one column
    return np.loadtxt(path, ndmin=2)


def video_figures_from_files(data_folder, figures_folder, freq, prefix="") -> bool:
    """Redraws the 6 figures of one video from the per-frequency ``.dat`` files.

    Accepts current slosh names and legacy MATLAB names. Returns False when
    the horizontal-CM series for ``freq`` does not exist.
    """
    cm = _read_dat(find_series(data_folder, "cm_x", freq))
    if cm is None:
        return False
    time = cm[:, 0]
    n = time.size
    nan = np.full(n, np.nan)

    def series(kind, c):
        A = _read_dat(find_series(data_folder, kind, freq))
        if A is None or A.shape[1] <= c:
            return nan
        v = A[:n, c]
        return np.concatenate([v, np.full(n - v.size, np.nan)]) if v.size < n else v

    video_figures(
        figures_folder, freq, time, cm[:, 1],
        cm_y=series("cm_y", 1),
        tank_mm=series("tank", 0),
        amp_left=series("amp_left_right", 1),
        amp_right=series("amp_left_right", 2),
        crest_series_pct=series("crests_troughs", 1),
        trough_series_pct=series("crests_troughs", 2),
        prefix=prefix,
    )
    return True


def _col(A, c):
    return A[:, c] if A is not None and A.shape[1] > c else None


def response_figures_from_files(data_folder, figures_folder, f1_hz) -> bool:
    """Redraws the 4 response curves from the response ``.dat`` files.

    Accepts current slosh names and legacy MATLAB names (with or without
    error columns). Returns False when the phase file does not exist.
    """
    phase = _read_dat(find_response(data_folder, "phase"))
    if phase is None:
        return False
    cm = _read_dat(find_response(data_folder, "cm_x"))
    cmy = _read_dat(find_response(data_folder, "cm_y"))
    surf = _read_dat(find_response(data_folder, "surface"))

    om = phase[:, 0]

    def align(A, c):  # values of A in the same Ω order as the phase file
        v = _col(A, c)
        if v is None:
            return None
        out = np.full(om.size, np.nan)
        for i, w in enumerate(om):
            j = np.flatnonzero(np.isclose(A[:, 0], w))
            if j.size:
                out[i] = v[j[0]]
        return out

    response_figures(
        figures_folder, f1_hz, om,
        crest_pct=align(surf, 1), trough_pct=align(surf, 2),
        phase_deg=phase[:, 1], x_hat_pct=align(cm, 1), y_hat_pct=align(cmy, 1),
        err_crest=align(surf, 4), err_trough=align(surf, 5), err_phase=_col(phase, 2),
        err_x=align(cm, 2), err_y=align(cmy, 2),
    )
    return True
