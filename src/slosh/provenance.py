"""With which settings was each video processed? And which results are out of date now?

When a video is saved (:func:`slosh.pipeline.save_video_result`, the same
for the CLI, the interface and the parallel processes), :func:`record` goes
into its ``result_<f>.npz`` as ``provenance`` (a JSON text): every setting
that changes its results — ROIs, time window, tank, filter and detection,
decoder, tank centre, analyses, error bars, amplitude method, the
calibration file (its fingerprint) — and whether the run was limited to a
few frames (a quick test).

:func:`outdated` compares these records with the configuration as it is now:
a video processed with other settings is *out of date*, with the names of
what changed. Results saved before this record existed are simply not
judged. No Qt: used by the Processing page.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

import numpy as np

from .filenames import find_series
from .matlab_compat import round_half_away

# not settings: they say how the video was processed, not with what
META = ("frames", "limited", "slosh", "when")
# settings added later, recorded only when not at their default: a record without one was made
# with the default (results saved before the setting existed are not out of date because of it)
OPTIONAL = {"amplitude method": "peaks"}


def calibration_fingerprint(cfg) -> str | None:
    """Short hash of the calibration file (None when there is none)."""
    p = cfg.calibration
    if p is None or not Path(p).is_file():
        return None
    return hashlib.sha1(Path(p).read_bytes()).hexdigest()[:12]


def settings(cfg, freq: str, calibration: str | None | bool = False) -> dict:
    """The settings that change the results of video ``freq`` (JSON-plain values).
    ``calibration``: its fingerprint when already known (False: computed here)."""
    roi, rd = cfg.roi_for(freq), cfg.roi_dots
    run = next((r for r in cfg.runs if r.freq == freq), None)
    color = cfg.filter_mode.startswith("color_")
    s = {
        "surface ROI": [roi.y0 + 1, roi.y1, roi.x0 + 1, roi.x1],
        "dots ROI": [rd.y0 + 1, rd.y1, rd.x0 + 1, rd.x1],
        "time window": [run.t_start, run.t_end] if run is not None else None,
        "tank width": cfg.tank_width_mm,
        "water depth": cfg.water_depth_mm,
        "surface filter": cfg.filter_mode,
        "threshold": cfg.threshold,
        "filter colours": [list(cfg.liquid_rgb or []), list(cfg.air_rgb or [])] if color else None,
        "search window": cfg.search_window,
        "y_max_search": cfg.y_max_for(freq),
        "wall margin": cfg.wall_margin_px,
        "crest/trough exclusion": cfg.crest_exclude_pct,
        "still-water mode": cfg.y_ref_mode,
        "temporal check": cfg.temporal_check,
        "dot enhancement": [cfg.dot_enhance, cfg.dot_enhance_method if cfg.dot_enhance else None],
        "decoder": cfg.decoder,
        "tank centre": cfg.calib.tank_center,
        "analyses": list(cfg.analyses),
        "error bars": cfg.error_type,
        "calibration": calibration_fingerprint(cfg) if calibration is False else calibration,
    }
    if cfg.amplitude_method != OPTIONAL["amplitude method"]:
        s["amplitude method"] = cfg.amplitude_method
    return json.loads(json.dumps(s))                  # tuples -> lists, as read back


def record(cfg, r) -> dict:
    """What goes into the .npz of a processed video."""
    from . import __version__
    s = settings(cfg, r.freq)
    run = next((x for x in cfg.runs if x.freq == r.freq), None)
    limited = False
    if run is not None and r.fps:
        full_end = min(r.n_frames, round_half_away(run.t_end * r.fps))
        limited = r.frame_end < full_end
    s.update(frames=[int(r.frame_start), int(r.frame_end)], limited=bool(limited), slosh=__version__,
             when=datetime.now().isoformat(timespec="seconds"))
    return s


def stored(folder, freq: str) -> dict | None:
    """The record in ``result_<f>.npz`` (None: no file, or saved before the records existed)."""
    p = find_series(folder, "result", freq)
    if p is None:
        return None
    try:
        with np.load(p) as z:
            if "provenance" not in z.files:
                return None
            return json.loads(str(z["provenance"]))
    except Exception:  # noqa: BLE001 — an unreadable record is no record
        return None


def changes(old: dict, now: dict) -> list[str]:
    """What differs between a record and the settings of now ("surface ROI", "calibration"…)."""
    out = [k for k in now if k not in META and k not in OPTIONAL and k in old and old[k] != now[k]]
    out += [k for k in now if k not in META and k not in OPTIONAL and k not in old]
    out += [k for k, d in OPTIONAL.items() if old.get(k, d) != now.get(k, d)]
    if old.get("limited"):
        f = old.get("frames") or [0, -1]
        out.append(f"only {f[1] - f[0] + 1} frames (a quick test)")
    return out


def outdated(cfg, freqs) -> dict[str, list[str]]:
    """Videos (of ``freqs``) processed with other settings than ``cfg`` now: freq -> what changed."""
    fp = calibration_fingerprint(cfg)
    out = {}
    for f in freqs:
        old = stored(cfg.output_data, f)
        if old is None:
            continue
        diff = changes(old, settings(cfg, f, calibration=fp))
        if diff:
            out[f] = diff
    return out


def provenance_text(rec: dict) -> str:
    """For the .npz: one JSON text (np.savez stores it as a 0-d string array)."""
    return json.dumps(rec, ensure_ascii=False)
