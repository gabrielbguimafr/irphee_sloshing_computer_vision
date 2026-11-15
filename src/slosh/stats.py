"""Barras de erro e picos por ciclo (port de erro_media.m e picos_por_ciclo.m).

Cada ponto das curvas de resposta é uma MÉDIA na janela estacionária; a
barra de erro mede a variação em torno dessa média:

* ``'std'``: desvio padrão das amostras (dispersão ciclo a ciclo);
* ``'sem'``: erro padrão da média, ``std / sqrt(n_eff)``, com ``n_eff`` = nº
  de CICLOS independentes (não de frames, que são correlacionados).
"""

from __future__ import annotations

import math

import numpy as np

from .matlab_compat import fillmissing_linear_interior, findpeaks

TIPOS_ERRO = ("std", "sem")


def erro_media(x, tipo: str = "std", n_eff: float | None = None) -> float:
    """``erro_media.m``. NaN são ignorados; NaN se houver menos de 2 amostras."""
    x = np.asarray(x, dtype=float).ravel()
    x = x[~np.isnan(x)]
    if x.size < 2:
        return float("nan")
    s = float(np.std(x, ddof=1))  # std do MATLAB normaliza por N-1
    tipo = tipo.lower()
    if tipo == "std":
        return s
    if tipo == "sem":
        if n_eff is None or not np.isfinite(n_eff):
            n_eff = x.size
        return s / math.sqrt(max(n_eff, 1))
    raise ValueError(f"tipo_erro deve ser um de {TIPOS_ERRO} (recebido: {tipo!r})")


def picos_por_ciclo(serie, fps: float, f_exc: float) -> tuple[float, np.ndarray]:
    """``picos_por_ciclo.m``: um pico por ciclo de excitação.

    Retorna ``(média dos picos, picos)``. Lacunas internas são interpoladas,
    as bordas NaN descartadas; os picos ficam separados por mais de
    ``floor(0.75·fps/f_exc)`` amostras (no máximo um por período). Para vales,
    passe ``-serie``.
    """
    x = np.asarray(serie, dtype=float).ravel()
    if np.all(np.isnan(x)):
        return float("nan"), np.empty(0)
    x = fillmissing_linear_interior(x)
    x = x[~np.isnan(x)]
    if x.size < 3:
        return float("nan"), np.empty(0)

    dist = float("nan")
    if np.isfinite(f_exc) and f_exc > 0 and np.isfinite(fps) and fps > 0:
        dist = math.floor(0.75 * fps / f_exc)

    if np.isfinite(dist) and 1 <= dist < x.size - 1:
        picos, _ = findpeaks(x, int(dist))
    else:
        picos, _ = findpeaks(x)
    if picos.size == 0:
        picos = np.array([x.max()])  # série monotônica/curta: usa o extremo
    return float(picos.mean()), picos
