"""Validates stats.py / error bars against MATLAB, without video.

Recomputes the error bars of every water depth from the MATLAB .dat series
(``slosh.analysis.error_bars``) and compares them column by column with the
``dados_barras_erro_<type>.dat`` written by ``calcular_barras_erro_alturas.m``.

Usage:
    python tools/validate_error_bars.py <series_folder> [std|sem] [0900 1150 ...]

<series_folder> contains one sub-folder per water depth (e.g.
``0_64_por_cento``); the depth in mm is the folder name / 10 ('1465' -> 146.5).
"""

import sys
from pathlib import Path

import numpy as np

from slosh.analysis.error_bars import COLUMNS, offline_error_bars

DEPTHS = ["0900", "1150", "1250", "1350", "1465", "4000"]


def main(base, kind="std", depths=None):
    base = Path(base)
    worst = 0.0
    for dep in depths or DEPTHS:
        folder = base / dep / "dados_brutos"
        ref_p = folder / f"dados_barras_erro_{kind}.dat"
        if not ref_p.exists():
            print(f"== {dep}: no {ref_p.name}")
            continue
        ref = np.loadtxt(ref_p, ndmin=2)
        py = offline_error_bars(folder, int(dep) / 10, kind=kind)
        print(f"== {dep} (h = {int(dep) / 10:.1f} mm): {len(py)} frequencies (MATLAB {len(ref)})")
        if py.shape != ref.shape or not np.allclose(py[:, 0], ref[:, 0]):
            print("   different frequencies!")
            worst = np.inf
            continue
        for j, name in enumerate(COLUMNS[1:], start=1):
            a, b = ref[:, j], py[:, j]
            nan_diff = int(np.sum(np.isnan(a) != np.isnan(b)))
            m = ~np.isnan(a) & ~np.isnan(b)
            d = np.abs(a[m] - b[m])
            if name == "phase":
                d = np.abs(np.mod(a[m] - b[m] + 180, 360) - 180)
            dmax = float(d.max()) if d.size else 0.0
            worst = max(worst, dmax) if not nan_diff else np.inf
            # the .dat files have 8 significant digits ('%.7e'): relative tolerance
            tol = 1e-6 * max(1.0, float(np.nanmax(np.abs(a)))) if np.any(m) else 0.0
            flag = "" if dmax <= tol and not nan_diff else "   <--"
            print(f"   {name:<9s} max|Δ| = {dmax:.2e}   NaN mismatches = {nan_diff}{flag}")
    print(f"\nLargest difference over all depths: {worst:.2e}")
    return worst


if __name__ == "__main__":
    a = sys.argv[1:]
    main(a[0], a[1] if len(a) > 1 else "std", a[2:] or None)
