"""The laboratory at a glance: every test series, on the start page of Home (no Qt).

:func:`lab_overview` goes through the configurations the program knows (the
library, the recent ones, the examples) and, for each one whose videos or
results are there, builds the overview of :mod:`slosh.gui.series_data`. From
these it gathers:

- one card per series: name, depth, processed n / N, when it was last
  processed, its X̂ curve, how many things are pending, the next step;
- what to do in every series, each item with its series;
- the recent activity of all the series (processing histories, newest first);
- the X̂ curves of all the series, to compare the depths;
- the shortcuts of each series (:func:`shortcuts`): open it, show it in
  Results, process what is left or out of date, the summary of its last run,
  its history, export its figures, a new series from it, its results folder.

Two configurations that write to the same results folder are one series
(the first one met is kept: the recent ones come first). Only small files are
read; the main window runs it in a background thread.
"""

from __future__ import annotations

from ..i18n import tr, trn

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .series_data import Issue, SeriesOverview, codes_of, series_overview

MAX_TODO = 14
MAX_ACTIVITY = 10


@dataclass
class SeriesCard:
    name: str
    config: Path
    folder: Path | None              # the folder of its videos (None: not found)
    output: Path | None
    depth_mm: float | None = None
    done: int = 0
    total: int = 0
    last: str = ""                   # ISO time of the last processing ("" = never / unknown)
    overview: SeriesOverview | None = None
    error: str = ""                  # the configuration could not be read

    @property
    def pending(self) -> int:
        return len(self.overview.issues) if self.overview else 0

    @property
    def warnings(self) -> int:
        return sum(i.level == "warn" for i in self.overview.issues) if self.overview else 0


@dataclass
class LabOverview:
    series: list[SeriesCard] = field(default_factory=list)
    todo: list[tuple[SeriesCard, Issue]] = field(default_factory=list)
    more_todo: int = 0
    activity: list[tuple[SeriesCard, dict]] = field(default_factory=list)


def _videos(n: int) -> str:
    return "the video" if n == 1 else f"the {n} videos"


def shortcuts(c: SeriesCard, here: bool = False) -> list[tuple[str, str, str]]:
    """(key, text, tooltip) of what can be done from the card of a series (``here``: from its own
    overview, which already shows the folder, the pending items and the history)."""
    ov = c.overview
    has_out = c.output is not None and Path(c.output).is_dir()
    out: list[tuple[str, str, str]] = []
    if not here and c.folder is not None:
        out.append(("open", tr("Open the series"), str(c.folder)))
    if has_out and c.done:
        out.append(("results", tr("Show in Results"), tr("The response curves of {name} on the Results page").format(name=c.name)))
    if not here:
        left, old = codes_of(ov, "missing"), codes_of(ov, "outdated")
        if left:
            out.append(("process_left", trn(len(left), "Process the video left…", "Process the {n} videos left…"),
                        ", ".join(left)))
        if old:
            out.append(("process_outdated", trn(len(old), "Process the video out of date again…",
                                                 "Process the {n} videos out of date again…"),
                        tr("Processed with other settings than the configuration has now: ") + ", ".join(old)))
    if ov is not None and ov.history:
        out.append(("last_run", tr("Summary of the last run…"),
                    tr("The table of the end of the queue, again: the videos of the last run, their results "
                    "and warnings")))
    if not here and has_out and ov is not None and ov.history:
        out.append(("history", tr("Full history…"), tr("Every video processed in this results folder")))
    if has_out and ov is not None and ov.curves:
        out.append(("export", tr("Export the figures…"),
                    tr("Every response curve of the series (X̂, Δφ, Ŷ, crests…) in one go, with the style of "
                    "Save figure (size, font, format)")))
    if c.config is not None:
        out.append(("new_series", tr("New series from this one…"),
                    tr("A configuration for the videos of another folder with the settings of this series "
                    "(tank, ROIs, detection, reading…): only the depth and the runs change")))
    if has_out:
        out.append(("folder", tr("Open the results folder"), str(c.output)))
    return out


def _folder_of(cfg) -> Path | None:
    try:
        spec = cfg.runs[0].freq if cfg.runs else "0000"
        return cfg.video_for(spec).parent
    except (ValueError, IndexError, OSError):
        return None


def series_card(path: Path, override=None) -> SeriesCard:
    """The card of the configuration ``path`` (``override``: its results folder chosen in the
    interface, or None)."""
    from ..config import load_config
    from ..filenames import find_processed
    from .progress import experiment_progress
    from .scan import FolderSummary, list_folder, summarize
    path = Path(path)
    try:
        cfg = load_config(path)
        if override is not None:
            cfg.set_output_folder(override)
    except Exception as e:  # noqa: BLE001 — shown on the card
        return SeriesCard(path.stem, path, None, None, error=f"{type(e).__name__}: {e}")
    folder = _folder_of(cfg)
    out = Path(cfg.output_data)
    card = SeriesCard(cfg.name, path, folder if folder is not None and folder.is_dir() else None, out,
                      cfg.water_depth_mm, total=len(cfg.runs))
    card.done = sum(find_processed(out, r.freq) is not None for r in cfg.runs)
    if card.folder is not None:
        summary = summarize(card.folder, list_folder(card.folder))
    else:
        summary = FolderSummary(folder or path.parent)
    steps = experiment_progress(summary, path, cfg)
    card.overview = series_overview(summary, path, cfg, steps)
    if card.overview.history:
        card.last = card.overview.history[0].get("when", "")
    elif card.done:
        t = max((find_processed(out, r.freq).stat().st_mtime for r in cfg.runs
                 if find_processed(out, r.freq) is not None), default=None)
        card.last = datetime.fromtimestamp(t).isoformat(timespec="seconds") if t else ""
    return card


def lab_overview(config_paths, override=lambda p: None) -> LabOverview:
    """The series of ``config_paths`` that have their videos or results here."""
    lab = LabOverview()
    seen: set[str] = set()
    for p in config_paths:
        try:
            card = series_card(p, override(Path(p)))
        except Exception as e:  # noqa: BLE001 — one bad series never hides the others
            card = SeriesCard(Path(p).stem, Path(p), None, None, error=f"{type(e).__name__}: {e}")
        if card.error:
            continue
        key = str(Path(card.output).resolve()) if card.output else str(p)
        if key in seen:
            continue
        has_results = card.output is not None and card.output.is_dir() and card.done > 0
        if card.folder is None and not has_results:
            continue                    # neither its videos nor its results on this computer
        seen.add(key)
        lab.series.append(card)
    lab.series.sort(key=lambda c: (c.last or "", c.name), reverse=True)        # the last worked on first
    todo = [(c, i) for c in lab.series for i in c.overview.issues]
    todo.sort(key=lambda t: t[1].level != "warn")                              # warnings first (stable)
    lab.todo, lab.more_todo = todo[:MAX_TODO], max(0, len(todo) - MAX_TODO)
    act = [(c, e) for c in lab.series for e in c.overview.history]
    act.sort(key=lambda t: t[1].get("when", ""), reverse=True)
    lab.activity = act[:MAX_ACTIVITY]
    return lab


def when_text(iso: str, now: datetime | None = None) -> str:
    """'today 14:05', 'yesterday', '3 days ago', '2026-11-20'."""
    if not iso:
        return tr("never")
    try:
        t = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    now = now or datetime.now()
    days = (now.date() - t.date()).days
    if days <= 0:
        return tr("today {t:%H:%M}").format(t=t)
    if days == 1:
        return tr("yesterday")
    if days < 30:
        return tr("{days} days ago").format(days=days)
    return f"{t:%Y-%m-%d}"
