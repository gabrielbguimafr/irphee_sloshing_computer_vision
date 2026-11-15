"""Barras de erro offline a partir das séries .dat (port de calcular_barras_erro_alturas.m).

Recalcula, para cada frequência de uma pasta ``dados_brutos``, os valores e
as barras de erro com a MESMA lógica do V12 (BLOCOS 4.6–4.8), sem precisar
dos vídeos. A janela estacionária é a parte não-NaN de cada série.

Saída com as colunas do ``dados_barras_erro_<tipo>.dat`` do MATLAB::

    Ω, crista, e_crista, vale, e_vale, X̂, e_X̂, Ŷ, e_Ŷ, fase, e_fase

(crista/vale/X̂ em % de w; Ŷ em % de h; fase em graus).
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from ..physics import natural_frequency, phase_fit, phase_segment_deviations, semi_amplitude_samples
from ..matlab_compat import round_half_away
from ..stats import erro_media, picos_por_ciclo

COLUNAS = ("omega", "crista", "e_crista", "vale", "e_vale", "x_hat", "e_x_hat",
           "y_hat", "e_y_hat", "fase", "e_fase")


def _load(p: Path):
    return np.loadtxt(p, ndmin=2) if p.exists() else None


def frequencias_disponiveis(pdat: Path) -> list[str]:
    """Frequências com ``dados_movimento_cm_<ffff>.dat`` (exclui decaimento, ex. '1030d')."""
    fs = []
    for f in pdat.glob("dados_movimento_cm_*.dat"):
        m = re.fullmatch(r"dados_movimento_cm_(\d{4})\.dat", f.name)
        if m:
            fs.append(m.group(1))
    return sorted(fs)


def _amp_e_erro(serie, norm_mm, tipo):
    v, s = semi_amplitude_samples(np.asarray(serie, dtype=float))
    return v / norm_mm * 100, erro_media(s, tipo, s.size) / norm_mm * 100


def barras_erro_offline(pdat, h_agua_mm: float, w_tanque_mm: float = 500.0, tipo: str = "std") -> np.ndarray:
    """Matriz (n_freq × 11) nas colunas de ``COLUNAS``."""
    pdat = Path(pdat)
    f1_hz, _ = natural_frequency(w_tanque_mm, h_agua_mm)
    linhas = []
    for f in frequencias_disponiveis(pdat):
        r = dict.fromkeys(COLUNAS, np.nan)
        om = int(f) / 1000
        r["omega"] = om
        fexc = om * f1_hz
        omega = 2 * np.pi * fexc

        dcm = _load(pdat / f"dados_movimento_cm_{f}.dat")
        tempo, cm = dcm[:, 0], dcm[:, 1]
        fps = 1 / np.median(np.diff(tempo))
        r["x_hat"], r["e_x_hat"] = _amp_e_erro(cm, w_tanque_mm, tipo)

        dy = _load(pdat / f"dados_movimento_cm_y_{f}.dat")
        if dy is not None:
            r["y_hat"], r["e_y_hat"] = _amp_e_erro(dy[:, 1], h_agua_mm, tipo)

        dcv = _load(pdat / f"dados_cristas_vales_{f}.dat")
        if dcv is not None:
            r["crista"], pc = picos_por_ciclo(dcv[:, 1], fps, fexc)
            r["vale"], pv = picos_por_ciclo(-dcv[:, 2], fps, fexc)
            r["e_crista"] = erro_media(pc, tipo, pc.size)
            r["e_vale"] = erro_media(pv, tipo, pv.size)

        tq = _load(pdat / f"dados_movimento_tanque_{f}.dat")
        if tq is not None:
            tq = tq[:, -1]
            n = min(tq.size, cm.size)
            vidx = np.nonzero(~np.isnan(cm[:n]) & ~np.isnan(tq[:n]))[0]
            if vidx.size > round_half_away(2 * fps):
                t = (vidx - vidx[0]) / fps
                d, *_ = phase_fit(t, tq[vidx], cm[vidx], omega)
                dev = phase_segment_deviations(t, tq[vidx], cm[vidx], omega, fexc, fps, np.radians(d))
                r["fase"] = d
                r["e_fase"] = erro_media(dev, tipo, dev.size)
        linhas.append([r[c] for c in COLUNAS])
    return np.array(linhas, dtype=float).reshape(-1, len(COLUNAS))
