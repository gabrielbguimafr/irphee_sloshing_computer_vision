"""Replay of the animation: a temporary, per-session cache of the frames shown.

While a video is processed, every frame of the animation (the reduced ROI
image the interface draws) is written as a JPEG to a session folder in the
system temporary directory, and the detection drawn on top of it (profile,
walls, dots, CM, caption...) is kept as small arrays. The slider under the
animation reads them back, so any frame of the videos processed in this
session can be shown again, at any speed, without decoding the 4K video.

Nothing here is a result: the folder is deleted when the program closes, and
folders left by a program that crashed are deleted at the next start (a lock
file tells live sessions apart). ``MAX_CACHE_BYTES`` caps the disk use: the
oldest recordings are dropped first.

Sizes (IRPHE 4K, ROI 1201 × 1011 shown at half resolution): ~25 kB per
frame, ~40 MB per 1801-frame video. Writing costs ~3 ms per frame, in the
worker thread (~3 % of the processing time); reading one back ~7 ms. No Qt in
this module.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

import cv2
import numpy as np

CACHE_DIR_NAME = "slosh-replay-cache"
LOCK_NAME = "session.lock"
JPEG_QUALITY = 88
MAX_CACHE_BYTES = 6 * 1024**3          # 6 GB, then the oldest recordings are deleted
OVERLAY_SCALARS = ("scale", "liquid_alpha", "y_ref", "y_ref_slope", "y_max", "mid", "col_l", "col_r",
                   "wall_l", "wall_r", "rest_center", "tilt", "line_row", "angle_deg", "dots_line")


def cache_root() -> Path:
    return Path(tempfile.gettempdir()) / CACHE_DIR_NAME


# =========================================================================
# lock file: tells whether the session that owns a folder is still running
# =========================================================================
class _Lock:
    def __init__(self, path: Path):
        self.path = path
        self.fh = open(path, "a+b")                    # kept open for the whole session
        if sys.platform != "win32":
            import fcntl
            fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # (Windows: a file open in this process cannot be deleted by another one)

    def release(self):
        try:
            if sys.platform != "win32":
                import fcntl
                fcntl.flock(self.fh, fcntl.LOCK_UN)
            self.fh.close()
        except OSError:
            pass


def _is_abandoned(folder: Path) -> bool:
    """True when no running program owns ``folder`` (its lock is free)."""
    lock = folder / LOCK_NAME
    if not lock.exists():
        # being created right now, or a crash before the lock: only old ones
        return time.time() - folder.stat().st_mtime > 3600
    if sys.platform == "win32":
        try:                                           # fails while the owner keeps it open
            lock.unlink()
            return True
        except OSError:
            return False
    import fcntl
    try:
        with open(lock, "a+b") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fh, fcntl.LOCK_UN)
        return True
    except OSError:
        return False


def clean_abandoned(root: Path | None = None) -> int:
    """Deletes the session folders of programs that are no longer running."""
    root = root or cache_root()
    n = 0
    if not root.is_dir():
        return 0
    for d in root.iterdir():
        if d.is_dir() and d.name.startswith("session-"):
            try:
                if _is_abandoned(d):
                    shutil.rmtree(d, ignore_errors=True)
                    n += 1
            except OSError:
                pass
    return n


# =========================================================================
# one frame: JPEG + overlay data
# =========================================================================
def encode_frame(f: dict) -> tuple[bytes | None, dict]:
    """``f`` = a frame dict of the animation. Returns (JPEG bytes, overlay):
    what is stored per frame. Usable in any process."""
    ok, buf = cv2.imencode(".jpg", np.ascontiguousarray(f["image"][..., ::-1]),
                           [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    ov = {k: f[k] for k in OVERLAY_SCALARS if k in f}
    ov["profile"] = np.asarray(f["profile"], np.float16)   # drawn at reduced scale: 0.5 px is plenty
    ov["liquid_color"] = tuple(f["liquid_color"])
    ov["dots"] = list(f["dots"])
    ov["cm"] = tuple(f["cm"])
    ov["caption"] = f.get("caption", "")
    ov["k"] = int(f.get("k", 0))
    ov["fps"] = float(f.get("fps", 0.0) or 0.0)
    ov["cm_mm"] = tuple(float(v) for v in f.get("cm_mm", (np.nan, np.nan)))
    ov["tank_mm"] = float(f.get("tank_mm", np.nan))
    return (buf.tobytes() if ok else None), ov


# =========================================================================
# one recorded video
# =========================================================================
class Recording:
    """Frames of one processed video. Written by the worker thread, read by
    the UI thread: only frames ``< count`` are complete."""

    def __init__(self, folder: Path, label: str, fps: float = 60.0):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.label = label
        self.fps = fps
        self.k: list[int] = []                     # video frame number of each recorded frame
        self.t: list[float] = []                   # time (s) of each recorded frame
        self.cm_x: list[float] = []                # raw CM of each frame (mm), as in the live traces
        self.cm_y: list[float] = []
        self.tank: list[float] = []                # tank position of each frame (mm), as in the live trace
        self.angle: list[float] = []               # tank angle θ of each frame (deg; NaN: not measured)
        self.overlay: list[dict] = []              # small per-frame data (profile as float32)
        self.bytes = 0
        self.finished = False
        self.deleted = False
        self.created = time.time()
        self._lock = threading.Lock()

    @property
    def count(self) -> int:
        return len(self.k)

    def add(self, f: dict) -> None:
        """``f`` = the frame dict of the animation (image in RGB + overlay)."""
        if self.deleted:
            return
        data, ov = encode_frame(f)
        if data is None:
            return
        (self.folder / f"{self.count:06d}.jpg").write_bytes(data)
        self.register(ov, len(data))

    def register(self, ov: dict, nbytes: int) -> None:
        """Adds a frame whose JPEG is already in the folder as ``<count>.jpg``
        (written here by :meth:`add`, or by a child process in parallel mode)."""
        if self.deleted:
            return
        i = self.count
        k = int(ov.get("k", i))
        cx, cy = ov.get("cm_mm", (np.nan, np.nan))
        fps = float(ov.get("fps") or self.fps)
        with self._lock:
            if not self.k:
                self.fps = fps
            self.overlay.append(ov)
            self.bytes += nbytes + ov["profile"].nbytes
            self.t.append(k / fps)
            self.cm_x.append(float(cx))
            self.cm_y.append(float(cy))
            self.tank.append(float(ov.get("tank_mm", np.nan)))
            a = ov.get("angle_deg", np.nan)
            self.angle.append(float(a) if a is not None else np.nan)
            self.k.append(k)                       # last: the frame is now readable

    def frame(self, i: int) -> dict | None:
        """The frame dict (same keys as the live animation), or None."""
        if self.deleted or not 0 <= i < self.count:
            return None
        data = np.fromfile(self.folder / f"{i:06d}.jpg", np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if img is None:
            return None
        f = dict(self.overlay[i])
        f["image"] = np.ascontiguousarray(img[..., ::-1])
        f["profile"] = f["profile"].astype(float)
        f["k"] = self.k[i]
        return f

    def trace_window(self, i: int, before_s: float, after_s: float):
        """(t, cm_x, cm_y, tank) of the recorded frames within [t_i − before, t_i + after]."""
        n = self.count
        t = np.asarray(self.t[:n])
        if not n:
            return t, t, t, t
        tc = t[min(max(i, 0), n - 1)]
        a, b = np.searchsorted(t, [tc - before_s, tc + after_s], side="left")
        b = min(n, b + 1)
        return (t[a:b], np.asarray(self.cm_x[a:b]), np.asarray(self.cm_y[a:b]),
                np.asarray(self.tank[a:b], float))

    def angle_window(self, i: int, before_s: float, after_s: float):
        """(t, θ) of the recorded frames within [t_i − before, t_i + after]."""
        n = self.count
        t = np.asarray(self.t[:n])
        if not n:
            return t, t
        tc = t[min(max(i, 0), n - 1)]
        a, b = np.searchsorted(t, [tc - before_s, tc + after_s], side="left")
        b = min(n, b + 1)
        return t[a:b], np.asarray(self.angle[a:b], float)

    def cm_window(self, i: int, before_s: float, after_s: float):
        """(t, cm_x, cm_y) of the recorded frames within [t_i − before, t_i + after]."""
        return self.trace_window(i, before_s, after_s)[:3]

    def index_of_t(self, t: float) -> int:
        """Index of the recorded frame closest to time ``t`` (s)."""
        n = self.count
        if not n:
            return -1
        return int(np.argmin(np.abs(np.asarray(self.t[:n]) - t)))

    def index_of_k(self, k: int) -> int:
        """Index of the recorded frame closest to video frame ``k``."""
        if not self.k:
            return -1
        return int(np.argmin(np.abs(np.asarray(self.k) - k)))

    def delete(self) -> None:
        self.deleted = True
        shutil.rmtree(self.folder, ignore_errors=True)


# =========================================================================
# the session cache
# =========================================================================
class SessionCache:
    """All the recordings of this program run, in one temporary folder."""

    def __init__(self, root: Path | None = None, max_bytes: int = MAX_CACHE_BYTES):
        self.root = Path(root) if root else cache_root()
        self.max_bytes = max_bytes
        self.folder: Path | None = None         # created on the first recording
        self.recordings: list[Recording] = []
        self._lock: _Lock | None = None
        self._n = 0

    def _ensure_folder(self) -> Path:
        if self.folder is None:
            self.root.mkdir(parents=True, exist_ok=True)
            clean_abandoned(self.root)
            self.folder = Path(tempfile.mkdtemp(prefix=f"session-{os.getpid()}-", dir=self.root))
            self._lock = _Lock(self.folder / LOCK_NAME)
        return self.folder

    def new_recording(self, label: str, fps: float = 60.0) -> Recording:
        self._n += 1
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in label)[:40]
        rec = Recording(self._ensure_folder() / f"{self._n:03d}_{safe}", label, fps)
        self.recordings.append(rec)
        return rec

    @property
    def bytes(self) -> int:
        return sum(r.bytes for r in self.recordings if not r.deleted)

    def enforce_limit(self, keep: Recording | None = None) -> list[Recording]:
        """Deletes the oldest recordings (never ``keep``) until under the limit."""
        dropped = []
        for r in list(self.recordings):
            if self.bytes <= self.max_bytes:
                break
            if r is keep:
                continue
            r.delete()
            self.recordings.remove(r)
            dropped.append(r)
        return dropped

    def remove(self, rec: Recording) -> None:
        rec.delete()
        if rec in self.recordings:
            self.recordings.remove(rec)

    def clear(self) -> None:
        """Deletes every recording and the session folder (called on exit)."""
        for r in self.recordings:
            r.deleted = True
        self.recordings.clear()
        if self._lock is not None:
            self._lock.release()
            self._lock = None
        if self.folder is not None:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.folder = None
