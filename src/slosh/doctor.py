"""Installation check: is everything there for slosh to work? (no Qt)

``slosh doctor`` and *Help → Check installation…* run the same checks and
give one line per item, ✓ ok / ⚠ warning / ✗ problem, with what to do:

1. **Installation** — Python version, the libraries and their versions, the
   video backends (FFmpeg in OpenCV, H.264 in PyAV), the files shipped inside
   the package (icons);
2. **Folders** — the workspace (``configs/``, ``results/``; created when
   missing), the temporary folder of the replay, free disk space;
3. **Each configuration** of the library — the ``.toml`` opens, videos found,
   the first frame can be decoded and the ROIs fit in it, free-decay video,
   calibration (slosh / MATLAB / none, compatible with the ROIs), result
   folders (created and tested).

Missing folders are created; everything else is only reported (videos and
calibrations cannot be made up). Nothing here raises: an unexpected error of
one check becomes a ✗ line.
"""

from __future__ import annotations

import importlib
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

OK, WARN, FAIL = "ok", "warn", "fail"
SYMBOL = {OK: "✓", WARN: "⚠", FAIL: "✗"}
MIN_PYTHON = (3, 10)
TEMP_FREE_GB = 7.0          # the replay cache uses up to 6 GB
RESULTS_FREE_GB = 2.0

# (import name, pip name, required, what for)
LIBRARIES = [
    ("numpy", "numpy", True, "arrays"),
    ("scipy", "scipy", True, "filters, peaks, interpolation"),
    ("cv2", "opencv-python-headless", True, "video reading, template matching"),
    ("matplotlib", "matplotlib", True, "figures"),
    ("av", "av", True, "decoders auto / bt709 / bt601"),
    ("PySide6", "PySide6", False, "graphical interface"),
    ("tomlkit", "tomlkit", False, "editing .toml files in the interface"),
    ("numba", "numba", False, "optional speed-up"),
]


@dataclass
class Check:
    section: str
    name: str
    status: str
    detail: str = ""
    fix: str = ""

    def line(self) -> str:
        s = f"  {SYMBOL[self.status]} {self.name}" + (f": {self.detail}" if self.detail else "")
        return s + (f"\n      → {self.fix}" if self.fix and self.status != OK else "")


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)

    def add(self, *a, **k) -> Check:
        c = Check(*a, **k)
        self.checks.append(c)
        return c

    def count(self, status: str) -> int:
        return sum(c.status == status for c in self.checks)

    @property
    def ok(self) -> bool:
        return self.count(FAIL) == 0

    def sections(self) -> list[str]:
        return list(dict.fromkeys(c.section for c in self.checks))

    def text(self) -> str:
        out = []
        for s in self.sections():
            out.append(s)
            out += [c.line() for c in self.checks if c.section == s]
            out.append("")
        out.append(f"{self.count(OK)} ok, {self.count(WARN)} warning(s), {self.count(FAIL)} problem(s)")
        return "\n".join(out)


def _safe(report: Report, section: str, name: str, fn) -> None:
    """Runs one check; an unexpected error is a ✗ line, never an exception."""
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        report.add(section, name, FAIL, f"check failed: {type(e).__name__}: {e}")


# =========================================================================
# 1. installation
# =========================================================================
def check_installation(report: Report, gui: bool = True) -> None:
    sec = "Installation"
    v = sys.version_info
    report.add(sec, "Python", OK if v[:2] >= MIN_PYTHON else FAIL, f"{v.major}.{v.minor}.{v.micro} ({sys.executable})",
               f"install Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer")
    try:
        from . import __version__
        report.add(sec, "slosh", OK, f"{__version__} ({Path(__file__).resolve().parent})")
    except Exception as e:  # noqa: BLE001
        report.add(sec, "slosh", FAIL, str(e))

    for mod, pip, required, why in LIBRARIES:
        if not gui and mod in ("PySide6", "tomlkit"):
            continue
        try:
            m = importlib.import_module(mod)
            ver = getattr(m, "__version__", "") or getattr(getattr(m, "version", None), "version", "")
            report.add(sec, pip, OK, f"{ver} — {why}".strip(" —"))
        except Exception as e:  # noqa: BLE001
            needed = required or (gui and mod in ("PySide6", "tomlkit"))
            report.add(sec, pip, FAIL if needed else WARN, f"not available ({type(e).__name__}) — {why}",
                       f'pip install {pip}' if mod != "PySide6" and mod != "tomlkit" else 'pip install -e ".[gui]"')

    def backends():
        import cv2
        ffmpeg = cv2.videoio_registry.hasBackend(cv2.CAP_FFMPEG)
        report.add(sec, "OpenCV video backend", OK if ffmpeg else FAIL,
                   "FFmpeg" if ffmpeg else "OpenCV was built without FFmpeg: it cannot read .mp4",
                   "pip install --force-reinstall opencv-python-headless")
        import av
        try:
            av.codec.Codec("h264", "r")
            report.add(sec, "PyAV H.264 decoder", OK, f"FFmpeg {'.'.join(map(str, av.library_versions['libavcodec']))}"
                       if hasattr(av, "library_versions") else "")
        except Exception:  # noqa: BLE001
            report.add(sec, "PyAV H.264 decoder", WARN, "not available: use decoder = \"opencv\"",
                       "pip install --force-reinstall av")
    _safe(report, sec, "video backends", backends)

    if gui:
        icons = Path(__file__).resolve().parent / "gui" / "icons"
        n = len(list(icons.glob("*.png"))) if icons.is_dir() else 0
        report.add(sec, "interface files (icons)", OK if n else WARN, f"{n} in {icons}",
                   'reinstall: pip install -e ".[gui]"')


# =========================================================================
# 2. folders
# =========================================================================
def _free_gb(folder: Path) -> float:
    p = Path(folder)
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free / 1024**3


def check_folders(report: Report) -> None:
    from .paths import ENV_HOME, ensure_workspace, is_writable
    sec = "Folders"
    ws = ensure_workspace()
    for name, folder in (("configs", ws.configs), ("results", ws.results)):
        if not folder.is_dir():
            report.add(sec, f"workspace {name}/", FAIL, f"{folder} could not be created",
                       f"set the environment variable {ENV_HOME} to a folder you can write")
        elif not is_writable(folder):
            report.add(sec, f"workspace {name}/", FAIL, f"{folder} cannot be written",
                       f"check the permissions, or set {ENV_HOME}")
        else:
            report.add(sec, f"workspace {name}/", OK, str(folder) + ("  (created now)" if folder in ws.created else ""))

    tmp = Path(tempfile.gettempdir())
    report.add(sec, "temporary folder (replay)", OK if is_writable(tmp) else WARN, str(tmp),
               "the replay of the animation will not be recorded; set TMPDIR / TEMP to a writable folder")

    def space():
        for name, folder, need in (("free space (results)", ws.results, RESULTS_FREE_GB),
                                   ("free space (temporary)", tmp, TEMP_FREE_GB)):
            gb = _free_gb(folder)
            report.add(sec, name, OK if gb >= need else WARN, f"{gb:.1f} GB",
                       f"less than {need:g} GB: free some space"
                       + (" or turn the replay recording off" if "temporary" in name else ""))
    _safe(report, sec, "free space", space)


# =========================================================================
# 3. configurations
# =========================================================================
def check_config(report: Report, path: Path, read_video: bool = True) -> None:
    from .calibration import check_compatible, load_calibration, read_calibration_file
    from .config import load_config
    from .paths import prepare_output
    path = Path(path)
    sec = f"Configuration {path.name}"
    try:
        cfg = load_config(path)
    except Exception as e:  # noqa: BLE001
        report.add(sec, "file", FAIL, f"{type(e).__name__}: {e}", "open it on the Configuration page and fix it")
        return
    report.add(sec, "file", OK, f"{cfg.name} — {len(cfg.runs)} runs ({path})")

    # ---- videos
    have = [r for r in cfg.runs if r.video.is_file()]
    if not cfg.runs:
        report.add(sec, "videos", WARN, "no run listed", "add the runs on the Configuration page")
    elif not have:
        report.add(sec, "videos", FAIL, f"none of the {len(cfg.runs)} found (e.g. {cfg.runs[0].video})",
                   "fix [paths] video (Configuration page → Pick a video…)")
    else:
        missing = [r.freq for r in cfg.runs if not r.video.is_file()]
        report.add(sec, "videos", OK if not missing else WARN, f"{len(have)} of {len(cfg.runs)} found"
                   + (f"; missing: {', '.join(missing[:8])}{'…' if len(missing) > 8 else ''}" if missing else ""),
                   "check the names / the folder of the missing ones")

    # ---- first frame and ROIs
    if have and read_video:
        def frame():
            from .video import VideoSource
            run = have[0]
            with VideoSource(run.video, cfg.decoder) as vs:
                W, H, n = vs.width, vs.height, vs.n_frames
                img = next(iter(vs.frames(1, 1)), (None, None))[1]
            if img is None:
                report.add(sec, "first frame", FAIL, f"{run.video.name} could not be decoded",
                           "try decoder = \"opencv\" or re-encode the video")
                return
            report.add(sec, "first frame", OK, f"{run.video.name}: {W}×{H}, {n} frames, decoder {cfg.decoder}")
            bad = []
            for r in cfg.runs:
                roi = cfg.roi_for(r.freq)
                for what, reg in (("surface ROI", roi), ("dot ROI", cfg.roi_dots)):
                    if reg.x1 > W or reg.y1 > H or reg.x0 < 0 or reg.y0 < 0:
                        bad.append(f"{what} ({r.freq})")
            report.add(sec, "ROIs inside the frame", OK if not bad else FAIL,
                       f"frame {W}×{H}" if not bad else ", ".join(dict.fromkeys(bad)),
                       "redraw the ROIs on the Configuration page")
        _safe(report, sec, "first frame", frame)

    # ---- free-decay video (needed to calibrate)
    try:
        dv = cfg.decay_video()
        report.add(sec, "free-decay video", OK if dv.is_file() else WARN, str(dv.name),
                   "needed to (re)calibrate: set [calibration] decay_video")
    except ValueError as e:
        report.add(sec, "free-decay video", WARN, str(e), "needed to (re)calibrate")

    # ---- calibration
    def calibration():
        r0 = cfg.roi_dots
        roi_dots = (r0.y0 + 1, r0.y1, r0.x0 + 1, r0.x1)
        roi = (cfg.roi.y0 + 1, cfg.roi.y1, cfg.roi.x0 + 1, cfg.roi.x1)
        if cfg.calibration is not None and Path(cfg.calibration).is_file():
            cal = load_calibration(cfg.calibration)
            try:
                check_compatible(cal, roi_dots, cfg.dot_enhance, roi)
            except ValueError as e:
                report.add(sec, "calibration", FAIL, str(e).splitlines()[0], "calibrate again (Calibration page)")
                return
            walls = str((read_calibration_file(cfg.calibration).get("walls") or {}).get("source", ""))
            if "MATLAB" in walls:
                report.add(sec, "calibration", WARN, f"{Path(cfg.calibration).name} — walls from {walls}",
                           "independent of MATLAB: mark the walls on the Calibration page and save")
            else:
                report.add(sec, "calibration", OK, f"slosh, {Path(cfg.calibration).name} "
                           f"(scale {cal.px_to_mm:.6f} mm/px)")
        elif cfg.decay_calibration and cfg.wall_offsets and cfg.decay_calibration.is_file() and cfg.wall_offsets.is_file():
            report.add(sec, "calibration", FAIL, f"none ({Path(cfg.calibration).name} does not exist); the MATLAB "
                       "files of the config are only used for comparison, never to process",
                       "Calibration page (or slosh calibrate <config>)")
        else:
            report.add(sec, "calibration", FAIL, f"none ({cfg.calibration} does not exist)",
                       "Calibration page (or slosh calibrate <config>)")
    _safe(report, sec, "calibration", calibration)

    # ---- result folders
    try:
        made = prepare_output(cfg.output_data, cfg.output_figures if cfg.save_figures else None)
        report.add(sec, "result folders", OK, f"{cfg.output_data}" + ("  (created now)" if made else ""))
    except OSError as e:
        report.add(sec, "result folders", FAIL, str(e), "fix [paths] output_data / output_figures, "
                   "or choose another folder on the Processing page (Results folder…)")


# =========================================================================
def run(configs: list[Path] | None = None, read_video: bool = True, gui: bool = True, progress=None) -> Report:
    """Every check. ``configs`` None = the configurations of the workspace library.
    ``progress(text)`` is called before each part (for a progress label)."""
    report = Report()
    say = progress or (lambda _t: None)
    say("Installation…")
    _safe(report, "Installation", "installation", lambda: check_installation(report, gui))
    say("Folders…")
    _safe(report, "Folders", "folders", lambda: check_folders(report))
    if configs is None:
        from .paths import configs_dir
        d = configs_dir()
        configs = sorted(p for p in d.glob("*.toml") if not p.name.startswith(".")) if d.is_dir() else []
        if not configs:
            report.add("Configurations", "library", WARN, f"no .toml in {d}",
                       "create one on the Configuration page (New) or import MATLAB parameters")
    for p in configs:
        say(f"Configuration {Path(p).name}…")
        _safe(report, f"Configuration {Path(p).name}", "configuration", lambda p=p: check_config(report, p, read_video))
    return report
