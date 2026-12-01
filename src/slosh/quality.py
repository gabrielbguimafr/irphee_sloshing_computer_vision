"""Quality of the processing of a video, frame by frame.

The pipeline gives every frame a few flags (what had to be rebuilt or was
lost in it). Counted over the video, they say whether its results can be
trusted: the interface warns while the video is processed (queue, Information
panel) and lists the warnings in the summary at the end of the queue.

Pure Python (no Qt, no NumPy needed), so it runs in the worker processes too.
"""

from __future__ import annotations

DOT_REBUILT = 1      # one dot was not found (or broke the rigidity gate): rebuilt from the other
POSITION_HELD = 2    # no dot at all: the tank position of the previous frame was kept
SURFACE_LOST = 4     # surface analysed but no CM in this frame (profile not found)
SURFACE_HELD = 8     # the temporal check kept the previous profile

# flag, key, threshold (% of the frames), what it means
CHECKS = (
    (DOT_REBUILT, "dot_rebuilt", 5.0, "a dot rebuilt from the other"),
    (POSITION_HELD, "position_held", 1.0, "no dot found (tank position held)"),
    (SURFACE_LOST, "surface_lost", 5.0, "surface lost (no CM)"),
    (SURFACE_HELD, "surface_held", 5.0, "previous profile kept (temporal check)"),
)
KEYS = tuple(c[1] for c in CHECKS)
MIN_FRAMES = 60      # no warning on fewer frames (the first ones say little)


def frame_flags(rebuilt: bool, held: bool, surface_lost: bool, surface_held: bool) -> int:
    return ((DOT_REBUILT if rebuilt else 0) | (POSITION_HELD if held else 0)
            | (SURFACE_LOST if surface_lost else 0) | (SURFACE_HELD if surface_held else 0))


class Quality:
    """Counts of the flags over the frames of one video."""

    def __init__(self):
        self.frames = 0
        self.counts = dict.fromkeys(KEYS, 0)

    def add(self, flags: int) -> None:
        self.frames += 1
        if flags:
            for bit, key, _t, _d in CHECKS:
                if flags & bit:
                    self.counts[key] += 1

    def as_dict(self) -> dict:
        return {"frames": self.frames, **self.counts}


def warnings_of(q: dict | None, min_frames: int = MIN_FRAMES) -> list[str]:
    """The checks above their threshold, e.g. 'a dot rebuilt from the other in 12.3 % of the
    frames'. Nothing before ``min_frames`` frames."""
    if not q:
        return []
    n = int(q.get("frames", 0))
    if n < max(1, min_frames):
        return []
    out = []
    for _bit, key, limit, what in CHECKS:
        pct = 100.0 * q.get(key, 0) / n
        if pct > limit:
            out.append(f"{what} in {pct:.1f} % of the frames (limit {limit:g} %)")
    return out
