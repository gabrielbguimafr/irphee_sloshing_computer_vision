"""Processing of one video and of a series of videos (BLOCKS 4 to 6 of V12)."""

from __future__ import annotations

import re
import time
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .calibration import Calibration
from .config import Config, Run
from .dots import DotTracker, enhance_dot
from .filenames import RESPONSE, find_response, response_name, series_name
from .matlab_compat import round_half_away, save_ascii
from .physics import (
    AMPLITUDE_TEXT,
    FrameMetrics,
    amplitude_samples,
    clean_crest_series,
    frame_metrics,
    natural_frequency,
    phase_fit,
    phase_segment_deviations,
)
from .provenance import provenance_text, record
from .quality import Quality, frame_flags
from .stats import error_bar, peaks_per_cycle
from .surface import SurfaceParams, TemporalCheck, detect_surface, filter_profile
from .tankframe import TankPose, profile_in_tank, row_at, tank_drawing
from .video import Region, VideoSource


def omega_nondim(freq: str) -> float:
    """'0960' -> 0.960. Same as MATLAB str2double: suffixed codes ('1000d') give NaN."""
    try:
        return float(freq) / 1000
    except ValueError:
        return float("nan")


def still_water_drawing(y_ref, w: int) -> tuple[float, float]:
    """(row at the ROI centre, slope in rows per column) of the still-water
    line, for the drawings (the slope is 0 for a flat y_ref)."""
    if np.ndim(y_ref) == 0:
        return float(y_ref), 0.0
    c = (w - 1) / 2
    slope = float((y_ref[-1] - y_ref[0]) / max(w - 1, 1))
    return float(y_ref[0] + slope * c), slope


def omega_axis(freq: str) -> float:
    """Ω axis of plots/response files (suffixes removed, like the V12 regexprep)."""
    return float(re.sub(r"[^\d.]", "", freq)) / 1000


@dataclass
class VideoResult:
    freq: str
    fps: float
    n_frames: int
    frame_start: int
    frame_end: int
    time: np.ndarray
    cm_x: np.ndarray                 # horizontal CM, DC removed (mm)
    cm_y: np.ndarray                 # vertical CM, DC removed (mm)
    tank_mm: np.ndarray              # tank position, zero mean (mm)
    amp_left: np.ndarray
    amp_right: np.ndarray
    crest_series_pct: np.ndarray     # crest per frame (% of tank width)
    trough_series_pct: np.ndarray    # trough per frame (% of tank width, negative)
    eta: np.ndarray                  # (N_x, n_window_frames) in mm
    xi_mm: np.ndarray
    phase_deg: float = np.nan
    x_hat_pct: float = np.nan
    y_hat_pct: float = np.nan
    crest_mm: float = np.nan
    trough_mm: float = np.nan        # negative (below rest), V12 convention
    crest_pct: float = np.nan
    trough_pct: float = np.nan       # positive (depth)
    wave_height_mm: float = np.nan
    wave_height_pct: float = np.nan
    mean_abs_cm_x_mm: float = np.nan
    mean_abs_cm_y_mm: float = np.nan
    # error bars (same unit as the quantity; see Config.error_type)
    err_phase_deg: float = np.nan
    err_x_hat_pct: float = np.nan
    err_y_hat_pct: float = np.nan
    err_crest_pct: float = np.nan
    err_trough_pct: float = np.nan
    n_phase_segments: int = 0
    n_crest_cycles: int = 0
    timings: dict = field(default_factory=dict)
    prev_anchor: tuple = ()
    # rotation analysis (and the tilt check when it is off)
    angle_deg: np.ndarray = field(default_factory=lambda: np.empty(0))   # θ(t) relative to rest (deg)
    theta_hat_deg: float = np.nan        # mean semi-amplitude of θ
    err_theta_hat_deg: float = np.nan
    angle_mean_deg: float = np.nan       # mean θ in the window (static tilt vs the calibration)
    phase_angle_deg: float = np.nan      # phase lag of the CM relative to θ
    err_phase_angle_deg: float = np.nan
    analyses: tuple = ("x_hat", "y_hat")   # what was computed (Config.analyses)
    quality: dict = field(default_factory=dict)   # slosh.quality: frames rebuilt / lost (Quality.as_dict)

    @property
    def surface(self) -> bool:
        return "x_hat" in self.analyses or "y_hat" in self.analyses


def analyze_video(
    cfg: Config,
    cal: Calibration,
    run: Run,
    prev_anchor=None,
    max_frames: int | None = None,
    log=print,
    viewer=None,
    progress=None,
    decoder_threads: int = 0,
    checkpoint=None,
) -> VideoResult:
    """Processes one video. ``viewer`` (optional, ``slosh.viewer.FrameViewer``)
    shows the detection frame by frame, like V12's MOSTRAR_FRAMES.

    ``progress`` (optional) is called after every frame as
    ``progress(k, frame_start, frame_end, fps, cm_x_mm, cm_y_mm, tank_mm, angle_deg, flags)``
    with the raw CM and tank position of that frame (before the DC removal;
    tank = centre of the dots − centre at rest, in mm), the tank angle θ
    (deg, NaN when not measured in that frame) and the quality flags of the
    frame (:mod:`slosh.quality`: a dot rebuilt, no dot, surface lost or kept). An exception raised by it
    stops the processing of the video and is passed on to the caller (the
    interface uses this for its Stop button); the video file is closed anyway.

    ``decoder_threads``: decoder threads for this video (0 = every core); set
    by :mod:`slosh.parallel` when several videos are processed at once.

    ``checkpoint`` (optional) is called with no arguments before the video is
    opened and again once it is open, before the first frame; like
    ``progress``, an exception raised by it stops the processing. Opening a 4K
    file can take seconds, so a Stop pressed meanwhile is not left waiting for
    the first frame.
    """
    if checkpoint is not None:
        checkpoint()
    f1_hz, _ = natural_frequency(cfg.tank_width_mm, cfg.water_depth_mm)
    roi = cfg.roi_for(run.freq)
    w = roi.w
    ymb = min(cfg.y_max_for(run.freq), roi.h)
    px = cal.px_to_mm
    rest_depth_px = cfg.water_depth_mm / px
    # still-water row: one value (flat, V12) or one per ROI column (tilted)
    y_ref = cal.y_ref_rows(roi.x0 + np.arange(w), cfg.y_ref_mode)
    y_ref_draw, y_ref_slope = still_water_drawing(y_ref, w)

    vs = VideoSource(run.video, cfg.decoder, Region.union(roi, cfg.roi_dots), threads=decoder_threads)
    if checkpoint is not None:
        try:
            checkpoint()
        except BaseException:
            vs.close()
            raise
    fps, nF = vs.fps, vs.n_frames
    fs = max(1, round_half_away(run.t_start * fps))
    fe = min(nF, round_half_away(run.t_end * fps))
    if max_frames:
        fe = min(fe, fs + max_frames - 1)
    log(f"Video {run.freq}: frames {fs}–{fe}  ({run.t_start:.1f}s–{run.t_end:.1f}s)")
    log(f"  decoder: {vs.describe()} · filter: {cfg.filter_mode}")
    if cfg.y_ref_mode == "tilted":
        log(f"  still water: tilted line, row {y_ref_draw:.1f} at the ROI centre, "
            f"{y_ref_slope * (w - 1):+.1f} px across the ROI")

    # fixed grid of the η profile in the tank frame of reference
    width_px = cal.offset_r - cal.offset_l
    N = round_half_away(width_px) + 1
    frac = np.linspace(0, 1, N)
    xi_mm = np.linspace(0, cfg.tank_width_mm, N)
    eta = np.full((N, fe - fs + 1), np.nan)

    nan = lambda: np.full(nF, np.nan)  # noqa: E731
    cm_x, cm_y, amp_l, amp_r = nan(), nan(), nan(), nan()
    tank_pos, global_pos, crest, trough = nan(), nan(), nan(), nan()
    angle = nan()                     # tank angle θ (deg): measured always, saved by the rotation analysis
    do_surface = cfg.detect_surface
    if not do_surface:
        log("  Surface not analysed (X̂ and Ŷ off in [analysis]): only the dots are tracked")
    no_profile = np.full(w, np.nan)

    f_exc = omega_nondim(run.freq) * f1_hz
    n_anchor = max(30, round_half_away(3 * fps / f_exc)) if f_exc > 0 else round_half_away(3 * fps)
    tracker = DotTracker(
        cal.tpl_l, cal.tpl_r, cal.rest,
        prev_anchor if prev_anchor is not None else cal.rest,
        n_anchor, log=log, rotation=cfg.analysis_rotation,
    )
    sp = SurfaceParams.from_config(cfg)
    sp_first = SurfaceParams.from_config(cfg, search_window=max(cfg.search_window, ymb))   # whole ROI height
    x_dots0 = cfg.roi_dots.x0
    # tank centre for the CM: mid-point of the dots (V12) or of the walls
    shift = cal.center_shift(cfg.calib.tank_center)
    if shift:
        log(f"  tank centre: mid-point of the walls ({shift:+.1f} px = {shift * px:+.2f} mm from the dots)")

    prev_center = cal.rest_center_x
    # rotation analysis: the CM, η, the walls and the centre line in the tank frame
    rot = cfg.analysis_rotation                  # the pose of the tank is followed (and drawn)
    tilt = rot and do_surface                    # ... and the surface is measured in its frame
    rest_cy = (cal.rest[1] + cal.rest[3]) / 2 + cfg.roi_dots.y0       # mid-point of the dots at rest (global)
    prev_center_y = rest_cy
    pose = TankPose(cal.rest_center_x, rest_cy)
    if rot:
        # on the tank at rest the centre and the walls do not move: fixed columns
        mid_t = cal.rest_center_x - roi.x0
        mid_ti = min(w - 2, max(1, round_half_away(mid_t)))
        col_l_t = max(0, mid_ti + cal.offset_l + cfg.wall_margin_px)
        col_r_t = min(w - 1, mid_ti + cal.offset_r - cfg.wall_margin_px)
        if col_r_t - col_l_t < 10:
            col_l_t, col_r_t = max(0, mid_ti + cal.offset_l), min(w - 1, mid_ti + cal.offset_r)
        if tilt:
            log("  Tank frame (rotation analysis): the CM, η, the walls and the centre line turn and move "
                "with the line of the dots")
    prev_profile = np.full(w, np.nan)
    check = TemporalCheck(cfg.temporal_check)
    quality = Quality()
    first_shift = False
    t_read = t_dots = t_surf = t_post = t_vis = 0.0
    if viewer is not None:
        viewer.new_video()
    t0 = time.perf_counter()
    tick = t0

    try:
        for k, frame in vs.frames(fs, fe, cfg.read_mode, prefetch=cfg.prefetch):
            now_ = time.perf_counter(); t_read += now_ - tick; tick = now_
            i = k - 1

            # --- PART 1: dots / tank position ---
            roi_d = enhance_dot(cfg.roi_dots.crop(frame)[..., ::-1], cfg.dot_enhance, cfg.dot_enhance_method)
            n_rebuilt, n_held, n_kept = sum(tracker.n_recon), tracker.n_held, check.n_held
            cxL, cyL, cxR, cyR, okL, okR = tracker.update(roi_d, run.freq)
            angle[i] = tracker.angle_deg
            center, center_y = prev_center, prev_center_y
            if okL and okR:
                pg = (cxL + cxR) / 2 + x_dots0
                pgy = (cyL + cyR) / 2 + cfg.roi_dots.y0
                global_pos[i] = pg
                if not first_shift:
                    center, center_y, first_shift = pg, pgy, True
                elif abs(pg - prev_center) < 50 and (not rot or abs(pgy - prev_center_y) < 50):
                    center, center_y = pg, pgy
            prev_center, prev_center_y = center, center_y
            tank_pos[i] = center
            now_ = time.perf_counter(); t_dots += now_ - tick; tick = now_

            if rot:
                # the image columns of the walls (at the still-water row) and of the centre, now
                pose.update(center, center_y, tracker.phi)
                img_col = lambda c: pose.to_image(roi.x0 + c, roi.y0 + row_at(y_ref, c))[0] - roi.x0  # noqa: E731
                col_l = min(w - 1, max(0, round_half_away(img_col(col_l_t))))
                col_r = min(w - 1, max(0, round_half_away(img_col(col_r_t))))
                mid = min(w - 2, max(1, round_half_away(img_col(mid_t))))
            else:
                mid = min(w - 2, max(1, round_half_away(center - roi.x0)))
                col_l = max(0, mid + cal.offset_l + cfg.wall_margin_px)
                col_r = min(w - 1, mid + cal.offset_r - cfg.wall_margin_px)
                if col_r - col_l < 10:
                    col_l = max(0, mid + cal.offset_l)
                    col_r = min(w - 1, mid + cal.offset_r)

            if do_surface:
                # --- PART 2: surface ---
                roi_rgb = roi.crop(frame)[:ymb, :, ::-1]
                # First frame: no previous profile, so the ±search_window band would be centred on
                # the still-water row and miss a crest higher than that (0960: crest at row 170,
                # band 280–680 → the profile dipped at the wall). Search the whole ROI height
                # instead; from the second frame on, the band follows the previous profile (V12).
                first = np.isnan(prev_profile).all()
                profile = detect_surface(roi_rgb, col_l, col_r, prev_profile, y_ref, ymb, sp_first if first else sp)
                now_ = time.perf_counter(); t_surf += now_ - tick; tick = now_

                # --- PART 3: spatial filtering ---
                profile = check(filter_profile(profile, col_l, col_r, cfg.temporal_check, mask=False), col_l, col_r)
                prev_profile = profile

                # --- PART 4: CM, amplitudes, η ---
                if tilt:                       # in the tank frame: the surface seen from the tank at rest
                    surf = profile_in_tank(profile, pose, roi.x0, roi.y0, col_l_t, col_r_t)
                    m = frame_metrics(surf, y_ref, mid_t + shift, col_l_t, col_r_t, rest_depth_px, px,
                                      cfg.crest_exclude_pct)
                    q = mid_t + cal.offset_l + frac * width_px
                else:
                    surf = profile
                    m = frame_metrics(profile, y_ref, mid + shift, col_l, col_r, rest_depth_px, px,
                                      cfg.crest_exclude_pct)
                    q = (center - roi.x0) + cal.offset_l + frac * width_px
                cm_x[i], cm_y[i] = m.cm_x_mm, m.cm_y_mm
                amp_l[i], amp_r[i] = m.amp_left_mm, m.amp_right_mm
                crest[i], trough[i] = m.crest_px, m.trough_px

                eta_roi = cfg.water_depth_mm + (y_ref - surf) * px
                eta[:, k - fs] = np.interp(q, np.arange(w), eta_roi, left=np.nan, right=np.nan)
                now_ = time.perf_counter(); t_post += now_ - tick; tick = now_

            else:                                  # rotation only: no surface
                profile, m = no_profile, FrameMetrics()
                now_ = time.perf_counter(); t_post += now_ - tick; tick = now_

            # --- PART 5: display (optional) ---
            if viewer is not None and viewer.active:
                dx = x_dots0 - roi.x0          # dot ROI -> surface ROI
                dy = cfg.roi_dots.y0 - roi.y0
                dots_xy = [(cx + dx, cy + dy) for cx, cy, ok in ((cxL, cyL, okL), (cxR, cyR, okR))
                           if ok and np.isfinite(cx)]
                cm_x_px = mid + shift + m.cm_x_mm / px if np.isfinite(m.cm_x_mm) else np.nan
                cm_y_px = m.y_cm_row if np.isfinite(m.y_cm_row) else y_ref_draw
                if tilt and np.isfinite(m.cm_x_mm):       # the CM of the tank frame, drawn where it is now
                    gx, gy = pose.to_image(roi.x0 + mid_t + shift + m.cm_x_mm / px, roi.y0 + cm_y_px)
                    cm_x_px, cm_y_px = gx - roi.x0, gy - roi.y0
                draw = dict(y_ref=y_ref_draw, y_ref_slope=y_ref_slope, mid=mid + shift,
                            wall_l=max(0, mid + cal.offset_l), wall_r=min(w - 1, mid + cal.offset_r))
                if rot:                        # the lines of the tank turn with it (tank_drawing)
                    draw = tank_drawing(pose, roi.x0, roi.y0, w, y_ref, mid_t, mid_ti, shift,
                                        cal.offset_l, cal.offset_r)
                    # lines: the last angle measured; caption and traces: this frame's (NaN when a dot
                    # was rebuilt, as in angle_<f>.dat)
                    draw.update(tilt=tracker.phi, angle_deg=angle[i], dots_line=True)
                viewer.show(
                    freq=run.freq, k=k, fps=fps, roi_rgb=roi.crop(frame)[..., ::-1], profile=profile,
                    y_max=ymb, col_l=col_l, col_r=col_r,
                    rest_center=cal.rest_center_x + shift - roi.x0, dots_xy=dots_xy,
                    cm_xy=(cm_x_px, cm_y_px), cm_mm=(m.cm_x_mm, m.cm_y_mm),
                    tank_mm=(center - cal.rest_center_x) * px, **draw,
                )
                now_ = time.perf_counter(); t_vis += now_ - tick; tick = now_

            flags = frame_flags(sum(tracker.n_recon) > n_rebuilt, tracker.n_held > n_held,
                                do_surface and not np.isfinite(m.cm_x_mm), check.n_held > n_kept)
            quality.add(flags)
            if (k - fs) % 300 == 0:
                el = time.perf_counter() - t0
                log(f"    frame {k} ({k - fs + 1}/{fe - fs + 1}) — {(k - fs + 1) / el:.1f} frames/s")
            if progress is not None:
                progress(k, fs, fe, fps, m.cm_x_mm, m.cm_y_mm, (center - cal.rest_center_x) * px, angle[i], flags)
                tick = time.perf_counter()   # a pause in the interface is not reading time
    finally:
        vs.close()

    n_proc = max(1, int(np.sum(~np.isnan(tank_pos))))
    timings = {
        "total_s": time.perf_counter() - t0,
        "read_ms": 1e3 * t_read / n_proc,
        "dots_ms": 1e3 * t_dots / n_proc,
        "surface_ms": 1e3 * t_surf / n_proc,
        "post_ms": 1e3 * t_post / n_proc,
        "display_ms": 1e3 * t_vis / n_proc,
        "frames": n_proc,
    }

    if check.n_held:
        log(f"  Temporal check ({cfg.temporal_check}): previous profile kept in {check.n_held} frames "
            f"({100 * check.n_held / max(n_proc, 1):.1f}%)")
    fL, fR = tracker.health()
    log(f"  Dot reconstruction: L={fL:.0f}% R={fR:.0f}% of frames")
    if fL > 30 or fR > 30:
        log("  WARNING: a dot was reconstructed in >30% of the frames — recalibrate the dot ROI.")
    st = tracker.stats()
    if st["both_lost"]:
        n = max(st["frames"], 1)
        log(f"  Both dots lost by the template in {st['both_lost']} frames ({100 * st['both_lost'] / n:.1f}%): "
            f"blob fallback found L={st['blob_l']} R={st['blob_r']}; position held in {st['held']} frames")
        if st["held"] > 0.05 * n:
            log("  WARNING: the tank position was held (no dot found) in >5% of the frames — "
                "check the dot ROI and the lighting.")
    if st["edge"]:
        n = max(st["frames"], 1)
        log(f"  WARNING: a dot touched the top or bottom of the dot ROI in {st['edge']} frames "
            f"({100 * st['edge'] / n:.1f}%): no tank angle there"
            + (" — make [roi_dots] taller (the dots go up and down when the tank turns)."
               if cfg.analysis_rotation else "."))
    if st["rigid"]:
        n = max(st["frames"], 1)
        log(f"  Dots not at their distance of rest in {st['rigid']} frames ({100 * st['rigid'] / n:.1f}%): "
            "the one that jumped was rebuilt from the other")

    # --- BLOCK 4.5: DC removal ---
    win = slice(fs - 1, fe)
    tank_mm = (tank_pos - cal.rest_center_x) * px
    tank_mm = tank_mm - _mean(tank_mm)
    cm_xc = cm_x - _mean(cm_x[win])            # all NaN when the surface is not analysed
    cm_yc = cm_y - _mean(cm_y[win])

    res = VideoResult(
        freq=run.freq, fps=fps, n_frames=nF, frame_start=fs, frame_end=fe,
        time=np.arange(1, nF + 1) / fps, cm_x=cm_xc, cm_y=cm_yc, tank_mm=tank_mm,
        amp_left=amp_l - _mean(amp_l), amp_right=amp_r - _mean(amp_r),
        crest_series_pct=np.empty(0), trough_series_pct=np.empty(0), eta=eta, xi_mm=xi_mm,
        timings=timings, prev_anchor=tuple(tracker.prev_anchor), angle_deg=angle,
        analyses=cfg.analyses, quality=quality.as_dict(),
    )

    kind = cfg.error_type
    f_exc_hz = omega_nondim(run.freq) * f1_hz
    omega = 2 * np.pi * f_exc_hz
    _tank_angle(cfg, res, win, fps, omega, f_exc_hz, log)
    if not res.surface:
        _log_timings(cfg, timings, log)
        return res

    # --- BLOCK 4.6: phase (+ error bar from 2-period segments) ---
    idx = np.arange(fs - 1, fe)
    idx = idx[~np.isnan(cm_xc[idx]) & ~np.isnan(tank_mm[idx])]
    if not cfg.analysis_x_hat:
        pass                                  # the phase lag is that of the horizontal CM
    elif idx.size > round_half_away(2 * fps) and np.isfinite(omega):
        t_loc = (idx - idx[0]) / fps
        d, pt, at, pc, ac = phase_fit(t_loc, tank_mm[idx], cm_xc[idx], omega)
        res.phase_deg = float(d)
        dev = phase_segment_deviations(t_loc, tank_mm[idx], cm_xc[idx], omega, f_exc_hz, fps, np.radians(d))
        res.err_phase_deg = error_bar(dev, kind, dev.size)
        res.n_phase_segments = int(dev.size)
        log(f"  Phase: tank={pt:.1f}° (amp={at:.2f}mm) | CM={pc:.1f}° (amp={ac:.2f}mm) | "
            f"Δφ={d:.1f}° ± {res.err_phase_deg:.1f}° ({kind}, {dev.size} segments)")
    else:
        log("  Phase: not enough valid points")

    # --- BLOCK 4.7 / 4.7-Y: CM amplitudes (+ their spread), by [output] amplitude_method ---
    am = cfg.amplitude_method
    xh, xs = amplitude_samples(cm_xc[win], am, fps, f_exc_hz)
    yh, ys = amplitude_samples(cm_yc[win], am, fps, f_exc_hz)
    res.x_hat_pct = xh / cfg.tank_width_mm * 100
    res.y_hat_pct = yh / cfg.water_depth_mm * 100
    res.err_x_hat_pct = error_bar(xs, kind, xs.size) / cfg.tank_width_mm * 100
    res.err_y_hat_pct = error_bar(ys, kind, ys.size) / cfg.water_depth_mm * 100
    if not cfg.analysis_x_hat:
        res.x_hat_pct = res.err_x_hat_pct = np.nan
    if not cfg.analysis_y_hat:
        res.y_hat_pct = res.err_y_hat_pct = np.nan
    parts = []
    if cfg.analysis_x_hat:
        name = {"peaks": "X_hat semi", "rms": "X_hat √2·RMS", "harmonic": "X_hat 1st harmonic"}[am]
        parts.append(f"{name} = {xh:.2f} mm -> X_hat = {res.x_hat_pct:.2f}% ± {res.err_x_hat_pct:.2f}%")
    if cfg.analysis_y_hat:
        parts.append(f"Y_hat = {res.y_hat_pct:.2f}% ± {res.err_y_hat_pct:.2f}%")
    if parts and am != "peaks":
        parts.append(f"amplitude: {AMPLITUDE_TEXT[am]}")
    log("  " + " | ".join(parts))

    # --- BLOCK 4.8: crests and troughs — mean of ONE PEAK PER CYCLE ---
    crest_mm = clean_crest_series(crest * px)
    trough_mm = clean_crest_series(trough * px)
    crest_val_mm, crest_peaks = peaks_per_cycle(crest_mm[win], fps, f_exc_hz)
    trough_depth_mm, trough_peaks = peaks_per_cycle(-trough_mm[win], fps, f_exc_hz)
    res.crest_mm = crest_val_mm
    res.trough_mm = -trough_depth_mm  # negative (below rest), V12 convention
    res.wave_height_mm = res.crest_mm - res.trough_mm
    res.n_crest_cycles = int(crest_peaks.size)
    res.err_crest_pct = error_bar(crest_peaks, kind, crest_peaks.size) / cfg.tank_width_mm * 100
    res.err_trough_pct = error_bar(trough_peaks, kind, trough_peaks.size) / cfg.tank_width_mm * 100
    res.mean_abs_cm_x_mm = float(np.nanmean(np.abs(cm_xc)))
    res.mean_abs_cm_y_mm = float(np.nanmean(np.abs(cm_yc)))
    res.crest_pct = res.crest_mm / cfg.tank_width_mm * 100
    res.trough_pct = -res.trough_mm / cfg.tank_width_mm * 100
    res.wave_height_pct = res.crest_pct + res.trough_pct
    res.crest_series_pct = crest_mm / cfg.tank_width_mm * 100
    res.trough_series_pct = trough_mm / cfg.tank_width_mm * 100
    if not cfg.analysis_x_hat:
        res.mean_abs_cm_x_mm = np.nan
    if not cfg.analysis_y_hat:
        res.mean_abs_cm_y_mm = np.nan
    log(f"  crest ζ/w = {res.crest_pct:.2f}% ± {res.err_crest_pct:.2f}% | "
        f"trough ζ/w = {res.trough_pct:.2f}% ± {res.err_trough_pct:.2f}%"
        + (f" | mean |ΔX| CM = {res.mean_abs_cm_x_mm:.2f} mm" if cfg.analysis_x_hat else ""))
    if cfg.analysis_rotation and cfg.analysis_x_hat:
        _phase_vs_angle(res, win, fps, omega, f_exc_hz, kind, log)
    _log_timings(cfg, timings, log)
    return res


def _mean(x: np.ndarray):
    """``np.nanmean`` (the same numbers, bit for bit), NaN without a warning for an
    all-NaN series (an analysis switched off)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmean(x)


# tilt check with the rotation analysis off: the angle is only reported (never used)
TILT_WARN_DEG = 0.1


def _tank_angle(cfg: Config, res: VideoResult, win: slice, fps: float, omega: float, f_exc_hz: float, log) -> None:
    """θ of the tank from the line of the dots. Rotation analysis on: θ̂ and its
    error bar. Off: a check only — how much the tank turned, with a warning when
    it is more than the noise (the CM assumes a tank that does not rotate)."""
    a = res.angle_deg[win]
    ok = np.isfinite(a)
    n = int(ok.sum())
    if n < 10:
        if cfg.analysis_rotation:
            log(f"  Tank angle: only {n} frames with both dots found — no θ̂")
        return
    res.angle_mean_deg = float(np.mean(a[ok]))
    lo, hi = np.percentile(a[ok], [1, 99])
    swing = (hi - lo) / 2
    if not cfg.analysis_rotation:
        log(f"  Tank angle (rotation analysis off, not used): mean {res.angle_mean_deg:+.3f}° from the "
            f"calibration, ±{swing:.3f}° (1–99 %)")
        if swing > TILT_WARN_DEG:
            log(f"  WARNING: the tank rotated ±{swing:.2f}° during the window — X̂ and Ŷ assume it only "
                "translates. Switch on the rotation analysis, or check the shaker.")
        if abs(res.angle_mean_deg) > TILT_WARN_DEG:
            log(f"  WARNING: the tank is tilted {res.angle_mean_deg:+.2f}° from the calibration — "
                "recalibrate if it was moved.")
        return
    th, ts = amplitude_samples(a - res.angle_mean_deg, cfg.amplitude_method, fps, f_exc_hz)
    res.theta_hat_deg = float(th)
    res.err_theta_hat_deg = float(error_bar(ts, cfg.error_type, ts.size))
    lost = 100 * (1 - n / max(a.size, 1))
    log(f"  Tank angle θ: θ̂ = {res.theta_hat_deg:.3f}° ± {res.err_theta_hat_deg:.3f}° | mean "
        f"{res.angle_mean_deg:+.3f}° from the calibration (positive = counter-clockwise in the image)"
        + (f" | {lost:.1f}% of the frames without both dots" if lost >= 0.5 else ""))


def _phase_vs_angle(res: VideoResult, win: slice, fps: float, omega: float, f_exc_hz: float, kind: str, log):
    """Phase lag of the horizontal CM relative to θ (same fit as the one relative to the tank)."""
    idx = np.arange(win.start, win.stop)
    idx = idx[np.isfinite(res.cm_x[idx]) & np.isfinite(res.angle_deg[idx])]
    if idx.size <= round_half_away(2 * fps) or not np.isfinite(omega):
        log("  Phase CM × θ: not enough valid points")
        return
    t_loc = (idx - idx[0]) / fps
    d, pt, at, pc, ac = phase_fit(t_loc, res.angle_deg[idx], res.cm_x[idx], omega)
    res.phase_angle_deg = float(d)
    dev = phase_segment_deviations(t_loc, res.angle_deg[idx], res.cm_x[idx], omega, f_exc_hz, fps, np.radians(d))
    res.err_phase_angle_deg = float(error_bar(dev, kind, dev.size))
    log(f"  Phase CM × θ: θ={pt:.1f}° (amp={at:.3f}°) | CM={pc:.1f}° | Δφ={d:.1f}° ± {res.err_phase_angle_deg:.1f}°")


def _log_timings(cfg: Config, t: dict, log) -> None:
    log(
        f"  Time: {t['total_s']:.1f} s for {t['frames']} frames ({t['frames'] / max(t['total_s'], 1e-9):.1f} frames/s)"
        f" — per frame: {'waiting for' if cfg.prefetch else 'reading'} the frame {t['read_ms']:.1f} ms | "
        f"dots {t['dots_ms']:.1f} ms | surface {t['surface_ms']:.1f} ms | post {t['post_ms']:.1f} ms"
        + (f" | display {t['display_ms']:.1f} ms" if t["display_ms"] > 0 else "")
    )


def save_video_result(cfg: Config, r: VideoResult) -> None:
    """Per-video time series (BLOCK 4.9 of V12) + one .npz with everything."""
    out = cfg.output_data
    out.mkdir(parents=True, exist_ok=True)
    t = r.time
    f = r.freq
    if "x_hat" in r.analyses:
        save_ascii(out / series_name("cm_x", f), np.column_stack([t, r.cm_x]))
    if "y_hat" in r.analyses:
        save_ascii(out / series_name("cm_y", f), np.column_stack([t, r.cm_y]))
    save_ascii(out / series_name("tank", f), r.tank_mm)
    if r.surface:
        save_ascii(out / series_name("amp_left_right", f), np.column_stack([t, r.amp_left, r.amp_right]))
        save_ascii(out / series_name("crests_troughs", f),
                   np.column_stack([t, r.crest_series_pct, r.trough_series_pct]))
        if cfg.save_eta:
            save_ascii(out / series_name("eta", f), r.eta)
    if "rotation" in r.analyses:
        save_ascii(out / series_name("angle", f), np.column_stack([t, r.angle_deg]))
    np.savez_compressed(
        out / series_name("result", f),
        time=t, cm_x=r.cm_x, cm_y=r.cm_y, tank_mm=r.tank_mm,
        amp_left=r.amp_left, amp_right=r.amp_right,
        crest_series_pct=r.crest_series_pct, trough_series_pct=r.trough_series_pct,
        eta=r.eta.astype(np.float32), xi_mm=r.xi_mm, frame_start=r.frame_start, frame_end=r.frame_end,
        phase_deg=r.phase_deg, x_hat_pct=r.x_hat_pct, y_hat_pct=r.y_hat_pct,
        crest_pct=r.crest_pct, trough_pct=r.trough_pct,
        err_phase_deg=r.err_phase_deg, err_x_hat_pct=r.err_x_hat_pct,
        err_y_hat_pct=r.err_y_hat_pct, err_crest_pct=r.err_crest_pct, err_trough_pct=r.err_trough_pct,
        error_type=cfg.error_type, angle_deg=r.angle_deg, theta_hat_deg=r.theta_hat_deg,
        err_theta_hat_deg=r.err_theta_hat_deg, phase_angle_deg=r.phase_angle_deg,
        err_phase_angle_deg=r.err_phase_angle_deg, analyses=np.array(r.analyses),
        provenance=provenance_text(record(cfg, r)),          # the settings it was processed with
    )
    try:                                                     # who, when, with what: processing_history.jsonl
        from .runlog import record_done
        record_done(cfg, r)
    except Exception as e:  # noqa: BLE001 — the history never stops a result from being saved
        warnings.warn(f"processing history not written: {e}", stacklevel=2)


def save_summary(cfg: Config, results: list[VideoResult]) -> None:
    """Response-curve files, one row per frequency (BLOCK 6).

    As in V12, the ERROR columns come last: readers that only use columns
    1–2 (or 1–4 in the surface file) keep working.
    """
    for kind, table in _summary_tables(results).items():
        save_ascii(cfg.output_data / response_name(kind), table)


def _summary_tables(results: list[VideoResult]) -> dict[str, np.ndarray]:
    """Rows of every response file (column 0 = Ω), one row per result."""
    om = np.array([omega_axis(r.freq) for r in results])
    col = lambda a: np.array([getattr(r, a) for r in results])  # noqa: E731
    on = set(results[0].analyses) if results else {"x_hat", "y_hat"}
    surface = bool(on & {"x_hat", "y_hat"})
    tables = {
        "cm_x": ("x_hat" in on, lambda: np.column_stack([om, col("x_hat_pct"), col("err_x_hat_pct")])),
        "cm_y": ("y_hat" in on, lambda: np.column_stack([om, col("y_hat_pct"), col("err_y_hat_pct")])),
        "mean_abs_cm_x": ("x_hat" in on, lambda: np.column_stack([om, col("mean_abs_cm_x_mm")])),
        "mean_abs_cm_y": ("y_hat" in on, lambda: np.column_stack([om, col("mean_abs_cm_y_mm")])),
        "crest_trough_mm": (surface, lambda: np.column_stack([om, col("crest_mm"), col("trough_mm")])),
        "wave_height": (surface, lambda: np.column_stack([om, col("wave_height_mm"), col("wave_height_pct")])),
        "surface": (surface, lambda: np.column_stack([om, col("crest_pct"), col("trough_pct"),
                                                      col("wave_height_pct"), col("err_crest_pct"),
                                                      col("err_trough_pct")])),
        "phase": ("x_hat" in on, lambda: np.column_stack([om, col("phase_deg"), col("err_phase_deg")])),
        "angle": ("rotation" in on, lambda: np.column_stack([om, col("theta_hat_deg"), col("err_theta_hat_deg")])),
        "phase_angle": ({"rotation", "x_hat"} <= on,
                        lambda: np.column_stack([om, col("phase_angle_deg"), col("err_phase_angle_deg")])),
    }
    return {k: make() for k, (wanted, make) in tables.items() if wanted}


def merge_summary(cfg: Config, results: list[VideoResult], log=print) -> None:
    """Like :func:`save_summary`, but keeps the rows of the OTHER frequencies
    already present in the response files.

    Used when only some videos of a series are (re)processed: the row of each
    processed frequency is replaced in place, new frequencies are appended,
    and every other row is kept as it was. With no previous file the result
    is exactly the one of ``save_summary``. A previous file with a different
    number of columns (e.g. an old file without error columns) is replaced,
    with a note in the log.
    """
    out = cfg.output_data
    out.mkdir(parents=True, exist_ok=True)
    for kind, new in _summary_tables(results).items():
        merged = new
        old_path = find_response(out, kind)
        if old_path is not None:
            try:
                old = np.loadtxt(old_path, ndmin=2)
            except ValueError as e:
                log(f"  Note: could not read {old_path.name} ({e}); it is rewritten.")
                old = np.empty((0, new.shape[1]))
            if old.size and old.shape[1] != new.shape[1]:
                log(f"  Note: {old_path.name} has {old.shape[1]} columns instead of {new.shape[1]}; "
                    "it is rewritten with the processed frequencies only.")
            elif old.size:
                rows = [r for r in old]
                used = np.zeros(len(new), bool)
                for i, r in enumerate(rows):
                    j = np.flatnonzero(np.isclose(new[:, 0], r[0], rtol=0, atol=1e-9) & ~used)
                    if j.size:
                        rows[i] = new[j[0]]
                        used[j[0]] = True
                rows += [new[j] for j in np.flatnonzero(~used)]
                merged = np.vstack(rows)
                merged = merged[np.argsort(merged[:, 0], kind="stable")]   # a new frequency lands in Ω order
        save_ascii(out / response_name(kind), merged)


def clear_summary(cfg: Config, log=print) -> list[Path]:
    """Deletes the response files (current names) of ``output_data``, so the
    next run starts the response curves from scratch (``--replace-summary``)."""
    removed = []
    for names in RESPONSE.values():
        p = Path(cfg.output_data) / names[0]
        if p.is_file():
            p.unlink()
            removed.append(p)
    if removed:
        log(f"Response files removed ({len(removed)}): the curves start from this run only.")
    return removed


def run_batch(cfg: Config, cal: Calibration, freqs=None, max_frames=None, log=print,
              viewer=None) -> list[VideoResult]:
    """Processes the series in order, passing the dot anchor from video to video (as in V12).

    The response files are MERGED after every video (:func:`merge_summary`):
    processing only some frequencies replaces their rows and keeps the
    others, as in the interface. On an empty folder the files are those of V12.
    """
    results = []
    anchor = None
    for run in cfg.runs:
        if freqs and run.freq not in freqs:
            continue
        try:
            r = analyze_video(cfg, cal, run, anchor, max_frames=max_frames, log=log, viewer=viewer)
        except Exception as e:
            try:
                from .runlog import record_failed
                record_failed(cfg, run.freq, e)
            except Exception:  # noqa: BLE001
                pass
            raise
        anchor = r.prev_anchor
        save_video_result(cfg, r)
        results.append(r)
        merge_summary(cfg, [r], log=log)  # incremental, as in V12; other frequencies kept
        if cfg.save_figures:
            save_figures(cfg, r, results, log)
    return results


def save_figures(cfg: Config, r: VideoResult, results: list[VideoResult], log=print) -> None:
    """Figures of BLOCK 4.9 of V12: the 6 per-video figures + the 4 response
    curves with every frequency processed so far (incremental). As in V12, a
    plotting failure only logs a warning and processing goes on."""
    from . import plots  # Matplotlib is only loaded when figures are made

    if "x_hat" not in r.analyses:
        log("  Figures: the V12 figures need the X̂ analysis — none made (plot the files on the Results page)")
        return
    try:
        plots.video_figures(
            cfg.output_figures, r.freq, r.time, r.cm_x, r.cm_y, r.tank_mm,
            r.amp_left, r.amp_right, r.crest_series_pct, r.trough_series_pct, prefix=cfg.figure_prefix,
        )
        f1_hz, _ = natural_frequency(cfg.tank_width_mm, cfg.water_depth_mm)
        # the response curves from the files: every frequency of the folder, not only this run
        plots.response_figures_from_files(cfg.output_data, cfg.output_figures, f1_hz)
        log(f"  Figures saved in: {cfg.output_figures}")
    except Exception as e:  # noqa: BLE001 — a figure never stops the processing
        log(f"  WARNING: figures failed ({e}) — continuing.")
