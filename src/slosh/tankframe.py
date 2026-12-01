"""The tank reference frame (rotation analysis, stage 2).

The tank is a rigid body: the two dots give, in every frame, where the
mid-point of the dots is and how much the line through them turned since the
calibration. That is enough to bring any point of the image back to where it
was on the tank at rest, whatever the motion (rotation about the hexapod
pivot, translation, or both): the pivot does not have to be known.

The surface is still detected in the image (columns of the image, where the
water is close to horizontal); its points are then carried to the tank at
rest, the frame of the calibration, where the walls, the centre line, the
still-water line and the η grid are fixed. The CM, the amplitudes, the crests
and η computed there are those of the tank frame: a static tilt shows up as a
CM displacement, because the water stays horizontal while the tank does not.
"""

from __future__ import annotations

import math

import numpy as np

# a few columns at each wall can fall just outside the part of the surface
# that was detected (the walls are mapped at the still-water row, the surface is
# a little higher or lower): their row is held from the nearest detected point
EDGE_HOLD_PX = 10


class TankPose:
    """Rigid map between the image and the tank at rest (global pixel coordinates,
    image axes: x to the right, y down).

    ``rest``: mid-point of the dots at rest (calibration). :meth:`update` takes
    the mid-point now and ``phi``, the angle the line of the dots turned since
    rest in image axes (``DotTracker.phi``; counter-clockwise in the image is
    negative)."""

    def __init__(self, rest_x: float, rest_y: float):
        self.rest = (float(rest_x), float(rest_y))
        self.at = self.rest
        self.c, self.s = 1.0, 0.0

    def update(self, x: float, y: float, phi: float) -> None:
        self.at = (float(x), float(y))
        self.c, self.s = math.cos(phi), math.sin(phi)

    def to_image(self, xr, yr):
        """Point of the tank at rest -> where it is in the image now."""
        dx, dy = np.subtract(xr, self.rest[0]), np.subtract(yr, self.rest[1])
        return self.at[0] + self.c * dx - self.s * dy, self.at[1] + self.s * dx + self.c * dy

    def to_rest(self, x, y):
        """Point of the image now -> where it was on the tank at rest."""
        dx, dy = np.subtract(x, self.at[0]), np.subtract(y, self.at[1])
        return self.rest[0] + self.c * dx + self.s * dy, self.rest[1] - self.s * dx + self.c * dy


def row_at(y_ref, col: float) -> float:
    """Still-water row at a ROI column (``y_ref``: one row, or one per column)."""
    if np.ndim(y_ref) == 0:
        return float(y_ref)
    y = np.asarray(y_ref, float)
    return float(np.interp(col, np.arange(y.size), y))


def profile_in_tank(profile: np.ndarray, pose: TankPose, x0: int, y0: int, col_l: int, col_r: int) -> np.ndarray:
    """The surface seen from the tank at rest.

    ``profile``: row of the surface per column of the ROI whose top-left corner
    is ``(x0, y0)`` (global), detected in the image now. Returns the row per
    column of the same ROI on the tank at rest, between ``col_l`` and
    ``col_r`` (NaN elsewhere). Columns up to :data:`EDGE_HOLD_PX` beyond the
    detected part hold its end row; further ones are NaN.
    """
    w = profile.size
    out = np.full(w, np.nan)
    j = np.nonzero(np.isfinite(profile))[0]
    if j.size < 2 or col_r < col_l:
        return out
    xr, yr = pose.to_rest(x0 + j, y0 + profile[j])
    xr = np.asarray(xr) - x0
    yr = np.asarray(yr) - y0
    order = np.argsort(xr, kind="stable")
    xr, yr = xr[order], yr[order]
    cols = np.arange(max(0, col_l), min(w - 1, col_r) + 1)
    keep = (cols >= xr[0] - EDGE_HOLD_PX) & (cols <= xr[-1] + EDGE_HOLD_PX)
    out[cols[keep]] = np.interp(cols[keep], xr, yr)
    return out


def tank_drawing(pose: TankPose, x0: int, y0: int, w: int, y_ref, mid_t: float, mid_ti: int, shift: float,
                 offset_l: int, offset_r: int) -> dict:
    """The lines of the animation that belong to the tank, where they are now (ROI
    coordinates of the image): the still-water line of the calibration turned with
    the tank (``y_ref`` at the ROI centre and its slope) and the centre line and
    walls, given by their column at ``line_row``; they lean by the angle of the
    tank (``DotTracker.phi``, drawn as ``tilt``)."""
    c = (w - 1) / 2
    xa, ya = pose.to_image(x0, y0 + row_at(y_ref, 0))
    xb, yb = pose.to_image(x0 + w - 1, y0 + row_at(y_ref, w - 1))
    slope = (yb - ya) / (xb - xa) if xb != xa else 0.0
    row_c = ya + slope * (x0 + c - xa) - y0
    lean = pose.s / pose.c if pose.c else 0.0      # tan φ: x of a tank-vertical line = x0 − tan φ · (y − y0)

    def col(ct):
        x, y = pose.to_image(x0 + ct, y0 + row_at(y_ref, ct))
        return float(x - x0 - lean * (row_c - (y - y0)))

    return {"y_ref": float(row_c), "y_ref_slope": float(slope), "line_row": float(row_c),
            "mid": col(mid_t + shift), "wall_l": col(mid_ti + offset_l), "wall_r": col(mid_ti + offset_r)}
