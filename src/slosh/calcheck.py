"""Is the calibration in use right for this setup? A check, with an "ok / suspect" verdict.

No Qt: used by the Calibration page (drawn over the frame shown, with the
verdict) and, without a frame, by the Processing page (chip of the
calibration).

Without a frame, from the files only:

- walls taken from MATLAB's ``offsets_paredes.mat`` instead of being marked
  on this setup (checklist item 28);
- a fixed scale (``px_to_mm`` typed in) or the scale of the dots, against the
  scale the walls give (tank width / distance between the walls);
- the calibration made for other ROIs, dot enhancement, decoder or filter.

With a frame of the tank at rest (the one the page shows), also what the
image says:

- the inner walls: the strongest vertical edge near each wall of the
  calibration, at the still-water row;
- the dots: the dark dot nearest to each dot at rest;
- the still water: the surface detected between the walls against y_ref.

A difference of a few pixels means the camera or the tank moved since the
calibration (or the frame is not at rest): the verdict is then *suspect*,
with the reasons, and the calibration should be made again. Nothing is
corrected here.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

WALL_TOL_PX = 3.0          # a wall seen farther than this from the calibration: suspect
DOT_TOL_PX = 4.0           # same for a dot at rest
SURFACE_TOL_PX = 6.0       # median still-water row of the frame vs y_ref
SCALE_TOL_PCT = 0.5        # fixed / dots scale vs the walls' scale


@dataclass
class Finding:
    level: str              # "ok" | "info" | "warn"
    text: str


@dataclass
class CalibrationCheck:
    findings: list[Finding] = field(default_factory=list)
    # where the calibration puts things, in full-frame px (for the drawing)
    walls_x: tuple[float, float] | None = None
    dots: list[tuple[float, float]] = field(default_factory=list)
    y_ref_row: float | None = None
    centre_x: float | None = None
    # what the frame shows (None: not looked at / not found)
    walls_seen: list[float | None] = field(default_factory=lambda: [None, None])
    dots_seen: list[tuple[float, float] | None] = field(default_factory=lambda: [None, None])
    surface_row: float | None = None
    with_frame: bool = False

    @property
    def status(self) -> str:
        return "suspect" if any(f.level == "warn" for f in self.findings) else "ok"

    def warnings(self) -> list[str]:
        return [f.text for f in self.findings if f.level == "warn"]

    def summary(self) -> str:
        w = self.warnings()
        return "ok" if not w else f"suspect: {w[0]}" + (f" (+{len(w) - 1} more)" if len(w) > 1 else "")


def _scale_of_walls(cfg, cal) -> float | None:
    d = cal.offset_r - cal.offset_l
    return cfg.tank_width_mm / d if d > 0 and cfg.tank_width_mm > 0 else None


def check_calibration(cfg, cal, doc: dict | None = None, frame_rgb: np.ndarray | None = None) -> CalibrationCheck:
    """``cal``: the Calibration in use; ``doc``: its calibration.json (``read_calibration_file``);
    ``frame_rgb``: a full frame (RGB) of the tank at rest, or None for the files only."""
    out = CalibrationCheck()
    add = lambda level, text: out.findings.append(Finding(level, text))  # noqa: E731
    roi, rd = cfg.roi, cfg.roi_dots
    out.walls_x = (cal.rest_center_x + cal.offset_l, cal.rest_center_x + cal.offset_r)
    out.centre_x = cal.rest_center_x + cal.center_shift(cfg.calib.tank_center)
    out.y_ref_row = roi.y0 + float(cal.y_ref)
    if all(np.isfinite(cal.rest)):
        out.dots = [(cal.rest[0] + rd.x0, cal.rest[1] + rd.y0), (cal.rest[2] + rd.x0, cal.rest[3] + rd.y0)]

    # ------------------------------------------------------------------ the files
    walls = (doc or {}).get("walls") or {}
    rest = (doc or {}).get("rest") or {}
    if "matlab" in str(walls.get("source", "")).lower():
        add("warn", "the walls come from MATLAB's offsets_paredes.mat, not from this setup: "
                    "mark them on the Calibration page")
    sw = _scale_of_walls(cfg, cal)
    src = str(rest.get("px_to_mm_source", ""))
    if sw is not None:
        d = 100 * (cal.px_to_mm / sw - 1)
        kind = "fixed" if src.startswith("fixed") else "dots" if "dot" in src else None
        if kind is not None:
            text = (f"{'fixed scale' if kind == 'fixed' else 'scale of the dots'} {cal.px_to_mm:.6f} mm/px; "
                    f"the walls give {sw:.6f} ({d:+.2f} %)")
            add("warn" if abs(d) > SCALE_TOL_PCT else "info", text)
        elif abs(d) > SCALE_TOL_PCT:
            add("warn", f"scale {cal.px_to_mm:.6f} mm/px but the walls and the tank width give {sw:.6f} ({d:+.2f} %)")
    try:
        from .calibration import check_compatible
        check_compatible(cal, (rd.y0 + 1, rd.y1, rd.x0 + 1, rd.x1), cfg.dot_enhance,
                         (roi.y0 + 1, roi.y1, roi.x0 + 1, roi.x1))
    except ValueError as e:
        add("warn", str(e))
    for what, made, now in (("decoder", cal.decoder, cfg.decoder), ("filter", cal.filter_mode, cfg.filter_mode)):
        if made is not None and made != now:
            add("info", f"made with {what} {made!r}, the configuration uses {now!r}")
    if not (0 <= cal.y_ref < roi.h):
        add("warn", f"y_ref (row {cal.y_ref:.0f}) is outside the surface ROI")

    # ------------------------------------------------------------------ the frame
    if frame_rgb is not None:
        out.with_frame = True
        _check_frame(cfg, cal, frame_rgb, out, add)
    if not any(f.level == "warn" for f in out.findings):
        add("ok", "walls, dots and still water where the calibration puts them" if out.with_frame
            else "the files are consistent (open the Calibration page to check on a frame)")
    return out


def _check_frame(cfg, cal, frame, out: CalibrationCheck, add) -> None:
    from .calibrate import refine_dot, refine_wall
    H, W = frame.shape[:2]
    # the dots first: where the tank is in this frame (a frame of a forced video may not be
    # exactly at rest; the walls are then compared with the tank where it is)
    shift = []
    for i, (xy, name) in enumerate(zip(out.dots, ("left", "right"))):
        x, yd = xy
        xs, ys, ok = refine_dot(frame, x, yd, cfg, radius=20)
        if not ok:
            add("warn", f"no dot found near the {name} dot at rest ({x:.0f}, {yd:.0f})")
            continue
        out.dots_seen[i] = (xs, ys)
        shift.append((xs - x, ys - yd))
    dx = float(np.mean([s[0] for s in shift])) if shift else 0.0
    if len(shift) == 2:
        (l0, r0), (l1, r1) = out.dots, out.dots_seen
        d_rest, d_now = np.hypot(r0[0] - l0[0], r0[1] - l0[1]), np.hypot(r1[0] - l1[0], r1[1] - l1[1])
        if abs(d_now - d_rest) > DOT_TOL_PX:
            add("warn", f"the dots are {d_now:.1f} px apart, {d_rest:.1f} at rest in the calibration "
                        f"({d_now - d_rest:+.1f} px: the camera moved or zoomed, or other dots)")
        if abs(dx) > DOT_TOL_PX or abs(np.mean([s[1] for s in shift])) > DOT_TOL_PX:
            add("info", f"the tank is {dx:+.1f} px from its position at rest in this frame (not at rest?): "
                        "the walls are compared with the tank where it is")
    y = out.y_ref_row if out.y_ref_row is not None else (cfg.roi.y0 + cfg.roi.y1) / 2
    for i, (x, name) in enumerate(zip(out.walls_x, ("left", "right"))):
        x = x + dx
        if not (0 <= x < W):
            add("warn", f"the {name} wall (x = {x:.0f}) is outside the frame")
            continue
        xs, ok = refine_wall(frame, x, y, radius=12)
        if not ok:
            add("info", f"no clear edge near the {name} wall (x = {x:.0f})")
            continue
        out.walls_seen[i] = xs
        if abs(xs - x) > WALL_TOL_PX:
            add("warn", f"the {name} wall is seen at x = {xs:.1f}, the calibration puts it at {x:.1f} "
                        f"({xs - x:+.1f} px)")
    try:
        from .surface import SurfaceParams, detect_surface
        roi = cfg.roi
        ymb = min(cfg.y_max_search, roi.h)
        sub = roi.crop(frame)[:ymb]
        w = sub.shape[1]
        mid = cal.rest_center_x - roi.x0
        col_l = int(max(0, mid + cal.offset_l + cfg.wall_margin_px))
        col_r = int(min(w - 1, mid + cal.offset_r - cfg.wall_margin_px))
        if col_r - col_l >= 10:
            prof = detect_surface(np.ascontiguousarray(sub), col_l, col_r, np.full(w, np.nan), float(cal.y_ref), ymb,
                                  SurfaceParams.from_config(cfg, search_window=ymb))
            seg = prof[col_l:col_r + 1]
            if np.isfinite(seg).mean() > 0.5:
                med = float(np.nanmedian(seg))
                out.surface_row = roi.y0 + med
                if abs(med - cal.y_ref) > SURFACE_TOL_PX:
                    add("warn", f"the still water of this frame is at row {roi.y0 + med:.0f}, the calibration has "
                                f"{out.y_ref_row:.0f} ({med - cal.y_ref:+.0f} px: the liquid is not at rest, or "
                                "the depth or the camera changed)")
            else:
                add("info", "the surface could not be followed on this frame")
    except Exception as e:  # noqa: BLE001 — a check never breaks the page
        add("info", f"surface not checked: {e}")
