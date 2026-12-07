"""Every response curve of a series saved as figures in one go (Home → *Export the figures…*).

The figures are drawn by the Results page itself (a page made for this and
never shown), with the style chosen in the dialog of *Save figure*
(:mod:`slosh.gui.figure_export`: size, font, format, LaTeX look), so they
are the same as one saved by hand from Results. Only the response curves
(× Ω) the results folder has are saved: X̂, Δφ, Ŷ, crests and troughs, wave
height, θ̂… — one file each, ``<series>_<curve>.<format>``.
"""

from __future__ import annotations

import re
from pathlib import Path

from .figure_export import ExportStyle
from .results_data import VIEWS

RESPONSE_VIEWS = [v for v in VIEWS if v.group == "response"]


def file_prefix(name: str) -> str:
    """'064_4000' -> '064_4000_' (characters a file name cannot have are replaced)."""
    s = re.sub(r"[^\w.\-]+", "_", str(name)).strip("_")
    return f"{s}_" if s else ""


def export_series_figures(results: Path, out_dir: Path, style: ExportStyle | None = None,
                          label: str | None = None) -> list[Path]:
    """Saves each response curve of the results folder ``results`` in ``out_dir``; returns the files."""
    from .results import ResultsPage
    style = style or ExportStyle()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = file_prefix(label or Path(results).parent.name)
    page = ResultsPage()
    saved: list[Path] = []
    try:
        page.add_folder(Path(results), label, quiet=True)
        for v in RESPONSE_VIEWS:
            if not any(s.has_view(v) for s in page.sets):
                continue
            page.select_view(v.key)
            saved.append(page.save_figure(out_dir / f"{prefix}{v.kind}.{style.fmt}", style))
    finally:
        page.deleteLater()
    return saved
