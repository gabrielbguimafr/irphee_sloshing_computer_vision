"""Detection on ONE frame, for the "ROI view" tab of the Configuration page.

Same steps as one iteration of :func:`slosh.pipeline.analyze_video` (dots →
tank centre → columns between the walls → surface → spatial filtering →
CM), on a frame already in memory and with the settings of the form, so the
user sees what the processing would see before running it. The result is
the same dict the Processing animation draws (``FrameSink`` format).

Without a usable calibration the whole ROI is searched (as on the first
frame of the calibration) and no walls or CM are drawn. No Qt in this module
apart from the shared payload builder.
"""

from __future__ import annotations

from ..i18n import tr

from dataclasses import dataclass, field

import numpy as np

from ..dots import detect_dots_blobs, detect_dots_template, enhance_dot
from ..matlab_compat import round_half_away
from ..physics import frame_metrics
from ..pipeline import still_water_drawing
from ..surface import SurfaceParams, detect_surface, detection_channel, postprocess_profile

SEARCH_X, SEARCH_Y, SCORE_MIN = 80, 30, 0.3     # wider than at rest: the tank may be displaced


@dataclass
class RoiCheck:
    frame: dict                                  # payload for live.FrameView
    coverage: float = 0.0                        # fraction of the columns with a raw detection
    dots_found: tuple[bool, bool] = (False, False)
    notes: list[str] = field(default_factory=list)


def detect_one_frame(frame_rgb: np.ndarray, cfg, cal=None, freq: str = "", k: int = 1, fps: float = 60.0,
                     show_channel: bool = False) -> RoiCheck:
    from .worker import FrameSink                # the same drawing data as the Processing animation

    notes: list[str] = []
    code = freq.rstrip("d")
    roi = cfg.roi_for(code) if code else cfg.roi
    w = roi.w
    ymb = min(cfg.y_max_for(code) if code else cfg.y_max_search, roi.h)
    roi_rgb = np.ascontiguousarray(roi.crop(frame_rgb))
    if roi_rgb.shape[0] < roi.h or roi_rgb.shape[1] < w:
        raise ValueError(tr("the surface ROI ({w} × {h} px) goes beyond the frame ({shape} × {shape2} px)").format(w=roi.w, h=roi.h, shape=frame_rgb.shape[1], shape2=frame_rgb.shape[0]))

    dots_xy, found = [], (False, False)
    if cal is not None:
        # ---- PART 1: dots -> tank centre
        rd = cfg.roi_dots
        roi_d = enhance_dot(rd.crop(frame_rgb), cfg.dot_enhance, cfg.dot_enhance_method)
        center = cal.rest_center_x
        # template when the calibration has one; blob detection (as the
        # processing's fallback) for a dot without template or not found by it
        (xl, yl, okl, _), (xr, yr, okr, _) = detect_dots_template(
            roi_d, cal.tpl_l, cal.tpl_r, cal.rest, SEARCH_X, SEARCH_Y, SCORE_MIN)
        if not (okl and okr):
            (bxl, byl, bokl), (bxr, byr, bokr) = detect_dots_blobs(roi_d, cal.rest[0], cal.rest[2])
            used = []
            if not okl and bokl:
                xl, yl, okl = bxl, byl, True
                used.append("left")
            if not okr and bokr:
                xr, yr, okr = bxr, byr, True
                used.append("right")
            if used:
                notes.append(tr("{join} dot found by blob detection (no template match)").format(join=' and '.join(used)))
        found = (bool(okl), bool(okr))
        dx, dy = rd.x0 - roi.x0, rd.y0 - roi.y0
        dots_xy = [(x + dx, y + dy) for x, y, ok in ((xl, yl, okl), (xr, yr, okr)) if ok and np.isfinite(x)]
        if okl and okr:
            center = (xl + xr) / 2 + rd.x0
        else:
            notes.append(tr("dots not both found: tank centre at rest used"))
        try:
            y_ref = cal.y_ref_rows(roi.x0 + np.arange(w), cfg.y_ref_mode)
        except ValueError as e:                  # tilted mode with a MATLAB calibration
            notes.append(str(e) + tr(" — flat y_ref shown"))
            y_ref = cal.y_ref
        mid = min(w - 2, max(1, round_half_away(center - roi.x0)))
        col_l = max(0, mid + cal.offset_l + cfg.wall_margin_px)
        col_r = min(w - 1, mid + cal.offset_r - cfg.wall_margin_px)
        if col_r - col_l < 10:
            col_l, col_r = max(0, mid + cal.offset_l), min(w - 1, mid + cal.offset_r)
        wall_l, wall_r = max(0, mid + cal.offset_l), min(w - 1, mid + cal.offset_r)
        shift = cal.center_shift(cfg.calib.tank_center)   # tank centre: dots (V12) or walls
        rest_center = cal.rest_center_x + shift - roi.x0
        px = cal.px_to_mm
    else:
        notes.append(tr("no calibration: the whole ROI is searched, no walls / CM"))
        y_ref = np.nan
        mid, shift = w // 2, 0.0
        col_l, col_r = cfg.wall_margin_px, w - 1 - cfg.wall_margin_px
        wall_l, wall_r = 0, w - 1
        rest_center = np.nan
        px = np.nan

    y_draw, y_slope = still_water_drawing(y_ref, w)

    # ---- PART 2-3: surface
    # The processing follows the surface from frame to frame (window around the
    # previous profile). A single frame has no previous one, so the "tracked"
    # state is imitated: a first pass over the whole band, then the normal
    # search around that profile.
    sp = SurfaceParams.from_config(cfg)
    first = detect_surface(roi_rgb[:ymb], col_l, col_r, np.full(w, np.nan), np.nan, ymb, sp)
    prev = postprocess_profile(first, None, col_l, col_r, mode=cfg.temporal_check) if np.isfinite(first).any() else np.full(w, np.nan)
    raw = detect_surface(roi_rgb[:ymb], col_l, col_r, prev, y_ref, ymb, sp)
    coverage = float(np.isfinite(raw[col_l:col_r + 1]).mean()) if col_r >= col_l else 0.0
    profile = postprocess_profile(raw, None, col_l, col_r, mode=cfg.temporal_check)

    # ---- PART 4: CM (only with a calibration: y_ref and the scale are needed)
    cm_xy, cm_mm = (np.nan, np.nan), (np.nan, np.nan)
    if cal is not None and np.isfinite(profile).any():
        m = frame_metrics(profile, y_ref, mid + shift, col_l, col_r, cfg.water_depth_mm / px, px,
                          cfg.crest_exclude_pct)
        cm_mm = (m.cm_x_mm, m.cm_y_mm)
        cm_xy = (mid + shift + m.cm_x_mm / px if np.isfinite(m.cm_x_mm) else np.nan,
                 m.y_cm_row if np.isfinite(m.y_cm_row) else y_draw)

    image = roi_rgb
    if show_channel:                              # what the filter "sees", as grey levels
        ch = detection_channel(roi_rgb[:ymb], cfg.filter_mode, cfg.liquid_rgb, cfg.air_rgb).astype(float)
        lo, hi = np.nanpercentile(ch, [1, 99])
        g = np.clip((ch - lo) / max(hi - lo, 1e-9), 0, 1)
        grey = np.zeros(roi_rgb.shape[:2])
        grey[:ymb] = g
        image = np.repeat((grey * 255).astype(np.uint8)[..., None], 3, axis=2)

    sink = FrameSink(lambda _f: None, cfg.filter_mode, liquid_rgb=cfg.liquid_rgb)
    f = sink._payload(dict(
        freq=freq or "—", k=k, fps=fps, roi_rgb=image, profile=profile, y_max=ymb,
        y_ref=0.0, mid=mid + shift, col_l=col_l, col_r=col_r,
        wall_l=wall_l, wall_r=wall_r, rest_center=rest_center, dots_xy=dots_xy, cm_xy=cm_xy, cm_mm=cm_mm))
    f["y_ref"], f["y_ref_slope"] = y_draw, y_slope   # NaN without a calibration: no line drawn
    if show_channel:
        f["liquid_alpha"] = 0.18                 # light: the channel under the surface stays readable
    parts = [freq or "—", tr("frame {k}").format(k=k), f"t = {k / fps:.2f} s", cfg.filter_mode,
             tr("surface in {v:.0f} % of the columns").format(v=100 * coverage)]
    if np.isfinite(y_draw):
        parts.insert(3, tr("y_ref = {v:.0f}").format(v=y_draw + 1) + (" (tilted)" if y_slope else ""))
    if np.isfinite(cm_mm[0]):
        parts.append(tr("CM x = {cm_mm:+.2f} mm  y = {cm_mm2:+.2f} mm").format(cm_mm=cm_mm[0], cm_mm2=cm_mm[1]))
    f["caption"] = "  |  ".join(parts)
    return RoiCheck(f, coverage, found, notes)
