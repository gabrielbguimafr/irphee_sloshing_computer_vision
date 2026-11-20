"""Check image of a calibration (equivalent of the MOSTRAR_CALIB figure of
calibrar_por_decaimento.m, plus the clicks of calibrar_paredes.m).

Left: the wall frame with the four points and the resulting walls.
Right: the first rest frame with the median surface profile, ``y_ref``, the
tank centre at rest, the columns used and the dots. Bottom: the templates.
"""

from __future__ import annotations

import numpy as np
from matplotlib.figure import Figure

ORANGE, CYAN, BLUE, GREEN, MAGENTA = (1, 0.5, 0), (0, 0.75, 0.9), (0.1, 0.35, 1), (0, 0.8, 0), (1, 0.3, 1)


def check_figure(result) -> Figure:
    cfg, walls, rest = result.cfg, result.walls, result.rest
    roi, rd = cfg.roi, cfg.roi_dots
    fig = Figure(figsize=(14, 7.8))
    gs = fig.add_gridspec(2, 4, height_ratios=[5, 1.4], hspace=0.25, wspace=0.15)
    ax_w = fig.add_subplot(gs[0, :2])
    ax_r = fig.add_subplot(gs[0, 2:])
    dy = rd.y0 - roi.y0          # dot ROI -> surface ROI
    dx = rd.x0 - roi.x0

    # ---- wall frame
    if walls.roi_image is not None:
        ax_w.imshow(walls.roi_image, interpolation="nearest")
        mid = walls.mid_col
        for x, name in ((mid + walls.offset_l, "left wall"), (mid + walls.offset_r, "right wall")):
            ax_w.axvline(x, color=CYAN, lw=1.2)
        ax_w.axvline(mid, color=GREEN, ls="--", lw=1)
        if walls.picks is not None:
            p = walls.picks
            for (x, y), m, c in ((p.left_wall, "x", CYAN), (p.right_wall, "x", CYAN),
                                 (p.left_dot, "+", MAGENTA), (p.right_dot, "+", MAGENTA)):
                ax_w.plot(x - roi.x0, y - roi.y0, m, color=c, ms=12, mew=2)
        ax_w.set_title(f"Walls and dots — {_name(walls.video)} frame {walls.frame}\n"
                       f"offsets L = {walls.offset_l:+d} px, R = {walls.offset_r:+d} px, "
                       f"centre = col {walls.mid_col}", fontsize=10)
    else:
        ax_w.text(0.5, 0.5, f"Walls from {walls.source}\n(no frame to show)", ha="center", va="center",
                  transform=ax_w.transAxes)
        ax_w.set_title(f"Walls — offsets L = {walls.offset_l:+d} px, R = {walls.offset_r:+d} px", fontsize=10)
    ax_w.set_axis_off()

    # ---- rest frame
    if rest.roi_image is not None:
        ax_r.imshow(rest.roi_image, interpolation="nearest")
    w = roi.w
    ax_r.plot(np.arange(w), rest.mean_profile, color=BLUE, lw=1.5, label="median profile")
    ax_r.axhline(rest.y_ref, color=ORANGE, ls="--", lw=1.8, label=f"y_ref = {rest.y_ref} (MATLAB {rest.y_ref + 1})")
    ax_r.axvline(rest.center_x - roi.x0, color=GREEN, ls="--", lw=1.2,
                 label=f"centre at rest = {rest.center_x:.1f} px")
    ax_r.axvline(rest.col_l, color=CYAN, ls="--", lw=1, label=f"columns {rest.col_l}–{rest.col_r}")
    ax_r.axvline(rest.col_r, color=CYAN, ls="--", lw=1)
    for (x, y) in (rest.dot_l, rest.dot_r):
        if np.isfinite(x):
            ax_r.plot(x + dx, y + dy, "o", mfc="none", mec=MAGENTA, ms=10, mew=2)
    ax_r.set_xlim(-0.5, w - 0.5)
    ax_r.set_ylim(roi.h - 0.5, -0.5)
    ax_r.set_title(f"Rest state — {_name(rest.video)} frames {rest.frame_start}–{rest.frame_end}\n"
                   f"px_to_mm = {rest.px_to_mm:.6f}  ·  dots: {rest.dot_method}, both in "
                   f"{rest.n_both_dots}/{rest.frame_end - rest.frame_start + 1} frames", fontsize=10)
    ax_r.legend(loc="upper center", fontsize=8, framealpha=0.85)   # the dots are at the bottom
    ax_r.set_axis_off()

    # ---- templates
    for j, (tpl, name) in enumerate(((rest.tpl_l, "left"), (rest.tpl_r, "right"))):
        ax = fig.add_subplot(gs[1, 1 + j])
        if tpl is not None:
            ax.imshow(tpl, cmap="gray", vmin=0, vmax=255, interpolation="nearest")
            ax.set_title(f"template {name} ({tpl.shape[1]}×{tpl.shape[0]}, {rest.template_source})", fontsize=8)
        else:
            ax.text(0.5, 0.5, "missing", ha="center", va="center", transform=ax.transAxes)
            ax.set_title(f"template {name}", fontsize=8)
        ax.set_xticks([])
        ax.set_yticks([])
    fig.suptitle(f"slosh calibration — {cfg.name}", fontsize=12, fontweight="bold")
    fig.subplots_adjust(left=0.02, right=0.98, top=0.9, bottom=0.03)
    return fig


def _name(p) -> str:
    from pathlib import Path
    return Path(p).name if p else "?"
