"""Equivalentes NumPy/SciPy das funções do MATLAB usadas no V12.

Cada função documenta a semântica MATLAB que replica. Elas existem para que
o port reproduza os resultados do V12 antes de qualquer "melhoria" — mudanças
de algoritmo devem vir depois, com a validação contra o MATLAB já passando.
"""

from __future__ import annotations

import warnings

import numpy as np
from scipy.interpolate import PchipInterpolator

# c = -1/(sqrt(2)*erfcinv(3/2)) — fator do MAD escalado do MATLAB (isoutlier)
_MAD_SCALE = 1.482602218505602


def round_half_away(x):
    """``round`` do MATLAB (meio arredonda para longe do zero).

    ``np.round`` arredonda meio para o par (0.5 -> 0), o que muda colunas em
    empates — por isso nunca usamos ``np.round`` em índices.
    """
    x = np.asarray(x, dtype=float)
    out = np.sign(x) * np.floor(np.abs(x) + 0.5)
    return out.astype(int) if out.ndim else int(out)


def _window_halves(k: int) -> tuple[int, int]:
    """Meias-janelas (antes, depois) usadas por movmean/movmedian do MATLAB."""
    if k % 2:
        return (k - 1) // 2, (k - 1) // 2
    return k // 2, k // 2 - 1


def movmean_axis0(a: np.ndarray, k: int) -> np.ndarray:
    """``movmean(a, k)`` ao longo das linhas (dim 1 do MATLAB), endpoints 'shrink'."""
    a = np.asarray(a, dtype=float)
    n = a.shape[0]
    kb, kf = _window_halves(k)
    c = np.concatenate([np.zeros((1,) + a.shape[1:]), np.cumsum(a, axis=0)], axis=0)
    i = np.arange(n)
    lo = np.maximum(0, i - kb)
    hi = np.minimum(n, i + kf + 1)
    cnt = (hi - lo).reshape((-1,) + (1,) * (a.ndim - 1))
    return (c[hi] - c[lo]) / cnt


def _sliding(x: np.ndarray, k: int) -> np.ndarray:
    """Janelas deslizantes (n, k) com padding NaN = endpoints 'shrink' + omitnan."""
    kb, kf = _window_halves(k)
    xp = np.concatenate([np.full(kb, np.nan), x, np.full(kf, np.nan)])
    return np.lib.stride_tricks.sliding_window_view(xp, k)


def movmedian(x: np.ndarray, k: int) -> np.ndarray:
    """``movmedian(x, k)`` (vetor). Ignora NaN (equivale ao MATLAB quando não há NaN)."""
    x = np.asarray(x, dtype=float)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmedian(_sliding(x, k), axis=1)


def isoutlier_movmedian(x: np.ndarray, k: int, threshold: float = 3.0) -> np.ndarray:
    """``isoutlier(x, 'movmedian', k, 'ThresholdFactor', threshold)``.

    Outlier = mais de ``threshold`` MADs escalados da mediana local. NaN nunca
    é outlier e é ignorado nas estatísticas locais.
    """
    x = np.asarray(x, dtype=float)
    w = _sliding(x, k)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        med = np.nanmedian(w, axis=1)
        mad = _MAD_SCALE * np.nanmedian(np.abs(w - med[:, None]), axis=1)
    with np.errstate(invalid="ignore"):
        tf = np.abs(x - med) > threshold * mad
    tf &= ~np.isnan(x)
    return tf


def _interp_linear_extrap(xk, yk, xq):
    """Interpolação linear com extrapolação linear nas pontas (EndValues='extrap')."""
    yq = np.interp(xq, xk, yk)
    if len(xk) >= 2:
        lo = xq < xk[0]
        hi = xq > xk[-1]
        if lo.any():
            s = (yk[1] - yk[0]) / (xk[1] - xk[0])
            yq[lo] = yk[0] + s * (xq[lo] - xk[0])
        if hi.any():
            s = (yk[-1] - yk[-2]) / (xk[-1] - xk[-2])
            yq[hi] = yk[-1] + s * (xq[hi] - xk[-1])
    return yq


def filloutliers_linear_movmedian(x: np.ndarray, k: int, threshold: float = 3.0) -> np.ndarray:
    """``filloutliers(x, 'linear', 'movmedian', k[, 'ThresholdFactor', t])``."""
    x = np.asarray(x, dtype=float).copy()
    tf = isoutlier_movmedian(x, k, threshold)
    if not tf.any():
        return x
    idx = np.arange(x.size)
    known = ~tf & ~np.isnan(x)
    if known.sum() < 2:
        return x
    x[tf] = _interp_linear_extrap(idx[known], x[known], idx[tf].astype(float))
    return x


def fillmissing_pchip(x: np.ndarray) -> np.ndarray:
    """``fillmissing(x, 'pchip')`` com extrapolação nas pontas (padrão do MATLAB)."""
    x = np.asarray(x, dtype=float)
    nan = np.isnan(x)
    if not nan.any() or (~nan).sum() < 2:
        return x.copy()
    idx = np.arange(x.size)
    out = x.copy()
    p = PchipInterpolator(idx[~nan], x[~nan], extrapolate=True)
    out[nan] = p(idx[nan])
    return out


def prctile(x: np.ndarray, p: float) -> float:
    """``prctile`` do MATLAB = método 'hazen' do NumPy."""
    return float(np.percentile(x, p, method="hazen"))


def nan_argmax_abs(x: np.ndarray) -> int | None:
    """``[~, idx] = max(abs(x))`` ignorando NaN; ``None`` se tudo NaN."""
    a = np.abs(x)
    if np.all(np.isnan(a)):
        return None
    return int(np.nanargmax(a))


def save_ascii(path, data) -> None:
    """``save(path, 'var', '-ascii')`` — mesmo formato de texto do MATLAB.

    Mantém compatibilidade com os scripts de plot/Duffing que fazem ``load``
    dos .dat. Formato: '   %.7e' por valor, NaN como 'NaN'.
    """
    data = np.atleast_1d(np.asarray(data, dtype=float))
    if data.ndim == 1:
        data = data[:, None]
    with open(path, "w", newline="\n") as fh:
        for row in data:
            fh.write("".join("   NaN" if np.isnan(v) else f"   {v:.7e}" for v in row) + "\n")
