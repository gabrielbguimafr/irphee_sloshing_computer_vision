"""Command line.

``slosh calibrate config.toml [--picks FILE] [--rest-only] [--export-matlab FOLDER]``
``slosh run  config.toml [--freq 0960 ...] [--max-frames N] [--show-frames]``
``slosh plot config.toml [--freq ...] [--data FOLDER] [--out FOLDER]``
``slosh new  <folder of videos> [--width MM] [--depth MM] [--roi ...] [--frame]``
``slosh plan <Omega ...> --width MM --depth MM [--prefix SERIES] [--csv FILE]``
``slosh results config.toml [--freq ...] [--export FILE] [--plot [FILE]]``
``slosh results a.toml b.toml [--quantity X_hat crest] [--plot [FILE]]``  (compare series)
``slosh gui  [folder]``
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .calibration import load_for_config
from .config import Config, load_config
from .pipeline import run_batch
from .video import DECODERS, READ_MODES


def _report_legacy(cfg: Config) -> None:
    """Tells the user which old (Portuguese) config names were found."""
    if not cfg.legacy_keys:
        return
    print("Note: this config file uses old names. They still work, but please rename:")
    for item in cfg.legacy_keys:
        print(f"    {item}")
    print()


def _load(path):
    """The configuration, or a one-line error (no traceback) when the file is
    missing or invalid."""
    try:
        return load_config(path)
    except FileNotFoundError:
        raise SystemExit(f"Error: configuration file not found: {Path(path).resolve()}") from None
    except Exception as e:  # noqa: BLE001 — TOML syntax, missing keys, invalid values
        raise SystemExit(f"Error in {path}: {type(e).__name__}: {e}") from None


def _overrides(cfg, a) -> None:
    """--decoder / --filter / --output (same checks as in the config file)."""
    from .config import _filter_mode
    if getattr(a, "output", None):
        cfg.set_output_folder(Path(a.output).resolve())
    if getattr(a, "decoder", None):
        cfg.decoder = a.decoder
    if getattr(a, "filter", None):
        cfg.filter_mode = _filter_mode(a.filter)
    if getattr(a, "y_ref_mode", None):
        cfg.y_ref_mode = a.y_ref_mode
    if getattr(a, "temporal_check", None):
        cfg.temporal_check = a.temporal_check
    if getattr(a, "tank_center", None):
        cfg.calib.tank_center = a.tank_center
    if cfg.filter_mode.startswith("color_") and (cfg.liquid_rgb is None or cfg.air_rgb is None):
        raise SystemExit("filter_mode color_* needs [detection] liquid_rgb and air_rgb in the config. "
                         "`slosh calibrate <config> --filter V_drop` (or any other filter) prints the colours "
                         "measured at rest.")


def main(argv=None) -> int:
    import multiprocessing
    multiprocessing.freeze_support()        # child processes of a packaged app (parallel videos)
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
    r.add_argument("--decoder", choices=DECODERS, help="override [reading] decoder")
    r.add_argument("--output", help="save the results in OUTPUT/data and OUTPUT/figures instead of the "
                                    "folders of the config file")
    r.add_argument("--filter", help="override [detection] filter_mode (e.g. V_drop, Lab_b_rise, color_rise)")
    r.add_argument("--y-ref-mode", choices=("flat", "tilted"),
                   help="override [detection] y_ref_mode: one still-water row (flat) or the tilted line of the "
                        "calibration")
    r.add_argument("--temporal-check", choices=("robust", "v12"),
                   help="override [detection] temporal_check: profile filter and 300-px jump test as in V12, or "
                        "the robust version (no extrapolation at the walls, no lock on a kept profile)")
    r.add_argument("--tank-center", choices=("dots", "walls"),
                   help="override [calibration] tank_center: origin of the horizontal CM at the mid-point of the "
                        "dots (V12) or of the walls")
    r.add_argument("--show-frames", action="store_true",
                   help="open a window showing the detection frame by frame (like MATLAB's MOSTRAR_FRAMES)")
    r.add_argument("--display-step", type=int, default=None,
                   help="in the display window, draw 1 out of N frames (all frames are still processed)")
    r.add_argument("--no-figures", action="store_true", help="do not save the .png figures")
    r.add_argument("--replace-summary", action="store_true",
                   help="delete the response files first: the curves then contain only the frequencies of this "
                        "run (by default the rows of the other frequencies are kept)")
    r.add_argument("--jobs", help='videos processed at the same time: "auto" (from the cores and the memory of '
                                  'this computer) or a number; 1 = one after the other ([processing] jobs)')

    c = sub.add_parser("calibrate", help="calibrate walls, dots and rest state (no MATLAB needed)")
    c.add_argument("config")
    c.add_argument("--decoder", choices=DECODERS, help="override [reading] decoder")
    c.add_argument("--filter", help="override [detection] filter_mode")
    c.add_argument("--picks", help="the 4 points from a file instead of clicking: a previous calibration.json "
                                   "(its clicks are reused) or a JSON/TOML with left_wall, right_wall, "
                                   "left_dot, right_dot = [x, y] (full frame, 0-based px)")
    c.add_argument("--walls", nargs=2, type=float, metavar=("X_LEFT", "X_RIGHT"),
                   help="no window: x of the inner left and right walls (1-based px, as read on --frame); "
                        "each goes to the edge within 12 px")
    c.add_argument("--dots", nargs=4, type=float, metavar=("XL", "YL", "XR", "YR"),
                   help="with --walls: centres of the two dots (1-based px); default: found in [roi_dots]")
    c.add_argument("--no-snap", action="store_true",
                   help="with --walls / --dots: keep the values given (no move to the edge / dot centre)")
    c.add_argument("--frame", nargs="?", const="", metavar="PNG",
                   help="only save the calibration frame with pixel axes, to read --walls on it "
                        "(default: <config>_calibration_frame.png next to the .toml)")
    c.add_argument("--rest-only", action="store_true",
                   help="keep the walls/dots/templates of the existing calibration file; redo only the rest "
                        "state (e.g. another free-decay video)")
    c.add_argument("--walls-from-mat", action="store_true",
                   help="take the walls from the MATLAB offsets_paredes.mat of the config (comparison with MATLAB)")
    c.add_argument("--out", help="calibration file to write (default: [paths] calibration, "
                                 "i.e. <output_data>/calibration.json)")
    c.add_argument("--export-matlab", metavar="FOLDER",
                   help="also write calibracao_decaimento.mat + offsets_paredes.mat (MATLAB names) in FOLDER")

    pl = sub.add_parser("plot", help="redraw the figures from the saved .dat files (no video)")
    pl.add_argument("config")
    pl.add_argument("--freq", nargs="*", help="per-video figures only for these frequencies")
    pl.add_argument("--data", help="folder with the .dat files (default: [paths] output_data); "
                                   "also accepts legacy MATLAB result folders")
    pl.add_argument("--out", help="figures folder (default: [paths] output_figures)")
    pl.add_argument("--response-only", action="store_true", help="only the 4 response curves")

    b = sub.add_parser("bench", help="measure how many videos at once are fastest on this computer")
    b.add_argument("config")
    b.add_argument("--frames", type=int, default=300, help="frames per video in each measurement (default 300)")
    b.add_argument("--max-jobs", type=int, default=None,
                   help="largest number of videos at once to try (default: the cores of this computer)")

    im = sub.add_parser("import-matlab", help="make a configuration from a MATLAB parameter file (BLOCK 0 of V12)")
    im.add_argument("params", nargs="+", help='the .txt file(s), e.g. "064 1150 DADOS.txt"')
    im.add_argument("--out", help="the .toml to write (one input file) or the folder for several "
                                  "(default: configs/ of slosh, named <series>_<depth>.toml)")
    im.add_argument("--experiment", help="folder with the depth folders (videos in <experiment>/<depth>/, MATLAB "
                                         "calibration in <depth>/dados_brutos); default: the folder of the .txt")
    im.add_argument("--force", action="store_true", help="overwrite an existing .toml")

    nw = sub.add_parser("new", help="make a configuration from a folder of videos (the set-up guide, "
                                    "without the interface)")
    nw.add_argument("videos", help="the folder of the videos, or one of them (<series>_<code>.mp4, "
                                   "e.g. 064_4000_0960.mp4)")
    nw.add_argument("--name", help="name of the series (default: the prefix of the videos, e.g. 064_4000)")
    nw.add_argument("--prefix", help="the series to take when the folder holds several (e.g. 064_4000)")
    nw.add_argument("--out", help="the .toml to write, or its folder (default: configs/<name>.toml of slosh)")
    nw.add_argument("--depth", type=float, help="water depth in mm (default: from a depth code in the name, "
                                                "_4000 = 400 mm)")
    nw.add_argument("--width", type=float, help="tank width along the motion, in mm (default: 500)")
    nw.add_argument("--freq", nargs="*", help="only these runs (default: every forced video of the folder)")
    nw.add_argument("--roi", nargs=4, type=int, metavar=("Y_MIN", "Y_MAX", "X_MIN", "X_MAX"),
                    help="window of the free surface (pixels, 1-based, inclusive)")
    nw.add_argument("--roi-dots", nargs=4, type=int, metavar=("Y_MIN", "Y_MAX", "X_MIN", "X_MAX"),
                    help="band of the two tracking dots (pixels, 1-based, inclusive)")
    nw.add_argument("--frame", nargs="?", const="", metavar="PNG",
                    help="also save a frame of the first video with pixel axes, to read the ROIs on it "
                         "(default name: <config>_frame.png next to the .toml)")
    nw.add_argument("--force", action="store_true", help="overwrite an existing .toml")

    pn = sub.add_parser("plan", help="plan a series: f1 of the tank and the frequency to set on the shaker "
                                     "for each Omega")
    pn.add_argument("omegas", nargs="+", help='the Omega = f / f1: values and ranges start:step:end, e.g. '
                                              '"0.90:0.01:0.94" 0.945 0.95 1.0')
    pn.add_argument("--config", help="take the tank width, the water depth and the video names from this "
                                     "configuration")
    pn.add_argument("--width", type=float, help="tank width along the motion, in mm")
    pn.add_argument("--depth", type=float, help="water depth in mm")
    pn.add_argument("--prefix", help="series of the video names (e.g. 064_4000 -> 064_4000_0950.mp4)")
    pn.add_argument("--csv", help="also write the table to this .csv")
    pn.add_argument("--freqs-only", action="store_true",
                    help="print only the frequencies to set, one per line (to paste in the shaker software)")

    fl = sub.add_parser("filters", help="rank the surface filters and video decoders on the videos of a "
                                        "configuration (no labelled frames needed)")
    fl.add_argument("config")
    fl.add_argument("--freq", nargs="*", help="rank on these videos (default: three spread over the series)")
    fl.add_argument("--all-videos", action="store_true", help="rank on every video of the configuration")
    fl.add_argument("--filters", nargs="*", help="only these filters (default: every gradient filter)")
    fl.add_argument("--decoders", nargs="*", choices=DECODERS, help="only these decoders (default: all available)")
    fl.add_argument("--pairs", type=int, default=8, help="pairs of consecutive frames per video (default 8)")
    fl.add_argument("--top", type=int, default=10, help="rows shown per video (default 10)")
    fl.add_argument("--csv", help="also write every score to this .csv (one row per video × decoder × filter)")

    dm = sub.add_parser("damping",help="damping of the first mode, from the free-decay videos (…d)")
    dm.add_argument("config")
    dm.add_argument("--folder", help="result folder to read (default: [paths] output_data of the config)")
    dm.add_argument("--process-decay", metavar="CODE", help="first process the free-decay video CODE (e.g. 1000d) "
                                                            "over its whole length")
    dm.add_argument("--breadth", type=float, help="tank breadth perpendicular to the motion (mm), for Keulegan's "
                                                  "estimate (default: [tank] breadth_mm)")
    dm.add_argument("--save", action="store_true", help="write damping_decay.dat")

    du = sub.add_parser("duffing", help="fit the Duffing oscillator to the response curve: the nonlinearity epsilon")
    du.add_argument("config")
    du.add_argument("--folder", help="result folder to read (default: [paths] output_data of the config)")
    du.add_argument("--forcing", type=float, help="forcing amplitude A in %% of the tank width (default: "
                                                  "[tank] forcing_pct, else the median measured on the tank)")
    du.add_argument("--gamma", type=float, help="fixed damping ratio gamma1 (default: fitted together with epsilon)")
    du.add_argument("--save", action="store_true", help="write duffing_fit.dat in the folder")

    dr = sub.add_parser("doctor", help="check the installation, the folders and the configurations "
                                       "(is everything there to process?)")
    dr.add_argument("configs", nargs="*", help="configurations to check (default: every .toml of the library)")
    dr.add_argument("--no-video", action="store_true", help="do not decode the first frame of the videos (faster)")

    rs = sub.add_parser("results", help="the results of a series in the terminal: response curve with error "
                                        "bars, state of each video, other results")
    rs.add_argument("configs", nargs="+", metavar="config",
                    help="configuration file or results folder; several: compare the series (the first is "
                         "the reference)")
    rs.add_argument("--output", help="results folder instead of the one of the configuration (one series only)")
    rs.add_argument("--freq", nargs="*", help="only these frequency codes")
    rs.add_argument("--no-videos", action="store_true", help="only the response curve, not the state of each video")
    rs.add_argument("--quantity", nargs="+", metavar="Q",
                    help="quantities to compare and plot: X_hat Y_hat phase crest trough H theta phase_cm_theta "
                         "(default: X_hat crest)")
    rs.add_argument("--plot", nargs="?", const="", metavar="FILE",
                    help="draw the response curves with their error bars: a window with zoom, or the figure "
                         "saved to FILE (.png, .pdf, .svg)")
    rs.add_argument("--export", metavar="FILE", help="also write the response table to FILE (.csv, .xlsx or .dat)")

    hi = sub.add_parser("history", help="who processed which video, when, with which configuration and slosh "
                                         "(processing_history.jsonl of the results folder)")
    hi.add_argument("config", help="configuration file (its results folder holds the history)")
    hi.add_argument("--freq", nargs="*", help="only these frequency codes")
    hi.add_argument("--output", help="results folder instead of the one of the configuration")

    g = sub.add_parser("gui", help='open the graphical interface (requires: pip install -e ".[gui]")')
    g.add_argument("folder", nargs="?", help="experiment folder to open directly")

    a = ap.parse_args(argv)
    from .paths import ensure_workspace
    ensure_workspace(log=print)                  # first run: configs/ and results/ of the workspace
    if a.cmd == "plot":
        return _cmd_plot(a)
    if a.cmd == "calibrate":
        return _cmd_calibrate(a)
    if a.cmd == "bench":
        return _cmd_bench(a)
    if a.cmd == "import-matlab":
        return _cmd_import(a)
    if a.cmd == "new":
        return _cmd_new(a)
    if a.cmd == "results":
        return _cmd_results(a)
    if a.cmd == "plan":
        return _cmd_plan(a)
    if a.cmd == "damping":
        return _cmd_damping(a)
    if a.cmd == "filters":
        return _cmd_filters(a)
    if a.cmd == "duffing":
        return _cmd_duffing(a)
    if a.cmd == "history":
        return _cmd_history(a)
    if a.cmd == "doctor":
        from . import doctor
        gui = True
        try:
            import PySide6  # noqa: F401
        except ImportError:
            gui = False                          # command-line only install: the interface is not checked
        report = doctor.run([Path(c) for c in a.configs] or None, read_video=not a.no_video, gui=gui,
                            progress=lambda t: print(f"... {t}", file=sys.stderr))
        print(report.text())
        return 0 if report.ok else 1
    if a.cmd == "gui":
        try:
            from .gui.app import main as gui_main
        except ImportError:
            print('The graphical interface needs PySide6. Install it with:  pip install -e ".[gui]"')
            return 1
        return gui_main(["slosh-gui"] + ([a.folder] if a.folder else []))
    if a.cmd == "run":
        cfg = _load(a.config)
        _report_legacy(cfg)
        if a.read_mode:
            cfg.read_mode = a.read_mode
        _overrides(cfg, a)
        if a.show_frames:
            cfg.show_frames = True
        if a.display_step:
            cfg.display_step = max(1, a.display_step)
        if a.no_figures:
            cfg.save_figures = False
        from .readiness import check as readiness_check
        missing = [p for p in readiness_check(cfg, calibration=False) if p.step != "videos"]
        if missing:                                   # never processed with an incomplete configuration
            print("The configuration is not complete, nothing was processed:")
            for p in missing:
                print(f"  - {p.text}")
            print("Complete it on the Configuration page of `slosh gui` (set-up guide) or in the .toml.")
            return 1
        try:
            cal = load_for_config(cfg)
        except (FileNotFoundError, ValueError) as e:
            print(e)
            return 1
        print(f"Calibration ({Path(cal.source.split(' + ')[0]).name}): y_ref={cal.y_ref + 1:.0f} px (1-based) | "
              f"centre={cal.rest_center_x + 1:.1f} px | px_to_mm={cal.px_to_mm:.6f}")
        viewer = None
        if cfg.show_frames:
            from .viewer import FrameViewer  # Matplotlib is only imported when the window is used
            viewer = FrameViewer(cfg.filter_mode, step=cfg.display_step, liquid_rgb=cfg.liquid_rgb)
        from .config import _jobs
        from .parallel import plan_jobs, run_batch_parallel
        runs = [r for r in cfg.runs if not a.freq or r.freq in a.freq]
        try:
            plan = plan_jobs(len(runs), _jobs(a.jobs) if a.jobs else cfg.jobs)
        except ValueError as e:
            print(e)
            return 1
        from . import runlog
        from .paths import prepare_output
        runlog.new_run()                         # the lines of this command in the history: one run
        try:                                     # before minutes of processing: can the results be written?
            prepare_output(cfg.output_data, cfg.output_figures if cfg.save_figures else None)
        except OSError as e:
            print(f"Error: {e}")
            return 1
        if a.replace_summary:
            from .pipeline import clear_summary
            clear_summary(cfg)
        if viewer is not None and plan.jobs > 1:
            print("--show-frames shows one video at a time: processing one after the other.")
            plan.jobs = 1
        print(f"{'Parallel' if plan.jobs > 1 else 'One after the other'}: {plan.describe()}")
        print(f"  {plan.resources.describe()}")
        try:
            if plan.jobs > 1:
                run_batch_parallel(cfg, cal, runs, plan, max_frames=a.max_frames)
            else:
                run_batch(cfg, cal, freqs=a.freq, max_frames=a.max_frames, viewer=viewer)
        finally:
            if viewer is not None:
                viewer.close()
        print(f"\n=== Processing complete. Data in: {cfg.output_data}")
    return 0


def _cmd_damping(a) -> int:
    """``slosh damping``: free decay of the decay videos …d (slosh.damping); the forced runs are not used."""
    from . import damping as D
    from .physics import natural_frequency
    cfg = _load(a.config)
    if a.process_decay:
        cal = load_for_config(cfg)
        video = cfg.video_for(a.process_decay)
        print(f"Processing the decay video {video.name} (whole length)…")
        D.process_decay_video(cfg, cal, video, a.process_decay, log=print)
    folder = Path(a.folder) if a.folder else cfg.output_data
    w, h = cfg.tank_width_mm, cfg.water_depth_mm
    f1, omega1 = natural_frequency(w, h)
    print(f"Tank {w:g} mm, depth {h:g} mm: f1 = {f1:.4f} Hz, omega1 = {omega1:.4f} rad/s, "
          f"c1 = {D.participating_mass(w, h):.4f}  —  {folder}")
    decays = []
    for code in D.decay_codes(folder):
        t, x, tank = D.load_series(folder, code)
        d = D.fit_decay(code, t, x, tank, omega1=omega1, omega_drive=D.omega_of_code(code))
        decays.append(d)
        print(f"  decay {code}: " + (f"delta1 = {d.delta:.4f} ± {d.err_delta:.4f} 1/s, gamma1 = {d.gamma:.5f}, "
                                     f"R² = {d.r2:.4f}, stop at {d.t_off:.1f} s, spectrum peak {d.f_peak:.4f} Hz"
                                     if d.ok else d.note))
    if not decays:
        print("  no free decay in this folder (process one with --process-decay <code>d)")
    else:
        ok = [d for d in decays if d.ok]
        if ok:
            mean = sum(d.delta for d in ok) / len(ok)
            print(f"  mean of {len(ok)} decay(s): delta1 = {mean:.4f} 1/s, gamma1 = {mean / omega1:.5f}")
    breadth = a.breadth or cfg.tank_breadth_mm
    if breadth:
        z, dl = D.keulegan(w, h, breadth)
        print(f"  Keulegan (laminar, breadth {breadth:g} mm): delta1 = {dl:.4f} 1/s, gamma1 = {z:.5f}")
    if a.save:
        for p in D.save_tables(folder, decays, []):
            print(f"  saved {p}")
    return 0


def _cmd_duffing(a) -> int:
    """``slosh duffing``: epsilon (and gamma1) of the Duffing oscillator (slosh.duffing)."""
    import math

    import numpy as np

    from . import damping as D
    from . import duffing as F
    from .filenames import find_response
    from .physics import natural_frequency
    cfg = _load(a.config)
    folder = Path(a.folder) if a.folder else cfg.output_data
    p = find_response(folder, "cm_x")
    if p is None:
        print(f"No response curve (response_cm_x.dat) in {folder}: process the videos first.")
        return 1
    d = np.loadtxt(p, ndmin=2)
    w, h = cfg.tank_width_mm, cfg.water_depth_mm
    _f1, omega1 = natural_frequency(w, h)
    c1 = D.participating_mass(w, h)
    A = a.forcing or cfg.forcing_pct
    src = "given" if a.forcing else "[tank] forcing_pct" if cfg.forcing_pct else "median measured on the tank"
    if not A:
        A = F.forcing_amplitude(D.effective_damping(folder, w, h)) * 100
    if not (A and math.isfinite(A)):
        print("The forcing amplitude is unknown: give --forcing (e.g. 0.64) or set [tank] forcing_pct.")
        return 1
    r = F.fit(d[:, 0], d[:, 1] / 100, c1, A / 100, omega1, w / 1000,
              fit_gamma=a.gamma is None, gamma0=a.gamma)
    print(f"{folder}: {r.n} points, c1 = {c1:.4f}, A = {A:.3f} % ({src})")
    print("  " + r.message())
    if math.isfinite(r.eps):
        print(f"  best: eps = {r.eps:.4g} ± {r.eps_ci95:.3g}, gamma1 = {r.gamma:.5f}, delta1 = {r.delta:.4f} 1/s, "
              f"ell = {r.ell:.4g} 1/(m² s²), mean error {r.err_rel:.1f} %")
    if a.save and math.isfinite(r.eps):
        out = folder / "duffing_fit.dat"
        np.savetxt(out, [[r.eps, r.eps_ci95, r.gamma, r.gamma_ci95, r.delta, r.ell, r.err_rel, r.n, A, c1,
                          1.0 if r.valid else 0.0]], fmt="%.7e",
                   header="eps eps_ci95 gamma gamma_ci95 delta_1/s ell_1/(m2s2) err_rel_pct n_points A_pct c1 valid")
        print(f"  saved {out}")
    return 0 if r.valid else 2


def _cmd_import(a) -> int:
    """``slosh import-matlab``: V12 parameter blocks -> slosh configurations."""
    import re

    from .matlab_params import import_matlab_params
    from .paths import configs_dir
    files = [Path(f) for f in a.params]
    status = 0
    for f in files:
        if not f.is_file():
            print(f"{f}: not found")
            status = 1
            continue
        nums = re.findall(r"\d+", f.stem)
        stem = f"{nums[0]}_{nums[1].ljust(4, '0')}" if len(nums) > 1 else re.sub(r"\W+", "_", f.stem)
        if a.out and (len(files) == 1 and Path(a.out).suffix == ".toml"):
            out = Path(a.out)
        else:
            out = Path(a.out or configs_dir()) / f"{stem}.toml"
        if out.exists() and not a.force:
            print(f"{out} already exists (use --force to overwrite)")
            status = 1
            continue
        try:
            path, notes = import_matlab_params(f, out, experiment=Path(a.experiment) if a.experiment else f.parent)
        except Exception as e:  # noqa: BLE001
            print(f"{f.name}: FAILED — {e}")
            status = 1
            continue
        print(f"{f.name} -> {path}")
        for n in notes:
            print(f"   - {n}")
    return status


def _cmd_new(a) -> int:
    """``slosh new``: a configuration from a folder of videos (the set-up guide, in the terminal)."""
    from .newconfig import find_series, new_config, save_frame
    try:
        out, notes = new_config(Path(a.videos), Path(a.out) if a.out else None, name=a.name, prefix=a.prefix,
                                depth_mm=a.depth, width_mm=a.width, codes=a.freq, roi=a.roi,
                                roi_dots=a.roi_dots, force=a.force)
    except (ValueError, FileExistsError) as e:
        print(f"Error: {e}")
        return 1
    print(f"Configuration written: {out}")
    for n in notes:
        print(f"   - {n}")
    if a.frame is not None:
        s = find_series(Path(a.videos), a.prefix)
        code = (a.freq or s.forced)[0]
        png = Path(a.frame) if a.frame else out.with_name(f"{out.stem}_frame.png")
        try:
            print(f"Frame with pixel axes: {save_frame(s.video(code), png)}")
        except Exception as e:  # noqa: BLE001 — a frame is a help, the configuration is written
            print(f"   (no frame: {e})")
    from .readiness import check as readiness_check
    left = readiness_check(load_config(out), calibration=False)
    print()
    if left:
        print("Still to do before processing (edit the .toml):")
        for p in left:
            print(f"  - {p.text}")
    print("Then:")
    print(f'  slosh calibrate "{out}" --frame                    # the frame to read the walls on')
    print(f'  slosh calibrate "{out}" --walls X_LEFT X_RIGHT     # walls, dots and rest state, no window')
    print(f'  slosh doctor "{out}"           # everything there?')
    print(f'  slosh run "{out}"')
    return 0


def _cmd_results(a) -> int:
    """``slosh results``: the Results page as text (and its plot); several series are compared."""
    from . import results_report as R
    if a.output and len(a.configs) > 1:
        print("Error: --output is for one series; give the results folders themselves to compare them")
        return 1
    series = []                                       # (configuration or None, folder of the .dat files)
    for c in a.configs:
        if Path(c).is_dir():                          # a results folder, without its configuration
            series.append((None, R.data_folder(Path(c).resolve())))
            continue
        cfg = _load(c)
        if a.output:
            cfg.set_output_folder(a.output)
        series.append((cfg, Path(cfg.output_data)))
    labels = R.unique_labels([cfg.name if cfg is not None else R.series_name(f) for cfg, f in series])
    folders = [f for _, f in series]
    try:
        if len(series) == 1:
            print(R.report_text(series[0][0], folder=folders[0], freqs=a.freq, videos=not a.no_videos), end="")
            omegas, cols = R.only_freqs(*R.response_table(folders[0]), a.freq)
        else:
            print(R.compare_text(labels, folders, a.quantity, a.freq), end="")
            tables = R.series_tables(folders, a.freq)
            keys = R.pick_keys(list(dict.fromkeys(c.key for _, cs in tables for c in cs)), a.quantity)
            omegas, cols = R.compare_columns(labels, tables, keys)
        if a.export:
            if not omegas.size:
                print("Nothing to export: no response file.")
                return 1
            print(f"\nTable written: {R.export(Path(a.export), omegas, cols)}")
        if a.plot is not None:
            out = R.plot_series(labels, folders, a.quantity, a.freq, Path(a.plot) if a.plot else None)
            if out is not None:
                print(f"Figure written: {out}")
    except ValueError as e:
        print(f"Error: {e}")
        return 1
    return 0


def _cmd_plan(a) -> int:
    """``slosh plan``: the frequency to set on the shaker for each Omega (the Plan tab of Home)."""
    from . import planner as P
    width, depth, prefix = a.width, a.depth, a.prefix
    if a.config:
        cfg = _load(a.config)
        width = width or cfg.tank_width_mm
        depth = depth or cfg.water_depth_mm
        if prefix is None:
            stem = cfg.video_pattern.replace("\\", "/").rsplit("/", 1)[-1]     # 064_4000_{freq}.mp4
            prefix = stem.split("{freq}")[0].rstrip("_") if "{freq}" in stem else cfg.name
    if not width or not depth:
        print("Error: give --width and --depth (mm), or --config")
        return 1
    try:
        omegas = P.parse_omegas(" ".join(a.omegas))
        p = P.plan(width, depth, omegas, prefix or "")
    except ValueError as e:
        print(f"Error: {e}")
        return 1
    if a.freqs_only:
        sys.stdout.write(P.frequencies_text(p))
    else:
        print(f"Tank {width:g} mm, water {depth:g} mm:  f1 = {p.f1:.4f} Hz   "
              f"omega1 = {p.omega1:.4f} rad/s   T1 = {p.period1:.4f} s")
        print()
        rows = [line.split("\t") for line in P.table_text(p).splitlines()]
        widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
        for r in rows:
            print("  ".join(c.rjust(w) if i < 4 else c for i, (c, w) in enumerate(zip(r, widths))).rstrip())
        print(f"\n{len(p.runs)} run(s). f_hexapod = Omega f1 rounded to {P.FREQ_DECIMALS} decimals; "
              "Omega_set = f_hexapod / f1 (the Omega actually run).")
    for w in p.warnings:
        print(f"Note: {w}", file=sys.stderr if a.freqs_only else sys.stdout)
    if a.csv:
        Path(a.csv).parent.mkdir(parents=True, exist_ok=True)
        Path(a.csv).write_text(P.table_text(p, sep=","), encoding="utf-8")
        print(f"Table written: {a.csv}", file=sys.stderr if a.freqs_only else sys.stdout)
    return 0


def _cmd_filters(a) -> int:
    """``slosh filters``: ranking of the (decoder, filter) pairs per video and overall."""
    from . import filter_rank as R
    from .config import _filter_mode
    cfg = _load(a.config)
    try:
        cal = load_for_config(cfg, log=lambda m: None)
    except (FileNotFoundError, ValueError):
        cal = None
        print("No calibration: the central 80 % of the ROI is searched (the walls are not known).")
    try:
        filters = [_filter_mode(f) for f in a.filters] if a.filters else R.default_filters(cfg)
    except ValueError as e:
        print(e)
        return 1
    decoders = a.decoders or R.available_decoders()
    runs = R.pick_runs(cfg, a.freq, a.all_videos)
    missing = [r.freq for r in runs if not r.video.is_file()]
    runs = [r for r in runs if r.video.is_file()]
    if missing:
        print(f"Video not found, skipped: {', '.join(missing)}")
    if not runs:
        print("No video of the configuration was found.")
        return 1
    print(f"Ranking {len(filters)} filters × {len(decoders)} decoders on {len(runs)} video"
          f"{'s' if len(runs) > 1 else ''} ({', '.join(r.freq for r in runs)}), {a.pairs} frame pairs each.")
    current = (cfg.decoder, cfg.filter_mode)
    per_video = {}
    for r in runs:
        print(f"\nVideo {r.freq}:")
        per_video[r.freq] = R.rank_video(cfg, cal, r, decoders, filters, max(1, a.pairs))
        print(R.table(per_video[r.freq], a.top, current))
    if len(per_video) > 1:
        print("\nOverall (mean score over the videos; worst video in brackets):")
        for i, (d, f, mean, worst) in enumerate(R.combine(per_video), 1):
            mine = (d, f) == current
            if i <= a.top or mine:
                print(f"  {i:>3}  {d:<7} {f:<14} {mean:5.2f}  ({worst:.2f})" + ("   ← configuration" if mine else ""))
    best = R.combine(per_video)[0] if per_video else None
    if best:
        print(f"\nBest: decoder = \"{best[0]}\", filter_mode = \"{best[1]}\""
              + ("  (the configuration already uses it)" if best[:2] == current else
                 f"  — try it with: slosh run {a.config} --decoder {best[0]} --filter {best[1]} --max-frames 600"))
        print("Scores within a few hundredths are a tie, and 1–3 px in 'agree' is often only which side of the "
              "same edge a filter marks (a constant offset that the calibration cancels): keep the configured "
              "filter unless it is clearly lower, and look at the frames before changing.")
        print("Recalibrate after changing the filter (y_ref is measured with it).")
    if a.csv:
        print(f"Scores written to {R.write_csv(Path(a.csv), per_video)}")
    return 0


def _cmd_bench(a) -> int:
    """``slosh bench``: frames per second with 1, 2, … videos at once on this computer."""
    from .parallel import benchmark, plan_jobs
    from .resources import detect
    cfg = _load(a.config)
    try:
        cal = load_for_config(cfg, log=lambda m: None)
    except (FileNotFoundError, ValueError) as e:
        print(e)
        return 1
    runs = [r for r in cfg.runs if r.video.is_file()]
    if not runs:
        print("No video of the configuration was found.")
        return 1
    res = detect()
    print(res.describe())
    print(f'"auto" would use: {plan_jobs(len(cfg.runs), "auto", res).describe()}')
    top = a.max_jobs or max(2, res.performance if res.efficiency else res.physical)
    print(f"Measuring {a.frames} frames per video with 1 to {min(top, len(runs))} videos at once…")
    out = benchmark(cfg, cal, runs, a.frames, list(range(1, top + 1)))
    if not out:
        return 1
    top_fps = max(f for _j, f in out)
    best = next(x for x in out if x[1] >= 0.95 * top_fps)     # fewest videos within 5 % of the fastest
    base = out[0][1]
    print()
    print(f"Recommended: {best[0]} video{'s' if best[0] > 1 else ''} at once "
          f"({best[1]:.1f} frames/s, {best[1] / base:.2f}× one at a time).")
    print(f"Use it with: slosh run {a.config} --jobs {best[0]}   (or [processing] jobs = {best[0]} "
          "in the configuration, or the Parallel videos field of the interface)")
    return 0


def _cmd_calibrate(a) -> int:
    """``slosh calibrate``: calibrar_paredes.m + calibrar_por_decaimento.m in Python."""
    from . import calibrate as C
    from .calibration import export_matlab, load_matlab_calibration

    cfg = _load(a.config)
    _report_legacy(cfg)
    _overrides(cfg, a)
    out = Path(a.out) if a.out else cfg.calibration
    if a.frame is not None:
        from .newconfig import save_frame
        video, k = cfg.wall_video(), cfg.calib.wall_frame
        png = Path(a.frame) if a.frame else cfg.source.with_name(f"{cfg.source.stem}_calibration_frame.png")
        try:
            print(f"Calibration frame ({video.name}, frame {k}) with pixel axes: {save_frame(video, png, k)}")
        except (OSError, ValueError) as e:
            print(f"Error: {e}")
            return 1
        print(f'Read the x of the two inner walls on it, then:  slosh calibrate "{cfg.source}" --walls X_LEFT X_RIGHT')
        return 0
    chosen = [n for n, v in (("--picks", a.picks), ("--walls", a.walls), ("--rest-only", a.rest_only),
                             ("--walls-from-mat", a.walls_from_mat)) if v]
    if len(chosen) > 1:
        print(f"Error: {' and '.join(chosen)} cannot be used together")
        return 1
    if a.dots and not a.walls:
        print("Error: --dots goes with --walls (the walls cannot be found without them)")
        return 1
    try:
        if a.rest_only:
            if not out.is_file():
                print(f"--rest-only needs an existing calibration: {out} not found")
                return 1
            walls = C.walls_from_file(out)
            result = C.run_calibration(cfg, walls=walls)
        elif a.walls_from_mat:
            if not (cfg.wall_offsets and cfg.wall_offsets.is_file()):
                print("--walls-from-mat: [paths] wall_offsets is not set or the file does not exist")
                return 1
            result = C.run_calibration(cfg, walls=C.walls_from_matlab(cfg.wall_offsets, cfg))
        else:
            if a.picks:
                picks = C.load_picks(a.picks)
                print(f"Points read from {a.picks}")
            elif a.walls:
                video, k = cfg.wall_video(), cfg.calib.wall_frame
                print(f"Walls and dots without a window: {video.name}, frame {k}")
                dots = [(a.dots[0], a.dots[1]), (a.dots[2], a.dots[3])] if a.dots else None
                picks = C.picks_without_clicks(C.read_frame(video, k, cfg.decoder), cfg, a.walls, dots,
                                               snap=not a.no_snap)
            else:
                from .calibration_picker import pick_points
                video, k = cfg.wall_video(), cfg.calib.wall_frame
                print(f"Click the 4 points on {video.name}, frame {k} (window opening)…")
                pts = pick_points(C.read_frame(video, k), cfg.roi, cfg.roi_dots, f"{video.name} — frame {k}")
                if pts is None:
                    print("Cancelled: nothing was saved.")
                    return 1
                picks = C.WallPicks.from_clicks(pts)
            result = C.run_calibration(cfg, picks=picks)
    except (FileNotFoundError, ValueError) as e:
        print(f"Calibration failed: {e}")
        return 1

    path = result.save(out)
    image = result.save_check_image(out.with_name(out.stem + "_check.png"))
    cal = result.calibration()
    print(f"\n=== Calibration saved: {path}\n    check image: {image}")
    print(f"    y_ref = {cal.y_ref:.0f} (MATLAB {cal.y_ref + 1:.0f}) | centre = {cal.rest_center_x:.2f} px | "
          f"walls L = {cal.offset_l:+d}, R = {cal.offset_r:+d} px | px_to_mm = {cal.px_to_mm:.6f}")

    # side by side with the MATLAB calibration, when the config still points to one
    if cfg.decay_calibration and cfg.wall_offsets and cfg.decay_calibration.is_file() and cfg.wall_offsets.is_file():
        m = load_matlab_calibration(cfg.decay_calibration, cfg.wall_offsets)
        print("\n    compared with the MATLAB calibration of the config:")
        rows = [("y_ref (row)", cal.y_ref, m.y_ref), ("tank centre x", cal.rest_center_x, m.rest_center_x),
                ("left wall offset", cal.offset_l, m.offset_l), ("right wall offset", cal.offset_r, m.offset_r),
                ("left dot x", cal.rest[0], m.rest[0]), ("right dot x", cal.rest[2], m.rest[2]),
                ("px_to_mm", cal.px_to_mm, m.px_to_mm)]
        for name, v, w in rows:
            print(f"      {name:18s} slosh {v:12.4f}   MATLAB {w:12.4f}   diff {v - w:+.4f}")
    if a.export_matlab:
        p1, p2 = export_matlab(cal, Path(a.export_matlab), result.walls.to_dict())
        print(f"\n    MATLAB files written: {p1}\n                          {p2}")
    return 0


def _cmd_history(a) -> int:
    from . import runlog
    from .config import load_config
    cfg = load_config(a.config)
    if a.output:
        cfg.set_output_folder(a.output)
    entries = [e for e in runlog.read(cfg.output_data) if not a.freq or e.get("freq") in a.freq]
    if not entries:
        print(f"No processing recorded in {cfg.output_data} ({runlog.FILE}).")
        return 0
    for e in entries:
        print(runlog.describe(e))
    print(f"{len(entries)} entr{'ies' if len(entries) != 1 else 'y'} — {cfg.output_data / runlog.FILE}")
    return 0


def _cmd_plot(a) -> int:
    """``slosh plot``: the 10 V12 figures from the .dat files, without processing video."""
    from pathlib import Path

    from . import plots
    from .physics import natural_frequency

    cfg = _load(a.config)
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
