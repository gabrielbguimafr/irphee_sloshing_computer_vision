"""Where the compiled manual (PDF) is, so the interface can open it (no Qt).

The manual is written in LaTeX (``docs/manual/slosh_manual.tex``) and
compiled to ``slosh_manual.pdf`` next to it (``latexmk -pdf``). It is looked
for, in this order:

1. ``$SLOSH_MANUAL``: an explicit path to the PDF (e.g. a shared copy);
2. ``docs/manual/slosh_manual.pdf`` of the slosh folder, when the program runs
   from it (a clone or the unpacked zip);
3. ``slosh/docs/slosh_manual.pdf`` inside the installed package (copy the PDF
   to ``src/slosh/docs/`` before building a wheel; it is package data).

:func:`find_manual` returns the first that exists, or None (not compiled
yet); :func:`expected_locations` lists them for the message shown then.
"""

from __future__ import annotations

import os
from pathlib import Path

from .paths import source_root

MANUAL_PDF = "slosh_manual.pdf"
ENV_MANUAL = "SLOSH_MANUAL"


def expected_locations() -> list[Path]:
    """Every place the PDF is looked for, in order."""
    out: list[Path] = []
    env = os.environ.get(ENV_MANUAL, "").strip()
    if env:
        out.append(Path(env).expanduser())
    root = source_root()
    if root is not None:
        out.append(root / "docs" / "manual" / MANUAL_PDF)
    out.append(Path(__file__).resolve().parent / "docs" / MANUAL_PDF)
    return out


def find_manual() -> Path | None:
    """The compiled manual, or None when there is none yet."""
    for p in expected_locations():
        if p.is_file():
            return p
    return None


def manual_source() -> Path | None:
    """The LaTeX source of the manual (only in the slosh folder)."""
    root = source_root()
    tex = root / "docs" / "manual" / "slosh_manual.tex" if root is not None else None
    return tex if tex is not None and tex.is_file() else None
