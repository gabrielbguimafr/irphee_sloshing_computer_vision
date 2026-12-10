"""Experiment configuration (equivalent to BLOCKS 0–2 of V12).

Everything that MATLAB users edited at the top of the script lives in one TOML
file per test series (``New…`` on the Configuration page writes a template). ROIs in the TOML
use the SAME convention as MATLAB (1-based, inclusive pixels) so numbers can
be copied without conversion; the conversion to 0-based happens here, in
``Roi``.

Older config files written with Portuguese keys (``[caminhos]``,
``saida_dados``, ``[ensaios]``, ``t_inicio``…) are still accepted: they are
translated on load and listed in ``Config.legacy_keys`` so the command line
can suggest the new names.
"""

from __future__ import annotations

import math
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

from .paths import portable_path
from .physics import AMPLITUDE_METHODS
from .stats import ERROR_TYPES
from .surface import parse_mode
from .video import DECODERS, READ_MODES

# ---------------------------------------------------------------------------
# Legacy (Portuguese) names -> current names
# ---------------------------------------------------------------------------
LEGACY_SECTIONS = {
    "caminhos": "paths",
    "tanque": "tank",
    "deteccao": "detection",
    "leitura": "reading",
    "saida": "output",
    "visualizacao": "display",
    "ensaios": "runs",
}
LEGACY_KEYS = {
    "": {"nome": "name"},
    "paths": {
        "saida_dados": "output_data",
        "saida_imagens": "output_figures",
        "calibracao_decaimento": "decay_calibration",
        "offsets_paredes": "wall_offsets",
    },
    "tank": {"largura_mm": "width_mm", "altura_agua_mm": "water_depth_mm"},
    "detection": {
        "modo_filtro": "filter_mode",
        "janela_busca": "search_window",
        "y_max_busca": "y_max_search",
        "y_max_busca_freq": "y_max_search_freq",
        "margem_parede_px": "wall_margin_px",
        "usar_realce_dot": "dot_enhance",
        "metodo_realce_dot": "dot_enhance_method",
    },
    "reading": {"modo": "mode"},
    "output": {
        "salvar_eta": "save_eta",
        "tipo_erro": "error_type",
        "salvar_graficos": "save_figures",
        "prefixo_figuras": "figure_prefix",
    },
    "display": {"mostrar_frames": "show_frames", "passo": "step"},
    "runs": {"t_inicio": "t_start", "t_final": "t_end"},
}
LEGACY_VALUES = {
    ("reading", "mode"): {"sequencial": "sequential"},
    ("detection", "dot_enhance_method"): {"canal": "channel"},
}


def normalize_legacy(d: dict) -> tuple[dict, list[str]]:
    """Translates legacy section/key names and values to the current ones.

    Returns ``(normalized dict, ["old -> new", ...])``. When both an old and a
    new name are present, the new one wins.
    """
    used: list[str] = []

    def rename(src: dict, section: str) -> dict:
        """Renames the keys of one table (sub-tables are kept as plain values)."""
        aliases = LEGACY_KEYS.get(section, {})
        where = f"[{section}] " if section else ""
        res: dict = {}
        for k, v in src.items():
            new = aliases.get(k, k)
            if new != k:
                used.append(f"{where}{k} -> {new}")
                if new in src:
                    continue  # the new name is also present: it wins
            fix = LEGACY_VALUES.get((section, new), {})
            if isinstance(v, str) and v in fix:
                used.append(f'{where}{new} = "{v}" -> "{fix[v]}"')
                v = fix[v]
            res[new] = v
        return res

    out = rename({k: v for k, v in d.items() if not isinstance(v, dict)}, "")
    for k, v in d.items():
        if not isinstance(v, dict):
            continue
        new = LEGACY_SECTIONS.get(k, k)
        if new != k:
            used.append(f"[{k}] -> [{new}]")
            if new in d:
                continue  # the new section is also present: it wins
        out[new] = rename(v, new)
    return out, used


# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Roi:
    """Rectangle in 0-based coordinates, EXCLUSIVE end (NumPy slicing)."""

    y0: int
    y1: int
    x0: int
    x1: int

    @classmethod
    def from_matlab(cls, y_min, y_max, x_min, x_max) -> "Roi":
        return cls(y_min - 1, y_max, x_min - 1, x_max)

    @property
    def h(self) -> int:
        return self.y1 - self.y0

    @property
    def w(self) -> int:
        return self.x1 - self.x0

    def crop(self, img):
        return img[self.y0 : self.y1, self.x0 : self.x1]


@dataclass
class Run:
    """One video of the series: frequency code and steady-state window."""

    freq: str
    t_start: float
    t_end: float
    video: Path


@dataclass
class CalibrationParams:
    """``[calibration]``: how ``slosh calibrate`` builds the calibration
    (the same procedure as calibrar_paredes.m + calibrar_por_decaimento.m)."""

    wall_video: str = ""          # frequency code ("0900") or path; "" = video of the first run
    wall_frame: int = 5           # 1-based frame where the walls and dots are clicked (tank at rest)
    decay_video: str = ""         # frequency code ("1000d") or path; "" = the only <prefix>_<f>d video
    rest_start_s: float = 9999.0  # first rest frame (s); larger than the video = its last frames
    rest_frames: int = 180        # number of rest frames
    px_to_mm: float = 0.431034482758620   # scale used when dots_distance_mm is not given
    dots_distance_mm: float | None = None # real distance between the two dots, if known
    # where the scale comes from: "walls" (tank width / distance between the
    # inner walls, measured on this series: the default), "dots"
    # (dots_distance_mm / distance between the dots), "fixed" (px_to_mm, only
    # when asked for), or "auto" = "dots" when dots_distance_mm is given,
    # otherwise "walls". The fixed 0.431034 of V12 (500 mm / 1160 px, measured
    # once) is never used unless scale_from = "fixed".
    scale_from: str = "walls"
    # tank centre for the horizontal CM and the left/right split of the wall
    # amplitudes: "dots" = mid-point of the two dots (V12); "walls" = mid-point
    # of the two inner walls (the dots tracked, plus the fixed shift
    # (offset_left + offset_right) / 2 of the calibration). Same tank motion.
    tank_center: str = "dots"


ANALYSES = ("x_hat", "y_hat", "rotation")   # [analysis]: what the processing computes
SCALE_SOURCES = ("auto", "walls", "dots", "fixed")
TANK_CENTERS = ("dots", "walls")
Y_REF_MODES = ("flat", "tilted")
TEMPORAL_CHECKS = ("robust", "v12")


@dataclass
class Config:
    name: str
    video_pattern: str
    output_data: Path
    output_figures: Path
    decay_calibration: Path | None       # MATLAB calibracao_decaimento.mat (optional)
    wall_offsets: Path | None            # MATLAB offsets_paredes.mat (optional)
    roi: Roi
    roi_dots: Roi
    runs: list[Run]
    calibration: Path | None = None      # slosh calibration (JSON); default output_data/calibration.json
    calib: CalibrationParams = field(default_factory=CalibrationParams)
    base_dir: Path = Path(".")           # folder of the config file (relative paths)
    tank_width_mm: float = 500.0
    tank_breadth_mm: float | None = None   # perpendicular to the motion: only for the Keulegan damping
    forcing_pct: float | None = None       # nominal tank amplitude / width (%), e.g. 0.64 (Duffing fit)
    water_depth_mm: float = 400.0
    filter_mode: str = "V_drop"
    threshold: float | None = None      # gradient threshold (None = default of the filter)
    liquid_rgb: tuple[float, float, float] | None = None   # filter color_*
    air_rgb: tuple[float, float, float] | None = None
    search_window: int = 200
    y_max_search: int = 808
    y_max_search_freq: dict[str, int] = field(default_factory=dict)
    roi_x_freq: dict[str, tuple[int, int]] = field(default_factory=dict)
    wall_margin_px: int = 2
    crest_exclude_pct: float = 1.0   # % of the columns left out at each end for crest / trough (V12: 1)
    # still water: "flat" = one row y_ref for every column (V12); "tilted" = the straight line
    # fitted on the rest profile of the calibration (corrects a still surface that is inclined
    # in the image: camera perspective, lens)
    y_ref_mode: str = "flat"
    # PART 3 (profile filter + 300-px temporal check): "robust" = filters between the walls
    # without extrapolation, a jump needs > 5 % of the columns, no lock on a kept profile;
    # "v12" = exactly V12 (one column can freeze the surface for many frames)
    temporal_check: str = "robust"
    dot_enhance: bool = False
    dot_enhance_method: str = "tophat"
    read_mode: str = "seek"       # 'seek' (fast) or 'sequential' (strict parity with MATLAB)
    decoder: str = "opencv"       # YUV -> RGB: opencv | auto | bt709 | bt601 (see slosh.video)
    prefetch: int = 4             # frames decoded ahead in a thread while one is analysed (0 = off)
    jobs: str | int = "auto"      # videos processed at the same time: "auto" or a number (see slosh.parallel)
    description: str = ""         # free text shown in the configuration library ("0.64 %, 115 mm, amber dye")
    # [analysis]: what is computed. x_hat: horizontal CM (X̂, phase lag, crests, η);
    # y_hat: vertical CM (Ŷ); rotation: tank angle θ(t) from the dots (θ̂, phase lag CM × θ).
    # The free surface is only detected when x_hat or y_hat is on (the costly part).
    analysis_x_hat: bool = True
    analysis_y_hat: bool = True
    analysis_rotation: bool = False
    save_eta: bool = True
    error_type: str = "std"       # error bars: 'std' (spread) | 'sem' (standard error of the mean)
    amplitude_method: str = "peaks"   # X̂, Ŷ, θ̂: 'peaks' (V12) | 'rms' (√2·RMS) | 'harmonic' (1st harmonic)
    save_figures: bool = True     # the 10 V12 figures (.png in output_figures)
    figure_prefix: str = ""       # goes into per-video figure names, e.g. cm_x_064_0960.png
    show_frames: bool = False     # frame-by-frame detection window (V12 MOSTRAR_FRAMES)
    display_step: int = 1         # draw 1 out of N frames (all frames are processed)
    legacy_keys: list[str] = field(default_factory=list)  # old names found in the file
    source: Path | None = field(default=None, compare=False)   # the .toml read (history; not compared)

    def set_output_folder(self, folder: str | Path) -> None:
        """Saves the results in ``folder/data`` and ``folder/figures`` instead of
        the folders of the file (the interface "Output folder" and ``--output``).

        The calibration goes along when ``folder/data/calibration.json``
        exists; otherwise the one already found is kept (it describes the
        setup, not the results).
        """
        folder = Path(folder)
        data = folder / "data"
        new_cal = data / "calibration.json"
        if self.calibration is None or new_cal.is_file() or not Path(self.calibration).is_file():
            self.calibration = new_cal
        self.output_data = data
        self.output_figures = folder / "figures"

    @property
    def analyses(self) -> tuple[str, ...]:
        """The analyses switched on, e.g. ("x_hat", "y_hat")."""
        on = (self.analysis_x_hat, self.analysis_y_hat, self.analysis_rotation)
        return tuple(a for a, o in zip(ANALYSES, on) if o)

    @property
    def detect_surface(self) -> bool:
        """The free surface is needed by X̂ and Ŷ only."""
        return self.analysis_x_hat or self.analysis_y_hat

    def roi_for(self, freq: str) -> Roi:
        if freq in self.roi_x_freq:
            x_min, x_max = self.roi_x_freq[freq]
            return Roi(self.roi.y0, self.roi.y1, x_min - 1, x_max)
        return self.roi

    def y_max_for(self, freq: str) -> int:
        return int(self.y_max_search_freq.get(freq, self.y_max_search))

    def video_for(self, spec: str) -> Path:
        """Video of a frequency code ("0960", "1000d") or a path (relative to the config)."""
        spec = str(spec)
        if re.fullmatch(r"[0-9]{4}d?", spec):
            p = Path(video_path(self.video_pattern, spec))
        else:
            p = Path(spec)
        return p if p.is_absolute() else self.base_dir / p

    def wall_video(self) -> Path:
        if self.calib.wall_video:
            return self.video_for(self.calib.wall_video)
        if not self.runs:
            raise ValueError("[calibration] wall_video is empty and there are no runs")
        return self.runs[0].video

    def decay_video(self) -> Path:
        """``[calibration] decay_video``, or the only free-decay video next to the runs."""
        if self.calib.decay_video:
            return self.video_for(self.calib.decay_video)
        pattern = self.video_for("0000")                      # just to get folder and name parts
        stem = Path(self.video_pattern).name
        rx = re.compile(re.escape(stem).replace(re.escape("{freq}"), r"[0-9]{4}d") + "$", re.IGNORECASE)
        found = sorted(p for p in pattern.parent.glob("*") if rx.match(p.name))
        if len(found) == 1:
            return found[0]
        what = "none" if not found else ", ".join(p.name for p in found)
        raise ValueError(f"Set [calibration] decay_video: free-decay videos found next to the runs: {what}")


class ConfigError(ValueError):
    """Every problem of a configuration file at once (``errors``), not only the
    first one. A ValueError, so callers that catch ValueError still work; with
    one problem the message is that problem alone."""

    def __init__(self, errors: list[str]):
        self.errors = list(errors)
        if len(self.errors) == 1:
            super().__init__(self.errors[0])
        else:
            super().__init__(f"{len(self.errors)} problems:\n" + "\n".join(f"- {e}" for e in self.errors))


def load_config(path: str | Path) -> Config:
    """Reads and checks a configuration. Every problem found is reported at
    once (:class:`ConfigError`): a missing key, a value out of range, each bad
    run…, so a file can be fixed in one go."""
    path = Path(path)
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    d, legacy = normalize_legacy(raw)

    base = path.parent
    errors: list[str] = []

    def p(x):  # paths are relative to the config file ("configs/../results" -> "results")
        q = Path(portable_path(x))          # ~, and on macOS / Linux the \\ of a Windows-made file
        return Path(os.path.abspath(q if q.is_absolute() else (base / q)))

    def get(fn, default=None):
        """fn(), or ``default`` with its problem noted (checking goes on)."""
        try:
            return fn()
        except (ValueError, TypeError, AttributeError) as e:
            errors.append(str(e))
            return default

    def table(name: str) -> dict:
        t = d.get(name, {})
        if not isinstance(t, dict):
            errors.append(f"[{name}] must be a table (a [{name}] section)")
            return {}
        return t

    def need(t: dict, sec: str, key: str, default=None):
        if key not in t:
            errors.append(f"missing: [{sec}] {key}")
            return default
        return t[key]

    paths, roi, dots = table("paths"), table("roi"), table("roi_dots")
    det, tank, runs = table("detection"), table("tank"), table("runs")
    out, disp, cal = table("output"), table("display"), table("calibration")
    rd, proc, ana = table("reading"), table("processing"), table("analysis")

    def switch(key: str, default: bool) -> bool:
        v = ana.get(key, default)
        if not isinstance(v, bool):
            errors.append(f"[analysis] {key} must be true or false (got {str(v)[:20]!r})")
            return default
        return v

    analysis = {k: switch(k, k != "rotation") for k in ANALYSES}
    unknown = sorted(set(ana) - set(ANALYSES))
    if unknown:
        errors.append(f"[analysis] unknown: {', '.join(unknown)} (known: {', '.join(ANALYSES)})")
    if not any(analysis.values()):
        errors.append("[analysis]: switch on at least one of x_hat, y_hat, rotation")

    dd = cal.get("dots_distance_mm")
    calib = CalibrationParams(
        wall_video=str(cal.get("wall_video", "")),
        wall_frame=get(lambda: max(1, int(cal.get("wall_frame", 5))), 5),
        decay_video=str(cal.get("decay_video", "")),
        rest_start_s=get(lambda: float(cal.get("rest_start_s", 9999.0)), 9999.0),
        rest_frames=get(lambda: max(1, int(cal.get("rest_frames", 180))), 180),
        px_to_mm=get(lambda: float(cal.get("px_to_mm", CalibrationParams.px_to_mm)), CalibrationParams.px_to_mm),
        dots_distance_mm=get(lambda: None if dd is None or (isinstance(dd, float) and math.isnan(dd)) else float(dd)),
        scale_from=get(lambda: _choice(cal.get("scale_from", "walls"), SCALE_SOURCES, "[calibration] scale_from"),
                       "walls"),
        tank_center=get(lambda: _choice(cal.get("tank_center", "dots"), TANK_CENTERS, "[calibration] tank_center"),
                        "dots"),
    )
    if calib.scale_from == "dots" and not calib.dots_distance_mm:
        errors.append('[calibration] scale_from = "dots" needs dots_distance_mm (the real distance between the dots)')

    video = need(paths, "paths", "video", "")
    data = need(paths, "paths", "output_data", "")
    output_data = get(lambda: p(data), Path(os.path.abspath(base)))
    opt = lambda k: get(lambda: p(paths[k])) if paths.get(k) else None  # noqa: E731

    def window(t: dict, sec: str):
        v = [need(t, sec, k, 1) for k in ("y_min", "y_max", "x_min", "x_max")]
        return get(lambda: Roi.from_matlab(*v), Roi.from_matlab(1, 1, 1, 1))

    freqs = need(runs, "runs", "freq", [])
    ts, te = need(runs, "runs", "t_start", []), need(runs, "runs", "t_end", [])
    run_list: list[Run] = []
    pattern = get(lambda: portable_path(video), "")
    if not all(isinstance(x, list) for x in (freqs, ts, te)):
        errors.append("runs.freq, runs.t_start and runs.t_end must be lists")
    elif not (len(freqs) == len(ts) == len(te)):
        errors.append("runs.freq, runs.t_start and runs.t_end must have the same length")
    else:
        for f, a, b in zip(freqs, ts, te):           # every bad run is reported, not only the first
            r = get(lambda f=f, a=a, b=b: Run(*_run_values(f, a, b), p(video_path(pattern, str(f)))))
            if r is not None:
                run_list.append(r)
        seen: set = set()
        for r in run_list:
            if r.freq in seen:
                errors.append(f"runs.freq: the frequency {r.freq} is listed twice")
            seen.add(r.freq)

    det_freq = det.get("y_max_search_freq", {})
    x_freq = d.get("roi_x_freq", {})
    cfg = Config(
        name=d.get("name", path.stem),
        description=str(d.get("description", "")),
        analysis_x_hat=analysis["x_hat"],
        analysis_y_hat=analysis["y_hat"],
        analysis_rotation=analysis["rotation"],
        video_pattern=pattern,
        output_data=output_data,
        output_figures=get(lambda: p(paths.get("output_figures", data)), output_data),
        decay_calibration=opt("decay_calibration"),
        wall_offsets=opt("wall_offsets"),
        calibration=opt("calibration") or output_data / "calibration.json",
        calib=calib,
        base_dir=base,
        roi=window(roi, "roi"),
        roi_dots=window(dots, "roi_dots"),
        runs=run_list,
        tank_width_mm=tank.get("width_mm", 500.0),
        water_depth_mm=tank.get("water_depth_mm", 400.0),
        tank_breadth_mm=get(lambda: float(tank["breadth_mm"]) if tank.get("breadth_mm") else None),
        forcing_pct=get(lambda: float(tank["forcing_pct"]) if tank.get("forcing_pct") else None),
        filter_mode=get(lambda: _filter_mode(det.get("filter_mode", "V_drop")), "V_drop"),
        threshold=get(lambda: None if det.get("threshold") is None else float(det["threshold"])),
        liquid_rgb=get(lambda: _rgb(det.get("liquid_rgb"), "[detection] liquid_rgb")),
        air_rgb=get(lambda: _rgb(det.get("air_rgb"), "[detection] air_rgb")),
        search_window=det.get("search_window", 200),
        y_max_search=det.get("y_max_search", 808),
        y_max_search_freq=get(lambda: {str(k): int(v) for k, v in det_freq.items()}, {}),
        roi_x_freq=get(lambda: {str(k): tuple(v) for k, v in x_freq.items()}, {}),
        wall_margin_px=det.get("wall_margin_px", 2),
        crest_exclude_pct=get(lambda: _percent(det.get("crest_trough_exclude_pct", 1.0)), 1.0),
        y_ref_mode=get(lambda: _choice(det.get("y_ref_mode", "flat"), Y_REF_MODES, "[detection] y_ref_mode"), "flat"),
        temporal_check=get(lambda: _choice(det.get("temporal_check", "robust"), TEMPORAL_CHECKS,
                                           "[detection] temporal_check"), "robust"),
        dot_enhance=det.get("dot_enhance", False),
        dot_enhance_method=det.get("dot_enhance_method", "tophat"),
        read_mode=get(lambda: _choice(rd.get("mode", "seek"), READ_MODES, "[reading] mode"), "seek"),
        decoder=get(lambda: _choice(rd.get("decoder", "opencv"), DECODERS, "[reading] decoder"), "opencv"),
        prefetch=get(lambda: _count(rd.get("prefetch", 4), 0, 64, "[reading] prefetch"), 4),
        jobs=get(lambda: _jobs(proc.get("jobs", "auto")), "auto"),
        save_eta=out.get("save_eta", True),
        error_type=get(lambda: _error_type(out.get("error_type", "std")), "std"),
        amplitude_method=get(lambda: _choice(out.get("amplitude_method", "peaks"), AMPLITUDE_METHODS,
                                             "[output] amplitude_method"), "peaks"),
        save_figures=bool(out.get("save_figures", True)),
        figure_prefix=get(lambda: _file_part(out.get("figure_prefix", ""), "[output] figure_prefix"), ""),
        show_frames=bool(disp.get("show_frames", False)),
        display_step=get(lambda: max(1, int(disp.get("step", 1))), 1),
        legacy_keys=legacy,
    )
    if errors:
        raise ConfigError(errors)
    cfg.source = path.resolve()
    return cfg

def video_path(pattern: str, freq: str) -> str:
    """The video of ``freq``: ``{freq}`` of the pattern replaced. Plain text
    replacement (not ``str.format``), so other braces in a path are kept and
    nothing else of the pattern is interpreted."""
    return str(pattern).replace("{freq}", freq)


FREQ_CODE = re.compile(r"[0-9]{4}")     # 0900 = 0.900 (ASCII digits only: the code goes into file names)


def _run_values(f, a, b) -> tuple[str, float, float]:
    """(code, t_start, t_end) of one run, checked: a 4-digit code and two
    finite times, the end after the start."""
    f = str(f)
    if not FREQ_CODE.fullmatch(f):
        raise ValueError(f'runs.freq: {f[:20]!r} is not a 4-digit code in quotes (e.g. "0900" = 0.900)')
    out = []
    for v, what in ((a, "t_start"), (b, "t_end")):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
            raise ValueError(f"runs.{what} of {f}: {str(v)[:20]!r} is not a time in seconds (a number ≥ 0)")
        out.append(float(v))
    if out[1] <= out[0]:
        raise ValueError(f"runs: t_end of {f} ({out[1]:g} s) must be after t_start ({out[0]:g} s)")
    return f, out[0], out[1]


def _file_part(v, name: str) -> str:
    """Text that goes into file names: no path separator, no '..', no control character."""
    s = str(v)
    if s and (not re.fullmatch(r"[A-Za-z0-9_\-.()+ À-ÿ]{1,40}", s) or ".." in s):
        raise ValueError(f"{name}: {s[:40]!r} — use letters, digits, spaces and _ - . ( ) + only (max 40)")
    return s


def _choice(v, allowed, name: str) -> str:
    v = str(v).lower()
    if v not in allowed:
        raise ValueError(f"{name} must be one of {allowed} (got: {v!r})")
    return v


def _filter_mode(v) -> str:
    try:
        parse_mode(v)
    except ValueError as e:
        raise ValueError(f"[detection] {e}") from None
    return str(v)


def _count(v, lo: int, hi: int, name: str) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or int(v) != v or not lo <= v <= hi:
        raise ValueError(f"{name} must be a whole number from {lo} to {hi} (got {v!r})")
    return int(v)


def _jobs(v):
    """``[processing] jobs``: "auto" or a number of videos at the same time (1 = one after the other)."""
    if isinstance(v, str):
        if v.strip().lower() == "auto":
            return "auto"
        if v.strip().isdigit():                  # from the command line
            v = int(v.strip())
    return _count(v, 1, 256, "[processing] jobs (or \"auto\")")


def _percent(v) -> float:
    v = float(v)
    if not 0.0 <= v < 50.0:
        raise ValueError(f"[detection] crest_trough_exclude_pct must be between 0 and 50 (got {v:g})")
    return v


def _rgb(v, name: str):
    if v is None:
        return None
    if not (isinstance(v, (list, tuple)) and len(v) == 3 and all(isinstance(x, (int, float)) for x in v)):
        raise ValueError(f"{name} must be [R, G, B] (0–255), got {v!r}")
    return tuple(float(x) for x in v)


def _error_type(v: str) -> str:
    return _choice(v, ERROR_TYPES, "[output] error_type")
