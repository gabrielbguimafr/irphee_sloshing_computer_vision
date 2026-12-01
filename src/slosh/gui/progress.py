"""Where an experiment folder stands in the workflow (no Qt).

The strip on Home: Configuration → Calibration → Processed n/N → Damping →
Duffing. Each step is read from what is on disk, never guessed:

- Configuration: the configuration whose videos are in the folder, complete
  enough to process (:func:`slosh.readiness.check`);
- Calibration: the slosh calibration of that configuration, checked against it
  (:func:`slosh.calibration.load_for_config`);
- Processed: runs of the configuration that have their CM series in the data
  folder;
- Damping: ``damping_decay.dat`` / ``damping_effective.dat`` saved, or a
  free-decay video processed / still to process;
- Duffing: ``duffing_fit.dat`` saved, or the response curve ready to fit.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..filenames import find_processed, find_response
from .scan import FolderSummary

DONE, PARTIAL, TODO, OFF = "done", "partial", "todo", "off"
MAX_LISTED = 12


@dataclass
class Step:
    name: str      # the step of the sidebar it leads to ("Configuration", "Processing"…)
    text: str      # shown on the strip
    state: str     # DONE | PARTIAL (something to finish) | TODO | OFF (not possible yet)
    tip: str = ""


def _listed(items: list[str]) -> str:
    return ", ".join(items[:MAX_LISTED]) + (" …" if len(items) > MAX_LISTED else "")


def experiment_progress(summary: FolderSummary, cfg_path: Path | None, cfg=None, error: str = "") -> list[Step]:
    """The five steps for the folder of ``summary``. ``cfg``: the configuration
    ``cfg_path`` already loaded (with the output folder chosen in the interface);
    ``error``: why it could not be loaded."""
    from .. import readiness

    folder = summary.folder.name
    probs = readiness.check(cfg, calibration=False) if cfg is not None else []
    # ---------------------------------------------------------------- configuration
    if cfg_path is None:
        conf = Step("Configuration", "Configuration", TODO,
                    f"No configuration uses the videos of {folder} yet.\n"
                    "Click: create one with the set-up guide.")
    elif cfg is None:
        conf = Step("Configuration", "Configuration: cannot be read", PARTIAL,
                    f"{cfg_path}\n{error}\nClick: open it on the Configuration page.")
    else:
        conf = (Step("Configuration", "Configuration: incomplete", PARTIAL,
                     f"{cfg_path.name}\n" + "\n".join(f"• {p.text}" for p in probs)
                     + "\nClick: complete it on the Configuration page.") if probs else
                Step("Configuration", "Configuration ✓", DONE,
                     f"{cfg_path.name}  ({cfg_path.parent})\n{len(cfg.runs)} run{'s' if len(cfg.runs) != 1 else ''}, "
                     f"results in {cfg.output_data}"))
    if cfg is None:
        need = "Needs a configuration first."
        return [conf,
                Step("Calibration", "Calibration", OFF, need),
                Step("Processing", "Processed", OFF, need),
                Step("Damping", "Damping", OFF, need),
                Step("Duffing", "Duffing", OFF, need)]

    # ---------------------------------------------------------------- calibration
    if any(p.step in ("tank", "rois") for p in probs):
        cal = Step("Calibration", "Calibration", OFF, "Possible once the tank size and the ROIs are set.")
    else:
        from ..calibration import load_for_config
        try:
            c = load_for_config(cfg, log=lambda *_: None)
            src = "" if str(c.source) == str(cfg.calibration) else f"\n{c.source}"
            cal = Step("Calibration", "Calibration ✓", DONE,
                       f"{cfg.calibration}{src}\npx_to_mm = {c.px_to_mm:.6f}")
        except FileNotFoundError as e:
            cal = Step("Calibration", "Calibration", TODO,
                       f"{e}\nClick: mark the walls and the dots on the Calibration page.")
        except Exception as e:  # noqa: BLE001 — e.g. made for other ROIs
            cal = Step("Calibration", "Calibration: redo", PARTIAL,
                       f"The calibration does not match this configuration:\n{type(e).__name__}: {e}\n"
                       "Click: calibrate again on the Calibration page.")

    # ---------------------------------------------------------------- processed
    data = Path(cfg.output_data)
    runs = [r.freq for r in cfg.runs]
    done = [f for f in runs if find_processed(data, f) is not None]       # cm_x, cm_y or angle
    missing = [f for f in runs if f not in done]
    outside = [v.freq for v in summary.videos_freq if v.freq and v.freq not in runs]
    n, total = len(done), len(runs)
    tip = [f"Results in {data}"]
    if missing:
        tip.append(f"Not processed yet: {_listed(missing)}")
    if outside:
        tip.append(f"{len(outside)} video{'s' if len(outside) != 1 else ''} of {folder} not in the configuration: "
                   f"{_listed(outside)}")
    tip.append("Click: the Processing page.")
    proc = Step("Processing", f"Processed {n}/{total}" + (" ✓" if total and n == total else ""),
                DONE if total and n == total else PARTIAL if n else TODO, "\n".join(tip))

    # ---------------------------------------------------------------- damping
    from ..damping import decay_codes
    saved = [p.name for p in (data / "damping_decay.dat", data / "damping_effective.dat") if p.is_file()]
    decays = decay_codes(data) if data.is_dir() else []
    if saved:
        damp = Step("Damping", "Damping ✓", DONE, f"Saved in {data}: {', '.join(saved)}")
    elif decays:
        damp = Step("Damping", "Damping: save the tables", PARTIAL,
                    f"Free-decay video processed ({', '.join(decays)}); Save tables on the Damping page writes "
                    "damping_decay.dat.")
    elif summary.videos_decay:
        k = len(summary.videos_decay)
        damp = Step("Damping", "Damping", TODO,
                    f"{k} free-decay video{'s' if k != 1 else ''} to process on the Damping page: "
                    + _listed([v.name for v in summary.videos_decay]))
    else:
        damp = Step("Damping", "Damping", OFF,
                    f"No free-decay video (<prefix>_<freq>d.mp4) in {folder}. The effective damping per "
                    "frequency needs processed videos.")

    # ---------------------------------------------------------------- duffing
    fit = data / "duffing_fit.dat"
    if fit.is_file():
        eps = _read_eps(fit)
        duff = Step("Duffing", "Duffing ✓", DONE,
                    f"{fit}" + (f"\nε = {eps[0]:.4g} ± {eps[1]:.2g} (95 %)" if eps else ""))
    elif find_response(data, "cm_x") is not None:
        duff = Step("Duffing", "Duffing", TODO, "The response curve is ready: fit ε on the Duffing page.")
    else:
        duff = Step("Duffing", "Duffing", OFF, "Needs the response curve (process the videos first).")
    return [conf, cal, proc, damp, duff]


@dataclass
class VideoStatus:
    """The *Config* and *Result* columns of Home for one video."""

    config: str              # "✓", "not in config", "—" (no configuration for the folder)
    config_state: str        # DONE | PARTIAL | OFF
    config_tip: str
    result: str              # date of the result, or "—"
    result_time: float | None
    result_tip: str


def video_status(entry, cfg_path: Path | None, cfg) -> VideoStatus | None:
    """Is the video ``entry`` (scan.Entry) in the configuration of its folder, and
    does it already have a result (its CM series in the data folder)? None for
    rows that are not videos of the series."""
    from datetime import datetime
    if entry.kind not in ("video_freq", "video_decay") or not entry.freq:
        return None
    decay = entry.kind == "video_decay"
    if cfg is None:
        why = (f"{cfg_path.name} cannot be read" if cfg_path is not None
               else "No configuration uses the videos of this folder yet")
        return VideoStatus("—", OFF, why, "—", None, "")
    if decay:
        conf = VideoStatus("✓", DONE, f"Free-decay video: processed on the Damping page with {cfg_path.name}",
                           "—", None, "")
    elif entry.freq in {r.freq for r in cfg.runs}:
        conf = VideoStatus("✓", DONE, f"A run of {cfg_path.name}", "—", None, "")
    else:
        conf = VideoStatus("not in config", PARTIAL,
                           f"{cfg_path.name} does not list {entry.freq}: Process adds it (the set-up guide asks "
                           "for its time window)", "—", None, "")
    data = Path(cfg.output_data)
    found = find_processed(data, entry.freq)
    if found is None:
        conf.result_tip = f"No result in {data}"
        return conf
    try:
        t = found.stat().st_mtime
    except OSError:
        return conf
    conf.result, conf.result_time = datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M"), t
    conf.result_tip = str(found)
    return conf


def _read_eps(path: Path) -> tuple[float, float] | None:
    """(ε, its 95 % half-interval) from ``duffing_fit.dat`` (None if unreadable)."""
    try:
        import numpy as np
        row = np.loadtxt(path, ndmin=2)[0]
        return float(row[0]), float(row[1])
    except (OSError, ValueError, IndexError):
        return None
