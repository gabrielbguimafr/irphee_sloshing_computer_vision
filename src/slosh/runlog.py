"""History of the processing: who processed what, when, with which configuration and slosh.

For the reproducibility of a figure or a table of an article: every video
processed (or failed) adds one line to ``processing_history.jsonl`` in the
results folder (``output_data``), so the history travels with the data:

- when, who (user name of the computer) and on which computer;
- slosh and Python versions, and how (interface / command line);
- the video (path, size, date of the file) and the configuration file;
- the settings it was processed with (:mod:`slosh.provenance`) and the
  frames of the window;
- the results (X̂, Δφ, Ŷ, crests, θ̂ with their errors) or the error.

The exact configuration and calibration used are kept as copies named by
their fingerprint in ``history/`` next to it (``config_<hash>.toml``,
``calibration_<hash>.json``): a later change of the files does not lose what
was used for a result. Nothing is ever deleted from the history.

The CLI, the interface and the parallel processes all write here; a lock
file keeps two processes from writing the same line at once.
"""

from __future__ import annotations

import getpass
import hashlib
import json
import os
import platform
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

FILE = "processing_history.jsonl"
FOLDER = "history"
LOCK_TIMEOUT_S = 5.0
RESULT_KEYS = ("x_hat_pct", "err_x_hat_pct", "phase_deg", "err_phase_deg", "y_hat_pct", "err_y_hat_pct",
               "crest_pct", "err_crest_pct", "theta_hat_deg", "err_theta_hat_deg")


def _sha(path: Path) -> str | None:
    try:
        return hashlib.sha1(Path(path).read_bytes()).hexdigest()[:12]
    except OSError:
        return None


def _keep_copy(src: Path | None, folder: Path, prefix: str) -> str | None:
    """A copy of ``src`` in ``folder/history/`` named by its fingerprint; returns that name."""
    if src is None or not Path(src).is_file():
        return None
    h = _sha(src)
    if h is None:
        return None
    dst = folder / FOLDER / f"{prefix}_{h}{Path(src).suffix}"
    if not dst.exists():
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        except OSError:
            return None
    return dst.name


def _user() -> str:
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001 — no user name: still recorded
        return ""


def _how() -> str:
    # SLOSH_INTERFACE: set by the interface, inherited by its parallel processes
    return "interface" if os.environ.get("SLOSH_INTERFACE") or "PySide6.QtWidgets" in sys.modules else "command line"


def _video(cfg, freq: str) -> dict:
    try:
        v = cfg.video_for(freq)
        st = v.stat()
        return {"path": str(v), "size": st.st_size,
                "modified": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")}
    except (OSError, ValueError):
        return {"path": "", "size": None, "modified": None}


def _base(cfg, freq: str) -> dict:
    from . import __version__
    from .provenance import settings
    out = Path(cfg.output_data)
    src = getattr(cfg, "source", None)
    return {
        "when": datetime.now().isoformat(timespec="seconds"),
        "user": _user(), "computer": platform.node(), "how": _how(),
        "slosh": __version__, "python": platform.python_version(),
        "config_name": cfg.name, "config_file": str(src) if src else "",
        "config_copy": _keep_copy(src, out, "config"),
        "calibration_copy": _keep_copy(cfg.calibration, out, "calibration"),
        "freq": freq, "video": _video(cfg, freq),
        "settings": settings(cfg, freq),
    }


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def record_done(cfg, r) -> dict:
    """The line of a video processed and saved (called by :func:`slosh.pipeline.save_video_result`)."""
    e = _base(cfg, r.freq)
    e.update(state="done", frames=[int(r.frame_start), int(r.frame_end)], fps=_num(r.fps),
             time_s=_num((r.timings or {}).get("total_s")), analyses=list(r.analyses),
             results={k: _num(getattr(r, k, None)) for k in RESULT_KEYS})
    q = getattr(r, "quality", None)
    if q:
        from .quality import warnings_of
        e["quality"] = dict(q)
        e["warnings"] = warnings_of(q)
    append(cfg.output_data, e)
    return e


def record_failed(cfg, freq: str, error: BaseException | str) -> dict:
    """The line of a video that could not be processed (the error, no results)."""
    e = _base(cfg, freq)
    text = error if isinstance(error, str) else f"{type(error).__name__}: {error}"
    e.update(state="failed", error=text)
    append(cfg.output_data, e)
    return e


def append(folder, entry: dict) -> None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    lock = folder / (FILE + ".lock")
    t0 = time.monotonic()
    fd = None
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            if time.monotonic() - t0 > LOCK_TIMEOUT_S:        # a lock left by a crash: taken over
                try:
                    os.remove(lock)
                except OSError:
                    pass
                t0 = time.monotonic()
            time.sleep(0.02)
        except OSError:
            break                                             # read-only folder…: written without a lock
    try:
        with open(folder / FILE, "a", encoding="utf-8") as fh:
            fh.write(line)
    finally:
        if fd is not None:
            os.close(fd)
            try:
                os.remove(lock)
            except OSError:
                pass


def read(folder) -> list[dict]:
    """Every line of the history of ``folder`` (oldest first; unreadable lines left out)."""
    p = Path(folder) / FILE
    if not p.is_file():
        return []
    out = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def copy_path(folder, name: str | None) -> Path | None:
    """The kept copy (``config_<hash>.toml``…) of an entry, if it is still there."""
    if not name:
        return None
    p = Path(folder) / FOLDER / name
    return p if p.is_file() else None


def describe(e: dict) -> str:
    """One line for the CLI: '2026-12-02 14:05  gabri  0960  done  X̂ = 4.84 %  config 064_4000  slosh 0.1.0'."""
    res = e.get("results") or {}
    xh = res.get("x_hat_pct")
    what = (f"X̂ = {xh:.2f} %" if xh is not None else "") if e.get("state") == "done" else e.get("error", "")
    return "  ".join(str(x) for x in (e.get("when", "").replace("T", " "), e.get("user", ""), e.get("freq", ""),
                                      e.get("state", ""), what, f"config {e.get('config_name', '')}",
                                      f"slosh {e.get('slosh', '')}") if x)
