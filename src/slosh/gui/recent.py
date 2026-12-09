"""The recent folders of the welcome card, with a summary of each (no Qt).

Under each folder: its videos, how many runs are processed, and when it was
last opened — e.g. ``18 videos + free decay · processed 18/18 · opened today
14:02``. The summary is written when Home shows the folder (and again when a
result is saved while it is shown), and read back when the welcome card is
drawn: the card never scans the folders, so it opens at once even with slow
or network drives. It says when it was read (tooltip), since results may be
saved later from another folder.
"""

from __future__ import annotations

from ..i18n import tr, trn

import json
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path


@dataclass
class FolderDigest:
    videos: int = 0               # frequency videos
    decays: int = 0               # free-decay videos
    done: int | None = None       # runs of the configuration with a result (None: no configuration)
    total: int | None = None      # runs of the configuration
    config: str = ""              # its file name
    opened: float | None = None   # last opened on Home (timestamp)
    checked: float | None = None  # when the counts were read

    @classmethod
    def from_dict(cls, d) -> FolderDigest:
        known = {k: d[k] for k in cls.__dataclass_fields__ if isinstance(d, dict) and k in d}
        try:
            return cls(**known)
        except TypeError:
            return cls()


def digest_of(summary, steps, cfg_path: Path | None, opened: float | None = None,
              now: float | None = None) -> FolderDigest:
    """From what Home just read: the scan summary and the progress steps."""
    done = total = None
    proc = next((s for s in steps if s.name == "Processing"), None)
    if cfg_path is not None and proc is not None and proc.text.startswith("Processed "):
        try:
            done, total = (int(x) for x in proc.text.split()[1].split("/"))
        except ValueError:
            done = total = None
    return FolderDigest(len(summary.videos_freq), len(summary.videos_decay), done, total,
                        cfg_path.name if cfg_path is not None else "", opened,
                        time.time() if now is None else now)


def when(ts: float | None, now: float | None = None) -> str:
    """``today 14:02``, ``yesterday 09:30``, ``3 days ago``, ``2026-10-02``."""
    if not ts:
        return ""
    now = time.time() if now is None else now
    t, n = datetime.fromtimestamp(ts), datetime.fromtimestamp(now)
    days = (n.date() - t.date()).days
    if days <= 0:
        return tr("today {t:%H:%M}").format(t=t)
    if days == 1:
        return tr("yesterday {t:%H:%M}").format(t=t)
    if days < 7:
        return tr("{days} days ago").format(days=days)
    return f"{t:%Y-%m-%d}"


def digest_text(d: FolderDigest | None, now: float | None = None) -> str:
    """The line under the folder."""
    if d is None:
        return tr("not opened with this version yet")
    parts = []
    nv = d.videos
    if nv or d.decays:
        parts.append(trn(nv, "1 video", "{n} videos") + (tr(" + free decay") if d.decays == 1 else
                                                         tr(" + {n} free decays").format(n=d.decays) if d.decays
                                                         else ""))
    else:
        parts.append(tr("no videos"))
    if d.total is not None:
        parts.append(tr("processed {done}/{total}").format(done=d.done, total=d.total) + (" ✓" if d.total and d.done == d.total else ""))
    elif nv:
        parts.append(tr("no configuration yet"))
    if d.opened:
        parts.append(tr("opened {when}").format(when=when(d.opened, now)))
    return "  ·  ".join(parts)


def digest_tip(path: str, d: FolderDigest | None, now: float | None = None) -> str:
    lines = [path]
    if d is not None:
        if d.config:
            lines.append(tr("Configuration: {config}").format(config=d.config))
        if d.checked:
            lines.append(tr("Read {when}: open the folder to read it again").format(when=when(d.checked, now)))
    return "\n".join(lines)


# ---------------------------------------------------------------- stored as JSON in the settings
def load_digests(text) -> dict[str, FolderDigest]:
    try:
        raw = json.loads(text) if text else {}
    except (TypeError, ValueError):
        return {}
    return {str(k): FolderDigest.from_dict(v) for k, v in raw.items()} if isinstance(raw, dict) else {}


def dump_digests(digests: dict[str, FolderDigest], keep: list[str]) -> str:
    """Only the folders still in the recent list are kept."""
    return json.dumps({k: asdict(v) for k, v in digests.items() if k in keep})
