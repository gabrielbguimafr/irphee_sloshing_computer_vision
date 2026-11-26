"""Calibration data: what the processing needs to know about the setup.

Two sources are understood:

* the **slosh calibration** (``calibration.json``), written by
  ``slosh calibrate`` (see ``slosh.calibrate``) — the default;
* the two MATLAB files ``calibracao_decaimento.mat`` and
  ``offsets_paredes.mat`` (calibrar_por_decaimento.m / calibrar_paredes.m),
  still accepted so older series keep working. Their field names are the
  MATLAB ones and are kept as they are.

:func:`load_for_config` picks the right one for a configuration.
:func:`export_matlab` writes a slosh calibration in the MATLAB format, so the
MATLAB V12 code can use a calibration made in Python.

Coordinates: 0-based pixels. ``*_global`` = full video frame, ``roi`` = the
free-surface ROI, ``dots`` = the dot ROI.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
from scipy.io import loadmat, savemat

FORMAT = "slosh-calibration"
FORMAT_VERSION = 1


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
    roi_matlab: tuple[int, int, int, int] | None = None       # surface ROI used (slosh files only)
    source: str = ""           # file(s) it was read from
    decoder: str | None = None       # video decoder used to calibrate (None: unknown, e.g. MATLAB)
    filter_mode: str | None = None   # surface filter used to find y_ref
    # still water as a straight line in the image (fitted on the median rest
    # profile): row = row_at_centre + slope · (x_global − rest_center_x).
    # None for calibrations without a rest profile (MATLAB files).
    still_water_line: tuple[float, float] | None = None   # (row_at_centre, slope in rows per column)

    def center_shift(self, mode: str = "dots") -> float:
        """px from the mid-point of the dots to the tank centre used for the CM.

        ``"dots"``: 0 (V12). ``"walls"``: the mid-point of the inner walls,
        ``(offset_l + offset_r) / 2`` — the walls are fixed to the dots, so the
        shift is the same in every frame.
        """
        return (self.offset_l + self.offset_r) / 2 if mode == "walls" else 0.0

    def y_ref_rows(self, x_global: np.ndarray, mode: str = "flat"):
        """Still-water row of each column (``x_global``: global 0-based x).

        ``"flat"``: the single row ``y_ref`` (V12), returned as a float.
        ``"tilted"``: the fitted line, one row per column (array).
        """
        if mode == "flat":
            return float(self.y_ref)
        if self.still_water_line is None:
            raise ValueError("y_ref_mode = \"tilted\" needs a calibration with the rest profile "
                             "(made by slosh calibrate / the Calibration page); this one has none")
        row_c, slope = self.still_water_line
        return row_c + slope * (np.asarray(x_global, float) - self.rest_center_x)


def fit_still_water_line(profile, col_l: int, col_r: int, roi_x0: int, x_centre: float,
                         level: float | None = None) -> tuple[float, float] | None:
    """Straight line through the median rest profile (ROI rows per ROI column),
    between ``col_l`` and ``col_r``, robust to the meniscus and wrong columns
    (refitted without the points beyond 3σ). Returns ``(row at x_centre,
    slope)`` in global x, or None with too few points. ``level``: force the
    row at the centre (still water marked by hand: only the slope is used)."""
    p = np.asarray(profile, float)
    cols = np.arange(max(0, col_l), min(p.size - 1, col_r) + 1)
    if cols.size < 10:
        return None
    x = cols + roi_x0 - x_centre
    y = p[cols]
    keep = np.isfinite(y)
    if keep.sum() < 10:
        return None
    for _ in range(3):
        a, b = np.polyfit(x[keep], y[keep], 1)
        r = y - (a * x + b)
        s = max(np.nanstd(r[keep]), 0.5)
        new = np.isfinite(y) & (np.abs(r) <= 3 * s)
        if new.sum() < 10 or (new == keep).all():
            break
        keep = new
    return (float(b) if level is None else float(level)), float(a)


# =========================================================================
# MATLAB files
# =========================================================================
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
        source=f"{decay_mat} + {wall_offsets_mat}",
    )


def export_matlab(cal: Calibration, folder: Path, walls: dict | None = None) -> tuple[Path, Path]:
    """Writes ``calibracao_decaimento.mat`` and ``offsets_paredes.mat`` (MATLAB
    names, 1-based) so COD_IRPHE_V12.m can load a calibration made by slosh.

    ``walls``: the "walls" part of a slosh calibration file (dot clicks and
    templates of the wall step), stored as MATLAB stores them.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    cxL, cyL, cxR, cyR = cal.rest
    tpl = lambda t: np.asarray(t, np.uint8) if t is not None else np.zeros((0, 0), np.uint8)  # noqa: E731
    decay = {
        "y_ref_local": float(cal.y_ref + 1),
        "ref_centro_global": float(cal.rest_center_x + 1),
        "px_to_mm_calib": float(cal.px_to_mm),
        "ref_cx_L_rest": cxL + 1, "ref_cx_R_rest": cxR + 1, "ref_cy_L_rest": cyL + 1, "ref_cy_R_rest": cyR + 1,
        "template_L": tpl(cal.tpl_l), "template_R": tpl(cal.tpl_r),
        "cal_usar_realce_dot": np.uint8(cal.dot_enhance),
    }
    if cal.roi_dots_matlab is not None:
        for k, v in zip(("cal_y_dot_min", "cal_y_dot_max", "cal_x_dot_min", "cal_x_dot_max"), cal.roi_dots_matlab):
            decay[k] = float(v)
    offsets = {"offset_L_px": float(cal.offset_l), "offset_R_px": float(cal.offset_r)}
    if walls:
        offsets["mid_col_calib"] = float(walls["mid_col_roi"] + 1)
        (lx, ly), (rx, ry) = walls["dot_left_dots"], walls["dot_right_dots"]
        offsets.update({"ref_cx_L_par": lx + 1, "ref_cy_L_par": ly + 1, "ref_cx_R_par": rx + 1, "ref_cy_R_par": ry + 1,
                        "tpl_paredes_L": tpl(walls.get("template_left")), "tpl_paredes_R": tpl(walls.get("template_right"))})
    p_decay, p_off = folder / "calibracao_decaimento.mat", folder / "offsets_paredes.mat"
    savemat(p_decay, decay)
    savemat(p_off, offsets)
    return p_decay, p_off


# =========================================================================
# slosh calibration file (JSON)
# =========================================================================
def _plain(v):
    """JSON-friendly value (arrays -> lists, NaN -> None)."""
    if isinstance(v, np.ndarray):
        return v.tolist()
    if isinstance(v, (np.floating, float)):
        return None if not np.isfinite(v) else float(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    return v


def save_calibration_file(path: Path, data: dict) -> Path:
    """Writes the calibration document (see ``slosh.calibrate.CalibrationResult.to_dict``)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {"format": FORMAT, "version": FORMAT_VERSION,
           "created": datetime.now().isoformat(timespec="seconds"),
           "coordinates": "0-based pixels; *_global = full video frame, *_roi = surface ROI, "
                          "*_dots = dot ROI; ROIs as in the config (MATLAB 1-based, inclusive)"}
    doc.update(_plain(data))
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
    return path


def read_calibration_file(path: Path) -> dict:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("format") != FORMAT:
        raise ValueError(f"{path} is not a slosh calibration file")
    if int(d.get("version", 0)) > FORMAT_VERSION:
        raise ValueError(f"{path}: calibration format v{d['version']} is newer than this slosh (v{FORMAT_VERSION})")
    return d


def calibration_from_dict(d: dict, source: str = "") -> Calibration:
    rest, walls, setup = d["rest"], d["walls"], d["setup"]
    tpl = lambda k: None if d["templates"].get(k) is None else np.asarray(d["templates"][k], np.uint8)  # noqa: E731
    nan = lambda v: np.nan if v is None else float(v)  # noqa: E731
    (lx, ly), (rx, ry) = rest["dot_left_dots"], rest["dot_right_dots"]
    line = None
    if rest.get("still_water_line"):                  # written since the tilted mode exists
        line = tuple(float(v) for v in rest["still_water_line"])
    elif rest.get("mean_profile_roi") and rest.get("columns_roi"):   # older files: fitted here
        prof = [np.nan if v is None else v for v in rest["mean_profile_roi"]]
        manual = rest.get("y_ref_source") == "manual"
        line = fit_still_water_line(prof, *rest["columns_roi"], int(setup["roi"][2]) - 1,
                                    float(rest["center_x_global"]), float(rest["y_ref_roi"]) if manual else None)
    return Calibration(
        y_ref=float(rest["y_ref_roi"]),
        rest_center_x=float(rest["center_x_global"]),
        px_to_mm=float(rest["px_to_mm"]),
        rest=(nan(lx), nan(ly), nan(rx), nan(ry)),
        tpl_l=tpl("left"), tpl_r=tpl("right"),
        offset_l=int(walls["offset_left_px"]), offset_r=int(walls["offset_right_px"]),
        dot_enhance=bool(setup["dot_enhance"]),
        roi_dots_matlab=tuple(int(v) for v in setup["roi_dots"]),
        roi_matlab=tuple(int(v) for v in setup["roi"]),
        source=source,
        decoder=setup.get("decoder", "opencv"),      # files before the decoder option: OpenCV
        filter_mode=setup.get("filter_mode"),
        still_water_line=line,
    )


def load_calibration(path: Path) -> Calibration:
    """Reads a slosh ``calibration.json``."""
    return calibration_from_dict(read_calibration_file(path), str(path))


# =========================================================================
# choosing the calibration of a configuration
# =========================================================================
def load_for_config(cfg, log=print) -> Calibration:
    """The calibration a configuration uses, already checked against it.

    1. ``[paths] calibration`` (default ``<output_data>/calibration.json``)
       when the file exists — the slosh calibration;
    2. otherwise the MATLAB pair ``decay_calibration`` + ``wall_offsets``;
    3. otherwise an error that says how to calibrate.
    """
    if cfg.calibration is not None and Path(cfg.calibration).is_file():
        cal = load_calibration(cfg.calibration)
    elif cfg.decay_calibration and cfg.wall_offsets and cfg.decay_calibration.is_file() and cfg.wall_offsets.is_file():
        cal = load_matlab_calibration(cfg.decay_calibration, cfg.wall_offsets)
        log(f"Note: using the MATLAB calibration ({cfg.decay_calibration.name} + {cfg.wall_offsets.name}); "
            f"`slosh calibrate` creates {Path(cfg.calibration).name if cfg.calibration else 'calibration.json'}.")
    else:
        raise FileNotFoundError(
            f"No calibration found: {cfg.calibration} does not exist and no MATLAB calibration is set. "
            "Run `slosh calibrate <config.toml>` first.")
    r0 = cfg.roi_dots
    check_compatible(cal, (r0.y0 + 1, r0.y1, r0.x0 + 1, r0.x1), cfg.dot_enhance,
                     (cfg.roi.y0 + 1, cfg.roi.y1, cfg.roi.x0 + 1, cfg.roi.x1))
    for what, made, now in (("decoder", cal.decoder, cfg.decoder), ("filter_mode", cal.filter_mode, cfg.filter_mode)):
        if made is not None and made != now:
            log(f"WARNING: calibration made with {what} = {made!r}, the config uses {now!r}: "
                f"y_ref and the templates may be slightly off — consider running `slosh calibrate` again.")
    return cal


def check_compatible(cal: Calibration, roi_dots_matlab: tuple[int, int, int, int], dot_enhance: bool,
                     roi_matlab: tuple[int, int, int, int] | None = None) -> None:
    """Same checks as BLOCK 3.7 of V12 (dot ROI and enhancement flag), plus the
    surface ROI for slosh calibrations (y_ref and the walls are ROI coordinates)."""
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
    # y_ref is a row of the surface ROI: only its top (y_min) matters (the
    # walls are relative to the tank centre, and x may change per frequency)
    if roi_matlab is not None and cal.roi_matlab is not None and cal.roi_matlab[0] != roi_matlab[0]:
        raise ValueError(
            f"Calibration INCOMPATIBLE with the surface ROI: made with y_min={cal.roi_matlab[0]}, "
            f"config has y_min={roi_matlab[0]}. Recalibrate (y_ref is a row of the ROI)."
        )
