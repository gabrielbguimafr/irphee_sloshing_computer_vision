"""Frame-by-frame detection display (equivalent to V12's MOSTRAR_FRAMES).

Draws over the surface ROI the same elements as PART 5 of COD_IRPHE_V12.m:

- the liquid painted in a translucent colour, from the detected profile down
  to ``y_max_search``;
- the calibrated inner wall (light blue) and the detection limit including
  the meniscus margin (cyan);
- the final surface profile (red);
- the still-water line ``y_ref`` (dashed orange);
- the tank centre in this frame (dashed green), the ROI middle (dotted grey)
  and the calibrated rest centre (dotted magenta);
- the tracked dots (green circles);
- rotation analysis: the walls, the detection limits and the tank centre lean
  with the tank, the still-water line turns with it, the line of the dots is
  dashed and the title gives the angle θ;
- the liquid centre of mass (blue dot): x from the horizontal CM, y from the
  vertical CM, so the point moves in both directions.

Uses Matplotlib (the package's OpenCV is the *headless* build, without windows).
Keys in the window: ``space`` pause/resume, ``→`` next frame while paused,
``q``/``Esc`` close the display (processing continues).
"""

from __future__ import annotations

import numpy as np

# Liquid colour per detection mode (R, G, B), as in BLOCK 0 of V12.
LIQUID_COLOR = {"V_drop": (255, 180, 0)}   # amber
DEFAULT_COLOR = (200, 50, 200)             # purple (the other filters)


def liquid_color(filter_mode: str, liquid_rgb=None) -> tuple[int, int, int]:
    """Colour of the liquid layer drawn on the frames (the real colour for color_*)."""
    if liquid_rgb is not None and str(filter_mode).startswith("color_"):
        return tuple(int(v) for v in liquid_rgb)
    return LIQUID_COLOR.get(filter_mode, DEFAULT_COLOR)

WALL_BLUE = (80 / 255, 180 / 255, 1.0)
CYAN = (0.0, 220 / 255, 220 / 255)
ORANGE = (1.0, 0.5, 0.0)


def liquid_overlay(roi_rgb: np.ndarray, profile: np.ndarray, y_max: int, color, alpha: float = 0.55) -> np.ndarray:
    """Paints the liquid in a translucent colour over the ROI.

    In every column with a valid profile, rows ``round(profile[col])`` up to
    ``y_max`` (exclusive) are blended as ``alpha·color + (1−alpha)·image``.
    Columns where the profile is NaN (outside the walls) are left untouched.

    roi_rgb : (H, W, 3) uint8 image
    profile : (W,) surface row in px (0-based), NaN where nothing was detected
    """
    img = roi_rgb.astype(np.float32)  # copy
    h, w = img.shape[:2]
    y_max = int(min(max(y_max, 0), h))
    top = np.full(w, y_max, dtype=np.int64)  # top = y_max -> nothing painted
    ok = np.isfinite(profile)
    top[ok] = np.clip(np.floor(profile[ok] + 0.5).astype(np.int64), 0, y_max)
    rows = np.arange(h)[:, None]
    mask = (rows >= top[None, :]) & (rows < y_max)
    img[mask] = alpha * np.asarray(color, np.float32) + (1.0 - alpha) * img[mask]
    return img.astype(np.uint8)


class FrameViewer:
    """Window that follows the detection frame by frame."""

    def __init__(self, filter_mode: str = "V_drop", step: int = 1, alpha: float = 0.55, liquid_rgb=None):
        import matplotlib.pyplot as plt  # late import: the rest of the package needs no GUI

        self.plt = plt
        self.color = liquid_color(filter_mode, liquid_rgb)
        self.mode = filter_mode
        self.step = max(1, int(step))
        self.alpha = alpha
        self.active = True
        self.paused = False
        self._advance = False
        self._n = 0
        self._a = None  # artists reused between frames
        self._title = ""

        plt.ion()
        self.fig, self.ax = plt.subplots(figsize=(11, 8))
        try:
            self.fig.canvas.manager.set_window_title("slosh — frame-by-frame detection")
        except AttributeError:
            pass
        self.fig.canvas.mpl_connect("key_press_event", self._key)
        self.fig.canvas.mpl_connect("close_event", lambda _ev: self._deactivate())
        print("  [display] space = pause/resume | → = next frame (while paused) | q = close the window")

    # ------------------------------------------------------------------ keys
    def _key(self, ev):
        if ev.key == " ":
            self.paused = not self.paused
            self._update_title()
            self.fig.canvas.draw_idle()
        elif ev.key in ("right", "n"):
            self._advance = True
        elif ev.key in ("q", "escape"):
            self.close()

    def _deactivate(self):
        self.active = False

    def close(self):
        if self.active:
            self.active = False
            self.plt.close(self.fig)

    # ------------------------------------------------------------------ video
    def new_video(self):
        """Rebuilds the artists (the ROI width may change between frequencies)."""
        self._n = 0
        if self.active:
            self.ax.clear()
        self._a = None

    def _create(self, img, w):
        ax = self.ax
        a = {}
        a["im"] = ax.imshow(img, interpolation="nearest")
        a["wall_l"] = ax.axvline(0, color=WALL_BLUE, lw=1.2)
        a["wall_r"] = ax.axvline(0, color=WALL_BLUE, lw=1.2)
        a["det_l"] = ax.axvline(0, color=CYAN, lw=1.2)
        a["det_r"] = ax.axvline(0, color=CYAN, lw=1.2)
        a["profile"], = ax.plot(np.arange(w), np.full(w, np.nan), "r", lw=2)
        a["yref"] = ax.axhline(0, color=ORANGE, ls="--", lw=2)
        a["mid"] = ax.axvline(0, color=(0, 1, 0), ls="--", lw=1.5)
        a["roi_mid"] = ax.axvline(w / 2, color=(0, 0, 0), alpha=0.3, ls=":", lw=0.8)   # faint: not the tank centre
        a["rest_center"] = ax.axvline(0, color=(0.9, 0, 0.9), ls=":", lw=1.6)
        a["dots"], = ax.plot([], [], "o", mfc="none", mec=(0, 1, 0), ms=6, mew=2)
        a["dots_line"], = ax.plot([], [], color=(0, 1, 0), ls="--", lw=1)
        a["cm"], = ax.plot([], [], "o", color="b", mfc="b", ms=7)
        ax.set_xlim(-0.5, w - 0.5)
        ax.set_ylim(img.shape[0] - 0.5, -0.5)
        ax.set_axis_off()
        # fixed top margin for the two-line title (tight_layout cut it off)
        self.fig.subplots_adjust(left=0.01, right=0.99, bottom=0.01, top=0.92)
        self._a = a

    def _update_title(self):
        if self.active and self._title:
            self.ax.set_title(self._title + ("    [PAUSED]" if self.paused else ""), fontsize=10)

    @staticmethod
    def _vx(line, x, h=0.0, lean=0.0, row=0.0):
        """Vertical line at column ``x`` (taken at ``row``), leaning by ``lean`` =
        tan φ (a line of the tank turned with it). The line spans the axes height:
        y data are axes fractions, 0 = bottom (row h − 0.5), 1 = top (row −0.5)."""
        line.set_xdata([x - lean * (h - 0.5 - row), x - lean * (-0.5 - row)])

    # ------------------------------------------------------------------ frame
    def show(self, *, freq, k, fps, roi_rgb, profile, y_max, y_ref, mid, col_l, col_r,
             wall_l, wall_r, rest_center, dots_xy, cm_xy, cm_mm, y_ref_slope=0.0, tank_mm=None,
             tilt=0.0, line_row=None, angle_deg=None, dots_line=False):
        """Draws one frame. Coordinates in 0-based px of the surface ROI."""
        if not self.active:
            return
        self._n += 1
        if (self._n - 1) % self.step:
            return

        img = liquid_overlay(roi_rgb, profile, y_max, self.color, self.alpha)
        w = img.shape[1]
        if self._a is None:
            self._create(img, w)
        a = self._a
        a["im"].set_data(img)
        a["profile"].set_ydata(profile)
        half = y_ref_slope * w / 2                   # tilted still water: inclined line
        a["yref"].set_ydata([y_ref - half, y_ref + half])
        h = img.shape[0]
        lean, row = float(np.tan(tilt or 0.0)), (y_ref if line_row is None else line_row)
        for name, x in (("wall_l", wall_l), ("wall_r", wall_r), ("det_l", col_l),
                        ("det_r", col_r), ("mid", mid)):
            self._vx(a[name], x, h, lean, row)
        self._vx(a["rest_center"], rest_center)        # the centre at rest: a line of the laboratory
        a["dots"].set_data([p[0] for p in dots_xy], [p[1] for p in dots_xy])
        if dots_line and len(dots_xy) == 2 and dots_xy[1][0] != dots_xy[0][0]:
            (xa, ya), (xb, yb) = dots_xy
            sl = (yb - ya) / (xb - xa)
            a["dots_line"].set_data([-0.5, w - 0.5], [ya + sl * (-0.5 - xa), ya + sl * (w - 0.5 - xa)])
        else:
            a["dots_line"].set_data([], [])
        if np.all(np.isfinite(cm_xy)):
            a["cm"].set_data([cm_xy[0]], [cm_xy[1]])
        else:
            a["cm"].set_data([], [])

        # Title with 1-based values, as on the MATLAB screen
        self._title = (
            f"{freq} | frame {k} | t = {k / fps:.2f} s | y_ref = {y_ref + 1:.0f} | "
            f"L = {col_l + 1} R = {col_r + 1} | {self.mode}\n"
            f"CM: x = {cm_mm[0]:+.2f} mm   y = {cm_mm[1]:+.2f} mm"
            + ((f"   θ = {angle_deg:+.2f}°" if np.isfinite(angle_deg) else "   θ = —")
               if dots_line and angle_deg is not None else "")
        )
        self._update_title()
        self.fig.canvas.draw_idle()
        self.plt.pause(0.001)

        # Paused: wait for resume, one-frame advance or close
        while self.active and self.paused and not self._advance:
            self.plt.pause(0.05)
        self._advance = False
