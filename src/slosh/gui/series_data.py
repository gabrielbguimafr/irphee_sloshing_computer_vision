"""What the overview of a series shows on Home (no Qt: tested on its own).

:func:`series_overview` gathers, for the folder of a series and its
configuration, everything already known elsewhere in the program:

- the series: name, description, tank width, water depth, f₁, the Ω range
  and the number of runs, where the results go;
- the response curves (X̂, Δφ, Ŷ × Ω) from the response files, and ε of the
  Duffing fit when there is one;
- the next step: the first step of the progress strip not done, with a
  sentence that says what to do;
- the pending items, each with the action that solves it: videos not
  processed, out of date (slosh.provenance), failed or with quality warnings
  at their last run (slosh.runlog), videos the configuration does not list,
  names outside the pattern, the calibration in use suspect (slosh.calcheck,
  from the files), a configuration not complete;
- the last lines of the processing history.

Only small files are read (response files, the history, the record inside
each .npz), so it is quick enough to run whenever the folder changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .progress import DONE, OFF, PARTIAL, TODO, Step

N_HISTORY = 6


@dataclass
class Issue:
    level: str                  # "warn" | "info"
    text: str
    action: str                 # what the button does (see HomePage._series_action)
    button: str                 # its text
    codes: list[str] = field(default_factory=list)
    tip: str = ""
    kind: str = ""              # "missing" | "outdated" | "failed" | "warned" | "outside" | "misnamed" | …


@dataclass
class Curve:
    omega: np.ndarray
    y: np.ndarray
    err: np.ndarray | None


@dataclass
class SeriesOverview:
    title: str
    description: str = ""
    facts: list[tuple[str, str]] = field(default_factory=list)      # (text of a chip, tooltip)
    config: Path | None = None
    output: Path | None = None
    curves: dict[str, Curve] = field(default_factory=dict)          # "cm_x" | "phase" | "cm_y"
    epsilon: tuple[float, float] | None = None
    next_step: Step | None = None
    next_text: str = ""
    issues: list[Issue] = field(default_factory=list)
    history: list[dict] = field(default_factory=list)              # newest first
    processed: set = field(default_factory=set)                    # codes with a result


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'s' if n != 1 else ''}"


def _listed(codes: list[str], n: int = 8) -> str:
    return ", ".join(codes[:n]) + (" …" if len(codes) > n else "")


def _curve(folder: Path, kind: str) -> Curve | None:
    from ..filenames import find_response
    p = find_response(folder, kind)
    if p is None:
        return None
    try:
        a = np.loadtxt(p, ndmin=2)
    except (OSError, ValueError):
        return None
    if a.shape[0] == 0 or a.shape[1] < 2:
        return None
    a = a[np.argsort(a[:, 0], kind="stable")]
    return Curve(a[:, 0], a[:, 1], a[:, 2] if a.shape[1] > 2 else None)


NEXT = {
    "Configuration": ("Create the configuration", "Complete the configuration"),
    "Calibration": ("Calibrate the setup", "Calibrate again"),
    "Processing": ("Process the videos", "Process the {missing} videos left"),
    "Damping": ("Process the free-decay video", "Save the damping tables"),
    "Duffing": ("Fit the Duffing oscillator", "Fit the Duffing oscillator"),
}


def next_step(steps: list[Step], missing: int = 0) -> tuple[Step | None, str]:
    """The first step not done (and possible), with what to do — ("", None) when all is done."""
    for s in steps:
        if s.state in (TODO, PARTIAL):
            todo, partial = NEXT.get(s.name, (s.name, s.name))
            text = (partial if s.state == PARTIAL else todo).format(missing=missing)
            if s.name == "Processing" and missing == 1:
                text = "Process the video left"
            return s, text
    return None, ""


def series_overview(summary, cfg_path: Path | None, cfg, steps: list[Step], misnamed=()) -> SeriesOverview:
    """The overview of the folder of ``summary`` (scan.FolderSummary) with its configuration."""
    from ..filenames import find_processed
    if cfg is None:
        ov = SeriesOverview(title=summary.folder.name, config=cfg_path)
        nv = len(summary.videos_freq)
        if nv:
            om = summary.omegas
            ov.facts.append((f"{_plural(nv, 'frequency video')} · Ω {om[0]:.3f}–{om[-1]:.3f}", ""))
        ov.next_step, ov.next_text = next_step(steps)
        if cfg_path is None and nv:
            ov.issues.append(Issue("warn", f"No configuration uses the videos of {summary.folder.name} yet.",
                                   "configuration", "Create one…", kind="configuration"))
        return ov

    from ..physics import natural_frequency
    out = Path(cfg.output_data)
    ov = SeriesOverview(title=cfg.name, description=getattr(cfg, "description", "") or "", config=cfg_path, output=out)
    f1, _ = natural_frequency(cfg.tank_width_mm, cfg.water_depth_mm)
    runs = [r.freq for r in cfg.runs]
    oms = sorted(float(f) / 1000 for f in runs if f.isdigit())
    ov.facts = [
        (f"depth {cfg.water_depth_mm:g} mm", "Still-water depth ([tank] water_depth_mm)"),
        (f"tank {cfg.tank_width_mm:g} mm", "Inner width of the tank along the motion ([tank] width_mm)"),
        (f"f₁ = {f1:.3f} Hz", "Natural frequency of the first mode (linear theory, rectangular tank)"),
    ]
    if oms:
        ov.facts.append((f"{_plural(len(runs), 'run')} · Ω {oms[0]:.3f}–{oms[-1]:.3f}", ", ".join(runs)))
    if cfg_path is not None:
        ov.facts.append((Path(cfg_path).name, str(cfg_path)))

    for kind in ("cm_x", "phase", "cm_y"):
        c = _curve(out, kind)
        if c is not None:
            ov.curves[kind] = c
    fit = out / "duffing_fit.dat"
    if fit.is_file():
        try:
            row = np.loadtxt(fit, ndmin=2)[0]
            ov.epsilon = (float(row[0]), float(row[1]))
        except (OSError, ValueError, IndexError):
            pass

    # ---------------------------------------------------------------- pending items
    done = [f for f in runs if find_processed(out, f) is not None]
    missing = [f for f in runs if f not in done]
    ov.next_step, ov.next_text = next_step(steps, len(missing))
    conf = next((s for s in steps if s.name == "Configuration"), None)
    if conf is not None and conf.state == PARTIAL:
        ov.issues.append(Issue("warn", "The configuration is not complete.", "configuration", "Complete it…",
                               tip=conf.tip, kind="configuration"))
    cal = next((s for s in steps if s.name == "Calibration"), None)
    if cal is not None and cal.state in (TODO, PARTIAL):
        ov.issues.append(Issue("warn", cal.text if cal.state == PARTIAL else "No calibration yet.", "calibration",
                               "Calibrate…", tip=cal.tip, kind="calibration"))
    elif cal is not None and cal.state == DONE:
        try:
            from ..calcheck import check_calibration
            from ..calibration import load_for_config, read_calibration_file
            chk = check_calibration(cfg, load_for_config(cfg, log=lambda *_: None),
                                    read_calibration_file(cfg.calibration))
            if chk.status == "suspect":
                ov.issues.append(Issue("warn", f"Calibration suspect: {chk.warnings()[0]}", "calibration",
                                       "Check it…", tip="\n".join(chk.warnings()), kind="calibration"))
        except Exception:  # noqa: BLE001 — the strip already says what is wrong
            pass
    if missing and conf is not None and conf.state == DONE:
        ov.issues.append(Issue("info", f"{_plural(len(missing), 'video')} not processed yet: {_listed(missing)}",
                               "tick", "Process them…", missing, kind="missing"))
    try:
        from ..provenance import outdated
        old = outdated(cfg, done)
    except Exception:  # noqa: BLE001
        old = {}
    if old:
        what = sorted({k for v in old.values() for k in v})
        ov.issues.append(Issue("warn", f"{_plural(len(old), 'video')} processed with other settings "
                                       f"({', '.join(what[:3])}{' …' if len(what) > 3 else ''}): {_listed(sorted(old))}",
                               "tick", "Process them again…", sorted(old),
                               tip="\n".join(f"{f}: {', '.join(v)}" for f, v in sorted(old.items())),
                               kind="outdated"))

    from .. import runlog
    hist = runlog.read(out)
    last: dict[str, dict] = {}
    for e in hist:
        last[e.get("freq", "")] = e
    failed = sorted(f for f, e in last.items() if e.get("state") == "failed" and f in runs and f not in done)
    if failed:
        ov.issues.append(Issue("warn", f"{_plural(len(failed), 'video')} failed at the last run: {_listed(failed)}",
                               "tick", "Try again…", failed,
                               tip="\n".join(f"{f}: {last[f].get('error', '')}" for f in failed), kind="failed"))
    warned = sorted(f for f, e in last.items() if e.get("state") == "done" and e.get("warnings") and f in runs)
    if warned:
        ov.issues.append(Issue("info", f"{_plural(len(warned), 'video')} with quality warnings: {_listed(warned)}",
                               "history", "See the history…", warned,
                               tip="\n".join(f"{f}: {'; '.join(last[f]['warnings'])}" for f in warned),
                               kind="warned"))
    outside = sorted(v.freq for v in summary.videos_freq if v.freq and v.freq not in runs)
    if outside:
        ov.issues.append(Issue("info", f"{_plural(len(outside), 'video')} of the folder not in the configuration: "
                                       f"{_listed(outside)}", "add", "Add them…", outside, kind="outside"))
    if misnamed:
        ov.issues.append(Issue("warn", f"{_plural(len(misnamed), 'video')} with a name outside the pattern",
                               "rename", "Rename…", tip="\n".join(m.path.name for m in misnamed), kind="misnamed"))
    ov.history = list(reversed(hist))[:N_HISTORY]
    ov.processed = set(done)
    return ov


def codes_of(ov: SeriesOverview | None, kind: str) -> list[str]:
    """The videos of the pending item of ``kind`` ("missing", "outdated"…), [] when there is none."""
    if ov is None:
        return []
    return next((list(i.codes) for i in ov.issues if i.kind == kind), [])


def video_mark(ov: SeriesOverview | None, freq: str) -> tuple[str, str]:
    """(✓ | ⚠ | ○, why) of one video of the series, for the Videos tab of Home: ⚠ when an item to do
    names it (out of date, failed, quality warnings, not in the configuration), ✓ processed, ○ not yet."""
    if ov is None:
        return "", ""
    why = [i.text for i in ov.issues if freq in i.codes and "not processed yet" not in i.text]
    if why:
        return "⚠", "\n".join(why)
    if freq in ov.processed:
        return "✓", "processed"
    return "○", "not processed yet"


def history_line(e: dict) -> str:
    """'06/12 14:05 · gabri · 0960 ✓ X̂ 4.84 %' (or '✗ FileNotFoundError…')."""
    when = e.get("when", "")
    try:
        from datetime import datetime
        when = datetime.fromisoformat(when).strftime("%d/%m %H:%M")
    except (ValueError, TypeError):
        pass
    head = " · ".join(x for x in (when, e.get("user", ""), e.get("freq", "")) if x)
    if e.get("state") == "done":
        xh = (e.get("results") or {}).get("x_hat_pct")
        return f"{head}  ✓" + (f"  X̂ {xh:.2f} %" if xh is not None else "") + ("  ⚠" if e.get("warnings") else "")
    return f"{head}  ✗  {str(e.get('error', ''))[:80]}"


__all__ = ["SeriesOverview", "Issue", "Curve", "series_overview", "next_step", "history_line", "codes_of", "OFF"]
