"""Video reading.

Main difference from V12: MATLAB decodes EVERY frame from the start of the
file up to ``frame_final`` (VideoReader seeking was unreliable). Here the
``seek`` mode jumps straight to the first frame of the window — with windows
starting at 50–90 s this avoids decoding 3 000–5 400 4K frames for nothing.
The ``sequential`` mode exists for strict parity checks against MATLAB.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import cv2
import numpy as np

READ_MODES = ("seek", "sequential")


class VideoSource:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self.cap = cv2.VideoCapture(self.path)
        if not self.cap.isOpened():
            raise FileNotFoundError(f"Could not open the video: {self.path}")
        self.fps = float(self.cap.get(cv2.CAP_PROP_FPS))
        self.n_frames = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    def frames(self, k_start: int, k_end: int, mode: str = "seek") -> Iterator[tuple[int, np.ndarray]]:
        """Yields (k, frame_bgr) for k = k_start..k_end (1-based, as in MATLAB)."""
        if mode == "seek":
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, k_start - 1)
        else:
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            for _ in range(k_start - 1):
                if not self.cap.grab():
                    return
        for k in range(k_start, k_end + 1):
            ok, frame = self.cap.read()
            if not ok:
                return
            yield k, frame

    def close(self):
        self.cap.release()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
