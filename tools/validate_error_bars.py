"""Valida stats.py / barras de erro contra o MATLAB, sem vídeo.

Recalcula as barras de erro de cada altura a partir das séries .dat do
MATLAB (``slosh.analysis.error_bars``) e compara coluna a coluna com o
``dados_barras_erro_<tipo>.dat`` gerado por ``calcular_barras_erro_alturas.m``.

Uso:
    python tools/validar_barras_erro.py <pasta_serie> [std|sem] [0900 1150 ...]

<pasta_serie> é a pasta que contém as subpastas por altura (ex.
``0_64_por_cento``); a altura em mm é o nome da pasta / 10 ('1465' -> 146.5).
"""

import sys
from pathlib import Path

import numpy as np

from slosh.analysis.error_bars import COLUNAS, barras_erro_offline

ALTURAS = ["0900", "1150", "1250", "1350", "1465", "4000"]


def main(base, tipo="std", alturas=None):
    base = Path(base)
    pior = 0.0
    for alt in alturas or ALTURAS:
        pdat = base / alt / "dados_brutos"
        ref_p = pdat / f"dados_barras_erro_{tipo}.dat"
        if not ref_p.exists():
            print(f"== {alt}: sem {ref_p.name}")
            continue
        ref = np.loadtxt(ref_p, ndmin=2)
        py = barras_erro_offline(pdat, int(alt) / 10, tipo=tipo)
        print(f"== {alt} (h = {int(alt) / 10:.1f} mm): {len(py)} frequências (MATLAB {len(ref)})")
        if py.shape != ref.shape or not np.allclose(py[:, 0], ref[:, 0]):
            print("   frequências diferentes!")
            pior = np.inf
            continue
        for j, nome in enumerate(COLUNAS[1:], start=1):
            a, b = ref[:, j], py[:, j]
            nan_dif = int(np.sum(np.isnan(a) != np.isnan(b)))
            m = ~np.isnan(a) & ~np.isnan(b)
            d = np.abs(a[m] - b[m])
            if nome == "fase":
                d = np.abs(np.mod(a[m] - b[m] + 180, 360) - 180)
            dmax = float(d.max()) if d.size else 0.0
            pior = max(pior, dmax) if not nan_dif else np.inf
            # os .dat têm 8 algarismos significativos ('%.7e'): tolerância relativa
            tol = 1e-6 * max(1.0, float(np.nanmax(np.abs(a)))) if np.any(m) else 0.0
            flag = "" if dmax <= tol and not nan_dif else "   <--"
            print(f"   {nome:<9s} máx|Δ| = {dmax:.2e}   NaN diferentes = {nan_dif}{flag}")
    print(f"\nMaior diferença em todas as alturas: {pior:.2e}")
    return pior


if __name__ == "__main__":
    a = sys.argv[1:]
    main(a[0], a[1] if len(a) > 1 else "std", a[2:] or None)
