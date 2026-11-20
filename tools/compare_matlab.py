"""Compares two result folders: slosh outputs vs MATLAB V12 outputs (or any two runs).

Usage:
    python tools/compare_matlab.py <reference_folder> <python_folder> 0960 [0970 ...]

File names are matched through ``slosh.filenames``, so a folder with legacy
MATLAB names (``dados_*.dat``) can be compared with a folder with current
slosh names. For every frequency it prints, inside the steady-state window,
the RMS and maximum error of the series (CM-x, CM-y, tank, crests/troughs,
left/right amplitudes) and their correlation, then the response-curve rows.
"""

import sys
from pathlib import Path

import numpy as np

from slosh.filenames import find_response, find_series


def _load(p):
    return np.loadtxt(p) if p is not None else None


def _compare(name, a, b, unit):
    m = ~np.isnan(a) & ~np.isnan(b)
    if m.sum() == 0:
        print(f"  {name:<22s} no common points (NaN ref={np.isnan(a).sum()}, python={np.isnan(b).sum()})")
        return
    d = a[m] - b[m]
    amp = np.nanmax(np.abs(a[m])) or 1.0
    r = np.corrcoef(a[m], b[m])[0, 1] if m.sum() > 2 else np.nan
    print(f"  {name:<22s} n={m.sum():5d}  RMS={np.sqrt(np.mean(d**2)):.4f} {unit}  "
          f"max={np.max(np.abs(d)):.4f} {unit}  (peak {amp:.2f})  r={r:.6f}")


def main(ref_dir, py_dir, freqs):
    ref_dir, py_dir = Path(ref_dir), Path(py_dir)
    for f in freqs:
        print(f"== {f}")
        for kind, cols, names, unit in [
            ("cm_x", [1], ["CM x"], "mm"),
            ("cm_y", [1], ["CM y"], "mm"),
            ("tank", [0], ["tank"], "mm"),
            ("crests_troughs", [1, 2], ["crest", "trough"], "%w"),
            ("amp_left_right", [1, 2], ["amp left", "amp right"], "mm"),
        ]:
            a, b = _load(find_series(ref_dir, kind, f)), _load(find_series(py_dir, kind, f))
            if a is None or b is None:
                print(f"  {kind}: missing ({'reference' if a is None else 'python'})")
                continue
            a = a.reshape(len(a), -1)
            b = b.reshape(len(b), -1)
            n = min(len(a), len(b))
            for c, nm in zip(cols, names):
                _compare(nm, a[:n, c], b[:n, c], unit)
    for kind in ("phase", "cm_x", "cm_y", "surface"):
        a, b = _load(find_response(ref_dir, kind)), _load(find_response(py_dir, kind))
        if a is None or b is None:
            continue
        a = a.reshape(-1, a.shape[-1]) if a.ndim > 1 else a[None]
        b = b.reshape(-1, b.shape[-1]) if b.ndim > 1 else b[None]
        print(f"== response: {kind}")
        for row in b:
            ref = a[np.isclose(a[:, 0], row[0])]
            if len(ref):
                print("  Ω=%.3f  reference=%s  python=%s" % (
                    row[0], np.array2string(ref[0, 1:], precision=4), np.array2string(row[1:], precision=4)))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
