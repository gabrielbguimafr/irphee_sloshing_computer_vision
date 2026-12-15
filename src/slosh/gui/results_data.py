"""Data side of the Results page (no Qt: tested on its own).

- :class:`ResultSet`: one loaded source — a result folder (all its ``.dat``)
  or a single file. Current slosh names and legacy MATLAB names are both
  recognised (``slosh.filenames``); other ``.dat`` files are kept as "other"
  and can be plotted column by column.
- A table from elsewhere (``.dat``, ``.txt``, ``.csv``, ``.xlsx``: a paper,
  MATLAB, a spreadsheet; see :mod:`slosh.gui.tables`) is a set of its own
  whose curves (columns x / y / error, chosen in the interface) go on one
  plot: the plot of the tables, or a response curve / time series of slosh
  to compare with.
- :data:`VIEWS`: the plots the page offers (response curves × Ω, time series,
  other files).
- :func:`build_curves`: the curves of one view for several sets at once
  (overlay), with legend labels and styles.
- :func:`find_peaks_auto`: maxima/minima of an oscillating series, one per
  cycle, without knowing the forcing frequency.

Files are read lazily (only when a view needs them) and cached by
modification time, so a folder with the large η profiles opens instantly.
"""

from __future__ import annotations

from ..i18n import tr, trn

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..filenames import classify_name, find_response, find_series
from ..matlab_compat import findpeaks
from .tables import Table, TablePlot, curve_data, guess_curves, read_table

# colours that read well on the light and on the dark theme
PALETTE = ["#3d8fd9", "#e5534b", "#57ab5a", "#c69026", "#b083f0", "#39c5cf",
           "#e0823d", "#d85fa8", "#8b949e", "#2f9e72"]

_FREQ_CODE = re.compile(r"^\d{4}d?$")


# =========================================================================
# views
# =========================================================================
@dataclass(frozen=True)
class Sub:
    """One curve of a view inside one file: column of y (and of its error)."""
    col: int
    err_col: int | None = None
    name: str = ""          # "crests", "left"… (empty when the view has one curve)
    marker: str = "o"


@dataclass(frozen=True)
class View:
    key: str
    group: str              # "response" | "series" | "other"
    kind: str               # response/series kind (filenames.py); "" for other
    title: str
    xlabel: str
    ylabel: str
    y_short: str            # name used in the hover box
    unit: str
    subs: tuple[Sub, ...] = (Sub(1),)


OMEGA = "Ω = f / f₁"
TIME = tr("Time (s)")
VIEWS: list[View] = [
    View("r_phase", "response", "phase", tr("Phase lag of the CM relative to the tank"), OMEGA,
         tr("Phase lag Δφ (deg)"), "Δφ", "°", (Sub(1, 2),)),
    View("r_cm_x", "response", "cm_x", tr("Horizontal CM amplitude  X̂"), OMEGA,
         tr("X̂ (% of tank width)"), "X̂", " %", (Sub(1, 2),)),
    View("r_cm_y", "response", "cm_y", tr("Vertical CM amplitude  Ŷ"), OMEGA,
         tr("Ŷ (% of water depth)"), "Ŷ", " %", (Sub(1, 2),)),
    View("r_surface", "response", "surface", tr("Free-surface crests and troughs"), OMEGA,
         "ζ / w (%)", "ζ/w", " %", (Sub(1, 4, tr("crests"), "^"), Sub(2, 5, tr("troughs"), "v"))),
    View("r_wave_height", "response", "wave_height", tr("Wave height"), OMEGA,
         tr("H (mm)"), "H", " mm", (Sub(1, None, "", "s"),)),
    View("r_crest_trough_mm", "response", "crest_trough_mm", tr("Crest and trough (mm)"), OMEGA,
         tr("ζ (mm)"), "ζ", " mm", (Sub(1, None, tr("crest"), "^"), Sub(2, None, tr("trough"), "v"))),
    View("r_mean_abs_cm_x", "response", "mean_abs_cm_x", tr("Mean |ΔX| of the CM"), OMEGA,
         tr("mean |ΔX| (mm)"), tr("mean |ΔX|"), " mm", (Sub(1, None, "", "D"),)),
    View("r_mean_abs_cm_y", "response", "mean_abs_cm_y", tr("Mean |ΔY| of the CM"), OMEGA,
         tr("mean |ΔY| (mm)"), tr("mean |ΔY|"), " mm", (Sub(1, None, "", "D"),)),
    View("r_angle", "response", "angle", tr("Rotation amplitude of the tank  θ̂"), OMEGA,
         tr("θ̂ (deg)"), "θ̂", "°", (Sub(1, 2, "", "o"),)),
    View("r_phase_angle", "response", "phase_angle", tr("Phase lag of the CM relative to the tank angle θ"), OMEGA,
         tr("Phase lag Δφ (deg)"), "Δφ", "°", (Sub(1, 2),)),
    View("s_cm_x", "series", "cm_x", tr("Horizontal CM (DC removed)"), TIME,
         tr("CM X (mm)"), tr("CM X"), " mm"),
    View("s_cm_y", "series", "cm_y", tr("Vertical CM (DC removed)"), TIME,
         tr("CM Y (mm)"), tr("CM Y"), " mm"),
    View("s_tank", "series", "tank", tr("Tank motion (forcing)"), TIME,
         tr("Tank position (mm)"), "tank", " mm", (Sub(0),)),
    View("s_angle", "series", "angle", tr("Tank angle θ (from the line of the dots)"), TIME,
         tr("θ (deg, counter-clockwise)"), "θ", "°"),
    View("s_amp_left_right", "series", "amp_left_right", tr("Amplitude at the walls"), TIME,
         tr("Amplitude (mm)"), "amplitude", " mm", (Sub(1, None, tr("left")), Sub(2, None, tr("right")))),
    View("s_crests_troughs", "series", "crests_troughs", tr("Crests and troughs"), TIME,
         "ζ / w (%)", "ζ/w", " %", (Sub(1, None, tr("crests")), Sub(2, None, tr("troughs")))),
    View("s_hysteresis", "series", "hysteresis", tr("Hysteresis loop: CM × tank"), tr("Tank position (mm)"),
         tr("CM X (mm)"), tr("CM X"), " mm"),
    View("s_eta", "series", "eta", tr("Free surface η(x, t) — space-time"), tr("Position ξ along the tank (mm)"),
         tr("Time (s)"), "ζ", " mm"),
    View("s_eta_profile", "series", "eta", tr("Free surface profile η(x) — one instant"), tr("Position x along the tank"),
         tr("η (mm)"), "η", " mm"),
    View("other", "other", "", tr("Tables and other files (.dat, .csv, .xlsx)"), "x", "y",
         "y", ""),
]
VIEW_BY_KEY = {v.key: v for v in VIEWS}
GROUP_NAMES = {"response": tr("Response curves (all frequencies)"), "series": tr("Time series (per frequency)"),
               "other": tr("Tables and other files")}
GROUP_BUTTONS = {"response": tr("Response curves"), "series": tr("Time series"), "other": tr("Tables")}
TABLE_MARKERS = ["o", "s", "^", "D", "v", "P", "X", "<", ">"]


# =========================================================================
# result sets
# =========================================================================
@dataclass
class ResultSet:
    label: str
    source: Path                                   # folder, or the single file
    response: dict[str, Path] = field(default_factory=dict)
    series: dict[tuple[str, str], Path] = field(default_factory=dict)   # (kind, freq) -> file
    other: dict[str, Path] = field(default_factory=dict)                # file name -> file
    tables: list[Table] = field(default_factory=list)                   # a table from elsewhere
    plots: list[TablePlot] = field(default_factory=list)                # … and how each is plotted
    color: str = PALETTE[0]
    visible: bool = True

    @property
    def is_table(self) -> bool:
        return bool(self.tables)

    def table_targets(self) -> set[str]:
        return {pl.target for pl in self.plots if pl.curves}

    @property
    def is_folder(self) -> bool:
        return self.source.is_dir()

    def freqs(self, kind: str) -> list[str]:
        if kind == "hysteresis":
            return sorted(f for (k, f) in self.series if k == "cm_x" and ("tank", f) in self.series)
        if kind == "eta":                 # the .dat profile, or the one inside result_<f>.npz
            return sorted({f for (k, f) in self.series if k in ("eta", "result")})
        return sorted(f for (k, f) in self.series if k == kind)

    def has_view(self, view: View) -> bool:
        if view.key in self.table_targets():
            return True
        if view.group == "response":
            return view.kind in self.response
        if view.group == "series":
            return bool(self.freqs(view.kind))
        return bool(self.other)

    def summary(self) -> str:
        if self.tables:
            n = sum(len(pl.curves) for pl in self.plots)
            where = sorted({VIEW_BY_KEY[pl.target].title for pl in self.plots if pl.curves
                            and pl.target in VIEW_BY_KEY})
            sheets = tr("{n} sheets, ").format(n=len(self.tables)) if len(self.tables) > 1 else ""
            curves = trn(n, "1 curve", "{n} curves")
            return (tr("table: {sheets}{curves}").format(sheets=sheets, curves=curves)
                    + (tr(" on {where}").format(where=", ".join(tr(w) for w in where)) if where else
                       tr(" (none chosen: right-click → Columns)")))
        n_f = len({f for (_k, f) in self.series})
        parts = []
        if self.response:
            parts.append(trn(len(self.response), "1 response file", "{n} response files"))
        if n_f:
            parts.append(trn(n_f, "series for 1 frequency", "series for {n} frequencies"))
        if self.other:
            parts.append(tr("{n} other .dat").format(n=len(self.other)))
        return ", ".join(parts) or tr("no recognised .dat file")


def default_label(path: Path) -> str:
    path = Path(path)
    if path.is_dir():
        return f"{path.parent.name}/{path.name}" if path.parent.name else path.name
    return path.name


def _add_file(rs: ResultSet, p: Path) -> None:
    c = classify_name(p.name)
    if c is None:
        rs.other[p.name] = p
        return
    role, kind, freq = c
    if role == "response":
        # current name wins over the legacy one when both exist
        best = find_response(p.parent, kind) if rs.is_folder else p
        rs.response[kind] = best or p
    else:
        best = find_series(p.parent, kind, freq) if rs.is_folder else p
        rs.series[(kind, freq)] = best or p


def scan_folder(folder: Path, label: str | None = None) -> ResultSet:
    """Every ``.dat`` of ``folder`` (not recursive)."""
    folder = Path(folder)
    rs = ResultSet(label or default_label(folder), folder)
    for p in sorted(folder.glob("*.dat")):
        if p.is_file():
            _add_file(rs, p)
    for p in sorted(folder.glob("*.npz")):          # result_<f>.npz: η(x, t) of the space-time plot
        c = classify_name(p.name)
        if p.is_file() and c is not None and c[1] == "result":
            _add_file(rs, p)
    return rs


def is_result_file(path: Path) -> bool:
    """A file slosh (or the MATLAB code) wrote: read by name, not as a table."""
    return Path(path).suffix.lower() == ".dat" and classify_name(Path(path).name) is not None


def load_table(path: Path, label: str | None = None) -> ResultSet:
    """A table from elsewhere as its own set, with a first guess of its curves
    (on the plot of the tables). Raises tables.TableError when it cannot be read."""
    path = Path(path)
    rs = ResultSet(label or path.stem, path)
    rs.tables = read_table(path)
    rs.plots = [TablePlot(guess_curves(t) if k == 0 else []) for k, t in enumerate(rs.tables)]
    return rs


def load_file(path: Path, label: str | None = None) -> ResultSet:
    """A single ``.dat`` file as its own set (so it can be overlaid with others)."""
    path = Path(path)
    rs = ResultSet(label or default_label(path), path)
    _add_file(rs, path)
    return rs


# =========================================================================
# reading (lazy, cached)
# =========================================================================
_CACHE: dict[Path, tuple[float, np.ndarray]] = {}


def read_dat(path: Path) -> np.ndarray:
    """2-D array of a ``.dat`` file (MATLAB ``-ascii`` or any whitespace table)."""
    path = Path(path)
    mtime = path.stat().st_mtime
    hit = _CACHE.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    a = np.loadtxt(path, ndmin=2)
    _CACHE[path] = (mtime, a)
    return a


def _col(a: np.ndarray, c: int | None) -> np.ndarray | None:
    if c is None or a.shape[1] <= c:
        return None
    return a[:, c]


def freq_label(freq: str) -> str:
    if freq.endswith("d"):
        return tr("{freq} (free decay)").format(freq=freq)
    try:
        return f"Ω {float(freq) / 1000:.3f}"
    except ValueError:
        return freq


# =========================================================================
# curves of a view
# =========================================================================
@dataclass
class Curve:
    x: np.ndarray
    y: np.ndarray
    err: np.ndarray | None
    label: str                # legend
    set_index: int
    item: str                 # frequency code, file name or ""
    sub: str
    file: Path
    marker: str = "o"
    color: str = ""
    linestyle: str = "-"
    table: bool = False       # from a table of elsewhere (styled by table_curves)


LINESTYLES = ["-", "--", ":", "-."]


def available_items(view: View, sets: list[ResultSet]) -> list[str]:
    """Frequencies (series views) or file names (other view) present in the visible sets."""
    found: set[str] = set()
    for rs in sets:
        if not rs.visible:
            continue
        if view.group == "series":
            found.update(rs.freqs(view.kind))
        elif view.group == "other":
            found.update(rs.other)
    return sorted(found)


def table_curves(view: View, sets: list[ResultSet]) -> list[Curve]:
    """The curves of the tables placed on ``view``, styled: the colour of their set
    (several curves of one table: the next colours), markers / lines as chosen."""
    out: list[Curve] = []
    for si, rs in enumerate(sets):
        if not rs.visible or not rs.tables:
            continue
        k = 0
        n_curves = sum(len(pl.curves) for pl in rs.plots if pl.target == view.key)
        for t, pl in zip(rs.tables, rs.plots):
            if pl.target != view.key:
                continue
            for spec in pl.curves:
                if not (0 <= spec.y < t.data.shape[1]) or spec.x >= t.data.shape[1]:
                    continue
                x, y, err = curve_data(t, spec, pl.x_scale, pl.y_scale)
                ycol = t.columns[spec.y]
                sub = ycol.split(":", 1)[1].strip() if ":" in ycol else ycol
                if spec.label:
                    label = spec.label
                elif n_curves > 1:
                    label = f"{rs.label} · {sub}" + (f" [{t.sheet}]" if len(rs.tables) > 1 else "")
                else:
                    label = rs.label
                color = rs.color if k == 0 else PALETTE[(PALETTE.index(rs.color) + k) % len(PALETTE)
                                                        if rs.color in PALETTE else k % len(PALETTE)]
                c = Curve(x, y, err, label, si, "", sub, rs.source, "", color, "-")
                c.table = True
                if pl.style in ("markers", "both"):
                    c.marker = TABLE_MARKERS[k % len(TABLE_MARKERS)]
                if pl.style == "markers":
                    c.linestyle = "none"
                out.append(c)
                k += 1
    return out


def build_curves(view: View, sets: list[ResultSet], items: list[str] | None = None,
                 errors: list[str] | None = None) -> list[Curve]:
    """Curves of ``view`` for the visible sets; ``items`` = frequencies/files to show.

    Problems (unreadable file…) are appended to ``errors`` instead of raised.
    """
    errors = errors if errors is not None else []
    raw: list[Curve] = []
    for si, rs in enumerate(sets):
        if not rs.visible or rs.is_table:
            continue
        try:
            raw += _curves_of_set(view, rs, si, items or [])
        except Exception as e:  # noqa: BLE001 — one bad file does not hide the others
            errors.append(f"{rs.label}: {e}")
    _style(raw, sets)
    return raw + table_curves(view, sets)


def _curves_of_set(view: View, rs: ResultSet, si: int, items: list[str]) -> list[Curve]:
    out: list[Curve] = []
    if view.group == "response":
        p = rs.response.get(view.kind)
        if p is None:
            return out
        a = read_dat(p)
        o = np.argsort(a[:, 0], kind="stable")
        a = a[o]
        for s in view.subs:
            y = _col(a, s.col)
            if y is not None:
                out.append(Curve(a[:, 0], y, _col(a, s.err_col), "", si, "", s.name, p, s.marker))
        return out

    if view.group == "series":
        if view.kind == "eta":            # an image, drawn by the page (results_eta), not curves
            return out
        for f in items:
            if view.kind == "hysteresis":
                pc, pt = rs.series.get(("cm_x", f)), rs.series.get(("tank", f))
                if pc is None or pt is None:
                    continue
                cm, tank = read_dat(pc), read_dat(pt)
                n = min(len(cm), len(tank))
                out.append(Curve(tank[:n, 0], cm[:n, 1], None, "", si, f, "", pc, ""))
                continue
            p = rs.series.get((view.kind, f))
            if p is None:
                continue
            a = read_dat(p)
            t = a[:, 0]
            if view.kind == "tank":
                t = _time_for(rs, f, len(a))      # the tank file has no time column
            for s in view.subs:
                y = _col(a, s.col)
                if y is not None:
                    out.append(Curve(t, y, None, "", si, f, s.name, p, ""))
        return out

    for name in items:                            # other .dat files
        p = rs.other.get(name)
        if p is None:
            continue
        a = read_dat(p)
        if a.shape[1] == 1:
            out.append(Curve(np.arange(1, len(a) + 1, dtype=float), a[:, 0], None, "", si, name, "", p, ""))
        else:
            for c in range(1, a.shape[1]):
                out.append(Curve(a[:, 0], a[:, c], None, "", si, name,
                                 tr("col {v}").format(v=c + 1) if a.shape[1] > 2 else "", p, ""))
    return out


def _time_for(rs: ResultSet, freq: str, n: int) -> np.ndarray:
    """Time axis of the tank series: taken from another series of the same video."""
    for kind in ("cm_x", "cm_y", "amp_left_right", "crests_troughs"):
        p = rs.series.get((kind, freq))
        if p is not None:
            try:
                t = read_dat(p)[:, 0]
            except Exception:  # noqa: BLE001
                continue
            if len(t) == n:
                return t
    return np.arange(1, n + 1, dtype=float)   # frame number when no time is available


def _style(curves: list[Curve], sets: list[ResultSet]) -> None:
    """Legend labels, colours and line styles of an overlay.

    The dimension that varies most gets the colour: the set (when several are
    shown), otherwise the frequency/file, otherwise the sub-curve. The other
    dimensions get line styles / markers.
    """
    set_ids = sorted({c.set_index for c in curves})
    items = sorted({c.item for c in curves})
    subs = list(dict.fromkeys(c.sub for c in curves))
    many_sets, many_items, many_subs = len(set_ids) > 1, len(items) > 1, len(subs) > 1
    for c in curves:
        parts = []
        if many_sets or not (many_items or many_subs):
            parts.append(sets[c.set_index].label)
        if many_items:
            parts.append(freq_label(c.item) if _FREQ_CODE.match(c.item) else c.item)
        if many_subs and c.sub:
            parts.append(c.sub)
        c.label = " · ".join(parts)
        if many_sets:
            c.color = sets[c.set_index].color
            c.linestyle = LINESTYLES[items.index(c.item) % len(LINESTYLES)] if many_items else "-"
        elif many_items:
            c.color = PALETTE[items.index(c.item) % len(PALETTE)]
            c.linestyle = "-"
        elif many_subs:
            c.color = PALETTE[subs.index(c.sub) % len(PALETTE)]
        else:
            c.color = sets[c.set_index].color
        if many_subs and c.marker == "":
            c.linestyle = LINESTYLES[subs.index(c.sub) % len(LINESTYLES)] if many_sets or many_items else "-"


# =========================================================================
# peaks
# =========================================================================
@dataclass
class Peaks:
    i_max: np.ndarray
    i_min: np.ndarray
    period: float            # in x units (s); NaN when it could not be estimated

    def stats(self, y: np.ndarray) -> dict:
        mx, mn = y[self.i_max], y[self.i_min]
        d = {"n_max": mx.size, "n_min": mn.size,
             "mean_max": float(np.mean(mx)) if mx.size else np.nan,
             "std_max": float(np.std(mx, ddof=1)) if mx.size > 1 else np.nan,
             "mean_min": float(np.mean(mn)) if mn.size else np.nan,
             "std_min": float(np.std(mn, ddof=1)) if mn.size > 1 else np.nan,
             "period": self.period}
        d["semi_amplitude"] = (d["mean_max"] - d["mean_min"]) / 2
        return d


def find_peaks_auto(x: np.ndarray, y: np.ndarray) -> Peaks:
    """One maximum and one minimum per cycle of an oscillating series.

    The dominant period comes from the spectrum of the finite part of the
    series; peaks closer than 0.75 period are merged — the same rule as the
    pipeline (``stats.peaks_per_cycle``), which uses the forcing frequency
    instead. NaN stretches are left out.
    """
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    empty = Peaks(np.empty(0, int), np.empty(0, int), np.nan)
    ok = np.isfinite(y) & np.isfinite(x)
    if ok.sum() < 8:
        return empty
    i0, i1 = np.flatnonzero(ok)[[0, -1]]
    seg = slice(i0, i1 + 1)
    xs, ys = x[seg], y[seg].copy()
    bad = ~np.isfinite(ys)
    if bad.any():                                   # fill inner gaps for the spectrum only
        ys[bad] = np.interp(np.flatnonzero(bad), np.flatnonzero(~bad), ys[~bad])
    dx = float(np.median(np.diff(xs))) if xs.size > 1 else 1.0
    if not dx > 0:
        return empty
    spec = np.abs(np.fft.rfft(ys - ys.mean()))
    freqs = np.fft.rfftfreq(ys.size, dx)
    if spec.size < 3:
        return empty
    k = 1 + int(np.argmax(spec[1:]))
    period = 1.0 / freqs[k] if freqs[k] > 0 else np.nan
    md = max(1, int(np.floor(0.75 * period / dx))) if np.isfinite(period) else None
    y_seg = y[seg]                                  # NaN stay NaN: never a peak
    _, imax = findpeaks(y_seg, md)
    _, imin = findpeaks(-y_seg, md)
    imax, imin = imax + i0, imin + i0
    # the spectrum only gives the period to ±1 bin; the mean spacing of the
    # maxima is much finer
    if imax.size >= 3:
        period = (x[imax[-1]] - x[imax[0]]) / (imax.size - 1)
    return Peaks(imax, imin, period)


__all__ = ["VIEWS", "VIEW_BY_KEY", "GROUP_NAMES", "View", "Sub", "ResultSet", "Curve", "Peaks",
           "scan_folder", "load_file", "load_table", "is_result_file", "read_dat", "build_curves",
           "available_items", "table_curves",
           "find_peaks_auto", "freq_label", "default_label", "PALETTE"]
