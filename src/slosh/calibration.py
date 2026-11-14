"""Leitura das calibrações geradas pelo MATLAB.

Nesta primeira fase o Python REAPROVEITA os .mat da calibração interativa
(calibrar_paredes.m) e da calibração por decaimento (calibrar_por_decaimento.m).
O port dessas duas rotinas é a próxima etapa do roadmap (ver README).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.io import loadmat


@dataclass
class Calibration:
    # todas as posições em 0-based
    y_ref: float               # linha d'água em repouso (linha da ROI)
    centro_global: float       # x global do centro do tanque em repouso
    px_to_mm: float
    rest: tuple[float, float, float, float]  # cxL, cyL, cxR, cyR na ROI dos dots
    tpl_l: np.ndarray | None
    tpl_r: np.ndarray | None
    offset_l: int              # px do centro até a parede esquerda (negativo)
    offset_r: int
    usar_realce_dot: bool = False
    roi_dots_matlab: tuple[int, int, int, int] | None = None  # y_min,y_max,x_min,x_max


def _scalar(S, k, default=np.nan):
    if k not in S:
        return default
    return float(np.asarray(S[k]).ravel()[0])


def _arr(S, k):
    if k not in S:
        return None
    a = np.asarray(S[k])
    return a if a.size else None


def load_matlab_calibration(decaimento_mat: Path, offsets_mat: Path) -> Calibration:
    S = loadmat(decaimento_mat)
    P = loadmat(offsets_mat)
    roi_d = None
    if "cal_y_dot_min" in S:
        roi_d = tuple(int(_scalar(S, k)) for k in ("cal_y_dot_min", "cal_y_dot_max", "cal_x_dot_min", "cal_x_dot_max"))
    return Calibration(
        y_ref=_scalar(S, "y_ref_local") - 1,
        centro_global=_scalar(S, "ref_centro_global") - 1,
        px_to_mm=_scalar(S, "px_to_mm_calib"),
        rest=tuple(_scalar(S, k) - 1 for k in ("ref_cx_L_rest", "ref_cy_L_rest", "ref_cx_R_rest", "ref_cy_R_rest")),
        tpl_l=_arr(S, "template_L"),
        tpl_r=_arr(S, "template_R"),
        offset_l=int(_scalar(P, "offset_L_px")),
        offset_r=int(_scalar(P, "offset_R_px")),
        usar_realce_dot=bool(_scalar(S, "cal_usar_realce_dot", 0)),
        roi_dots_matlab=roi_d,
    )


def check_compatible(cal: Calibration, roi_dots_matlab: tuple[int, int, int, int], usar_realce: bool) -> None:
    """Mesmas validações do BLOCO 3.7 do V12 (ROI dos dots e flag de realce)."""
    if cal.roi_dots_matlab is not None and cal.roi_dots_matlab != tuple(roi_dots_matlab):
        raise ValueError(
            f"Calibração INCOMPATÍVEL com a ROI dos dots: salva={cal.roi_dots_matlab} "
            f"atual={tuple(roi_dots_matlab)}. Recalibre."
        )
    if cal.usar_realce_dot != usar_realce:
        raise ValueError(
            f"Realce do dot INCOMPATÍVEL: calibração com usar_realce_dot={cal.usar_realce_dot}, "
            f"config com {usar_realce}."
        )
