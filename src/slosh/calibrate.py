"""Calibration of the setup, without MATLAB.

Port of the two MATLAB routines, with the same procedure and the same numbers:

1. **Walls and dots** (``calibrar_paredes.m``): on one frame of a video with
   the tank at rest (default: frame 5 of the first run), the user marks four
   points — the inner edge of the left and right walls and the centre of the
   left and right tracking dots. From them:

   - tank centre = mean x of the two dots (``mid_col``);
   - wall offsets = wall x − centre (px, constant in the tank frame);
   - dot positions in the dot ROI (seeds for the tracking);
   - dot templates, 25×25 px around each dot (for the NCC tracking).

2. **Rest state** (``calibrar_por_decaimento.m``): on the last frames of the
   free-decay video (motor stopped, liquid at rest):

   - the dots are tracked with the templates (or, without templates, with the
     morphological detector ``detectar_dots.m``) → rest position of each dot
     and of the tank centre (median over the frames);
   - the free surface is detected with EXACTLY the algorithm of the
     processing (same channel, window, filters), between the walls → the
     still-water row ``y_ref`` (median over columns and frames), so ``y_ref``
     agrees pixel by pixel with what the processing detects;
   - the scale ``px_to_mm``: from ``dots_distance_mm`` when given, otherwise
     the fixed value of the config (as in V12).

Nothing here opens a window: the four points come in as a :class:`WallPicks`
(from the interface, from a file, or from the small picker of
``slosh calibrate``). Every function accepts ``log`` (text) and ``progress``
(``progress(stage, i, n)``) callbacks for the interface.

Coordinates are 0-based pixels: ``*_global`` = full video frame, ``*_roi`` =
free-surface ROI, ``*_dots`` = dot ROI.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .calibration import Calibration, fit_still_water_line, read_calibration_file, save_calibration_file
from .config import Config
from .dots import BlobParams, detect_dots_blobs, detect_dots_template, enhance_dot, extract_template
from .matlab_compat import fillmissing_pchip, filloutliers_linear_movmedian, round_half_away
from .surface import SurfaceParams, detect_surface, postprocess_profile
from .video import Region, VideoSource

# parameters of calibrar_por_decaimento.m for the template tracking of the rest frames
REST_SEARCH_X, REST_SEARCH_Y, REST_SCORE_MIN = 30, 15, 0.3
BOOTSTRAP_OUTLIER_WINDOW = 30     # filloutliers(…, 'movmedian', 30) of the bootstrap


def _nanmedian(a, axis=None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmedian(np.asarray(a, float), axis=axis)


def _xy(v) -> tuple[float, float]:
    return float(v[0]), float(v[1])


def read_frame(video: Path, k: int, decoder: str = "opencv") -> np.ndarray:
    """Frame ``k`` (1-based, like MATLAB ``read(vid, k)``) in RGB."""
    with VideoSource(video, decoder) as vs:
        for _k, frame in vs.frames(k, k):
            return frame[..., ::-1].copy()
    raise ValueError(f"{video}: frame {k} could not be read")


class VideoFrames:
    """Frames of a video file for :func:`calibrate_rest`.

    Any object with ``name``, ``fps``, ``n_frames`` and ``frames(first, last)``
    (yielding ``(k, frame_bgr)``, 1-based ``k``) can replace it — e.g. frames
    already in memory (tests, or an interface that has decoded them).
    """

    def __init__(self, path: Path, decoder: str = "opencv", region=None):
        self.path = Path(path)
        self.name = self.path.name
        self.decoder, self.region = decoder, region
        with VideoSource(self.path, decoder, region) as vs:
            self.fps, self.n_frames = vs.fps, vs.n_frames
            self.describe = vs.describe()

    def frames(self, first: int, last: int):
        with VideoSource(self.path, self.decoder, self.region) as vs:
            yield from vs.frames(first, last, "seek")


# =========================================================================
# 1. walls and dots
# =========================================================================
@dataclass
class WallPicks:
    """The four points marked by the user, in FULL-FRAME 0-based pixels."""

    left_wall: tuple[float, float]
    right_wall: tuple[float, float]
    left_dot: tuple[float, float]
    right_dot: tuple[float, float]

    @classmethod
    def from_clicks(cls, clicks, origin=(0.0, 0.0)) -> "WallPicks":
        """Four clicks in the MATLAB order (wall, wall, dot, dot), each pair in
        any order (sorted by x as calibrar_paredes.m does). ``origin`` = (x, y)
        of the image clicked on, to convert to full-frame coordinates."""
        if len(clicks) != 4:
            raise ValueError(f"4 points are needed (walls, then dots); got {len(clicks)}")
        ox, oy = origin
        pts = [(float(x) + ox, float(y) + oy) for x, y in clicks]
        walls = sorted(pts[:2], key=lambda p: p[0])
        dots = sorted(pts[2:], key=lambda p: p[0])
        return cls(walls[0], walls[1], dots[0], dots[1])

    def to_dict(self) -> dict:
        return {"left_wall": list(self.left_wall), "right_wall": list(self.right_wall),
                "left_dot": list(self.left_dot), "right_dot": list(self.right_dot)}

    @classmethod
    def from_dict(cls, d: dict) -> "WallPicks":
        return cls(_xy(d["left_wall"]), _xy(d["right_wall"]), _xy(d["left_dot"]), _xy(d["right_dot"]))


@dataclass
class WallCalibration:
    offset_l: int                         # px from the tank centre to the inner left wall (< 0)
    offset_r: int                         # … to the inner right wall (> 0)
    mid_col: int                          # tank centre on the wall frame (ROI column)
    dot_l: tuple[float, float]            # dot centres in the dot ROI
    dot_r: tuple[float, float]
    tpl_l: np.ndarray | None
    tpl_r: np.ndarray | None
    picks: WallPicks | None = None
    video: str = ""
    frame: int = 0                        # 1-based
    source: str = "clicks"
    roi_image: np.ndarray | None = field(default=None, repr=False)   # ROI of the frame (check image)

    def to_dict(self) -> dict:
        return {"source": self.source, "video": self.video, "frame": self.frame,
                "picks_global": self.picks.to_dict() if self.picks else None,
                "mid_col_roi": self.mid_col, "offset_left_px": self.offset_l, "offset_right_px": self.offset_r,
                "dot_left_dots": list(self.dot_l), "dot_right_dots": list(self.dot_r),
                "template_left": self.tpl_l, "template_right": self.tpl_r}

    @classmethod
    def from_dict(cls, d: dict) -> "WallCalibration":
        tpl = lambda k: None if d.get(k) is None else np.asarray(d[k], np.uint8)  # noqa: E731
        nan = lambda p: (np.nan, np.nan) if p is None else tuple(np.nan if v is None else float(v) for v in p)  # noqa: E731
        return cls(int(d["offset_left_px"]), int(d["offset_right_px"]), int(d["mid_col_roi"]),
                   nan(d.get("dot_left_dots")), nan(d.get("dot_right_dots")), tpl("template_left"), tpl("template_right"),
                   WallPicks.from_dict(d["picks_global"]) if d.get("picks_global") else None,
                   d.get("video", ""), int(d.get("frame", 0)), d.get("source", "clicks"))


def calibrate_walls(frame_rgb: np.ndarray, cfg: Config, picks: WallPicks, log=print,
                    video: str = "", frame: int = 0) -> WallCalibration:
    """calibrar_paredes.m: offsets of the walls, dot seeds and dot templates.

    ``frame_rgb``: the whole video frame (RGB) on which ``picks`` were marked.
    """
    roi, rd = cfg.roi, cfg.roi_dots
    to_roi_x = lambda p: p[0] - roi.x0  # noqa: E731
    cxl, cxr = to_roi_x(picks.left_dot), to_roi_x(picks.right_dot)
    mid = round_half_away((cxl + cxr) / 2)
    off_l = round_half_away(to_roi_x(picks.left_wall) - mid)
    off_r = round_half_away(to_roi_x(picks.right_wall) - mid)
    # dot ROI coordinates (V12 assumed x_dot_min == x_min; done in general here)
    dot_l = (picks.left_dot[0] - rd.x0, picks.left_dot[1] - rd.y0)
    dot_r = (picks.right_dot[0] - rd.x0, picks.right_dot[1] - rd.y0)
    log(f"  Tank centre (mean of the dots): ROI column {mid}")
    log(f"  Wall offsets: L = {off_l:+d} px | R = {off_r:+d} px (distance between walls {off_r - off_l} px)")
    log(f"  Dots (dot ROI): L = ({dot_l[0]:.1f}, {dot_l[1]:.1f}) | R = ({dot_r[0]:.1f}, {dot_r[1]:.1f})")
    if not (0 <= dot_l[1] < rd.h and 0 <= dot_r[1] < rd.h):
        log("  WARNING: a dot is outside the dot ROI ([roi_dots] in the config) — check the clicks or the ROI.")

    roi_d = enhance_dot(rd.crop(frame_rgb), cfg.dot_enhance, cfg.dot_enhance_method)
    tpl_l = extract_template(roi_d, *dot_l, name="L", log=log)
    tpl_r = extract_template(roi_d, *dot_r, name="R", log=log)
    if tpl_l is not None and tpl_r is not None:
        log(f"  Templates: L = {tpl_l.shape[1]}×{tpl_l.shape[0]} px, R = {tpl_r.shape[1]}×{tpl_r.shape[0]} px")
    return WallCalibration(off_l, off_r, mid, dot_l, dot_r, tpl_l, tpl_r, picks, str(video), frame, "clicks",
                           roi.crop(frame_rgb).copy())


def walls_from_matlab(offsets_mat: Path, cfg: Config) -> WallCalibration:
    """Walls of a MATLAB ``offsets_paredes.mat`` (older files have only the offsets)."""
    from scipy.io import loadmat

    S = loadmat(offsets_mat)
    g = lambda k, d=np.nan: float(np.asarray(S[k]).ravel()[0]) if k in S and np.asarray(S[k]).size else d  # noqa: E731
    tpl = lambda k: np.asarray(S[k], np.uint8) if k in S and np.asarray(S[k]).size else None  # noqa: E731
    mid = g("mid_col_calib")
    return WallCalibration(
        int(g("offset_L_px")), int(g("offset_R_px")), int(mid) - 1 if np.isfinite(mid) else -1,
        (g("ref_cx_L_par") - 1, g("ref_cy_L_par") - 1), (g("ref_cx_R_par") - 1, g("ref_cy_R_par") - 1),
        tpl("tpl_paredes_L"), tpl("tpl_paredes_R"), None, "", 0, f"MATLAB {Path(offsets_mat).name}")


# =========================================================================
# 2. rest state (free-decay video)
# =========================================================================
@dataclass
class RestCalibration:
    video: str
    frame_start: int                      # 1-based, inclusive
    frame_end: int
    fps: float
    y_ref: int                            # still-water row (ROI)
    y_ref_bootstrap: float                # wide-search estimate (NaN when the band is empty, as in V12)
    center_x: float                       # tank centre at rest (global)
    dot_l: tuple[float, float]            # dot ROI
    dot_r: tuple[float, float]
    dot_method: str                       # "template" | "blobs"
    n_both_dots: int                      # frames with both dots detected
    px_to_mm: float
    px_to_mm_source: str
    tpl_l: np.ndarray | None
    tpl_r: np.ndarray | None
    template_source: str
    col_l: int                            # columns used for y_ref (ROI, inclusive)
    col_r: int
    mid_col: int
    mean_profile: np.ndarray = field(repr=False, default=None)        # median profile (ROI rows)
    roi_image: np.ndarray | None = field(default=None, repr=False)    # ROI of the first rest frame
    liquid_rgb: tuple[int, int, int] | None = None                    # median colours at rest
    air_rgb: tuple[int, int, int] | None = None
    scale_from: str = "walls"             # "walls" | "dots" | "fixed"
    y_ref_detected: int | None = None     # what the detection gave (y_ref may be marked by hand)
    y_ref_source: str = "detected"        # "detected" | "manual"
    still_water_line: tuple[float, float] | None = None   # (row at the centre, slope): see Calibration
    roi_x0: int = 0                       # global x of ROI column 0 (for the line)

    def to_dict(self) -> dict:
        return {"video": self.video, "frames": [self.frame_start, self.frame_end], "fps": self.fps,
                "y_ref_roi": self.y_ref, "y_ref_source": self.y_ref_source,
                "y_ref_detected_roi": self.y_ref_detected, "y_ref_bootstrap_roi": self.y_ref_bootstrap,
                "still_water_line": None if self.still_water_line is None else list(self.still_water_line),
                "scale_from": self.scale_from,
                "center_x_global": self.center_x,
                "dot_left_dots": list(self.dot_l), "dot_right_dots": list(self.dot_r),
                "dot_detection": self.dot_method, "frames_with_both_dots": self.n_both_dots,
                "px_to_mm": self.px_to_mm, "px_to_mm_source": self.px_to_mm_source,
                "template_source": self.template_source,
                "columns_roi": [self.col_l, self.col_r], "mid_col_roi": self.mid_col,
                "mean_profile_roi": self.mean_profile,
                "liquid_rgb": self.liquid_rgb, "air_rgb": self.air_rgb}


def rest_frames(n_video_frames: int, fps: float, rest_start_s: float, n: int) -> tuple[int, int]:
    """1-based [first, last] rest frames, like calibrar_por_decaimento.m: from
    ``rest_start_s``, but never beyond the last ``n`` frames of the video."""
    first = min(round_half_away(rest_start_s * fps) + 1, n_video_frames - n)
    first = max(first, 1)
    return first, min(first + n - 1, n_video_frames)


def calibrate_rest(video, cfg: Config, walls: WallCalibration, log=print, progress=None) -> RestCalibration:
    """calibrar_por_decaimento.m: rest position of the dots/tank, ``y_ref`` and scale.

    ``video``: path of the free-decay video, or a frame source (see :class:`VideoFrames`).
    """
    roi, rd, cp = cfg.roi, cfg.roi_dots, cfg.calib
    progress = progress or (lambda *_a: None)
    src = video if hasattr(video, "frames") else VideoFrames(video, cfg.decoder, Region.union(roi, rd))
    fps, n_video = src.fps, src.n_frames
    fs, fe = rest_frames(n_video, fps, cp.rest_start_s, cp.rest_frames)
    n = fe - fs + 1
    log(f"  Video: {src.name} — rest frames {fs}–{fe} ({(fs - 1) / fps:.1f}–{fe / fps:.1f} s)")
    if getattr(src, "describe", None):
        log(f"  Decoder: {src.describe}")

    # ---- step 2: dots on every rest frame (prior carried from frame to frame)
    use_tpl = walls.tpl_l is not None and walls.tpl_r is not None
    if use_tpl:
        log("  Dots: template matching (templates of the wall frame)")
        last = [*walls.dot_l, *walls.dot_r]
    else:
        log("  Dots: morphological detection (no templates from the wall step)")
        last = [np.nan] * 4
    hist = np.full((n, 4), np.nan)
    centers = np.full(n, np.nan)
    first_roi_d = None
    for i, (_k, frame) in enumerate(src.frames(fs, fe)):
        roi_d = enhance_dot(rd.crop(frame)[..., ::-1], cfg.dot_enhance, cfg.dot_enhance_method)
        if i == 0:
            first_roi_d = roi_d
        if use_tpl:
            (xl, yl, okl, _), (xr, yr, okr, _) = detect_dots_template(
                roi_d, walls.tpl_l, walls.tpl_r, tuple(last), REST_SEARCH_X, REST_SEARCH_Y, REST_SCORE_MIN)
        else:
            (xl, yl, okl), (xr, yr, okr) = detect_dots_blobs(roi_d, last[0], last[2], BlobParams())
        if okl:
            last[0:2] = [xl, yl]
            hist[i, 0:2] = [xl, yl]
        if okr:
            last[2:4] = [xr, yr]
            hist[i, 2:4] = [xr, yr]
        if okl and okr:
            centers[i] = (xl + xr) / 2 + rd.x0
        progress("dots", i + 1, n)
    if first_roi_d is None:
        raise ValueError(f"{src.name}: the rest frames {fs}–{fe} could not be read")

    med = _nanmedian(hist, axis=0)
    dot_l, dot_r = (float(med[0]), float(med[1])), (float(med[2]), float(med[3]))
    if np.isnan(dot_l[0]) and np.isfinite(walls.dot_l[0]):
        dot_l = walls.dot_l
        log("  Left dot at rest: not detected — using the position marked on the wall frame")
    if np.isnan(dot_r[0]) and np.isfinite(walls.dot_r[0]):
        dot_r = walls.dot_r
        log("  Right dot at rest: not detected — using the position marked on the wall frame")
    n_both = int(np.sum(np.isfinite(centers)))
    log(f"  Dots at rest (dot ROI): L = ({dot_l[0]:.1f}, {dot_l[1]:.1f}) | R = ({dot_r[0]:.1f}, {dot_r[1]:.1f})"
        f"  [both found in {n_both}/{n} frames]")

    center = float(_nanmedian(centers))
    if np.isnan(center):
        if np.isfinite(dot_l[0]) and np.isfinite(dot_r[0]):
            center = (dot_l[0] + dot_r[0]) / 2 + rd.x0
            log("  Tank centre from the dot positions")
        else:
            center = (rd.x0 + rd.x1 - 1) / 2
            log("  WARNING: dots not found and no seeds — using the middle of the dot ROI as the tank centre.")
    log(f"  Tank centre at rest: x = {center:.2f} px (global, 0-based)")

    # ---- templates: those of the wall frame, or cut from the first rest frame
    if use_tpl:
        tpl_l, tpl_r, tpl_src = walls.tpl_l, walls.tpl_r, "wall frame"
    else:
        tpl_l = extract_template(first_roi_d, *dot_l, name="L", log=log)
        tpl_r = extract_template(first_roi_d, *dot_r, name="R", log=log)
        tpl_src = "first rest frame"
        log(f"  Templates cut from the first rest frame: L {'ok' if tpl_l is not None else 'MISSING'}, "
            f"R {'ok' if tpl_r is not None else 'MISSING'}")

    # ---- scale
    px_to_mm, px_src, scale_mode = scale_px_to_mm(cfg, walls, dot_l, dot_r)
    log(f"  px_to_mm = {px_to_mm:.6f} mm/px ({px_src})")
    for name, v in scale_candidates(cfg, walls, dot_l, dot_r).items():
        if name != scale_mode and np.isfinite(v):
            log(f"  (check: from the {name}: {v:.6f} mm/px, {100 * (v / px_to_mm - 1):+.2f} % from the value used)")

    # ---- columns between the walls (as in the processing)
    w = roi.w
    mid = round_half_away(center - roi.x0)
    col_l = max(0, mid + walls.offset_l + cfg.wall_margin_px)
    col_r = min(w - 1, mid + walls.offset_r - cfg.wall_margin_px)
    log(f"  Columns between the walls: {col_l}–{col_r} (ROI, centre {mid}, margin {cfg.wall_margin_px} px)")

    # ---- step 3: y_ref with the algorithm of the processing
    ymb = min(cfg.y_max_search, roi.h)
    profiles = np.full((n, w), np.nan)
    prev = np.full(w, np.nan)
    y_boot = np.nan
    first_roi = None
    for i, (_k, frame) in enumerate(src.frames(fs, fe)):
        roi_rgb = roi.crop(frame)[..., ::-1]
        if i == 0:
            first_roi = roi_rgb.copy()
            # bootstrap: wide search between the dot band and y_max_search
            # (MATLAB: y_min_busca = y_dot_max - y_min + 20, 1-based)
            y_min_search = rd.y1 - (roi.y0 + 1) + 20
            ref_mid = round_half_away((y_min_search + cfg.y_max_search) / 2)
            half = int(np.ceil((cfg.y_max_search - y_min_search) / 2))
            p0 = detect_surface(roi_rgb, col_l, col_r, np.full(w, np.nan), ref_mid - 1, ymb,
                                SurfaceParams.from_config(cfg, search_window=half))
            p0 = fillmissing_pchip(filloutliers_linear_movmedian(p0, BOOTSTRAP_OUTLIER_WINDOW))
            m = _nanmedian(p0)
            y_boot = float(round_half_away(m)) if np.isfinite(m) else np.nan
            log(f"  y_ref bootstrap (wide search): {y_boot if np.isfinite(y_boot) else 'none'}"
                + ("" if np.isfinite(y_boot) else " — the first frame searches the whole band, as in V12"))
        p = detect_surface(roi_rgb, col_l, col_r, prev, y_boot, ymb,
                           SurfaceParams.from_config(cfg))
        p = postprocess_profile(p, None, col_l, col_r)
        profiles[i] = p
        prev = p
        progress("surface", i + 1, n)
    mean_profile = _nanmedian(profiles, axis=0)
    m = _nanmedian(mean_profile)
    if not np.isfinite(m):
        raise ValueError("The free surface was not found on the rest frames: check [roi], "
                         "[detection] filter_mode and y_max_search.")
    y_ref = int(round_half_away(m))
    spread = float(np.nanpercentile(mean_profile, 95) - np.nanpercentile(mean_profile, 5))
    log(f"  y_ref = {y_ref} (ROI row, 0-based; MATLAB {y_ref + 1}) — profile spread P5–P95 = {spread:.1f} px")
    line = fit_still_water_line(mean_profile, col_l, col_r, roi.x0, center)
    if line is not None:
        tilt = line[1] * (col_r - col_l)
        log(f"  Still water as a line: row {line[0]:.1f} at the centre, {tilt:+.1f} px from the left to the "
            f"right wall ({np.degrees(np.arctan(line[1])):+.2f}°) — used with [detection] y_ref_mode = \"tilted\"")
    liquid_rgb, air_rgb = rest_colors(first_roi, mean_profile, col_l, col_r)
    if liquid_rgb is not None:
        log(f"  Colours at rest (median RGB): liquid = {list(liquid_rgb)}, air = {list(air_rgb)}  "
            f"(for filter_mode = \"color_rise\": [detection] liquid_rgb / air_rgb)")

    return RestCalibration(str(getattr(src, "path", src.name)), fs, fe, fps, y_ref, y_boot, center, dot_l, dot_r,
                           "template" if use_tpl else "blobs", n_both, px_to_mm, px_src, tpl_l, tpl_r, tpl_src,
                           col_l, col_r, mid, mean_profile, first_roi, liquid_rgb, air_rgb,
                           scale_from=scale_mode, y_ref_detected=y_ref,
                           still_water_line=line, roi_x0=roi.x0)


# =========================================================================
# scale
# =========================================================================
def wall_distance_px(walls: WallCalibration) -> float:
    """Distance between the inner walls (px): from the clicks (sub-pixel)
    when they exist, otherwise from the wall offsets."""
    if walls.picks is not None:
        return float(walls.picks.right_wall[0] - walls.picks.left_wall[0])
    return float(walls.offset_r - walls.offset_l)


def scale_candidates(cfg: Config, walls: WallCalibration, dot_l, dot_r) -> dict[str, float]:
    """mm/px given by each source (NaN when it cannot be computed)."""
    out = {"fixed": float(cfg.calib.px_to_mm), "walls": np.nan, "dots": np.nan}
    d = wall_distance_px(walls)
    if d > 0:
        out["walls"] = cfg.tank_width_mm / d
    dd = cfg.calib.dots_distance_mm
    if dd and np.isfinite(dot_l[0]) and np.isfinite(dot_r[0]) and abs(dot_r[0] - dot_l[0]) > 0:
        out["dots"] = dd / abs(dot_r[0] - dot_l[0])
    return out


def scale_px_to_mm(cfg: Config, walls: WallCalibration, dot_l, dot_r) -> tuple[float, str, str]:
    """(mm/px, description, source) according to ``[calibration] scale_from``.

    ``walls``: the tank width (``[tank] width_mm``) over the distance between
    the inner walls marked on the wall frame; ``dots``: ``dots_distance_mm``
    over the distance between the dots at rest; ``fixed``: ``px_to_mm`` (only
    when asked for); ``auto``: dots when ``dots_distance_mm`` is given,
    otherwise walls (always a scale measured on this series).
    """
    mode = cfg.calib.scale_from
    if mode == "auto":
        mode = "dots" if cfg.calib.dots_distance_mm else "walls"
    c = scale_candidates(cfg, walls, dot_l, dot_r)
    if mode == "walls":
        if not np.isfinite(c["walls"]):
            raise ValueError("scale from the walls: the right wall must be to the right of the left wall")
        return c["walls"], (f"walls: {cfg.tank_width_mm:g} mm over {wall_distance_px(walls):.1f} px"), "walls"
    if mode == "dots":
        if not np.isfinite(c["dots"]):
            raise ValueError("scale from the dots: dots_distance_mm and both dots at rest are needed")
        return c["dots"], (f"dots_distance_mm = {cfg.calib.dots_distance_mm:g} mm over "
                           f"{abs(dot_r[0] - dot_l[0]):.1f} px"), "dots"
    return c["fixed"], "fixed value ([calibration] px_to_mm)", "fixed"


def set_still_water_row(rest: RestCalibration, row: float | None, log=print) -> None:
    """Replaces the detected still-water row by one marked by hand (ROI row,
    0-based), or goes back to the detected one with ``None``."""
    if row is None:
        rest.y_ref, rest.y_ref_source = rest.y_ref_detected, "detected"
        if rest.still_water_line is not None:
            rest.still_water_line = fit_still_water_line(rest.mean_profile, rest.col_l, rest.col_r,
                                                         rest.roi_x0, rest.center_x)
        return
    rest.y_ref = int(round_half_away(row))
    rest.y_ref_source = "manual"
    if rest.still_water_line is not None:              # the slope of the rest profile, at the level marked
        rest.still_water_line = (float(row), rest.still_water_line[1])
    log(f"  y_ref marked by hand: {rest.y_ref} (detected: {rest.y_ref_detected}, "
        f"{rest.y_ref - rest.y_ref_detected:+d} px)")


# =========================================================================
# snapping a click (interface)
# =========================================================================
def refine_dot(frame_rgb: np.ndarray, x: float, y: float, cfg: Config, radius: int = 25):
    """Centre of the dark dot nearest to the click (x, y) (full-frame px),
    with the blob detector of the tracking. Returns (x, y, found)."""
    H, W = frame_rgb.shape[:2]
    x0, x1 = max(0, int(x) - radius), min(W, int(x) + radius + 1)
    y0, y1 = max(0, int(y) - radius), min(H, int(y) + radius + 1)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return x, y, False
    img = enhance_dot(frame_rgb[y0:y1, x0:x1], cfg.dot_enhance, cfg.dot_enhance_method)
    from .dots import _detect_half
    cx, cy, ok = _detect_half(img, x - x0, BlobParams(threshold_pct=5.0, max_jump_px=radius))
    if not ok or abs(cy - (y - y0)) > radius:
        return x, y, False
    return float(cx + x0), float(cy + y0), True


def refine_wall(frame_rgb: np.ndarray, x: float, y: float, radius: int = 12, half_rows: int = 60):
    """x of the strongest vertical edge within ``radius`` px of the click
    (brightness averaged over ``half_rows`` rows above and below), sub-pixel.
    Returns (x, found)."""
    H, W = frame_rgb.shape[:2]
    r0, r1 = max(0, int(y) - half_rows), min(H, int(y) + half_rows + 1)
    x0, x1 = max(1, int(round(x)) - radius), min(W - 1, int(round(x)) + radius + 1)
    if r1 - r0 < 3 or x1 - x0 < 3:
        return x, False
    prof = frame_rgb[r0:r1, x0 - 1:x1 + 1].astype(float).mean(axis=(0, 2))
    g = np.abs(prof[2:] - prof[:-2]) / 2               # central gradient at x0..x1-1
    i = int(np.argmax(g))
    if g[i] < 2.0:                                     # no clear edge: keep the click
        return x, False
    d = 0.0
    if 0 < i < g.size - 1:
        den = g[i - 1] - 2 * g[i] + g[i + 1]
        if abs(den) > 1e-9:
            d = float(np.clip((g[i - 1] - g[i + 1]) / (2 * den), -0.5, 0.5))
    return float(x0 + i + d), True


def rest_colors(roi_rgb, profile, col_l: int, col_r: int, gap: int = 15, depth: int = 60):
    """Median RGB of the liquid (``gap``..``gap+depth`` px below the surface)
    and of the air (the same band above it), between the walls."""
    if roi_rgb is None:
        return None, None
    h = roi_rgb.shape[0]
    liq, air = [], []
    for c in range(col_l, col_r + 1):
        y = profile[c]
        if not np.isfinite(y):
            continue
        y = int(round(y))
        liq.append(roi_rgb[min(h, y + gap):min(h, y + gap + depth), c])
        air.append(roi_rgb[max(0, y - gap - depth):max(0, y - gap), c])
    liq = np.concatenate(liq) if liq else np.empty((0, 3))
    air = np.concatenate(air) if air else np.empty((0, 3))
    if len(liq) == 0 or len(air) == 0:
        return None, None
    med = lambda a: tuple(int(v) for v in np.median(a, axis=0))  # noqa: E731
    return med(liq), med(air)


# =========================================================================
# result
# =========================================================================
@dataclass
class CalibrationResult:
    cfg: Config
    walls: WallCalibration
    rest: RestCalibration

    def calibration(self) -> Calibration:
        """What the processing uses (same object as for a MATLAB calibration)."""
        c, r = self.cfg, self.rest
        return Calibration(
            y_ref=float(r.y_ref), rest_center_x=r.center_x, px_to_mm=r.px_to_mm,
            rest=(*r.dot_l, *r.dot_r), tpl_l=r.tpl_l, tpl_r=r.tpl_r,
            offset_l=self.walls.offset_l, offset_r=self.walls.offset_r, dot_enhance=c.dot_enhance,
            roi_dots_matlab=_matlab_roi(c.roi_dots), roi_matlab=_matlab_roi(c.roi), source="slosh calibrate",
            decoder=c.decoder, filter_mode=c.filter_mode, still_water_line=r.still_water_line,
        )

    def to_dict(self) -> dict:
        c = self.cfg
        return {
            "setup": {"config_name": c.name, "roi": list(_matlab_roi(c.roi)), "roi_dots": list(_matlab_roi(c.roi_dots)),
                      "dot_enhance": c.dot_enhance, "dot_enhance_method": c.dot_enhance_method,
                      "filter_mode": c.filter_mode, "threshold": c.threshold, "decoder": c.decoder,
                      "search_window": c.search_window,
                      "y_max_search": c.y_max_search, "wall_margin_px": c.wall_margin_px,
                      "tank_width_mm": c.tank_width_mm, "water_depth_mm": c.water_depth_mm,
                      "scale_from": self.rest.scale_from},
            "walls": self.walls.to_dict(),
            "rest": self.rest.to_dict(),
            "templates": {"left": self.rest.tpl_l, "right": self.rest.tpl_r},
        }

    def save(self, path: Path) -> Path:
        return save_calibration_file(path, self.to_dict())

    def save_check_image(self, path: Path) -> Path:
        from .calibration_plot import check_figure  # Matplotlib only here
        fig = check_figure(self)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, dpi=110)
        return path


def _matlab_roi(r) -> tuple[int, int, int, int]:
    return (r.y0 + 1, r.y1, r.x0 + 1, r.x1)


def walls_from_file(path: Path) -> WallCalibration:
    """Walls (clicks + templates) of an existing slosh calibration file."""
    return WallCalibration.from_dict(read_calibration_file(path)["walls"])


def load_picks(path: Path) -> WallPicks:
    """Four points from a file: a slosh calibration (its clicks are reused) or
    a small JSON/TOML file with ``left_wall``, ``right_wall``, ``left_dot``,
    ``right_dot`` = [x, y] in full-frame 0-based pixels."""
    path = Path(path)
    if path.suffix.lower() == ".toml":
        from .config import tomllib
        d = tomllib.loads(path.read_text(encoding="utf-8"))
    else:
        import json
        d = json.loads(path.read_text(encoding="utf-8"))
    if "walls" in d:
        d = d["walls"].get("picks_global") or {}
    return WallPicks.from_dict(d)


def picks_without_clicks(frame_rgb: np.ndarray, cfg: Config, walls_x, dots=None, snap: bool = True,
                         log=print) -> WallPicks:
    """The four points without a window (``slosh calibrate --walls``).

    ``walls_x``: x of the inner left and right walls, ``dots``: (x, y) of the left and
    right dots or None to find them; both in 1-BASED full-frame pixels, as read on the
    frame with pixel axes (``--frame``) and as the ROIs of the file. With ``snap``, each
    wall goes to the strongest vertical edge within 12 px and each dot to the centre of
    its dark blob, as the Snap options of the Calibration page. Raises ``ValueError``
    when the dots cannot be found."""
    roi, rd = cfg.roi, cfg.roi_dots
    row = (roi.y0 + roi.y1 - 1) / 2                     # the walls are read at mid-height of the surface ROI
    if dots is None:
        img = enhance_dot(rd.crop(frame_rgb), cfg.dot_enhance, cfg.dot_enhance_method)
        (xl, yl, okl), (xr, yr, okr) = detect_dots_blobs(img)
        if not (okl and okr):
            missing = " and ".join(s for s, ok in (("left", okl), ("right", okr)) if not ok)
            raise ValueError(f"the {missing} dot was not found in [roi_dots] (one dark dot in each half): "
                             "check the dot ROI on the frame (--frame) or give the dots with --dots")
        dot_l, dot_r = (xl + rd.x0, yl + rd.y0), (xr + rd.x0, yr + rd.y0)
        log(f"  Dots found in [roi_dots]: L = ({dot_l[0] + 1:.1f}, {dot_l[1] + 1:.1f}) | "
            f"R = ({dot_r[0] + 1:.1f}, {dot_r[1] + 1:.1f})  (1-based)")
    else:
        (xl, yl), (xr, yr) = sorted(((float(x) - 1, float(y) - 1) for x, y in dots), key=lambda p: p[0])
        dot_l, dot_r = (xl, yl), (xr, yr)
        if snap:
            out = []
            for name, (x, y) in (("left", dot_l), ("right", dot_r)):
                sx, sy, ok = refine_dot(frame_rgb, x, y, cfg)
                if not ok:
                    log(f"  {name} dot: no dark blob near ({x + 1:.0f}, {y + 1:.0f}), the point given is kept")
                out.append((sx, sy))
            dot_l, dot_r = out
    xs = sorted(float(x) - 1 for x in walls_x)
    walls = []
    for name, x in zip(("left", "right"), xs):
        if snap:
            sx, ok = refine_wall(frame_rgb, x, row)
            if ok:
                log(f"  {name} wall: edge at x = {sx + 1:.1f} ({sx - x:+.1f} px from the value given)")
                x = sx
            else:
                log(f"  {name} wall: no clear edge within 12 px of x = {x + 1:.0f}, the value given is kept")
        walls.append((x, row))
    if walls[1][0] - walls[0][0] < 10:
        raise ValueError(f"the two walls (x = {walls[0][0] + 1:.0f}, {walls[1][0] + 1:.0f}) are the same edge: "
                         "check --walls")
    return WallPicks(walls[0], walls[1], dot_l, dot_r)


def run_calibration(cfg: Config, picks: WallPicks | None = None, walls: WallCalibration | None = None,
                    log=print, progress=None, y_ref_row: float | None = None) -> CalibrationResult:
    """Whole calibration: walls from ``picks`` (marked on the wall frame) or
    ready-made ``walls``, then the rest state from the free-decay video.
    ``y_ref_row`` (ROI row, 0-based): still-water row marked by hand instead
    of the detected one."""
    if walls is None:
        if picks is None:
            raise ValueError("Give the four points (picks) or the walls of an earlier calibration")
        video, k = cfg.wall_video(), cfg.calib.wall_frame
        log(f"Walls and dots: {video.name}, frame {k}")
        walls = calibrate_walls(read_frame(video, k, cfg.decoder), cfg, picks, log, str(video), k)
    else:
        log(f"Walls and dots: reused ({walls.source}) — L = {walls.offset_l:+d} px, R = {walls.offset_r:+d} px")
        if walls.roi_image is None and walls.video and walls.frame:
            try:
                walls.roi_image = cfg.roi.crop(read_frame(Path(walls.video), walls.frame, cfg.decoder)).copy()
            except (OSError, ValueError):
                pass
    log("Rest state (free-decay video):")
    rest = calibrate_rest(cfg.decay_video(), cfg, walls, log, progress)
    if y_ref_row is not None:
        set_still_water_row(rest, y_ref_row, log)
    return CalibrationResult(cfg, walls, rest)
