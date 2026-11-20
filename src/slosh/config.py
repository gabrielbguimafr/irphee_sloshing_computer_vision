"""Experiment configuration (equivalent to BLOCKS 0–2 of V12).

Everything that MATLAB users edited at the top of the script lives in one TOML
file per test series (see ``configs/example_064_4000.toml``). ROIs in the TOML
use the SAME convention as MATLAB (1-based, inclusive pixels) so numbers can
be copied without conversion; the conversion to 0-based happens here, in
``Roi``.

Older config files written with Portuguese keys (``[caminhos]``,
``saida_dados``, ``[ensaios]``, ``t_inicio``…) are still accepted: they are
translated on load and listed in ``Config.legacy_keys`` so the command line
can suggest the new names.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

from .stats import ERROR_TYPES
from .video import READ_MODES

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
class Config:
    name: str
    video_pattern: str
    output_data: Path
    output_figures: Path
    decay_calibration: Path
    wall_offsets: Path
    roi: Roi
    roi_dots: Roi
    runs: list[Run]
    tank_width_mm: float = 500.0
    water_depth_mm: float = 400.0
    filter_mode: str = "V_drop"
    search_window: int = 200
    y_max_search: int = 808
    y_max_search_freq: dict[str, int] = field(default_factory=dict)
    roi_x_freq: dict[str, tuple[int, int]] = field(default_factory=dict)
    wall_margin_px: int = 2
    dot_enhance: bool = False
    dot_enhance_method: str = "tophat"
    read_mode: str = "seek"       # 'seek' (fast) or 'sequential' (strict parity with MATLAB)
    save_eta: bool = True
    error_type: str = "std"       # error bars: 'std' (spread) | 'sem' (standard error of the mean)
    save_figures: bool = True     # the 10 V12 figures (.png in output_figures)
    figure_prefix: str = ""       # goes into per-video figure names, e.g. cm_x_064_0960.png
    show_frames: bool = False     # frame-by-frame detection window (V12 MOSTRAR_FRAMES)
    display_step: int = 1         # draw 1 out of N frames (all frames are processed)
    legacy_keys: list[str] = field(default_factory=list)  # old names found in the file

    def roi_for(self, freq: str) -> Roi:
        if freq in self.roi_x_freq:
            x_min, x_max = self.roi_x_freq[freq]
            return Roi(self.roi.y0, self.roi.y1, x_min - 1, x_max)
        return self.roi

    def y_max_for(self, freq: str) -> int:
        return int(self.y_max_search_freq.get(freq, self.y_max_search))


def load_config(path: str | Path) -> Config:
    path = Path(path)
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    d, legacy = normalize_legacy(raw)

    base = path.parent

    def p(x):  # paths are relative to the config file
        q = Path(x)
        return q if q.is_absolute() else (base / q)

    paths = d["paths"]
    roi = d["roi"]
    dots = d["roi_dots"]
    det = d.get("detection", {})
    tank = d.get("tank", {})
    runs = d["runs"]
    out = d.get("output", {})
    disp = d.get("display", {})

    freqs = runs["freq"]
    ts, te = runs["t_start"], runs["t_end"]
    if not (len(freqs) == len(ts) == len(te)):
        raise ValueError("runs.freq, runs.t_start and runs.t_end must have the same length")
    pattern = paths["video"]
    run_list = [Run(f, float(a), float(b), p(pattern.format(freq=f))) for f, a, b in zip(freqs, ts, te)]

    return Config(
        name=d.get("name", path.stem),
        video_pattern=pattern,
        output_data=p(paths["output_data"]),
        output_figures=p(paths.get("output_figures", paths["output_data"])),
        decay_calibration=p(paths["decay_calibration"]),
        wall_offsets=p(paths["wall_offsets"]),
        roi=Roi.from_matlab(roi["y_min"], roi["y_max"], roi["x_min"], roi["x_max"]),
        roi_dots=Roi.from_matlab(dots["y_min"], dots["y_max"], dots["x_min"], dots["x_max"]),
        runs=run_list,
        tank_width_mm=tank.get("width_mm", 500.0),
        water_depth_mm=tank.get("water_depth_mm", 400.0),
        filter_mode=det.get("filter_mode", "V_drop"),
        search_window=det.get("search_window", 200),
        y_max_search=det.get("y_max_search", 808),
        y_max_search_freq={str(k): int(v) for k, v in det.get("y_max_search_freq", {}).items()},
        roi_x_freq={str(k): tuple(v) for k, v in d.get("roi_x_freq", {}).items()},
        wall_margin_px=det.get("wall_margin_px", 2),
        dot_enhance=det.get("dot_enhance", False),
        dot_enhance_method=det.get("dot_enhance_method", "tophat"),
        read_mode=_choice(d.get("reading", {}).get("mode", "seek"), READ_MODES, "[reading] mode"),
        save_eta=out.get("save_eta", True),
        error_type=_error_type(out.get("error_type", "std")),
        save_figures=bool(out.get("save_figures", True)),
        figure_prefix=str(out.get("figure_prefix", "")),
        show_frames=bool(disp.get("show_frames", False)),
        display_step=max(1, int(disp.get("step", 1))),
        legacy_keys=legacy,
    )


def _choice(v, allowed, name: str) -> str:
    v = str(v).lower()
    if v not in allowed:
        raise ValueError(f"{name} must be one of {allowed} (got: {v!r})")
    return v


def _error_type(v: str) -> str:
    return _choice(v, ERROR_TYPES, "[output] error_type")
