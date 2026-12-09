"""Planning a series: the frequency to set on the shaker (hexapod) for each Ω = f / f₁ (no Qt).

Before the runs, the first sloshing mode of the tank gives f₁ (:func:`slosh.physics.natural_frequency`,
Bäuerlein & Avila 2021: ω₁² = (g π / L) tanh(π h / L), f₁ = ω₁ / 2π); each chosen Ω gives the
frequency f = Ω f₁, rounded to what the hexapod takes (4 decimals in Hz). The rounding moves Ω a
little: the Ω actually set is f_set / f₁.

The list of Ω is free, irregular, usually denser around the resonance. :func:`parse_omegas` reads
single values and MATLAB-style ranges ``start:step:end`` (end included), mixed:
``0.90:0.01:0.94  0.945:0.0025:0.96  0.97 0.98 1.00``.

The video of each run is named ``<prefix>_<code>.mp4`` with code = Ω × 1000 on 4 digits
(:mod:`slosh.filenames`): an Ω with more than 3 decimals cannot be told apart in the name.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .i18n import tr
from .physics import natural_frequency

FREQ_DECIMALS = 4              # what the hexapod takes, in Hz
MAX_RUNS = 2000                # a range with a step too small is a typo
_SEPARATORS = re.compile(r"[\s;]+")
_DECIMAL_COMMA = re.compile(r"^-?\d+,\d+$")     # 0,95 (one number with a decimal comma)


def _number(text: str) -> float:
    try:
        v = float(text)
    except ValueError:
        raise ValueError(tr("“{text}” is not a number").format(text=text)) from None
    if not math.isfinite(v):
        raise ValueError(tr("“{text}” is not a number").format(text=text))
    return v


def _range(token: str) -> list[float]:
    parts = token.split(":")
    if len(parts) != 3 or not all(parts):
        raise ValueError(tr("“{token}”: a range is start:step:end, e.g. 0.90:0.01:0.95").format(token=token))
    start, step, end = (_number(p) for p in parts)
    if step <= 0:
        raise ValueError(tr("“{token}”: the step must be positive").format(token=token))
    if end < start:
        raise ValueError(tr("“{token}”: the end is smaller than the start").format(token=token))
    n = int(math.floor((end - start) / step + 1e-9)) + 1
    if n > MAX_RUNS:
        raise ValueError(tr("“{token}”: {n} values, too many (step too small?)").format(token=token, n=n))
    # rounded so that 0.9 + 3 × 0.01 is 0.93 and not 0.9299999999
    digits = max(_decimals(parts[0]), _decimals(parts[1]), _decimals(parts[2]))
    return [round(start + k * step, digits + 2) for k in range(n)]


def _decimals(text: str) -> int:
    text = text.strip().lower()
    if "e" in text:
        return 10
    return len(text.split(".", 1)[1]) if "." in text else 0


def parse_omegas(text: str) -> list[float]:
    """Ω values of ``text``, sorted, each once. Values and ranges ``start:step:end`` separated by
    spaces, new lines, ``;`` or ``,`` (``0,95`` alone is read as 0.95). Raises ``ValueError``
    naming the piece that cannot be read."""
    values: list[float] = []
    for piece in _SEPARATORS.split(text.strip()):
        if not piece:
            continue
        tokens = [piece.replace(",", ".")] if _DECIMAL_COMMA.match(piece) else piece.split(",")
        for token in tokens:
            token = token.strip()
            if not token:
                continue
            vals = _range(token) if ":" in token else [_number(token)]
            for v in vals:
                if v <= 0:
                    raise ValueError(tr("“{token}”: Ω must be positive").format(token=token))
            values.extend(vals)
    out = sorted({round(v, 6) for v in values})
    if len(out) > MAX_RUNS:
        raise ValueError(tr("{n} values, too many").format(n=len(out)))
    return out


def format_omegas(omegas) -> str:
    """The Ω as a list one can read back with :func:`parse_omegas` (3 decimals at least)."""
    return " ".join(_fmt_omega(o) for o in omegas)


def _fmt_omega(o: float) -> str:
    s = f"{o:.6f}".rstrip("0")
    whole, dec = s.split(".")
    return f"{whole}.{dec.ljust(3, '0')}"


def omega_code(omega: float) -> str:
    """Code of the video name: Ω × 1000 on 4 digits (0.95 → ``0950``)."""
    return f"{int(math.floor(round(omega * 1000, 6) + 0.5)):04d}"      # half up: 0.9525 → 0953


@dataclass
class Run:
    omega: float               # Ω chosen
    f_exact: float             # Ω f₁ (Hz)
    f_set: float               # what to set on the hexapod (Hz, FREQ_DECIMALS)
    omega_set: float           # Ω actually set: f_set / f₁
    period: float              # 1 / f_set (s)
    code: str                  # Ω × 1000, 4 digits
    video: str                 # expected name of the video


@dataclass
class Plan:
    width_mm: float
    depth_mm: float
    f1: float                  # Hz
    omega1: float              # rad/s
    runs: list[Run] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def period1(self) -> float:
        return 1.0 / self.f1


def video_prefix(text: str) -> str:
    """``064_4000`` → ``064_4000_`` (the names are ``<prefix>_<code>.mp4``); empty stays empty."""
    text = text.strip()
    return text if not text or text.endswith("_") else text + "_"


def plan(width_mm: float, depth_mm: float, omegas, prefix: str = "", ext: str = ".mp4",
         decimals: int = FREQ_DECIMALS) -> Plan:
    """Frequency to set for each Ω, the Ω actually set and the expected name of each video."""
    if not (width_mm > 0 and depth_mm > 0):
        raise ValueError(tr("The tank width and the water depth must be positive"))
    f1, omega1 = natural_frequency(width_mm, depth_mm)
    p = Plan(width_mm, depth_mm, float(f1), float(omega1))
    prefix = video_prefix(prefix)
    by_code: dict[str, list[float]] = {}
    fine = []
    for o in omegas:
        f = o * p.f1
        f_set = round(f, decimals)
        code = omega_code(o)
        by_code.setdefault(code, []).append(o)
        if abs(o * 1000 - round(o * 1000)) > 1e-6:
            fine.append(o)
        p.runs.append(Run(o, f, f_set, f_set / p.f1, 1.0 / f_set if f_set > 0 else math.inf, code,
                          f"{prefix}{code}{ext}"))
    if fine:
        p.warnings.append(tr("The name of a video keeps Ω with 3 decimals (Ω × 1000): {list}").format(
            list=", ".join(f"{_fmt_omega(o)} → {omega_code(o)}" for o in fine[:6]) + (" …" if len(fine) > 6 else "")))
    same = {c: os_ for c, os_ in by_code.items() if len(os_) > 1}
    if same:
        p.warnings.append(tr("Several Ω give the same video name: {list}").format(
            list="; ".join(f"{c} ← {', '.join(_fmt_omega(o) for o in os_)}" for c, os_ in same.items())))
    return p


def table_text(p: Plan, sep: str = "\t", status: dict[str, str] | None = None) -> str:
    """The plan as text (Tab or ; separated), header first; point as decimal mark."""
    head = ["Omega", "f_hexapod_Hz", "T_s", "Omega_set", "video"] + (["state"] if status is not None else [])
    lines = [sep.join(head)]
    for r in p.runs:
        row = [_fmt_omega(r.omega), f"{r.f_set:.{FREQ_DECIMALS}f}", f"{r.period:.4f}", f"{r.omega_set:.4f}", r.video]
        if status is not None:
            row.append(status.get(r.code, ""))
        lines.append(sep.join(row))
    return "\n".join(lines) + "\n"


def frequencies_text(p: Plan) -> str:
    """Only the frequencies to set, one per line (to paste in the software of the hexapod)."""
    return "\n".join(f"{r.f_set:.{FREQ_DECIMALS}f}" for r in p.runs) + "\n"
