"""Editable configuration file (model of the Configuration page, no Qt).

The ``.toml`` is edited with ``tomlkit``, which keeps the comments, the order
and the alignment of the file: only the values that changed are rewritten.

* :meth:`ConfigDoc.values` gives the settings as a plain dict, with the
  current (English) names and every default filled in;
* :meth:`ConfigDoc.update` writes a dict of the same shape back into the
  document (``None`` removes an optional key);
* :meth:`ConfigDoc.save` validates the text with :func:`slosh.config.load_config`
  BEFORE replacing the file, so an invalid configuration is never written.

A file with the old Portuguese names is converted to the current names when
it is saved (its comments are lost in that case: ``converted`` tells).
"""

from __future__ import annotations

import copy
import os
from pathlib import Path

import tomlkit

from ..config import CalibrationParams, load_config, normalize_legacy

# (section, key, default). "" = top level. None = optional (absent by default).
FIELDS: list[tuple[str, str, object]] = [
    ("", "name", ""),
    ("", "description", ""),
    ("analysis", "x_hat", True),
    ("analysis", "y_hat", True),
    ("analysis", "rotation", False),
    ("paths", "video", ""),
    ("paths", "output_data", ""),
    ("paths", "output_figures", ""),
    ("paths", "calibration", None),
    ("paths", "decay_calibration", None),
    ("paths", "wall_offsets", None),
    ("calibration", "wall_video", ""),
    ("calibration", "wall_frame", 5),
    ("calibration", "decay_video", ""),
    ("calibration", "rest_start_s", 9999),
    ("calibration", "rest_frames", 180),
    ("calibration", "px_to_mm", CalibrationParams.px_to_mm),
    ("calibration", "dots_distance_mm", None),
    ("calibration", "scale_from", "auto"),
    ("calibration", "tank_center", "dots"),
    ("tank", "width_mm", 500),
    ("tank", "water_depth_mm", 400),
    ("tank", "breadth_mm", None),
    ("tank", "forcing_pct", None),
    ("roi", "y_min", 1), ("roi", "y_max", 100), ("roi", "x_min", 1), ("roi", "x_max", 100),
    ("roi_dots", "y_min", 1), ("roi_dots", "y_max", 100), ("roi_dots", "x_min", 1), ("roi_dots", "x_max", 100),
    ("detection", "filter_mode", "V_drop"),
    ("detection", "threshold", None),
    ("detection", "liquid_rgb", None),
    ("detection", "air_rgb", None),
    ("detection", "search_window", 200),
    ("detection", "y_max_search", 808),
    ("detection", "wall_margin_px", 2),
    ("detection", "crest_trough_exclude_pct", 1.0),
    ("detection", "y_ref_mode", "flat"),
    ("detection", "temporal_check", "robust"),
    ("detection", "dot_enhance", False),
    ("detection", "dot_enhance_method", "tophat"),
    ("detection", "y_max_search_freq", {}),
    ("roi_x_freq", None, {}),               # whole table: "freq" = [x_min, x_max]
    ("reading", "mode", "seek"),
    ("reading", "decoder", "opencv"),
    ("processing", "jobs", "auto"),
    ("output", "save_eta", True),
    ("output", "error_type", "std"),
    ("output", "amplitude_method", "peaks"),
    ("output", "save_figures", True),
    ("output", "figure_prefix", ""),
    ("runs", "freq", []),
    ("runs", "t_start", []),
    ("runs", "t_end", []),
]

TEMPLATE = '''# {name} — slosh configuration
# Relative paths are resolved from THIS file's folder.
# ROIs use the MATLAB convention (1-based, inclusive pixels).

name = "{name}"
description = ""      # what this series is (depth, fill level, dye…): shown in the library

[analysis]            # what the processing computes (the surface is only detected for X̂ / Ŷ)
x_hat = true          # horizontal CM: X̂, phase lag, crests and troughs, η
y_hat = true          # vertical CM: Ŷ
rotation = false      # tank angle θ(t) from the line of the two dots: θ̂, phase lag CM × θ; CM and η in the tank frame

[paths]
video = ""            # {freq} is replaced by 0900, 0905...
output_data = ""      # results (.dat) and calibration.json
output_figures = ""   # .png figures

[calibration]          # how `slosh calibrate` works
wall_video = ""        # video where the walls and dots are clicked ("" = first run)
wall_frame = 5         # frame with the tank at rest
decay_video = ""       # free-decay video ("" = the only *_<f>d video next to the runs)
rest_start_s = 9999    # first rest frame (s); beyond the end = the last rest_frames frames
rest_frames = 180
px_to_mm = 0.431034482758620   # scale used when dots_distance_mm is not given
scale_from = "walls"   # mm/px from: "walls" (tank width / wall distance) | "dots" | "fixed" | "auto"
tank_center = "dots"   # origin of the horizontal CM: mid-point of the "dots" (V12) | of the "walls"

[tank]
width_mm = 0          # REQUIRED: inner width of the tank along the motion (mm)
water_depth_mm = 0    # REQUIRED: depth of the still water (mm)

[roi]          # window containing the free surface
y_min = 1
y_max = 100
x_min = 1
x_max = 100

[roi_dots]     # band containing the two tracking dots
y_min = 1
y_max = 100
x_min = 1
x_max = 100

[detection]
filter_mode = "V_drop"
search_window = 200
y_max_search = 808
wall_margin_px = 2
crest_trough_exclude_pct = 1.0   # % of the columns ignored at each end for crest / trough (0 = max / min)
y_ref_mode = "flat"   # still water: "flat" (one row, V12) | "tilted" (line fitted at rest, per column)
temporal_check = "robust"   # profile filter + 300-px jump test: "robust" | "v12" (exactly MATLAB)
dot_enhance = false
dot_enhance_method = "tophat"

[reading]
mode = "seek"
decoder = "auto"

[processing]
jobs = "auto"         # videos processed at the same time: "auto" (cores and memory of the computer) or a number

[output]
save_eta = true
error_type = "std"
amplitude_method = "peaks"   # X̂, Ŷ, θ̂: "peaks" (mean semi-amplitude, V12) | "rms" (√2·RMS) | "harmonic" (1st harmonic)
save_figures = true
figure_prefix = ""

[runs]
freq    = []
t_start = []
t_end   = []
'''


def _plain(v):
    """tomlkit item -> plain Python value."""
    return v.unwrap() if hasattr(v, "unwrap") else v


def _both_numbers(a, b) -> bool:
    return all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (a, b))


def _num(v):
    """90.0 -> 90 (keeps the file tidy); other values unchanged."""
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        return int(v)
    return v


class ConfigDoc:
    def __init__(self, doc, path: Path | None, converted: bool = False, legacy: list[str] | None = None):
        self.doc = doc
        self.path = Path(path) if path else None
        self.converted = converted          # old names: rewritten with the current ones on save
        self.legacy = legacy or []
        self.newline = os.linesep           # line endings written on save (those of the file when loaded)

    # ------------------------------------------------------------ creation
    @classmethod
    def load(cls, path: Path) -> "ConfigDoc":
        path = Path(path)
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig").replace("\r\n", "\n")
        doc = tomlkit.parse(text)
        _, legacy = normalize_legacy(_plain(doc))
        if legacy:                          # rebuild with the current names
            d, _ = normalize_legacy(_plain(doc))
            out = cls(_doc_from_dict(d), path, converted=True, legacy=legacy)
        else:
            out = cls(doc, path)
        out.newline = "\r\n" if b"\r\n" in raw else "\n"    # keep the file's own line endings
        return out

    @classmethod
    def new(cls, name: str = "new_test") -> "ConfigDoc":
        # the name is set as a TOML value (quoted by tomlkit), never pasted into the text
        one_line = " ".join(str(name).split())                 # the header comment: no line break
        doc = tomlkit.parse(TEMPLATE.replace('name = "{name}"', 'name = ""').replace("{name}", one_line))
        doc["name"] = str(name)
        return cls(doc, None)

    # ------------------------------------------------------------ reading
    def values(self) -> dict:
        """Settings with every default filled in: {section: {key: value}}, top level under ""."""
        raw, _ = normalize_legacy(_plain(self.doc))
        out: dict = {}
        for sec, key, default in FIELDS:
            src = raw if sec == "" else raw.get(sec, {})
            if key is None:                 # a whole table
                out[sec] = copy.deepcopy(dict(src)) if isinstance(src, dict) else {}
                continue
            out.setdefault(sec, {})[key] = copy.deepcopy(src.get(key, default)) if isinstance(src, dict) else default
        return out

    # ------------------------------------------------------------ writing
    def update(self, values: dict) -> None:
        """Writes ``values`` (same shape as :meth:`values`); unchanged values are not touched."""
        for sec, key, _default in FIELDS:
            if sec not in values or (key is not None and key not in values[sec]):
                continue
            new = values[sec] if key is None else values[sec][key]
            present = (key in self.doc) if sec == "" else (sec in self.doc and key is not None and key in self.doc[sec])
            if key is not None and not present and new == _default:
                continue                    # a default value is not added to a file that does not have it
            if sec == "":
                self._set(self.doc, key, new)
                continue
            if key is None:                 # whole table (roi_x_freq)
                if not new and sec not in self.doc:
                    continue                # an empty table is not added (an existing one keeps its comments)
                table = self._table(sec)
                for k in list(table.keys()):
                    if k not in new:
                        del table[k]
                for k, v in new.items():
                    self._set(table, k, v)
                continue
            if new is None:
                if sec in self.doc and key in self.doc[sec]:
                    del self.doc[sec][key]
                continue
            if isinstance(new, dict) and not new and not (sec in self.doc and key in self.doc[sec]):
                continue
            self._set(self._table(sec), key, new)

    def _table(self, sec):
        if sec not in self.doc:
            self.doc.add(tomlkit.nl())
            self.doc[sec] = tomlkit.table()
        return self.doc[sec]

    @staticmethod
    def _set(container, key, new):
        if isinstance(new, (list, tuple)):
            new = [_num(x) for x in new]
        elif isinstance(new, dict):
            if key in container and isinstance(container[key], dict):
                t = container[key]
                for k in list(t.keys()):
                    if k not in new:
                        del t[k]
                for k, v in new.items():
                    ConfigDoc._set(t, k, v)
                return
            t = tomlkit.table()
            for k, v in new.items():
                t[k] = [_num(x) for x in v] if isinstance(v, (list, tuple)) else _num(v)
            container[key] = t
            return
        else:
            new = _num(new)
        if key in container:
            old = _plain(container[key])
            if old == new and (type(old) is type(new) or _both_numbers(old, new)):
                return                                     # 1.0 in the file stays 1.0
            if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
                arr = container[key]                       # element by element: keeps the alignment
                for i, (a, b) in enumerate(zip(old, new)):
                    if a != b or type(a) is not type(b):
                        arr[i] = b
                return
        container[key] = new

    def dumps(self) -> str:
        return tomlkit.dumps(self.doc)

    # ------------------------------------------------------------ saving
    def validate(self, path: Path | None = None):
        """Loads the text as slosh would (relative paths from ``path``'s folder).
        Returns the Config; raises on an invalid configuration."""
        path = Path(path or self.path or "config.toml")
        tmp = path.with_name(f".{path.stem}.checking.toml")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(self.dumps(), encoding="utf-8")
        try:
            return load_config(tmp)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass

    def save(self, path: Path | None = None) -> Path:
        path = Path(path or self.path)
        self.validate(path)                                 # raises: nothing is written
        tmp = path.with_name(path.name + ".tmp")
        text = self.dumps().replace("\r\n", "\n").replace("\n", self.newline)
        tmp.write_text(text, encoding="utf-8", newline="")  # UTF-8 without BOM, line endings as read
        os.replace(tmp, path)
        self.path = path
        self.converted = False
        return path


def _doc_from_dict(d: dict):
    doc = tomlkit.document()
    for k, v in d.items():
        if not isinstance(v, dict):
            doc[k] = v
    for k, v in d.items():
        if isinstance(v, dict):
            doc[k] = v
    return doc


def rel_path(target: str | Path, base_dir: Path) -> str:
    """Path as written in the file: relative to ``base_dir`` when possible, with /."""
    target = Path(target)
    try:
        r = os.path.relpath(target, base_dir)
    except ValueError:                                     # another drive (Windows)
        return target.as_posix()
    return Path(r).as_posix()
