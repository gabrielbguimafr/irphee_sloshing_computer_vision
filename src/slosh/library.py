"""Library of saved configurations (no Qt).

A configuration (``.toml``) describes one test series: videos, tank, ROIs,
detection, runs. People keep several — one per depth, fill level, dye,
camera position — and pick the one to use. The library is a folder of
``.toml`` files (by default ``configs/`` of the workspace, see
:mod:`slosh.paths`; the interface can use another one, e.g. a shared drive). Nothing is stored elsewhere: a
saved configuration is just its file.

:func:`scan` reads every configuration of some folders into a
:class:`ConfigInfo` (what a list needs to show: name, description, depth,
filter, runs, videos found, calibration), :func:`duplicate` makes a new
configuration from an existing one (e.g. the same setup at another depth)
keeping the comments of the file.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path



@dataclass
class ConfigInfo:
    path: Path
    name: str = ""
    description: str = ""
    depth_mm: float | None = None
    width_mm: float | None = None
    filter_mode: str = ""
    decoder: str = ""
    n_runs: int = 0
    n_videos: int = 0              # runs whose video exists
    calibration: str = ""          # "slosh" | "MATLAB" | "" (none)
    modified: float = 0.0
    error: str = ""                # the file could not be read
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.error

    def summary(self) -> str:
        if self.error:
            return f"cannot be read: {self.error}"
        parts = []
        if self.depth_mm:
            parts.append(f"depth {self.depth_mm:g} mm")
        parts.append(f"{self.n_runs} runs ({self.n_videos} videos found)")
        parts.append(self.filter_mode)
        parts.append(f"{self.calibration} calibration" if self.calibration else "not calibrated")
        return " · ".join(parts)


def read_info(path: Path) -> ConfigInfo:
    from .config import load_config
    path = Path(path)
    info = ConfigInfo(path, name=path.stem)
    try:
        info.modified = path.stat().st_mtime
        cfg = load_config(path)
    except Exception as e:  # noqa: BLE001 — shown in the list
        errs = getattr(e, "errors", None)              # ConfigError: every problem of the file
        if errs and len(errs) > 1:
            info.error = f"{len(errs)} problems: {errs[0]} …"[:200]
        else:
            info.error = str(e).splitlines()[0][:200]
        return info
    info.name = cfg.name or path.stem
    info.description = cfg.description
    info.depth_mm, info.width_mm = cfg.water_depth_mm, cfg.tank_width_mm
    info.filter_mode, info.decoder = cfg.filter_mode, cfg.decoder
    info.n_runs = len(cfg.runs)
    info.n_videos = sum(1 for r in cfg.runs if r.video.is_file())
    if cfg.calibration is not None and Path(cfg.calibration).is_file():
        info.calibration = "slosh"
    elif cfg.decay_calibration and cfg.wall_offsets and cfg.decay_calibration.is_file() and cfg.wall_offsets.is_file():
        info.calibration = "MATLAB"
    return info


def scan(folders, extra=()) -> list[ConfigInfo]:
    """Every ``.toml`` of ``folders`` (not recursive) plus the ``extra`` files,
    each once, sorted by name."""
    seen, out = set(), []
    paths = []
    for d in folders:
        d = Path(d)
        if d.is_dir():
            paths += sorted(d.glob("*.toml"))
    paths += [Path(p) for p in extra]
    for p in paths:
        try:
            key = p.resolve()
        except OSError:
            continue
        if key in seen or not p.is_file() or p.name.startswith("."):
            continue
        seen.add(key)
        out.append(read_info(p))
    out.sort(key=lambda i: (i.error != "", i.name.lower()))
    return out


def safe_file_name(name: str) -> str:
    s = re.sub(r"[^\w.-]+", "_", name.strip()).strip("._")
    return s or "config"


def duplicate(src: Path, dst: Path, name: str, description: str = "", depth_mm: float | None = None,
              video: str | None = None) -> Path:
    """New configuration ``dst`` from ``src``: same setup, new name (and
    results folder), optionally another depth / video pattern. The comments
    and the layout of ``src`` are kept; relative paths are rewritten for the
    new folder. Nothing is written over an existing file."""
    from .config import load_config
    from .gui.config_doc import ConfigDoc, rel_path
    src, dst = Path(src), Path(dst)
    if dst.exists():
        raise FileExistsError(f"{dst} already exists")
    doc = ConfigDoc.load(src)
    cfg = load_config(src)
    base = dst.parent
    v = doc.values()
    v[""]["name"] = name
    v[""]["description"] = description
    if depth_mm is not None:
        v["tank"]["water_depth_mm"] = depth_mm
    # paths of the source, rewritten relative to the new file's folder
    if video is None:
        vp = Path(cfg.video_pattern)
        video = rel_path(vp if vp.is_absolute() else src.parent / vp, base)
    v["paths"]["video"] = video
    results = Path(cfg.output_data).parent.parent / safe_file_name(name)
    v["paths"]["output_data"] = rel_path(results / "data", base)
    v["paths"]["output_figures"] = rel_path(results / "figures", base)
    # same depth = same setup: keep using the source's calibration; another
    # depth must be calibrated on its own (y_ref, scale and walls change)
    same_setup = depth_mm is None or depth_mm == cfg.water_depth_mm
    cal = Path(cfg.calibration) if cfg.calibration is not None else None
    v["paths"]["calibration"] = rel_path(cal, base) if same_setup and cal is not None and cal.is_file() else None
    for k in ("decay_calibration", "wall_offsets"):
        p = getattr(cfg, k)
        v["paths"][k] = rel_path(p, base) if same_setup and p is not None else None
    doc.update(v)
    base.mkdir(parents=True, exist_ok=True)
    doc.save(dst)
    return dst


def age(info: ConfigInfo) -> str:
    """'today 14:02', '3 days ago'…"""
    if not info.modified:
        return ""
    d = time.time() - info.modified
    if d < 86400:
        return "today " + time.strftime("%H:%M", time.localtime(info.modified))
    days = int(d // 86400)
    return f"{days} day{'s' if days > 1 else ''} ago" if days < 60 else time.strftime("%Y-%m-%d",
                                                                                      time.localtime(info.modified))
