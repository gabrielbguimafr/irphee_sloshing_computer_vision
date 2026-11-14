"""Compara as saídas do slosh-python com os .dat gerados pelo MATLAB (V12).

Uso:
    python tools/compare_matlab.py <pasta_dados_matlab> <pasta_dados_python> 0960 [0970 ...]

Para cada frequência imprime, dentro da janela estacionária, o erro RMS e o
erro máximo das séries (CM-x, CM-y, tanque, cristas/vales) e a correlação.
"""

import sys
from pathlib import Path

import numpy as np


def _load(p):
    return np.loadtxt(p) if Path(p).exists() else None


def _cmp(name, a, b, unit):
    m = ~np.isnan(a) & ~np.isnan(b)
    if m.sum() == 0:
        print(f"  {name:<22s} sem pontos em comum (NaN MATLAB={np.isnan(a).sum()}, Python={np.isnan(b).sum()})")
        return
    d = a[m] - b[m]
    amp = np.nanmax(np.abs(a[m])) or 1.0
    r = np.corrcoef(a[m], b[m])[0, 1] if m.sum() > 2 else np.nan
    print(f"  {name:<22s} n={m.sum():5d}  RMS={np.sqrt(np.mean(d**2)):.4f} {unit}  "
          f"máx={np.max(np.abs(d)):.4f} {unit}  (pico {amp:.2f})  r={r:.6f}")


def main(mat_dir, py_dir, freqs):
    mat_dir, py_dir = Path(mat_dir), Path(py_dir)
    for f in freqs:
        print(f"== {f}")
        for fn, cols, name, unit in [
            (f"dados_movimento_cm_{f}.dat", [1], ["CM x"], "mm"),
            (f"dados_movimento_cm_y_{f}.dat", [1], ["CM y"], "mm"),
            (f"dados_movimento_tanque_{f}.dat", [0], ["tanque"], "mm"),
            (f"dados_cristas_vales_{f}.dat", [1, 2], ["crista", "vale"], "%w"),
            (f"dados_amp_lr_{f}.dat", [1, 2], ["amp esq", "amp dir"], "mm"),
        ]:
            a, b = _load(mat_dir / fn), _load(py_dir / fn)
            if a is None or b is None:
                print(f"  {fn}: ausente ({'MATLAB' if a is None else 'Python'})")
                continue
            a = a.reshape(len(a), -1)
            b = b.reshape(len(b), -1)
            n = min(len(a), len(b))
            for c, nm in zip(cols, name):
                _cmp(nm, a[:n, c], b[:n, c], unit)
    for fn in ["dados_fase.dat", "dados_cm_total_percent.dat", "dados_cm_y_total_percent.dat",
               "dados_superficie_percent.dat"]:
        a, b = _load(mat_dir / fn), _load(py_dir / fn)
        if a is None or b is None:
            continue
        a = a.reshape(-1, a.shape[-1]) if a.ndim > 1 else a[None]
        b = b.reshape(-1, b.shape[-1]) if b.ndim > 1 else b[None]
        print(f"== {fn}")
        for row in b:
            ref = a[np.isclose(a[:, 0], row[0])]
            if len(ref):
                print("  Ω=%.3f  MATLAB=%s  Python=%s" % (
                    row[0], np.array2string(ref[0, 1:], precision=4), np.array2string(row[1:], precision=4)))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
