"""Detecção da superfície livre (port de detectar_superficie.m + PARTE 3 do V12).

A versão MATLAB percorre as colunas uma a uma. Aqui a mesma conta é feita
para todas as colunas de uma vez:

* ``movmean`` é aplicado à coluna inteira (recortada em ``y_max_busca``). Os
  valores só diferem da versão "por janela" nos ``n_borda`` pixels de cada
  ponta da janela, que o algoritmo original zera de qualquer forma — logo o
  resultado é idêntico.
* As linhas fora da janela de busca de cada coluna são zeradas, exatamente
  como o MATLAB zera as bordas; ``argmin``/``argmax`` retornam o primeiro
  índice, como ``min``/``max`` do MATLAB.

Coordenadas 0-based: ``perfil[c]`` é a linha (0-based) da ROI.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .matlab_compat import (
    fillmissing_pchip,
    filloutliers_linear_movmedian,
    movmean_axis0,
    movmedian,
    round_half_away,
)

DEFAULT_THRESHOLDS = {
    "V_drop": -0.001,
    "S_rise": 0.005,
    "RG_rise": 0.01,
    "M_rise": 0.01,
    "M_zero_cross": 0.0,
}
MODES = tuple(DEFAULT_THRESHOLDS)


def detection_channel(roi_rgb: np.ndarray, mode: str) -> np.ndarray:
    """Canal escalar usado na detecção. ``roi_rgb`` em ordem RGB, uint8 (H, W, 3)."""
    if mode == "V_drop":  # V do HSV = max(R,G,B)
        return roi_rgb.max(axis=2).astype(float) / 255.0
    if mode == "S_rise":  # S do HSV = (max-min)/max
        mx = roi_rgb.max(axis=2).astype(float)
        mn = roi_rgb.min(axis=2).astype(float)
        return (mx - mn) / np.maximum(mx, 1.0)
    r = roi_rgb[..., 0].astype(float)
    g = roi_rgb[..., 1].astype(float)
    if mode == "RG_rise":
        return (r - g) / 255.0
    if mode in ("M_rise", "M_zero_cross"):
        b = roi_rgb[..., 2].astype(float)
        return (r + b - 2.0 * g) / 255.0
    raise ValueError(f"modo_filtro inválido: {mode!r}. Use um de {MODES}")


def _channel_int(roi_rgb: np.ndarray, mode: str) -> np.ndarray | None:
    """Mesmo canal de ``detection_channel`` multiplicado por 255, em inteiros (None se não for inteiro)."""
    if mode == "V_drop":
        return roi_rgb.max(axis=2).astype(np.int32)
    if mode == "RG_rise":
        return roi_rgb[..., 0].astype(np.int32) - roi_rgb[..., 1]
    if mode == "M_rise":
        r = roi_rgb[..., 0].astype(np.int32)
        return r + roi_rgb[..., 2] - 2 * roi_rgb[..., 1].astype(np.int32)
    return None


@dataclass
class SurfaceParams:
    mode: str = "V_drop"
    janela_busca: int = 200
    movmean_w: int = 9
    threshold: float | None = None
    min_water_length: int = 50  # só M_zero_cross

    def thr(self) -> float:
        return DEFAULT_THRESHOLDS[self.mode] if self.threshold is None else self.threshold


def detect_surface(
    roi_rgb: np.ndarray,
    col_l: int,
    col_r: int,
    perfil_anterior: np.ndarray,
    y_ref: float,
    y_max_busca: int,
    p: SurfaceParams,
) -> np.ndarray:
    """Perfil bruto da superfície (linha 0-based por coluna; NaN = sem detecção).

    Parâmetros espelham ``det_params`` do MATLAB:
    ``col_l..col_r`` inclusivos (0-based); ``y_max_busca`` = nº de linhas da
    ROI pesquisadas (mesmo número do MATLAB); ``y_ref`` 0-based.
    """
    h, w = roi_rgb.shape[:2]
    ymb = min(int(y_max_busca), h)
    perfil = np.full(w, np.nan)
    if col_r < col_l:
        return perfil

    cols = np.arange(col_l, col_r + 1)
    ref = perfil_anterior[cols]
    ref = np.where(np.isnan(ref), y_ref, ref)
    # Janela de busca (convertida de 1-based: y1 >= 5 -> 4 em 0-based)
    y1 = np.maximum(4, round_half_away(ref - p.janela_busca))
    y2 = np.minimum(ymb - 1, round_half_away(ref + p.janela_busca))
    ok = y2 > y1

    # Só a faixa de linhas que alguma coluna pesquisa (+ folga do movmean).
    # O MATLAB converte o canal na ROI inteira; o resultado é o mesmo.
    pad = p.movmean_w
    r0 = max(0, int(y1.min()) - pad)
    r1 = min(ymb, int(y2.max()) + 1 + pad)
    y1 = y1 - r0
    y2 = y2 - r0
    ymb_band = r1 - r0

    if p.mode == "M_zero_cross":
        # TODO(paridade): o MATLAB aplica o movmean só dentro da janela de cada
        # coluna; aqui é na coluna inteira (difere nos 4 px das pontas).
        C = detection_channel(roi_rgb[r0:r1, col_l : col_r + 1], p.mode)
        S = movmean_axis0(C, p.movmean_w)
        for j in np.nonzero(ok)[0]:
            v = _zero_cross_column(S[y1[j] : y2[j] + 1, j], ref[j] - y1[j], p.min_water_length)
            if v is not None:
                perfil[cols[j]] = r0 + y1[j] + v
        return perfil

    # movmean + gradiente central em todas as colunas de uma vez.
    # Nos canais inteiros (V, R-G, M) as somas da janela são feitas em
    # inteiros (exatas): o gradiente vira num/den com num inteiro, então
    # empates (comuns, pois os pixels são quantizados em 1/255) são
    # resolvidos sempre pelo 1º índice, sem depender de arredondamento.
    # Na região usada todas as janelas do movmean estão completas (as
    # incompletas caem nas bordas zeradas), então o divisor é constante.
    Ci = _channel_int(roi_rgb[r0:r1, col_l : col_r + 1], p.mode)
    if Ci is not None:
        kb, kf = (p.movmean_w - 1) // 2, p.movmean_w // 2
        cs = np.zeros((Ci.shape[0] + 1, Ci.shape[1]), dtype=np.int64)
        np.cumsum(Ci, axis=0, out=cs[1:])
        n = Ci.shape[0]
        i = np.arange(n)
        S = cs[np.minimum(n, i + kf + 1)] - cs[np.maximum(0, i - kb)]
        den = 2.0 * p.movmean_w * 255.0
    else:
        C = detection_channel(roi_rgb[r0:r1, col_l : col_r + 1], p.mode)
        S = movmean_axis0(C, p.movmean_w)
        den = 2.0
    num = np.zeros_like(S)
    num[1:-1] = S[2:] - S[:-2]

    length = y2 - y1 + 1
    n_borda = np.minimum(5, length // 4)
    rows = np.arange(ymb_band)[:, None]
    inside = (rows >= (y1 + n_borda)[None, :]) & (rows <= (y2 - n_borda)[None, :])
    num = np.where(inside, num, 0)

    thr = p.thr()
    ar = np.arange(num.shape[1])
    if p.mode == "V_drop":
        idx = np.argmin(num, axis=0)
        accept = num[idx, ar] / den < thr
    else:
        idx = np.argmax(num, axis=0)
        accept = num[idx, ar] / den > thr

    accept &= ok
    perfil[cols[accept]] = r0 + idx[accept]
    return perfil


def _zero_cross_column(c_smooth: np.ndarray, ref_local: float, min_len: int):
    """Cruzamento de zero do canal M (port literal do ramo M_zero_cross)."""
    b = c_smooth >= 0
    d = np.diff(np.concatenate([[False], b, [False]]).astype(np.int8))
    starts = np.nonzero(d == 1)[0]
    ends = np.nonzero(d == -1)[0]
    if starts.size == 0:
        return None
    lengths = ends - starts
    sv = starts[lengths >= min_len]
    if sv.size == 0:
        sv = starts[[int(np.argmax(lengths))]]
    i = int(sv[np.argmin(np.abs(sv - ref_local))])
    if i > 0:
        f1, f2 = c_smooth[i - 1], c_smooth[i]
        frac = float(np.clip(-f1 / (f2 - f1), 0, 1)) if f2 != f1 else 0.0
        return i - 1 + frac
    return float(i)


def postprocess_profile(
    perfil: np.ndarray,
    perfil_anterior: np.ndarray | None,
    col_l: int,
    col_r: int,
    jump_threshold: float = 300.0,
    outlier_window: int = 25,
    median_window: int = 21,
) -> np.ndarray:
    """PARTE 3 do V12: filloutliers -> fillmissing(pchip) -> movmedian -> checagem temporal -> máscara."""
    p = filloutliers_linear_movmedian(perfil, outlier_window)
    p = fillmissing_pchip(p)
    p = movmedian(p, median_window)
    if perfil_anterior is not None:
        d = np.abs(p - perfil_anterior)
        if np.any(~np.isnan(d)) and np.nanmax(d) > jump_threshold:
            p = perfil_anterior.copy()
    p = p.copy()
    p[:col_l] = np.nan
    p[col_r + 1 :] = np.nan
    return p
