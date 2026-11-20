"""Minimal click window for ``slosh calibrate`` (stand-in for MATLAB ``ginput``).

Temporary tool for the command line: the graphical interface will provide its
own way of marking the points and will call ``slosh.calibrate`` directly with
a :class:`~slosh.calibrate.WallPicks`.

Same four clicks as calibrar_paredes.m, on the free-surface ROI of the frame:
1) inner edge of the LEFT wall, 2) inner edge of the RIGHT wall,
3) centre of the LEFT dot, 4) centre of the RIGHT dot.

Mouse: left click = point · right click / Backspace = undo the last point.
Keys: Enter = accept (after 4 points) · Esc = cancel. The toolbar zoom/pan
can be used between clicks (clicks are ignored while a tool is active).
"""

from __future__ import annotations

import numpy as np

STEPS = ["inner edge of the LEFT wall", "inner edge of the RIGHT wall",
         "centre of the LEFT dot", "centre of the RIGHT dot"]


def pick_points(frame_rgb: np.ndarray, roi, roi_dots=None, title: str = ""):
    """Shows the ROI of ``frame_rgb`` and returns the 4 clicks as full-frame
    0-based (x, y) points, or None when the window is closed/cancelled."""
    import matplotlib.pyplot as plt

    img = roi.crop(frame_rgb)
    fig, ax = plt.subplots(figsize=(12, 9))
    try:
        fig.canvas.manager.set_window_title("slosh calibrate — walls and dots")
    except AttributeError:
        pass
    ax.imshow(img, interpolation="nearest")
    if roi_dots is not None:   # band where the dots must be
        ax.axhspan(roi_dots.y0 - roi.y0 - 0.5, roi_dots.y1 - roi.y0 - 0.5, color=(1, 0, 1), alpha=0.08)
    ax.set_axis_off()
    pts: list[tuple[float, float]] = []
    artists: list = []
    state = {"done": False, "cancel": False}

    def redraw():
        for a in artists:
            a.remove()
        artists.clear()
        for i, (x, y) in enumerate(pts):
            if i < 2:
                artists.append(ax.axvline(x, color=(0, 0.8, 1), lw=1.2))
                artists.append(ax.plot(x, y, "x", color=(0, 0.8, 1), ms=12, mew=2)[0])
            else:
                artists.append(ax.plot(x, y, "+", color=(1, 0.2, 1), ms=16, mew=2)[0])
                artists.append(ax.plot(x, y, "o", mfc="none", mec=(1, 0.2, 1), ms=14, mew=1)[0])
        if len(pts) < 4:
            msg = f"Click {len(pts) + 1}/4: {STEPS[len(pts)]}"
        else:
            msg = "Enter = accept   ·   right click / Backspace = undo"
        ax.set_title((title + "\n" if title else "") + msg + "\n(right click = undo · toolbar = zoom)",
                     fontsize=10)
        fig.canvas.draw_idle()

    def on_click(ev):
        if ev.inaxes is not ax or str(getattr(fig.canvas.toolbar, "mode", "")):
            return
        if ev.button == 1 and len(pts) < 4:
            pts.append((ev.xdata, ev.ydata))
        elif ev.button == 3 and pts:
            pts.pop()
        redraw()

    def on_key(ev):
        if ev.key == "backspace" and pts:
            pts.pop()
            redraw()
        elif ev.key == "enter" and len(pts) == 4:
            state["done"] = True
            plt.close(fig)
        elif ev.key == "escape":
            state["cancel"] = True
            plt.close(fig)

    fig.canvas.mpl_connect("button_press_event", on_click)
    fig.canvas.mpl_connect("key_press_event", on_key)
    redraw()
    plt.show()
    if state["cancel"] or len(pts) != 4:
        return None
    return [(x + roi.x0, y + roi.y0) for x, y in pts]
