"""The results of a series as text, without the interface (``slosh results``).

What the Results page shows, for the terminal:

- the response curve: one row per Ω with X̂, Ŷ, Δφ, crest, trough, wave height
  (and θ̂ with the rotation analysis), each with its error bar, read from the
  ``response_*.dat`` files of the results folder;
- where the response is largest (Ω of the maximum of X̂, of the crest);
- the state of each video of the configuration: processed when, warnings of the
  quality checks, failed (and why), or not processed yet (from the processing
  history, ``processing_history.jsonl``);
- the other files there: damping and Duffing fits, figures.

:func:`export` writes the response table to ``.csv``, ``.xlsx`` or ``.dat``.

Several series (configurations or results folders): :func:`compare_text` puts
their curves side by side, with the difference to the first one at each Ω
(what the Results page does with a reference set), and :func:`plot_series`
draws them with their error bars (a Matplotlib window with zoom, or a file).
No Qt.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .filenames import find_response

# (file kind, value column, error column or None, name in the table, name in an export)
QUANTITIES = [
    ("cm_x", 1, 2, "X_hat %", "X_hat_pct"),
    ("cm_y", 1, 2, "Y_hat %", "Y_hat_pct"),
    ("phase", 1, 2, "phase deg", "phase_deg"),
    ("surface", 1, 4, "crest %", "crest_pct"),
    ("surface", 2, 5, "trough %", "trough_pct"),
    ("surface", 3, None, "H %", "wave_height_pct"),
    ("angle", 1, 2, "theta deg", "theta_hat_deg"),
    ("phase_angle", 1, 2, "phase CM-theta deg", "phase_cm_theta_deg"),
]
# short names for --quantity (same order as QUANTITIES)
KEYS = {"X_hat_pct": "X_hat", "Y_hat_pct": "Y_hat", "phase_deg": "phase", "crest_pct": "crest",
        "trough_pct": "trough", "wave_height_pct": "H", "theta_hat_deg": "theta",
        "phase_cm_theta_deg": "phase_cm_theta"}
DEFAULT_KEYS = ("X_hat", "crest")       # compared and plotted when --quantity is not given
OTHER_FILES = {"damping_decay.dat": "damping of the free decay (slosh damping)",
               "duffing_fit.dat": "Duffing fit (slosh duffing)"}


@dataclass
class Column:
    name: str            # in the table
    export: str          # in an exported file
    values: np.ndarray   # one per Ω of the table (NaN = not in that file)
    errors: np.ndarray | None
    quantity: str = ""   # comparing series: the quantity and its unit ("X_hat %")

    @property
    def key(self) -> str:
        return KEYS.get(self.export, self.export)


def _read(path: Path) -> np.ndarray:
    a = np.loadtxt(path, ndmin=2, comments="%")
    return a if a.size else np.empty((0, 2))


def response_table(folder: Path) -> tuple[np.ndarray, list[Column]]:
    """The Ω of every response file of ``folder`` (sorted, each once) and the columns found,
    aligned on them."""
    folder = Path(folder)
    files: dict[str, np.ndarray] = {}
    for kind in dict.fromkeys(q[0] for q in QUANTITIES):
        p = find_response(folder, kind)
        if p is not None:
            try:
                files[kind] = _read(p)
            except ValueError:
                continue
    omegas = np.unique(np.round(np.concatenate([a[:, 0] for a in files.values()]), 6)) if files else np.empty(0)
    cols = []
    for kind, c, e, name, export in QUANTITIES:
        a = files.get(kind)
        if a is None or a.shape[1] <= c:
            continue
        idx = [np.flatnonzero(np.isclose(a[:, 0], o, rtol=0, atol=1e-6)) for o in omegas]
        take = lambda j: np.array([a[i[-1], j] if i.size else np.nan for i in idx])  # noqa: E731
        cols.append(Column(name, export, take(c), take(e) if e is not None and a.shape[1] > e else None))
    return omegas, cols


def only_freqs(omegas: np.ndarray, cols: list[Column], freqs: list[str] | None):
    """The rows of these frequency codes only (all when ``freqs`` is empty)."""
    if not freqs:
        return omegas, cols
    from .pipeline import omega_axis
    keep = np.isin(np.round(omegas, 6), [round(omega_axis(f), 6) for f in freqs])
    return omegas[keep], [Column(c.name, c.export, c.values[keep], None if c.errors is None else c.errors[keep])
                          for c in cols]


def _cell(v: float, err: float | None) -> str:
    if not math.isfinite(v):
        return ""
    if err is None or not math.isfinite(err):
        return f"{v:.3f}"
    return f"{v:.3f} ± {err:.3f}"


def latest_per_video(entries: list[dict]) -> dict[str, dict]:
    """The last line of the history of each video (by frequency code)."""
    out: dict[str, dict] = {}
    for e in entries:
        if e.get("freq"):
            out[e["freq"]] = e
    return out


def data_folder(path: Path) -> Path:
    """The folder of the ``.dat`` files: ``path`` itself, or its ``data/`` (a results folder)."""
    path = Path(path)
    return path / "data" if (path / "data").is_dir() and find_response(path, "cm_x") is None else path


def series_name(folder: Path) -> str:
    folder = Path(folder)
    return folder.parent.name if folder.name == "data" else folder.name


def report_text(cfg, folder: Path | None = None, freqs: list[str] | None = None, videos: bool = True) -> str:
    """The results of the series of ``cfg`` (results folder: ``folder`` or the configuration's).

    ``cfg`` may be None for a results folder without its configuration: the videos are
    then those of the processing history, the figures those of ``figures/`` next to it."""
    from . import runlog

    folder = Path(folder or cfg.output_data)
    name = cfg.name if cfg is not None else series_name(folder)
    lines = [f"Series {name}  —  results in {folder}"]
    if not folder.is_dir():
        return "\n".join(lines + ["", "No results folder yet: run  slosh run <config>  first."]) + "\n"
    omegas, cols = only_freqs(*response_table(folder), freqs)
    lines.append("")
    if not cols or not omegas.size:
        lines.append("Response curve: no response file (response_*.dat) in the folder yet.")
    else:
        head = ["Omega"] + [c.name for c in cols]
        rows = [[f"{o:.4f}"] + [_cell(c.values[i], None if c.errors is None else c.errors[i]) for c in cols]
                for i, o in enumerate(omegas)]
        widths = [max(len(r[j]) for r in rows + [head]) for j in range(len(head))]
        lines.append(f"Response curve ({len(omegas)} frequencies; value ± error bar):")
        for r in [head] + rows:
            lines.append("  " + "  ".join(c.rjust(w) for c, w in zip(r, widths)))
        for c in cols:
            if c.name in ("X_hat %", "crest %") and np.isfinite(c.values).any():
                i = int(np.nanargmax(c.values))
                lines.append(f"  largest {c.name.split()[0]}: {c.values[i]:.3f} % at Omega = {omegas[i]:.4f}")

    if videos:
        entries = runlog.read(folder)
        last = latest_per_video(entries)
        codes = [r.freq for r in cfg.runs] if cfg is not None else []
        codes += [f for f in last if f not in codes]
        if freqs:
            codes = [c for c in codes if c in freqs]
        lines += ["", "Videos:"]
        n_done = n_warn = n_fail = n_todo = 0
        for code in codes:
            e = last.get(code)
            if e is None:
                state, n_todo = "not processed yet", n_todo + 1
            elif e.get("state") == "failed":
                state, n_fail = f"FAILED {e.get('when', '').replace('T', ' ')}: {e.get('error', '')}", n_fail + 1
            else:
                n_done += 1
                state = f"done {e.get('when', '').replace('T', ' ')}"
                warns = e.get("warnings") or []
                if warns:
                    n_warn += 1
                    state += "  — " + "; ".join(warns)
            lines.append(f"  {code}  {state}")
        lines.append(f"  {n_done} processed ({n_warn} with warnings), {n_fail} failed, {n_todo} not processed")

    others = [f"  {name}: {what}" for name, what in OTHER_FILES.items() if (folder / name).is_file()]
    figs = (Path(cfg.output_figures) if getattr(cfg, "output_figures", None)
            else folder.parent / "figures" if cfg is None and folder.name == "data" else None)
    n_png = len(list(figs.glob("*.png"))) if figs and figs.is_dir() else 0
    if others or n_png:
        lines += ["", "Other results:"] + others
        if n_png:
            lines.append(f"  {n_png} figure(s) in {figs}")
    return "\n".join(lines) + "\n"


def export(path: Path, omegas: np.ndarray, cols: list[Column]) -> Path:
    """The response table to ``.csv``, ``.xlsx`` or ``.dat`` (one column per value and error bar)."""
    from .gui.tables import write_table   # Qt-free
    names, data = ["Omega"], [omegas]
    for c in cols:
        names.append(c.export)
        data.append(c.values)
        if c.errors is not None:
            names.append("err_" + c.export)
            data.append(c.errors)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return write_table(Path(path), names, data)


# ---------------------------------------------------------------- several series

def unique_labels(names: list[str]) -> list[str]:
    """The names of the series, made distinct (a, a → a, a (2))."""
    out: list[str] = []
    for n in names:
        lab, k = n, 2
        while lab in out:
            lab, k = f"{n} ({k})", k + 1
        out.append(lab)
    return out


def pick_keys(available: list[str], keys: list[str] | None) -> list[str]:
    """The quantities to compare: ``keys`` (checked) or the default ones found."""
    if keys:
        bad = [k for k in keys if k not in KEYS.values()]
        if bad:
            raise ValueError(f"unknown quantity {', '.join(bad)} (one of: {', '.join(KEYS.values())})")
        return list(keys)
    found = [k for k in DEFAULT_KEYS if k in available]
    return found or available[:1]


def series_tables(folders: list[Path], freqs: list[str] | None = None):
    """``(omegas, columns)`` of each folder, keeping only the frequency codes ``freqs``."""
    return [only_freqs(*response_table(f), freqs) for f in folders]


def _on(omegas: np.ndarray, om: np.ndarray, v: np.ndarray | None) -> np.ndarray:
    """The values ``v`` (given on ``om``) on the Ω of ``omegas`` (NaN where absent)."""
    out = np.full(omegas.shape, np.nan)
    if v is None:
        return out
    for i, o in enumerate(omegas):
        j = np.flatnonzero(np.isclose(om, o, rtol=0, atol=1e-6))
        if j.size:
            out[i] = v[j[-1]]
    return out


def compare_columns(labels: list[str], tables, keys: list[str]) -> tuple[np.ndarray, list[Column]]:
    """All the series on the union of their Ω: one column per (quantity, series) and, from the
    second series on, its difference to the first (``d_`` columns, no error bar)."""
    nonempty = [om for om, _ in tables if om.size]
    omegas = np.unique(np.round(np.concatenate(nonempty), 6)) if nonempty else np.empty(0)
    out: list[Column] = []
    for key in keys:
        ref = None
        for lab, (om, cols) in zip(labels, tables):
            c = next((c for c in cols if c.key == key), None)
            if c is None:
                continue
            v = _on(omegas, om, c.values)
            e = _on(omegas, om, c.errors) if c.errors is not None else None
            unit = c.name.split()[-1]
            q, safe = f"{key} {unit}", re.sub(r"\W+", "_", lab).strip("_") or "series"
            out.append(Column(lab, f"{safe}_{c.export}", v, e, q))
            if ref is None:
                ref = (lab, v)
            else:
                out.append(Column(f"{lab} - {ref[0]}", f"d_{safe}_{c.export}", v - ref[1], None, q))
    return omegas, out


def compare_text(labels: list[str], folders: list[Path], keys: list[str] | None = None,
                 freqs: list[str] | None = None) -> str:
    """The response curves of several series side by side, with the difference to the first."""
    tables = series_tables(folders, freqs)
    available = list(dict.fromkeys(c.key for _, cols in tables for c in cols))
    keys = pick_keys(available, keys)
    lines = [f"Comparing {len(labels)} series (reference: {labels[0]}):"]
    lines += [f"  {lab}: {f}" for lab, f in zip(labels, folders)]
    for lab, (om, cols) in zip(labels, tables):
        if not om.size:
            lines.append(f"  ({lab}: no response file)")
    omegas, cols = compare_columns(labels, tables, keys)
    for key in keys:
        cs = [c for c in cols if c.quantity.split()[0] == key]
        lines.append("")
        if not cs:
            lines.append(f"{key}: in none of the series.")
            continue
        head = ["Omega"] + [c.name for c in cs]
        rows = [[f"{o:.4f}"] + [_cell(c.values[i], None if c.errors is None else c.errors[i]) for c in cs]
                for i, o in enumerate(omegas) if any(math.isfinite(c.values[i]) for c in cs)]
        widths = [max(len(r[j]) for r in rows + [head]) for j in range(len(head))]
        lines.append(f"{cs[0].quantity} (value ± error bar; differences to {labels[0]} at the same Omega):")
        for r in [head] + rows:
            lines.append("  " + "  ".join(c.rjust(w) for c, w in zip(r, widths)))
        for c in cs:
            if not c.export.startswith("d_") and np.isfinite(c.values).any():
                i = int(np.nanargmax(c.values))
                lines.append(f"  largest {key} of {c.name}: {c.values[i]:.3f} at Omega = {omegas[i]:.4f}")
    return "\n".join(lines) + "\n"


def plot_series(labels: list[str], folders: list[Path], keys: list[str] | None = None,
                freqs: list[str] | None = None, path: Path | None = None) -> Path | None:
    """The response curves of the series, one panel per quantity, with their error bars.

    ``path``: save the figure there (.png, .pdf, .svg…); None: open a Matplotlib window
    (zoom and pan with its toolbar). Returns the file written."""
    tables = series_tables(folders, freqs)
    available = list(dict.fromkeys(c.key for _, cols in tables for c in cols))
    if not available:
        raise ValueError("no response file (response_*.dat) to plot")
    keys = pick_keys(available, keys)
    if path is not None:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure
        fig = Figure(figsize=(7, 3.2 * len(keys)), layout="constrained")
        FigureCanvasAgg(fig)
    else:
        import matplotlib.pyplot as plt
        fig = plt.figure(figsize=(7, 3.2 * len(keys)), layout="constrained")
    axes = fig.subplots(len(keys), 1, sharex=True, squeeze=False)[:, 0]
    for ax, key in zip(axes, keys):
        unit = ""
        for lab, (om, cols) in zip(labels, tables):
            c = next((c for c in cols if c.key == key), None)
            if c is None:
                continue
            unit = c.name.split()[-1]
            ok = np.isfinite(c.values)
            err = None if c.errors is None else np.where(np.isfinite(c.errors), c.errors, 0)[ok]
            ax.errorbar(om[ok], c.values[ok], yerr=err, marker="o", ms=4, capsize=3, lw=1.2, label=lab)
        ax.set_ylabel(f"{key} ({unit})" if unit else key)
        ax.grid(True, alpha=0.3)
        if len(labels) > 1:
            ax.legend(fontsize=8)
    axes[-1].set_xlabel("Omega = f / f1")
    if path is not None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, dpi=150)
        return Path(path)
    plt.show()
    return None
