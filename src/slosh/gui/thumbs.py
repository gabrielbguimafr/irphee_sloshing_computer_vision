"""Small pictures of the videos (their first frame), for the *Videos* tab of Home (no Qt).

Decoding a frame of a 4K video takes a fraction of a second, so each picture
is made once and kept in a cache folder of the user (not in the experiment
folder): ``%LOCALAPPDATA%\\slosh\\thumbnails`` on Windows, ``~/.cache/slosh/
thumbnails`` elsewhere (``SLOSH_THUMBS`` to choose another). The name of a
picture comes from the path, size and date of the video, so a video replaced
by another gets a new picture. Nothing is written next to the videos.
"""

from __future__ import annotations

from ..i18n import tr

import hashlib
import os
import sys
from pathlib import Path

import numpy as np

WIDTH = 320
FRAME = 1


def cache_dir() -> Path:
    env = os.environ.get("SLOSH_THUMBS", "").strip()
    if env:
        return Path(env)
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "slosh" / "thumbnails"
    return Path.home() / ".cache" / "slosh" / "thumbnails"


def thumb_path(video: Path) -> Path | None:
    """Where the picture of ``video`` is (or will be) kept; None when the video is not there."""
    video = Path(video)
    try:
        st = video.stat()
    except OSError:
        return None
    key = f"{video.resolve()}|{st.st_size}|{int(st.st_mtime)}|{WIDTH}"
    return cache_dir() / (hashlib.sha1(key.encode("utf-8")).hexdigest()[:20] + ".png")


def cached(video: Path) -> Path | None:
    p = thumb_path(video)
    return p if p is not None and p.is_file() else None


def make_thumb(video: Path, decoder: str = "opencv", width: int = WIDTH) -> Path:
    """The picture of ``video`` (made now if it is not in the cache). Raises when the video cannot be read."""
    import cv2

    from ..video import VideoSource
    out = thumb_path(video)
    if out is None:
        raise FileNotFoundError(tr("{video} not found").format(video=video))
    if out.is_file():
        return out
    with VideoSource(Path(video), decoder) as vs:
        got = next(vs.frames(FRAME, FRAME), None)
    if got is None:
        raise ValueError(tr("{name}: no frame").format(name=Path(video).name))
    bgr = np.asarray(got[1])
    h, w = bgr.shape[:2]
    small = cv2.resize(bgr, (width, max(1, round(h * width / w))), interpolation=cv2.INTER_AREA)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.png")
    if not cv2.imwrite(str(tmp), small):
        raise OSError(tr("could not write {tmp}").format(tmp=tmp))
    os.replace(tmp, out)
    return out
