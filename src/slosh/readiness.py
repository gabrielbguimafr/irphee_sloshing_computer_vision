"""Is a configuration complete enough to process its videos? (no Qt)

A video is processed only with a complete configuration: tank width and
water depth given, both ROIs drawn and inside the frame, at least one run
whose video exists, and a calibration that matches the ROIs. :func:`check`
lists what is missing, each item tagged with the step of the set-up guide
that fixes it (``videos``, ``tank``, ``rois``, ``runs``, ``calibration``).

The template of a new configuration leaves the tank size at 0 and the ROIs
at the placeholder 1–100: nothing is taken from a default silently.
"""

from __future__ import annotations

from .i18n import tr

from dataclasses import dataclass
from pathlib import Path

from .config import Config, Roi

PLACEHOLDER_ROI = Roi.from_matlab(1, 100, 1, 100)     # the ROIs of the template: not drawn yet
STEP_TITLES = {"videos": tr("Videos"), "tank": tr("Tank and depth"), "rois": tr("Regions (ROIs)"),
               "runs": tr("Time windows"), "results": tr("Results folder"), "save": tr("Save"),
               "calibration": tr("Calibration"), "process": tr("Process")}

_size_cache: dict[tuple[str, float], tuple[int, int] | None] = {}


@dataclass
class Problem:
    step: str          # step of the set-up guide that fixes it
    text: str          # short, says what to do
    detail: str = ""   # the full message (tooltips)

    def __str__(self) -> str:
        return self.text


def video_size(path: Path) -> tuple[int, int] | None:
    """(width, height) of a video as the processing sees it (rotation applied), or None."""
    path = Path(path)
    try:
        key = (str(path), path.stat().st_mtime)
    except OSError:
        return None
    if key not in _size_cache:
        try:
            from .video import VideoSource
            with VideoSource(path, "auto") as vs:
                _size_cache[key] = (int(vs.width), int(vs.height))
        except Exception:  # noqa: BLE001 — an unreadable video: no size
            _size_cache[key] = None
    return _size_cache[key]


_duration_cache: dict = {}


def video_duration(path: Path) -> float | None:
    """Length of a video in seconds (frames / fps), or None when it cannot be read."""
    path = Path(path)
    try:
        key = (str(path), path.stat().st_mtime)
    except OSError:
        return None
    if key not in _duration_cache:
        dur = None
        try:
            import cv2
            cap = cv2.VideoCapture(str(path))
            try:
                n, fps = cap.get(cv2.CAP_PROP_FRAME_COUNT), cap.get(cv2.CAP_PROP_FPS)
            finally:
                cap.release()
            if n > 0 and fps > 0:
                dur = float(n) / float(fps)
            else:
                from .video import VideoSource
                with VideoSource(path, "auto") as vs:
                    if vs.n_frames > 0 and vs.fps > 0:
                        dur = vs.n_frames / vs.fps
        except Exception:  # noqa: BLE001 — an unreadable video: no length
            dur = None
        _duration_cache[key] = dur
    return _duration_cache[key]


def roi_problem(name: str, roi: Roi, size: tuple[int, int] | None) -> str | None:
    """Why ``roi`` cannot be used (None = fine)."""
    if roi == PLACEHOLDER_ROI:
        return tr("the {name} is not drawn yet").format(name=name)
    if roi.h <= 1 or roi.w <= 1:
        return tr("the {name} is empty").format(name=name)
    if size is not None:
        w, h = size
        if roi.x1 > w or roi.y1 > h:
            return tr("the {name} goes beyond the frame ({w} × {h} px)").format(name=name, w=w, h=h)
    return None


def check(cfg: Config, *, calibration: bool = True) -> list[Problem]:
    """What is missing before the videos of ``cfg`` can be processed (empty = ready)."""
    out: list[Problem] = []
    found = [r for r in cfg.runs if r.video.is_file()]
    if not cfg.runs:
        out.append(Problem("runs", tr("No runs: add the videos to process and their time windows")))
    elif not found:
        out.append(Problem("videos", tr("None of the videos of the runs exists (check the video pattern)")))
    if not cfg.tank_width_mm or cfg.tank_width_mm <= 0:
        out.append(Problem("tank", tr("The tank width is not set")))
    if not cfg.water_depth_mm or cfg.water_depth_mm <= 0:
        out.append(Problem("tank", tr("The water depth is not set")))
    size = video_size(found[0].video) if found else None
    for name, roi in ((tr("surface ROI"), cfg.roi), (tr("dots ROI"), cfg.roi_dots)):
        why = roi_problem(name, roi, size)
        if why:
            out.append(Problem("rois", why[0].upper() + why[1:]))
    if calibration and not any(p.step in ("rois", "tank") for p in out):
        from .calibration import load_for_config
        try:
            load_for_config(cfg, log=lambda *_: None)
        except FileNotFoundError as e:
            out.append(Problem("calibration", tr("No calibration yet: mark the walls and the dots on the Calibration "
                                              "page, then Save calibration"), str(e)))
        except Exception as e:  # noqa: BLE001 — e.g. made for other ROIs
            out.append(Problem("calibration", tr("The calibration does not match this configuration: calibrate "
                                              "again on the Calibration page"), f"{type(e).__name__}: {e}"))
    elif calibration:
        out.append(Problem("calibration", tr("Calibration: possible once the tank and the ROIs are set")))
    return out


def summary(problems: list[Problem]) -> str:
    """One line for the interface."""
    if not problems:
        return tr("Ready to process")
    first = problems[0].text
    more = len(problems) - 1
    return first + (tr("  (+{more} more)").format(more=more) if more else "")
