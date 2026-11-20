"""Command line.

``slosh run  config.toml [--freq 0960 ...] [--max-frames N] [--show-frames]``
``slosh plot config.toml [--freq ...] [--data FOLDER] [--out FOLDER]``
``slosh gui  [folder]``
"""

from __future__ import annotations

import argparse
import sys

from .calibration import check_compatible, load_matlab_calibration
from .config import Config, load_config
from .pipeline import run_batch
from .video import READ_MODES


def _report_legacy(cfg: Config) -> None:
    """Tells the user which old (Portuguese) config names were found."""
    if not cfg.legacy_keys:
        return
    print("Note: this config file uses old names. They still work, but please rename:")
    for item in cfg.legacy_keys:
        print(f"    {item}")
    print()


def main(argv=None) -> int:
    # The Windows console (cp1252) chokes on the symbols in the logs (Δφ, ζ, ±).
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="slosh", description="Liquid sloshing analysis with computer vision")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="process the videos listed in a configuration file")
    r.add_argument("config")
    r.add_argument("--freq", nargs="*", help="process only these frequencies (e.g. 0960 0970)")
    r.add_argument("--max-frames", type=int, default=None, help="limit the frames per video (quick test)")
    r.add_argument("--read-mode", choices=READ_MODES, help="override [reading] mode")
    r.add_argument("--show-frames", action="store_true",
                   help="open a window showing the detection frame by frame (like MATLAB's MOSTRAR_FRAMES)")
    r.add_argument("--display-step", type=int, default=None,
                   help="in the display window, draw 1 out of N frames (all frames are still processed)")
    r.add_argument("--no-figures", action="store_true", help="do not save the .png figures")

    pl = sub.add_parser("plot", help="redraw the figures from the saved .dat files (no video)")
    pl.add_argument("config")
    pl.add_argument("--freq", nargs="*", help="per-video figures only for these frequencies")
    pl.add_argument("--data", help="folder with the .dat files (default: [paths] output_data); "
                                   "also accepts legacy MATLAB result folders")
    pl.add_argument("--out", help="figures folder (default: [paths] output_figures)")
    pl.add_argument("--response-only", action="store_true", help="only the 4 response curves")

    g = sub.add_parser("gui", help='open the graphical interface (requires: pip install -e ".[gui]")')
    g.add_argument("folder", nargs="?", help="experiment folder to open directly")

    a = ap.parse_args(argv)
    if a.cmd == "plot":
        return _cmd_plot(a)
    if a.cmd == "gui":
        try:
            from .gui.app import main as gui_main
        except ImportError:
            print('The graphical interface needs PySide6. Install it with:  pip install -e ".[gui]"')
            return 1
        return gui_main(["slosh-gui"] + ([a.folder] if a.folder else []))
    if a.cmd == "run":
        cfg = load_config(a.config)
        _report_legacy(cfg)
        if a.read_mode:
            cfg.read_mode = a.read_mode
        if a.show_frames:
            cfg.show_frames = True
        if a.display_step:
            cfg.display_step = max(1, a.display_step)
        if a.no_figures:
            cfg.save_figures = False
        cal = load_matlab_calibration(cfg.decay_calibration, cfg.wall_offsets)
        r0 = cfg.roi_dots
        check_compatible(cal, (r0.y0 + 1, r0.y1, r0.x0 + 1, r0.x1), cfg.dot_enhance)
        print(f"Calibration: y_ref={cal.y_ref + 1:.0f} px (1-based) | centre={cal.rest_center_x + 1:.1f} px | "
              f"px_to_mm={cal.px_to_mm:.6f}")
        viewer = None
        if cfg.show_frames:
            from .viewer import FrameViewer  # Matplotlib is only imported when the window is used
            viewer = FrameViewer(cfg.filter_mode, step=cfg.display_step)
        try:
            run_batch(cfg, cal, freqs=a.freq, max_frames=a.max_frames, viewer=viewer)
        finally:
            if viewer is not None:
                viewer.close()
        print(f"\n=== Processing complete. Data in: {cfg.output_data}")
    return 0


def _cmd_plot(a) -> int:
    """``slosh plot``: the 10 V12 figures from the .dat files, without processing video."""
    from pathlib import Path

    from . import plots
    from .physics import natural_frequency

    cfg = load_config(a.config)
    _report_legacy(cfg)
    data = Path(a.data) if a.data else cfg.output_data
    out = Path(a.out) if a.out else cfg.output_figures
    if not data.is_dir():
        print(f"Data folder not found: {data}")
        return 1
    f1_hz, _ = natural_frequency(cfg.tank_width_mm, cfg.water_depth_mm)

    n = 0
    if not a.response_only:
        freqs = a.freq or [r.freq for r in cfg.runs]
        for f in freqs:
            if plots.video_figures_from_files(data, out, f, cfg.figure_prefix):
                n += 1
                print(f"  {f}: 6 figures")
            else:
                print(f"  {f}: no horizontal-CM series found — skipped")
    ok = plots.response_figures_from_files(data, out, f1_hz)
    print("  response curves: " + ("4 figures" if ok else "no phase file found — skipped"))
    print(f"\n=== {n} video(s) + response curves. Figures in: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
