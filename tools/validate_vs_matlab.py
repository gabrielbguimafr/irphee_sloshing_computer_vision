"""Validation of a whole series: slosh vs MATLAB V12 (table + figure).

Usage:
    python tools/validate_vs_matlab.py <matlab_folder> <slosh_data_folder> <out_prefix> [--f1 HZ]

Reference values: ``dados_barras_erro_std.dat`` of the MATLAB folder (current
V12: one peak per cycle, with error bars; 11 columns = Ω, crest, e, trough,
e, X̂, e, Ŷ, e, Δφ, e). Older V12 runs (``dados_superficie_percent.dat``)
averaged the crest SERIES instead; for them the series are compared
directly (``tools/compare_matlab.py``).

Per frequency it reports the difference slosh − MATLAB of every response
value, the same difference in units of the MATLAB error bar, and — when the
MATLAB series exist — the RMS difference and the correlation of the CM-x
series. Writes ``<out_prefix>.md`` (table) and ``<out_prefix>.png`` (curves).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

from slosh.filenames import find_response, find_series

QUANTITIES = [  # (name, unit, MATLAB value col, MATLAB error col, slosh kind, value col, error col)
    ("crest ζ/w", "%", 1, 2, "surface", 1, 4),
    ("trough ζ/w", "%", 3, 4, "surface", 2, 5),
    ("X̂", "%", 5, 6, "cm_x", 1, 2),
    ("Ŷ", "%", 7, 8, "cm_y", 1, 2),
    ("Δφ", "°", 9, 10, "phase", 1, 2),
]


def _rows(path):
    return None if path is None else np.loadtxt(path, ndmin=2)


def _code(om: float) -> str:
    return f"{round(om * 1000):04d}"


def series_check(ref_dir: Path, py_dir: Path, code: str):
    """(RMS of the CM-x difference in mm, correlation) inside the steady window."""
    a, b = find_series(ref_dir, "cm_x", code), find_series(py_dir, "cm_x", code)
    if a is None or b is None:
        return None
    a, b = np.loadtxt(a, ndmin=2), np.loadtxt(b, ndmin=2)
    n = min(len(a), len(b))
    x, y = a[:n, 1], b[:n, 1]
    m = np.isfinite(x) & np.isfinite(y)
    if m.sum() < 3:
        return None
    return float(np.sqrt(np.mean((x[m] - y[m]) ** 2))), float(np.corrcoef(x[m], y[m])[0, 1])


def main(ref_dir, py_dir, out_prefix, f1=None):
    ref_dir, py_dir, out_prefix = Path(ref_dir), Path(py_dir), Path(out_prefix)
    ref = np.loadtxt(ref_dir / "dados_barras_erro_std.dat", ndmin=2)
    py = {k: _rows(find_response(py_dir, k)) for k in ("surface", "cm_x", "cm_y", "phase")}
    lines = ["| Ω | quantity | MATLAB | slosh | slosh − MATLAB | in MATLAB error bars |",
             "|---|---|---|---|---|---|"]
    worst = {}
    table = []
    for row in ref:
        om = row[0]
        for name, unit, vc, ec, kind, pc, pe in QUANTITIES:
            P = py[kind]
            if P is None:
                continue
            j = np.flatnonzero(np.isclose(P[:, 0], om, atol=1e-6))
            if not j.size:
                continue
            v_ref, e_ref = row[vc], row[ec]
            v_py = P[j[0], pc]
            e_py = P[j[0], pe] if P.shape[1] > pe else np.nan
            d = v_py - v_ref
            k = abs(d) / e_ref if e_ref > 0 else (0.0 if abs(d) < 1e-9 else np.inf)
            worst[name] = max(worst.get(name, 0.0), abs(d))
            table.append((om, name, v_ref, e_ref, v_py, e_py, d, k))
            lines.append(f"| {om:.3f} | {name} | {v_ref:.4f} ± {e_ref:.4f} {unit} | {v_py:.4f} ± {e_py:.4f} {unit} "
                         f"| {d:+.4f} {unit} | {k:.2f} |")
    series = []
    for om in ref[:, 0]:
        s = series_check(ref_dir, py_dir, _code(om))
        if s is not None:
            series.append((om, *s))
    out = [f"# slosh vs MATLAB V12 — {py_dir}", "",
           f"Reference: `{ref_dir / 'dados_barras_erro_std.dat'}`", "", "## Response values", ""] + lines
    out += ["", "## Largest absolute difference per quantity", ""]
    out += [f"- {k}: {v:.4f}" for k, v in worst.items()]
    if series:
        out += ["", "## CM-x series (steady window)", "", "| Ω | RMS difference (mm) | correlation |", "|---|---|---|"]
        out += [f"| {om:.3f} | {r:.4f} | {c:.6f} |" for om, r, c in series]
    out_prefix.parent.mkdir(parents=True, exist_ok=True)
    out_prefix.with_suffix(".md").write_text("\n".join(out) + "\n", encoding="utf-8")
    _figure(ref, py, out_prefix.with_suffix(".png"), f1)
    print("\n".join(out))
    return table, series


def _figure(ref, py, path, f1):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(2, 2, figsize=(11, 8), constrained_layout=True)
    panels = [("Δφ (°)", 9, 10, "phase", 1, 2), ("X̂ (%)", 5, 6, "cm_x", 1, 2),
              ("crest / trough ζ/w (%)", 1, 2, "surface", 1, 4), ("Ŷ (%)", 7, 8, "cm_y", 1, 2)]
    for ax, (label, vc, ec, kind, pc, pe) in zip(axes.flat, panels):
        ax.errorbar(ref[:, 0], ref[:, vc], ref[:, ec], fmt="o-", ms=5, color="0.35", capsize=2, label="MATLAB V12")
        P = py[kind]
        if P is not None:
            e = P[:, pe] if P.shape[1] > pe else None
            ax.errorbar(P[:, 0], P[:, pc], e, fmt="s--", ms=3.5, color="tab:blue", capsize=2, label="slosh")
        if kind == "surface":
            ax.errorbar(ref[:, 0], ref[:, 3], ref[:, 4], fmt="o-", ms=5, color="0.65", capsize=2)
            if P is not None:
                ax.errorbar(P[:, 0], P[:, 2], P[:, 5] if P.shape[1] > 5 else None, fmt="s--", ms=3.5,
                            color="tab:orange", capsize=2, label="slosh (trough)")
        ax.set_xlabel("Ω = f / f₁")
        ax.set_ylabel(label)
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8)
    fig.suptitle("064_4000 — slosh vs MATLAB V12")
    fig.savefig(path, dpi=120)


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) < 3:
        print(__doc__)
        sys.exit(1)
    main(args[0], args[1], args[2])
