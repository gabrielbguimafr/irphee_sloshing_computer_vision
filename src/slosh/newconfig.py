"""A new configuration from a folder of videos, without the interface (``slosh new``).

What the set-up guide of the Configuration page does, from the command line:

- the videos of the series are found in the folder (``<prefix>_<code>.mp4``,
  code = Ω × 1000 on 4 digits; ``<prefix>_<code>d.mp4`` = free decay);
- every forced video becomes a run, with the whole video as its window
  (t start / t end to change to the steady-state window);
- name, water depth (from a depth code such as ``_4000`` = 400 mm when not
  given), results folder and, when given, the two ROIs are filled in;
- the commented template of the interface is written (``ConfigDoc``), validated
  before it is saved;
- optionally, a frame of the first video with pixel axes, to read the ROIs on it.

Nothing is guessed silently: :func:`new_config` returns notes on what was
guessed and on what is still to be filled in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

VIDEO_EXT = {".mp4", ".avi", ".mov", ".mkv", ".m4v", ".mpg", ".mpeg", ".wmv"}
_VIDEO_NAME = re.compile(r"^(?P<prefix>.+)_(?P<code>\d{4})(?P<decay>d?)$", re.IGNORECASE)


@dataclass
class Series:
    """The videos of one series in a folder."""

    folder: Path
    prefix: str             # 064_4000
    ext: str                # .mp4 (as written in the names)
    forced: list[str]       # codes of the forced videos, sorted: 0900, 0950…
    decay: list[str]        # codes of the free-decay videos: 1000d…

    @property
    def pattern(self) -> Path:
        return self.folder / f"{self.prefix}_{{freq}}{self.ext}"

    def video(self, code: str) -> Path:
        return self.folder / f"{self.prefix}_{code}{self.ext}"


def safe_name(text: str) -> str:
    """A name usable in file names (the rule of the interface): no path separators,
    no leading/trailing dots or spaces, ``..`` cannot climb out of a folder."""
    s = re.sub(r"[^A-Za-z0-9_\-.()+ À-ÿ]+", "_", str(text)).strip(" .")
    return re.sub(r"\.{2,}", ".", s)[:80].replace(" ", "_")


def find_series(path: Path, prefix: str | None = None) -> Series:
    """The series of ``path``: a folder of videos, or one of its videos (its prefix
    is then the series). Raises ``ValueError`` when there is none, or several
    without ``prefix`` to choose."""
    path = Path(path)
    if path.is_file():
        m = _VIDEO_NAME.match(path.stem)
        if not m or path.suffix.lower() not in VIDEO_EXT:
            raise ValueError(f"{path.name}: not a video named <series>_<code>{path.suffix} "
                             "(code = Omega x 1000 on 4 digits, e.g. 064_4000_0960.mp4)")
        prefix = prefix or m.group("prefix")
        folder = path.parent
    elif path.is_dir():
        folder = path
    else:
        raise ValueError(f"{path}: no such folder or video")
    groups: dict[tuple[str, str], Series] = {}
    for f in sorted(folder.iterdir()):
        if not f.is_file() or f.suffix.lower() not in VIDEO_EXT:
            continue
        m = _VIDEO_NAME.match(f.stem)
        if not m or (prefix is not None and m.group("prefix") != prefix):
            continue
        s = groups.setdefault((m.group("prefix"), f.suffix), Series(folder, m.group("prefix"), f.suffix, [], []))
        (s.decay if m.group("decay") else s.forced).append(m.group("code") + m.group("decay").lower())
    if not groups:
        what = f"named {prefix}_<code>.mp4" if prefix else "named <series>_<code>.mp4 (e.g. 064_4000_0960.mp4)"
        raise ValueError(f"no video {what} in {folder}")
    if len(groups) > 1:
        names = ", ".join(f"{p}_<code>{e} ({len(s.forced)} videos)" for (p, e), s in groups.items())
        raise ValueError(f"several series in {folder}: {names}. Choose one with --prefix")
    s = next(iter(groups.values()))
    s.forced.sort()
    s.decay.sort()
    return s


def depth_from_prefix(prefix: str) -> float | None:
    """``064_4000`` → 400 mm (the last 4-digit group is the depth code of the IRPHE series)."""
    from .matlab_params import depth_from_code
    groups = re.findall(r"(?<!\d)\d{4}(?!\d)", prefix)
    return depth_from_code(groups[-1]) if groups else None


def _in_file(target: Path, base: Path) -> str:
    """Path as written in the file: relative to the .toml when it is near (at most two
    folders up), else absolute — ``../../../../Desktop/...`` is unreadable and breaks when
    the .toml is moved."""
    from .gui.config_doc import rel_path
    r = rel_path(target, base)
    return r if not r.startswith("../../../") and not Path(r).is_absolute() else Path(target).resolve().as_posix()


def _roi(values) -> dict:
    y0, y1, x0, x1 = (int(v) for v in values)
    if not (1 <= y0 < y1 and 1 <= x0 < x1):
        raise ValueError(f"ROI {y0} {y1} {x0} {x1}: expected Y_MIN < Y_MAX and X_MIN < X_MAX, 1-based pixels")
    return {"y_min": y0, "y_max": y1, "x_min": x0, "x_max": x1}


def new_config(path: Path, out: Path | None = None, *, name: str | None = None, prefix: str | None = None,
               depth_mm: float | None = None, width_mm: float | None = None, codes: list[str] | None = None,
               roi=None, roi_dots=None, force: bool = False) -> tuple[Path, list[str]]:
    """Writes a new configuration for the videos of ``path`` (folder or one video).

    ``out``: the ``.toml`` to write (default: ``configs/<name>.toml`` of the workspace);
    ``codes``: only these runs (default: every forced video); ``roi`` / ``roi_dots``:
    ``(y_min, y_max, x_min, x_max)``, 1-based inclusive pixels as in the file.
    Returns the path written and the notes (what was guessed, what is left to do)."""
    from .gui.config_doc import ConfigDoc   # Qt-free (tomlkit)
    from .paths import configs_dir, results_dir
    from .readiness import video_duration

    s = find_series(path, prefix)
    notes: list[str] = []
    name = safe_name(name or s.prefix)
    if not name:
        raise ValueError("the name of the series is empty")
    out = Path(out) if out else configs_dir() / f"{name}.toml"
    if out.suffix.lower() != ".toml":
        out = out / f"{name}.toml"
    if out.exists() and not force:
        raise FileExistsError(f"{out} already exists (use --force to overwrite)")

    run_codes = s.forced
    if codes:
        missing = [c for c in codes if c not in s.forced]
        if missing:
            raise ValueError(f"no video for {', '.join(missing)} (found: {', '.join(s.forced) or 'none'})")
        run_codes = sorted(set(codes))
    if not run_codes:
        raise ValueError(f"only free-decay videos for {s.prefix} in {s.folder}: no run to process")

    doc = ConfigDoc.new(name)
    v = doc.values()
    base = out.parent
    v["paths"]["video"] = _in_file(s.pattern, base)
    v["paths"]["output_data"] = _in_file(results_dir() / name / "data", base)
    v["paths"]["output_figures"] = _in_file(results_dir() / name / "figures", base)

    if depth_mm is None:
        depth_mm = depth_from_prefix(s.prefix)
        if depth_mm:
            notes.append(f"water depth {depth_mm:g} mm, from the depth code of {s.prefix} (else use --depth)")
        else:
            notes.append(f"water depth: not in the name {s.prefix}; the template value "
                         f"({v['tank']['water_depth_mm']:g} mm) is kept: set [tank] water_depth_mm or use --depth")
    if depth_mm:
        v["tank"]["water_depth_mm"] = float(depth_mm)
    if width_mm:
        v["tank"]["width_mm"] = float(width_mm)
    elif not v["tank"].get("width_mm"):
        notes.append("tank width: not set (use --width, or [tank] width_mm in the file)")

    t0, t1 = [], []
    unreadable = []
    for c in run_codes:
        dur = video_duration(s.video(c))
        if dur:
            t0.append(0.0)
            t1.append(int(dur * 100) / 100)          # rounded down: never past the last frame
        else:
            unreadable.append(c)
            t0.append(0.0)
            t1.append(1.0)
    v["runs"] = {"freq": list(run_codes), "t_start": t0, "t_end": t1}
    notes.append(f"{len(run_codes)} run(s) with the whole video as window: set t_start / t_end of [runs] "
                 "to the steady-state window of each video")
    if unreadable:
        notes.append(f"length unknown (video not readable): {', '.join(unreadable)}; their window is 0–1 s")
    if s.decay:
        notes.append(f"free-decay video(s): {', '.join(s.decay)} (calibration rest state, `slosh damping`)")

    for key, val in (("roi", roi), ("roi_dots", roi_dots)):
        if val is not None:
            v[key] = _roi(val)
    if roi is None or roi_dots is None:
        notes.append("ROIs not set: read them on the frame (--frame) and write [roi] (free surface) and "
                     "[roi_dots] (the two dots) in the file, or give --roi / --roi-dots")
    v[""]["description"] = f"{s.prefix}, {len(run_codes)} videos" + (f", water depth {depth_mm:g} mm"
                                                                     if depth_mm else "")
    doc.update(v)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    return out, notes


def save_frame(video: Path, png: Path, frame: int = 5) -> Path:
    """Frame ``frame`` of ``video`` with pixel axes (1-based, as the ROIs of the file) and a grid,
    to read the ROIs on it."""
    import cv2
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import AutoMinorLocator

    cap = cv2.VideoCapture(str(video))
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame)
        ok, img = cap.read()
    finally:
        cap.release()
    if not ok:
        raise ValueError(f"cannot read frame {frame} of {video}")
    h, w = img.shape[:2]
    fig = plt.figure(figsize=(14, 14 * h / w + 0.8), dpi=110)
    ax = fig.add_axes((0.06, 0.04, 0.92, 0.92))
    ax.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), extent=(0.5, w + 0.5, h + 0.5, 0.5))
    ax.set_xlabel("x (px, 1-based)")
    ax.set_ylabel("y (px, 1-based)")
    ax.set_title(f"{Path(video).name}, frame {frame}: {w} × {h} px — ROIs = [y_min, y_max, x_min, x_max]")
    ax.xaxis.set_minor_locator(AutoMinorLocator())
    ax.yaxis.set_minor_locator(AutoMinorLocator())
    ax.grid(True, which="major", color="yellow", alpha=0.45, lw=0.6)
    ax.grid(True, which="minor", color="yellow", alpha=0.18, lw=0.4)
    png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(png)
    plt.close(fig)
    return png
