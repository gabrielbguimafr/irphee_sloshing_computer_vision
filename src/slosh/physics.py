"""Grandezas físicas: frequência natural, centro de massa, fase e amplitudes
(port das PARTES 4 do loop e dos BLOCOS 4.5–4.8 do V12)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.signal import detrend, find_peaks

from .matlab_compat import filloutliers_linear_movmedian, nan_argmax_abs, prctile


def natural_frequency(w_tanque_mm: float, h_agua_mm: float, g: float = 9.81) -> tuple[float, float]:
    """Modo 1 de um tanque retangular: retorna (f1 [Hz], omega1 [rad/s])."""
    w = w_tanque_mm / 1000
    h = h_agua_mm / 1000
    omega1 = np.sqrt(g * (np.pi / w) * np.tanh(np.pi * h / w))
    return omega1 / (2 * np.pi), omega1


@dataclass
class FrameMetrics:
    cm_x_mm: float = np.nan
    cm_y_mm: float = np.nan
    amp_left_mm: float = np.nan
    amp_right_mm: float = np.nan
    crest_px: float = np.nan
    trough_px: float = np.nan
    y_cm_row: float = np.nan


def frame_metrics(perfil, y_ref, mid_col, col_l, col_r, h_est_px, px_to_mm) -> FrameMetrics:
    """CM horizontal (eq. 7.1 de Bäuerlein & Avila 2021), CM vertical, amplitudes."""
    m = FrameMetrics()
    w = perfil.size
    delta_h = y_ref - perfil  # ζ em px (+ = crista)

    x_rel = np.arange(w) - mid_col
    coluna = np.fmax(0.0, h_est_px + delta_h)  # fmax ignora NaN como o max do MATLAB
    valid = ~np.isnan(coluna)
    valid[:col_l] = False
    valid[col_r + 1 :] = False
    if valid.any():
        n = valid.sum()
        m.cm_x_mm = float(np.sum(x_rel[valid] * coluna[valid]) / (n * h_est_px) * px_to_mm)
        fundo = y_ref + h_est_px
        yc = fundo - coluna / 2
        area = coluna[valid].sum()
        if area > 0:
            ycm = np.sum(coluna[valid] * yc[valid]) / area
            m.cm_y_mm = float(((y_ref + h_est_px / 2) - ycm) * px_to_mm)
            m.y_cm_row = float(ycm)

    if 0 < mid_col < w - 1:
        left = delta_h[: mid_col + 1]
        right = delta_h[mid_col + 1 :]
        i = nan_argmax_abs(left)
        if i is not None:
            m.amp_left_mm = float(left[i] * px_to_mm)
        i = nan_argmax_abs(right)
        if i is not None:
            m.amp_right_mm = float(right[i] * px_to_mm)

    dh = delta_h[~np.isnan(delta_h)]
    if dh.size > 10:
        m.crest_px = prctile(dh, 99)
        m.trough_px = prctile(dh, 1)
    return m


def phase_fit(t, tanque, cm, omega):
    """Fit duplo em cos/sin (BLOCO 4.6). Retorna (Δφ [graus], φ_tanque, amp_tanque, φ_cm, amp_cm)."""
    C = np.column_stack([np.cos(omega * t), np.sin(omega * t)])
    (At, Bt), *_ = np.linalg.lstsq(C, detrend(tanque), rcond=None)
    (Ac, Bc), *_ = np.linalg.lstsq(C, detrend(cm), rcond=None)
    phi_t = np.arctan2(-Bt, At)
    phi_c = np.arctan2(-Bc, Ac)
    d = np.mod(phi_c - phi_t + np.pi, 2 * np.pi) - np.pi
    return np.degrees(d), np.degrees(phi_t), np.hypot(At, Bt), np.degrees(phi_c), np.hypot(Ac, Bc)


def semi_amplitude(x: np.ndarray) -> float:
    """Semi-amplitude média por picos e vales (BLOCO 4.7, findpeaks + MinPeakProminence)."""
    x = x[~np.isnan(x)]
    if x.size <= 10:
        return np.nan
    est = (x.max() - x.min()) / 2
    prom = max(0.05, 0.10 * est)
    pk, _ = find_peaks(x, prominence=prom)
    vl, _ = find_peaks(-x, prominence=prom)
    pks = x[pk] if pk.size else np.array([x.max()])
    vls = -x[vl] if vl.size else np.array([-x.min()])
    return float((pks.mean() + vls.mean()) / 2)


def clean_crest_series(series_mm: np.ndarray) -> np.ndarray:
    """filloutliers temporal (movmedian 5, 3σ) das séries de crista/vale."""
    return filloutliers_linear_movmedian(series_mm, 5, 3.0)
