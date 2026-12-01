"""Frames of the animation, without Qt.

* :class:`FramePayload` turns what the pipeline gives its viewer
  (``viewer.show(**kw)``) into the small dict the interface draws: a reduced
  copy of the ROI plus the detection (profile, walls, dots, CM, caption).
  Used by the in-process animation (``worker.FrameSink``) and by the child
  processes of the parallel mode.
* :class:`RecordingWriter` is the viewer of a child process (parallel mode):
  it writes every frame of its video to the replay folder of the session
  (JPEG, like :class:`slosh.gui.replay.Recording`) and sends the small
  overlay data to the parent through the event queue. No image crosses the
  process boundary; the parent registers the frame and reads the JPEG only
  for the video it shows.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..viewer import liquid_color

DISPLAY_MAX_WIDTH = 900       # wider ROIs are shown at half resolution


def _theta(angle: float) -> str:
    return f"  |  θ = {angle:+.2f}°" if np.isfinite(angle) else "  |  θ = — (a dot rebuilt)"


class FramePayload:
    def __init__(self, filter_mode: str, alpha: float = 0.55, liquid_rgb=None):
        self.color = liquid_color(filter_mode, liquid_rgb)
        self.mode = filter_mode
        self.alpha = alpha

    def __call__(self, kw) -> dict:
        roi = kw["roi_rgb"]
        # Only a reduced copy of the ROI is made here (the liquid layer is drawn
        # by the UI with QPainter): < 1 ms per shown frame.
        step = 2 if roi.shape[1] > DISPLAY_MAX_WIDTH else 1
        cm_x_mm, cm_y_mm = kw["cm_mm"]
        angle = kw.get("angle_deg")
        angle = float(angle) if angle is not None else float("nan")
        return {
            "k": kw["k"], "fps": float(kw["fps"]), "cm_mm": (float(cm_x_mm), float(cm_y_mm)),
            "tank_mm": float(kw["tank_mm"]) if kw.get("tank_mm") is not None else float("nan"),
            "image": np.ascontiguousarray(roi[::step, ::step]),
            "scale": 1.0 / step,                       # image px per ROI px
            "liquid_color": self.color, "liquid_alpha": self.alpha,
            "profile": np.array(kw["profile"], float),
            "y_ref": float(kw["y_ref"]), "y_ref_slope": float(kw.get("y_ref_slope", 0.0)),
            "y_max": int(kw["y_max"]),
            "mid": kw["mid"], "col_l": kw["col_l"], "col_r": kw["col_r"],
            "wall_l": kw["wall_l"], "wall_r": kw["wall_r"], "rest_center": kw["rest_center"],
            "dots": list(kw["dots_xy"]), "cm": tuple(kw["cm_xy"]),
            # rotation analysis: the lines of the tank lean by ``tilt`` (rad, image axes), taken at
            # ``line_row``; the line of the dots is drawn; θ in the caption
            "tilt": float(kw.get("tilt") or 0.0),
            "line_row": float(kw["line_row"]) if kw.get("line_row") is not None else float(kw["y_ref"]),
            "angle_deg": angle, "dots_line": bool(kw.get("dots_line", False)),
            # caption with 1-based values, as on the MATLAB screen
            "caption": (f"{kw['freq']}  |  frame {kw['k']}  |  t = {kw['k'] / kw['fps']:.2f} s  |  "
                        f"y_ref = {kw['y_ref'] + 1:.0f}  |  L = {kw['col_l'] + 1}  R = {kw['col_r'] + 1}  |  "
                        f"{self.mode}  |  CM x = {cm_x_mm:+.2f} mm  y = {cm_y_mm:+.2f} mm"
                        + (_theta(angle) if kw.get("dots_line") else "")),
        }


class RecordingWriter:
    """Viewer of a child process: every frame to ``folder`` + overlay events.

    Events put on ``events``: ``("frame", index, i, overlay, nbytes)`` per
    frame (``i`` = position in the recording), so the parent can register it
    and show it. ``index`` = position of the video in the queue.
    """

    def __init__(self, folder, index: int, cfg, events):
        from .replay import encode_frame
        self._encode = encode_frame
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.index = index
        self.events = events
        self.payload = FramePayload(cfg.filter_mode, liquid_rgb=cfg.liquid_rgb)
        self.count = 0
        self.active = True

    def new_video(self):
        pass

    def show(self, **kw):
        f = self.payload(kw)
        data, overlay = self._encode(f)
        if data is None:
            return
        (self.folder / f"{self.count:06d}.jpg").write_bytes(data)
        self.events.put(("frame", self.index, self.count, overlay, len(data)))
        self.count += 1

    def close(self):
        self.active = False
