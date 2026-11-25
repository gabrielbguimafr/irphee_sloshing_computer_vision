"""Free-surface detection (port of detectar_superficie.m + PART 3 of V12).

The MATLAB version walks the columns one by one. Here the same computation is
done for all columns at once:

* ``movmean`` is applied to the whole column (cropped at ``y_max_search``).
  The values only differ from the "per window" version in the ``n_edge``
  pixels at each end of the window, which the original algorithm zeroes
  anyway — so the result is identical.
* Rows outside each column's search window are zeroed, exactly as MATLAB
  zeroes the edges; ``argmin``/``argmax`` return the first index, like
  MATLAB ``min``/``max``.

0-based coordinates: ``profile[c]`` is the (0-based) ROI row of column ``c``.

Filters
-------
A filter turns the RGB image into one scalar channel; in each column the
surface is the strongest change of that channel going DOWN (air -> liquid):

* ``<channel>_drop`` — the liquid is lower in the channel (e.g. darker);
* ``<channel>_rise`` — the liquid is higher in the channel;
* ``M_zero_cross`` — zero crossing of the M channel (V12 special case).

Channels (all scaled to roughly 0–1):

=========  ==================================================================
``V``      HSV value, max(R, G, B) — brightness (V12, amber water)
``S``      HSV saturation (V12)
``RG``     R − G (V12)
``M``      R + B − 2G, magenta/green (V12)
``L``      BT.709 luma 0.2126 R + 0.7152 G + 0.0722 B (brightness only)
``R``      red channel (also ``G``, ``B``; e.g. ``B_drop`` for yellow dyes)
``Lab_L``  CIE L* lightness
``Lab_a``  CIE a* (red + / green −): red, pink or green dyes
``Lab_b``  CIE b* (yellow + / blue −): yellow, amber or blue dyes
``color``  projection on the line air colour -> liquid colour
           (``[detection] air_rgb`` / ``liquid_rgb``): 0 = air, 1 = liquid.
           Works with any dye; ``slosh calibrate`` prints both colours
           measured on the rest frames.
=========  ==================================================================

The V12 names (``V_drop``, ``S_rise``, ``RG_rise``, ``M_rise``,
``M_zero_cross``) keep their V12 thresholds; the others default to
``±DEFAULT_THRESHOLD``. ``[detection] threshold`` overrides any of them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import cv2
import numpy as np

from .matlab_compat import (
    fillmissing_pchip,
    filloutliers_linear_movmedian,
    movmean_axis0,
    movmedian,
    round_half_away,
)

DEFAULT_THRESHOLDS = {           # V12 values (gradient of the movmean'ed channel)
    "V_drop": -0.001,
    "S_rise": 0.005,
    "RG_rise": 0.01,
    "M_rise": 0.01,
    "M_zero_cross": 0.0,
}
DEFAULT_THRESHOLD = 0.002        # |threshold| of the other filters
CHANNELS = {
    "V": "HSV value (brightness)",
    "S": "HSV saturation",
    "RG": "R − G",
    "M": "R + B − 2G (magenta − green)",
    "L": "BT.709 luma (brightness)",
    "R": "red channel",
    "G": "green channel",
    "B": "blue channel",
    "Lab_L": "CIE L* lightness",
    "Lab_a": "CIE a* (red + / green −)",
    "Lab_b": "CIE b* (yellow + / blue −)",
    "color": "projection air colour → liquid colour",
}
DIRECTIONS = ("drop", "rise")
MODES = tuple(f"{c}_{d}" for c in CHANNELS for d in DIRECTIONS) + ("M_zero_cross",)
_MODE_RX = re.compile(r"^(?P<ch>.+)_(?P<dir>drop|rise)$")


def parse_mode(mode: str) -> tuple[str, str]:
    """``"Lab_b_rise"`` -> ``("Lab_b", "rise")``; ``"M_zero_cross"`` -> ``("M", "zero_cross")``."""
    if mode == "M_zero_cross":
        return "M", "zero_cross"
    m = _MODE_RX.match(str(mode))
    if not m or m["ch"] not in CHANNELS:
        raise ValueError(f"invalid filter_mode: {mode!r}. Use <channel>_drop or <channel>_rise "
                         f"with channel in {tuple(CHANNELS)}, or M_zero_cross")
    return m["ch"], m["dir"]


def describe_mode(mode: str) -> str:
    ch, d = parse_mode(mode)
    if d == "zero_cross":
        return "zero crossing of R + B − 2G"
    return f"{CHANNELS[ch]}, {'decreasing' if d == 'drop' else 'increasing'} into the liquid"


def _rgb_f(roi_rgb):
    return roi_rgb.astype(np.float32) / np.float32(255.0)


def detection_channel(roi_rgb: np.ndarray, mode: str, liquid_rgb=None, air_rgb=None) -> np.ndarray:
    """Scalar channel used for detection. ``roi_rgb`` in RGB order, uint8 (H, W, 3)."""
    ch, _ = parse_mode(mode)
    if ch == "V":  # HSV V = max(R,G,B)
        return roi_rgb.max(axis=2).astype(float) / 255.0
    if ch == "S":  # HSV S = (max-min)/max
        mx = roi_rgb.max(axis=2).astype(float)
        mn = roi_rgb.min(axis=2).astype(float)
        return (mx - mn) / np.maximum(mx, 1.0)
    if ch in ("R", "G", "B"):
        return roi_rgb[..., "RGB".index(ch)].astype(float) / 255.0
    if ch == "RG":
        return (roi_rgb[..., 0].astype(float) - roi_rgb[..., 1]) / 255.0
    if ch == "M":
        r, g, b = (roi_rgb[..., j].astype(float) for j in range(3))
        return (r + b - 2.0 * g) / 255.0
    if ch == "L":
        return _rgb_f(roi_rgb) @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    if ch.startswith("Lab_"):
        lab = cv2.cvtColor(np.ascontiguousarray(_rgb_f(roi_rgb)), cv2.COLOR_RGB2Lab)
        return lab[..., ("Lab_L", "Lab_a", "Lab_b").index(ch)] / np.float32(100.0)
    if ch == "color":
        if liquid_rgb is None or air_rgb is None:
            raise ValueError("filter_mode color_* needs [detection] liquid_rgb and air_rgb")
        air = np.asarray(air_rgb, np.float32)
        d = np.asarray(liquid_rgb, np.float32) - air
        n2 = float(d @ d)
        if n2 < 1.0:
            raise ValueError("[detection] liquid_rgb and air_rgb are (almost) the same colour")
        return (roi_rgb.astype(np.float32) - air) @ (d / np.float32(n2))
    raise AssertionError(ch)


def _channel_int(roi_rgb: np.ndarray, mode: str) -> np.ndarray | None:
    """Same channel as ``detection_channel`` times 255, as integers (None if not integer)."""
    ch, _ = parse_mode(mode)
    if ch == "V":
        return roi_rgb.max(axis=2).astype(np.int32)
    if ch in ("R", "G", "B"):
        return roi_rgb[..., "RGB".index(ch)].astype(np.int32)
    if ch == "RG":
        return roi_rgb[..., 0].astype(np.int32) - roi_rgb[..., 1]
    if ch == "M":
        r = roi_rgb[..., 0].astype(np.int32)
        return r + roi_rgb[..., 2] - 2 * roi_rgb[..., 1].astype(np.int32)
    return None


@dataclass
class SurfaceParams:
    mode: str = "V_drop"
    search_window: int = 200
    movmean_w: int = 9
    threshold: float | None = None
    min_water_length: int = 50  # M_zero_cross only
    liquid_rgb: tuple[float, float, float] | None = None   # color_* only
    air_rgb: tuple[float, float, float] | None = None

    def __post_init__(self):
        self.channel, self.direction = parse_mode(self.mode)

    def thr(self) -> float:
        if self.threshold is not None:
            return self.threshold
        if self.mode in DEFAULT_THRESHOLDS:
            return DEFAULT_THRESHOLDS[self.mode]
        return -DEFAULT_THRESHOLD if self.direction == "drop" else DEFAULT_THRESHOLD

    @classmethod
    def from_config(cls, cfg, search_window: int | None = None) -> "SurfaceParams":
        return cls(mode=cfg.filter_mode,
                   search_window=cfg.search_window if search_window is None else search_window,
                   threshold=cfg.threshold, liquid_rgb=cfg.liquid_rgb, air_rgb=cfg.air_rgb)


def detect_surface(
    roi_rgb: np.ndarray,
    col_l: int,
    col_r: int,
    prev_profile: np.ndarray,
    y_ref,                     # still-water row: a number, or one per ROI column (tilted mode)
    y_max_search: int,
    p: SurfaceParams,
) -> np.ndarray:
    """Raw surface profile (0-based row per column; NaN = no detection).

    Parameters mirror MATLAB's ``det_params``: ``col_l..col_r`` inclusive
    (0-based); ``y_max_search`` = number of ROI rows searched (same number as
    in MATLAB); ``y_ref`` 0-based.
    """
    h, w = roi_rgb.shape[:2]
    ymb = min(int(y_max_search), h)
    profile = np.full(w, np.nan)
    if col_r < col_l:
        return profile

    cols = np.arange(col_l, col_r + 1)
    ref = prev_profile[cols]
    y_ref = np.asarray(y_ref, float)
    ref = np.where(np.isnan(ref), y_ref[cols] if y_ref.ndim else y_ref, ref)   # one row, or one per column
    # Search window (converted from 1-based: y1 >= 5 -> 4 in 0-based).
    # A NaN reference (possible in the free-decay calibration) searches the
    # whole band, because MATLAB max/min ignore NaN: max(5, NaN) = 5.
    no_ref = np.isnan(ref)
    refv = np.where(no_ref, 0.0, ref)
    y1 = np.where(no_ref, 4, np.maximum(4, round_half_away(refv - p.search_window)))
    y2 = np.where(no_ref, ymb - 1, np.minimum(ymb - 1, round_half_away(refv + p.search_window)))
    ok = y2 > y1
    if not ok.any():          # every window empty (MATLAB skips every column)
        return profile

    # Only the band of rows that some column searches (+ movmean margin).
    # MATLAB converts the channel on the whole ROI; the result is the same.
    pad = p.movmean_w
    r0 = max(0, int(y1.min()) - pad)
    r1 = min(ymb, int(y2.max()) + 1 + pad)
    y1 = y1 - r0
    y2 = y2 - r0
    band_rows = r1 - r0

    if p.direction == "zero_cross":
        # TODO(parity): MATLAB applies movmean only inside each column's
        # window; here it is applied to the whole column (differs in the
        # 4 px at the window ends).
        C = detection_channel(roi_rgb[r0:r1, col_l : col_r + 1], p.mode)
        S = movmean_axis0(C, p.movmean_w)
        for j in np.nonzero(ok)[0]:
            v = _zero_cross_column(S[y1[j] : y2[j] + 1, j], ref[j] - y1[j], p.min_water_length)
            if v is not None:
                profile[cols[j]] = r0 + y1[j] + v
        return profile

    # movmean + central gradient on all columns at once.
    # For the integer channels (V, R-G, M) the window sums are done in
    # integers (exact): the gradient becomes num/den with an integer num, so
    # ties (common, since pixels are quantised in 1/255) are always resolved
    # by the first index, independently of rounding.
    # In the region used, every movmean window is complete (the incomplete
    # ones fall in the zeroed edges), so the divisor is constant.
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
        C = detection_channel(roi_rgb[r0:r1, col_l : col_r + 1], p.mode, p.liquid_rgb, p.air_rgb)
        S = movmean_axis0(np.asarray(C, float), p.movmean_w)
        den = 2.0
    num = np.zeros_like(S)
    num[1:-1] = S[2:] - S[:-2]

    length = y2 - y1 + 1
    n_edge = np.minimum(5, length // 4)
    rows = np.arange(band_rows)[:, None]
    inside = (rows >= (y1 + n_edge)[None, :]) & (rows <= (y2 - n_edge)[None, :])
    num = np.where(inside, num, 0)

    thr = p.thr()
    ar = np.arange(num.shape[1])
    if p.direction == "drop":
        idx = np.argmin(num, axis=0)
        accept = num[idx, ar] / den < thr
    else:
        idx = np.argmax(num, axis=0)
        accept = num[idx, ar] / den > thr

    accept &= ok
    profile[cols[accept]] = r0 + idx[accept]
    return profile


def _zero_cross_column(c_smooth: np.ndarray, ref_local: float, min_len: int):
    """Zero crossing of the M channel (literal port of the M_zero_cross branch)."""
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
    profile: np.ndarray,
    prev_profile: np.ndarray | None,
    col_l: int,
    col_r: int,
    jump_threshold: float = 300.0,
    outlier_window: int = 25,
    median_window: int = 21,
) -> np.ndarray:
    """PART 3 of V12: filloutliers -> fillmissing(pchip) -> movmedian -> temporal check -> mask."""
    p = filloutliers_linear_movmedian(profile, outlier_window)
    p = fillmissing_pchip(p)
    p = movmedian(p, median_window)
    if prev_profile is not None:
        d = np.abs(p - prev_profile)
        if np.any(~np.isnan(d)) and np.nanmax(d) > jump_threshold:
            p = prev_profile.copy()
    p = p.copy()
    p[:col_l] = np.nan
    p[col_r + 1 :] = np.nan
    return p
