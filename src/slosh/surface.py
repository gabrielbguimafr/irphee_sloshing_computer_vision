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

from .i18n import N_, tr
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
    "V": N_("HSV value (brightness)"),
    "S": N_("HSV saturation"),
    "RG": N_("R − G"),
    "M": N_("R + B − 2G (magenta − green)"),
    "L": N_("BT.709 luma (brightness)"),
    "R": N_("red channel"),
    "G": N_("green channel"),
    "B": N_("blue channel"),
    "Lab_L": N_("CIE L* lightness"),
    "Lab_a": N_("CIE a* (red + / green −)"),
    "Lab_b": N_("CIE b* (yellow + / blue −)"),
    "color": N_("projection air colour → liquid colour"),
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
    """In the language of the interface (English unless the GUI chose another: see slosh.i18n)."""
    ch, d = parse_mode(mode)
    if d == "zero_cross":
        return tr("zero crossing of R + B − 2G")
    text = tr("{channel}, decreasing into the liquid") if d == "drop" else tr("{channel}, increasing into the liquid")
    return text.format(channel=tr(CHANNELS[ch]))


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


TEMPORAL_CHECKS = ("robust", "v12")
JUMP_THRESHOLD_PX = 300.0    # V12: a column that moves more than this between two frames is a jump
JUMP_FRACTION = 0.05         # robust: the frame is a jump only when > 5 % of the columns jump
MAX_HOLD_FRAMES = 5          # robust: at most this many frames in a row keep the previous profile


def filter_profile(
    profile: np.ndarray,
    col_l: int,
    col_r: int,
    mode: str = "v12",
    outlier_window: int = 25,
    median_window: int = 21,
    mask: bool = True,
) -> np.ndarray:
    """Spatial part of PART 3 of V12: filloutliers -> fillmissing(pchip) -> movmedian
    (-> NaN outside ``[col_l, col_r]`` when ``mask``).

    ``"v12"``: on the whole ROI width, with MATLAB's linear / pchip extrapolation
    at the ends. Near a wall the detection often follows the meniscus or the
    reflection on the wall; the extrapolation then carries that slope beyond
    the wall and the moving median brings it back into the last columns, which
    can end hundreds of pixels below the surface (0955 of 064_4000: 1150 px in a
    1011-px ROI).

    ``"robust"``: the same filters on the columns between the walls only, with
    the end values held (``'EndValues', 'nearest'``). No extrapolation, so the
    profile stays within the range of the detected rows.
    """
    if mode == "v12":
        p = filloutliers_linear_movmedian(profile, outlier_window)
        p = fillmissing_pchip(p)
        p = movmedian(p, median_window)
    else:
        p = np.full(np.shape(profile), np.nan)
        seg = np.asarray(profile, dtype=float)[col_l : col_r + 1]
        seg = filloutliers_linear_movmedian(seg, outlier_window, end_values="nearest")
        seg = fillmissing_pchip(seg, end_values="nearest")
        p[col_l : col_r + 1] = movmedian(seg, median_window)
    return _mask(p, col_l, col_r) if mask else p


def _mask(p: np.ndarray, col_l: int, col_r: int) -> np.ndarray:
    p = p.copy()
    p[:col_l] = np.nan
    p[col_r + 1 :] = np.nan
    return p


def is_jump(p: np.ndarray, ref: np.ndarray | None, mode: str = "v12",
            jump_threshold: float = JUMP_THRESHOLD_PX) -> bool:
    """True when ``p`` jumped from ``ref`` (temporal check of V12).

    ``"v12"``: one column that moved more than ``jump_threshold`` is enough.
    ``"robust"``: more than ``JUMP_FRACTION`` of the columns compared must
    have moved — one bad column near a wall no longer rejects the whole surface.
    """
    if ref is None:
        return False
    d = np.abs(p - ref)
    ok = ~np.isnan(d)
    if not ok.any():
        return False
    if mode == "v12":
        return bool(np.nanmax(d) > jump_threshold)
    return bool(np.count_nonzero(d[ok] > jump_threshold) > JUMP_FRACTION * np.count_nonzero(ok))


class TemporalCheck:
    """Temporal check of PART 3, frame after frame: keeps the previous profile
    when the new one jumped.

    ``"v12"``: compared with the profile kept at the previous frame. Once a bad
    profile is kept, every later frame is compared with it, and the surface can
    stay frozen for many frames (0955 of 064_4000: 30 frames, 0.5 s).

    ``"robust"``: a new profile is also accepted when it agrees with the
    profile detected at the previous frame (two frames in a row that agree are
    a real movement, not a detection error), and after ``MAX_HOLD_FRAMES``
    frames kept in a row.
    """

    def __init__(self, mode: str = "v12", jump_threshold: float = JUMP_THRESHOLD_PX):
        self.mode = mode
        self.jump_threshold = jump_threshold
        self.kept: np.ndarray | None = None        # profile used at the previous frame
        self.candidate: np.ndarray | None = None   # profile detected at the previous frame
        self.held = 0                              # frames kept in a row
        self.n_held = 0                            # frames kept in total

    def __call__(self, p: np.ndarray, col_l: int, col_r: int) -> np.ndarray:
        """``p`` = profile of this frame from :func:`filter_profile` with
        ``mask=False`` (V12 compares it before the mask). Returns the profile to
        use, NaN outside ``[col_l, col_r]``."""
        out = p
        if is_jump(p, self.kept, self.mode, self.jump_threshold):
            accept = self.mode != "v12" and (
                self.held >= MAX_HOLD_FRAMES
                or not is_jump(p, self.candidate, self.mode, self.jump_threshold))
            if not accept:
                out = self.kept.copy()
        if out is p:
            self.held = 0
        else:
            self.held += 1
            self.n_held += 1
        out = _mask(out, col_l, col_r)
        self.candidate, self.kept = _mask(p, col_l, col_r), out
        return out


def postprocess_profile(
    profile: np.ndarray,
    prev_profile: np.ndarray | None,
    col_l: int,
    col_r: int,
    jump_threshold: float = JUMP_THRESHOLD_PX,
    outlier_window: int = 25,
    median_window: int = 21,
    mode: str = "v12",
) -> np.ndarray:
    """PART 3 of V12 for one frame: filloutliers -> fillmissing(pchip) ->
    movmedian -> temporal check -> mask. Stateless: the frame-by-frame rules of
    ``"robust"`` live in :class:`TemporalCheck`."""
    p = filter_profile(profile, col_l, col_r, mode, outlier_window, median_window, mask=False)
    if is_jump(p, prev_profile, mode, jump_threshold):
        p = prev_profile
    return _mask(p, col_l, col_r)
