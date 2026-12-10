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
No Qt.
"""

from __future__ import annotations

import math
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
OTHER_FILES = {"damping_decay.dat": "damping of the free decay (slosh damping)",
               "duffing_fit.dat": "Duffing fit (slosh duffing)"}


@dataclass
class Column:
    name: str            # in the table
    export: str          # in an exported file
    values: np.ndarray   # one per Ω of the table (NaN = not in that file)
    errors: np.ndarray | None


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


def report_text(cfg, folder: Path | None = None, freqs: list[str] | None = None, videos: bool = True) -> str:
    """The results of the series of ``cfg`` (results folder: ``folder`` or the configuration's)."""
    from . import runlog

    folder = Path(folder or cfg.output_data)
    lines = [f"Series {cfg.name}  —  results in {folder}"]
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
        codes = [r.freq for r in cfg.runs]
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
    figs = Path(cfg.output_figures) if getattr(cfg, "output_figures", None) else None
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
