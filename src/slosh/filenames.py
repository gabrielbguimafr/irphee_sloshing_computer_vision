"""Output file names, and their legacy (MATLAB V12) equivalents.

slosh writes English names. Every reader (plots, analysis tools, GUI) also
accepts the legacy names written by the MATLAB code (``dados_*.dat``), so old
result folders keep working. This module is the single source of truth for
both.

Per-video files carry the frequency code (Ω×1000, 4 digits, e.g. ``0960``;
a trailing ``d`` marks a free-decay video, e.g. ``1000d``).
"""

from __future__ import annotations

import re
from pathlib import Path

# kind -> (current name, legacy MATLAB name); "{f}" is the frequency code
SERIES = {
    "cm_x": ("cm_x_{f}.dat", "dados_movimento_cm_{f}.dat"),
    "cm_y": ("cm_y_{f}.dat", "dados_movimento_cm_y_{f}.dat"),
    "tank": ("tank_{f}.dat", "dados_movimento_tanque_{f}.dat"),
    "amp_left_right": ("amp_left_right_{f}.dat", "dados_amp_lr_{f}.dat"),
    "crests_troughs": ("crests_troughs_{f}.dat", "dados_cristas_vales_{f}.dat"),
    "eta": ("eta_profile_{f}.dat", "dados_eta_perfil_{f}.dat"),
    "angle": ("angle_{f}.dat",),                  # tank angle θ(t) (rotation analysis; no MATLAB name)
    "result": ("result_{f}.npz", "resultado_{f}.npz"),
}

RESPONSE = {
    "cm_x": ("response_cm_x.dat", "dados_cm_total_percent.dat"),
    "cm_y": ("response_cm_y.dat", "dados_cm_y_total_percent.dat"),
    "surface": ("response_surface.dat", "dados_superficie_percent.dat"),
    "phase": ("response_phase.dat", "dados_fase.dat"),
    "crest_trough_mm": ("response_crest_trough_mm.dat", "dados_media_maior_menor.dat"),
    "wave_height": ("response_wave_height.dat", "dados_media_altura.dat"),
    "mean_abs_cm_x": ("response_mean_abs_cm_x.dat", "dados_media_deslocamento_cm.dat"),
    "mean_abs_cm_y": ("response_mean_abs_cm_y.dat", "dados_media_deslocamento_cm_y.dat"),
    "angle": ("response_angle.dat",),             # θ̂ of the tank (rotation analysis)
    "phase_angle": ("response_phase_angle.dat",),  # phase lag of the CM relative to θ
}

# a video is "processed" when one of these series exists (which ones depends on
# the analyses of the configuration: X̂ → cm_x, Ŷ → cm_y, rotation → angle)
PROCESSED_KINDS = ("cm_x", "cm_y", "angle")

_FREQ = r"(?P<f>\d{4}d?)"


def _pattern(template: str) -> re.Pattern:
    stem, ext = template.split("{f}")
    return re.compile(re.escape(stem) + _FREQ + re.escape(ext) + r"$", re.IGNORECASE)


_SERIES_RE = [(kind, _pattern(t)) for kind, pair in SERIES.items() for t in pair]
_RESPONSE_NAMES = {n.lower(): kind for kind, pair in RESPONSE.items() for n in pair}


def series_name(kind: str, freq: str) -> str:
    """Current file name of a per-video series, e.g. ``series_name("cm_x", "0960")``."""
    return SERIES[kind][0].format(f=freq)


def response_name(kind: str) -> str:
    """Current file name of a response-curve file, e.g. ``response_name("phase")``."""
    return RESPONSE[kind][0]


def find_series(folder, kind: str, freq: str) -> Path | None:
    """Existing per-video file in ``folder`` (current name first, then legacy)."""
    for template in SERIES[kind]:
        p = Path(folder) / template.format(f=freq)
        if p.is_file():
            return p
    return None


def find_response(folder, kind: str) -> Path | None:
    """Existing response-curve file in ``folder`` (current name first, then legacy)."""
    for name in RESPONSE[kind]:
        p = Path(folder) / name
        if p.is_file():
            return p
    return None


def series_freqs(folder, kind: str = "cm_x", include_decay: bool = False) -> list[str]:
    """Frequency codes that have a ``kind`` series in ``folder`` (current or legacy name)."""
    found = set()
    for k, rx in _SERIES_RE:
        if k != kind:
            continue
        for p in Path(folder).iterdir():
            m = rx.match(p.name)
            if m and (include_decay or not m.group("f").endswith("d")):
                found.add(m.group("f"))
    return sorted(found)


def find_processed(folder, freq: str) -> Path | None:
    """The series that shows a video was processed (cm_x, else cm_y, else angle)."""
    for kind in PROCESSED_KINDS:
        p = find_series(folder, kind, freq)
        if p is not None:
            return p
    return None


def processed_freqs(folder, include_decay: bool = False) -> list[str]:
    """Frequency codes processed in ``folder`` (any of :data:`PROCESSED_KINDS`)."""
    return sorted(set().union(*(series_freqs(folder, k, include_decay) for k in PROCESSED_KINDS)))


def classify_name(name: str) -> tuple[str, str, str | None] | None:
    """``("series", kind, freq)``, ``("response", kind, None)`` or ``None``.

    Recognises both current and legacy names.
    """
    kind = _RESPONSE_NAMES.get(name.lower())
    if kind:
        return "response", kind, None
    for k, rx in _SERIES_RE:
        m = rx.match(name)
        if m:
            return "series", k, m.group("f")
    return None
