"""Reading the calibrations produced by MATLAB.

In this first phase Python REUSES the .mat files of the interactive
calibration (calibrar_paredes.m) and of the free-decay calibration
(calibrar_por_decaimento.m). Porting those two routines is the next roadmap
step (see the README). The field names inside the .mat files are the ones
written by MATLAB and are kept as they are.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.io import loadmat


@dataclass
class Calibration:
    # all positions are 0-based
    y_ref: float               # still-water surface row (in the ROI)
    rest_center_x: float       # global x of the tank centre at rest
    px_to_mm: float
    rest: tuple[float, float, float, float]  # cxL, cyL, cxR, cyR in the dot ROI
    tpl_l: np.ndarray | None
    tpl_r: np.ndarray | None
    offset_l: int              # px from the tank centre to the left wall (negative)
    offset_r: int
    dot_enhance: bool = False
    roi_dots_matlab: tuple[int, int, int, int] | None = None  # y_min, y_max, x_min, x_max


def _scalar(S, k, default=np.nan):
    if k not in S:
        return default
    return float(np.asarray(S[k]).ravel()[0])


def _arr(S, k):
    if k not in S:
        return None
    a = np.asarray(S[k])
    return a if a.size else None


def load_matlab_calibration(decay_mat: Path, wall_offsets_mat: Path) -> Calibration:
    """Reads ``calibracao_decaimento.mat`` and ``offsets_paredes.mat``."""
    S = loadmat(decay_mat)
    P = loadmat(wall_offsets_mat)
    roi_d = None
    if "cal_y_dot_min" in S:
        roi_d = tuple(int(_scalar(S, k)) for k in ("cal_y_dot_min", "cal_y_dot_max", "cal_x_dot_min", "cal_x_dot_max"))
    return Calibration(
        y_ref=_scalar(S, "y_ref_local") - 1,
        rest_center_x=_scalar(S, "ref_centro_global") - 1,
        px_to_mm=_scalar(S, "px_to_mm_calib"),
        rest=tuple(_scalar(S, k) - 1 for k in ("ref_cx_L_rest", "ref_cy_L_rest", "ref_cx_R_rest", "ref_cy_R_rest")),
        tpl_l=_arr(S, "template_L"),
        tpl_r=_arr(S, "template_R"),
        offset_l=int(_scalar(P, "offset_L_px")),
        offset_r=int(_scalar(P, "offset_R_px")),
        dot_enhance=bool(_scalar(S, "cal_usar_realce_dot", 0)),
        roi_dots_matlab=roi_d,
    )


def check_compatible(cal: Calibration, roi_dots_matlab: tuple[int, int, int, int], dot_enhance: bool) -> None:
    """Same checks as BLOCK 3.7 of V12 (dot ROI and enhancement flag)."""
    if cal.roi_dots_matlab is not None and cal.roi_dots_matlab != tuple(roi_dots_matlab):
        raise ValueError(
            f"Calibration INCOMPATIBLE with the dot ROI: saved={cal.roi_dots_matlab} "
            f"current={tuple(roi_dots_matlab)}. Recalibrate."
        )
    if cal.dot_enhance != dot_enhance:
        raise ValueError(
            f"Dot enhancement INCOMPATIBLE: calibration made with dot_enhance={cal.dot_enhance}, "
            f"config has {dot_enhance}."
        )
