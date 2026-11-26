"""How much the image moves along a video: a quick guide to the time window of a run (no Qt).

At every key frame of the video (about one per second for camera files) the
key frame and the next two frames are decoded (a seek lands on a key frame,
so nothing else is decoded) and the mean absolute difference of consecutive
frames is taken, on the luma plane reduced 4×:

* inside the surface ROI — the liquid sloshing;
* inside the dots ROI — the tank (dots) moving with the motor.

Both are relative (grey levels per pixel and frame). The steady state is
where the liquid curve is flat after the start-up transient and before the
motor stops; after the stop the tank curve falls to ~0 while the liquid
decays. A 2.5-min 4K video takes about 10–30 s.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .config import Roi

SCALE = 4


@dataclass
class MotionProfile:
    t: np.ndarray = field(default_factory=lambda: np.zeros(0))        # s
    liquid: np.ndarray = field(default_factory=lambda: np.zeros(0))   # surface ROI
    tank: np.ndarray = field(default_factory=lambda: np.zeros(0))     # dots ROI
    duration: float = 0.0
    fps: float = 0.0


def _crop(img: np.ndarray, roi: Roi | None) -> np.ndarray:
    if roi is None:
        return img
    y0, y1 = roi.y0 // SCALE, max(roi.y0 // SCALE + 1, roi.y1 // SCALE)
    x0, x1 = roi.x0 // SCALE, max(roi.x0 // SCALE + 1, roi.x1 // SCALE)
    out = img[y0:y1, x0:x1]
    return out if out.size else img


def profile(video, roi: Roi | None = None, roi_dots: Roi | None = None, *, max_samples: int = 400,
            progress=None, stop=lambda: False) -> MotionProfile:
    """Motion inside ``roi`` (liquid) and ``roi_dots`` (tank) at the key frames of ``video``.

    ``progress(done, total)`` is called after each sample; ``stop()`` True ends early
    (the samples read so far are returned). ROIs in full-frame pixels (0-based, end
    exclusive, as :class:`slosh.config.Roi`); None = the whole frame.
    """
    from .video import _SUBSAMPLING, _import_av
    av = _import_av()
    c = av.open(str(Path(video)))
    try:
        s = c.streams.video[0]
        s.thread_type = "AUTO"
        tb = s.time_base
        start = s.start_time or 0
        rate = float(s.average_rate or s.guessed_rate or 30)
        keys = [pk.pts for pk in c.demux(s) if pk.is_keyframe and pk.pts is not None]
        dur = float(s.duration * tb) if s.duration else (float((max(keys) - start) * tb) if keys else 0.0)
        if len(keys) > max_samples:
            keys = keys[:: -(-len(keys) // max_samples)]
        rot = None
        t, liq, tank = [], [], []
        for n, k in enumerate(keys):
            if stop():
                break
            c.seek(k, stream=s, backward=True, any_frame=False)
            frames, t0 = [], None
            for f in c.decode(s):
                if rot is None:
                    rot = int(round((getattr(f, "rotation", 0) or 0) / 90.0)) % 4
                if f.format.name not in _SUBSAMPLING:
                    f = f.reformat(format="yuv420p")
                p = f.planes[0]
                y = np.frombuffer(p, np.uint8).reshape(-1, p.line_size)[:f.height, :f.width]
                if rot:
                    y = np.rot90(y, rot)
                frames.append(y[::SCALE, ::SCALE].astype(np.int16))
                if t0 is None:
                    t0 = float((f.pts - start) * tb) if f.pts is not None else float(f.time or 0)
                if len(frames) == 3:
                    break
            if len(frames) >= 2:
                d = [np.abs(b - a) for a, b in zip(frames, frames[1:])]
                t.append(t0)
                liq.append(float(np.mean([_crop(x, roi).mean() for x in d])))
                tank.append(float(np.mean([_crop(x, roi_dots).mean() for x in d])))
            if progress is not None:
                progress(n + 1, len(keys))
    finally:
        c.close()
    order = np.argsort(t)
    return MotionProfile(np.asarray(t)[order], np.asarray(liq)[order], np.asarray(tank)[order], dur, rate)
