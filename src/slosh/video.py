"""Video reading.

Reading modes
-------------
Main difference from V12: MATLAB decodes EVERY frame from the start of the
file up to ``frame_final`` (VideoReader seeking was unreliable). Here the
``seek`` mode jumps straight to the first frame of the window — with windows
starting at 50–90 s this avoids decoding 3 000–5 400 4K frames for nothing.
The ``sequential`` mode exists for strict parity checks against MATLAB.

Decoders (YUV -> RGB)
---------------------
Cameras store YUV, not RGB. Turning it into RGB needs a colour matrix, and the
choice changes the colours the filters see:

``opencv``
    OpenCV/FFmpeg conversion. It always uses the BT.601 matrix, whatever the
    file says. The HEVC 4K videos of the IRPHE tests are tagged BT.709, so
    the colours are slightly off (up to ~25 levels on saturated amber).
``auto``
    Reads the matrix and the range (limited/full) from the file. For our
    videos this is BT.709 and it reproduces MATLAB ``VideoReader`` (Windows
    Media Foundation): ~95 % of the pixels identical, 99.7 % within 1 level.
``bt709`` / ``bt601``
    Forces a matrix (for files without, or with wrong, colour tags).

All decoders but ``opencv`` use PyAV (``pip install av``) and convert in
NumPy: chroma by pixel replication (what Media Foundation does), rounding to
the nearest level. Only the ``region`` passed to :class:`VideoSource` is
converted — the rest of the frame stays black — so converting the surface and
dot ROIs of a 4K frame costs a few ms.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Iterator

import cv2
import numpy as np

READ_MODES = ("seek", "sequential")
DECODERS = ("opencv", "auto", "bt709", "bt601")

# Kr, Kb of each matrix (ITU-R BT.709 / BT.601; BT.2020 for completeness).
MATRICES = {"bt709": (0.2126, 0.0722), "bt601": (0.299, 0.114), "bt2020": (0.2627, 0.0593)}
# FFmpeg AVColorSpace codes -> matrix name.
_AV_COLORSPACE = {1: "bt709", 5: "bt601", 6: "bt601", 9: "bt2020", 10: "bt2020"}


def decoder_info(decoder: str) -> str:
    return {
        "opencv": "OpenCV (BT.601 always)",
        "auto": "PyAV, matrix from the file",
        "bt709": "PyAV, BT.709 forced",
        "bt601": "PyAV, BT.601 forced",
    }.get(decoder, decoder)


def _check_decoder(decoder: str) -> str:
    d = str(decoder).lower()
    if d not in DECODERS:
        raise ValueError(f"invalid decoder {decoder!r}: use one of {DECODERS}")
    return d


@dataclass(frozen=True)
class Region:
    """Part of the frame to convert (0-based, exclusive end, display orientation)."""

    y0: int
    y1: int
    x0: int
    x1: int

    @classmethod
    def union(cls, *rois) -> "Region":
        rois = [r for r in rois if r is not None]
        return cls(min(r.y0 for r in rois), max(r.y1 for r in rois),
                   min(r.x0 for r in rois), max(r.x1 for r in rois))


class VideoSource:
    """Frames of a video file, in BGR (like ``cv2.VideoCapture.read``).

    ``decoder`` picks the YUV -> RGB conversion (see the module docstring).
    ``region`` (PyAV decoders only) limits the conversion to a rectangle; the
    pixels outside it are 0. Each frame is a new array.
    """

    def __init__(self, path: str | Path, decoder: str = "opencv", region=None, threads: int = 0):
        """``threads``: decoder threads (0 = the library decides, i.e. every core).
        With several videos processed at once each one gets a share of the cores."""
        self.path = str(path)
        self.decoder = _check_decoder(decoder)
        if self.decoder == "opencv":
            self._r = _OpenCvReader(self.path, threads)
        else:
            self._r = _AvReader(self.path, self.decoder, region, threads)
        self.fps, self.n_frames = self._r.fps, self._r.n_frames
        self.width, self.height = self._r.width, self._r.height
        self.matrix = self._r.matrix          # colour matrix actually used
        self.full_range = self._r.full_range
        self._prefetch: Prefetcher | None = None

    def frames(self, k_start: int, k_end: int, mode: str = "seek",
               prefetch: int = 0) -> Iterator[tuple[int, np.ndarray]]:
        """Yields (k, frame_bgr) for k = k_start..k_end (1-based, as in MATLAB).

        ``prefetch`` > 0: a thread decodes up to that many frames ahead while
        the caller analyses the current one (same frames, same order)."""
        it = self._r.frames(k_start, k_end, mode)
        if prefetch <= 0:
            return it
        self._stop_prefetch()
        self._prefetch = Prefetcher(it, prefetch)
        return iter(self._prefetch)

    def describe(self) -> str:
        rng = "full" if self.full_range else "limited"
        return f"{decoder_info(self.decoder)} — {self.matrix.upper()}, {rng} range"

    def _stop_prefetch(self):
        if self._prefetch is not None:
            self._prefetch.close()             # the reading thread must stop before the file closes
            self._prefetch = None

    def close(self):
        self._stop_prefetch()
        self._r.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


# =========================================================================
# reading ahead in a thread
# =========================================================================
class Prefetcher:
    """Runs a frame iterator in a thread, ``depth`` frames ahead of the consumer.

    Decoding (FFmpeg) and the NumPy/OpenCV work of the analysis release the
    GIL, so reading frame k+1 overlaps with analysing frame k. The frames come
    out unchanged and in order; an exception of the reader is raised in the
    consumer. ``close()`` (also when the consumer stops early) ends the thread.
    """

    _END = object()

    def __init__(self, it, depth: int = 4):
        import queue
        import threading
        self._q: queue.Queue = queue.Queue(maxsize=max(1, depth))
        self._stop = threading.Event()
        self._it = it
        self._t = threading.Thread(target=self._run, name="slosh-prefetch", daemon=True)
        self._t.start()

    def _put(self, item) -> bool:
        import queue
        while not self._stop.is_set():
            try:
                self._q.put(item, timeout=0.1)
                return True
            except queue.Full:
                continue
        return False

    def _run(self):
        try:
            for item in self._it:
                if not self._put(item):
                    return
            self._put(self._END)
        except BaseException as e:  # noqa: BLE001 — passed on to the consumer
            self._put(e)

    def __iter__(self):
        try:
            while True:
                item = self._q.get()
                if item is self._END:
                    return
                if isinstance(item, BaseException):
                    raise item
                yield item
        finally:
            self.close()

    def close(self):
        self._stop.set()
        while self._t.is_alive():
            try:                                  # unblock a reader waiting on a full queue
                self._q.get_nowait()
            except Exception:  # noqa: BLE001
                pass
            self._t.join(timeout=0.05)


# =========================================================================
# OpenCV
# =========================================================================
class _OpenCvReader:
    matrix, full_range = "bt601", False

    def __init__(self, path: str, threads: int = 0):
        params = []
        if threads > 0 and hasattr(cv2, "CAP_PROP_N_THREADS"):   # OpenCV >= 4.6, FFmpeg backend
            params = [cv2.CAP_PROP_N_THREADS, int(threads)]
        self.cap = cv2.VideoCapture(path, cv2.CAP_ANY, params) if params else cv2.VideoCapture(path)
        if not self.cap.isOpened():
            raise FileNotFoundError(f"Could not open the video: {path}")
        self.fps = float(self.cap.get(cv2.CAP_PROP_FPS))
        self.n_frames = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    def frames(self, k_start, k_end, mode):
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


# =========================================================================
# PyAV + own colour conversion
# =========================================================================
def _import_av():
    try:
        import av
    except ImportError as e:  # pragma: no cover - depends on the installation
        raise ImportError("The decoders 'auto', 'bt709' and 'bt601' need PyAV: pip install av  "
                          "(or use [reading] decoder = \"opencv\")") from e
    return av


class YuvToRgb:
    """YUV 4:2:0 / 4:2:2 / 4:4:4 (8-bit planes) -> RGB, with lookup tables."""

    def __init__(self, matrix: str = "bt709", full_range: bool = False):
        kr, kb = MATRICES[matrix]
        kg = 1.0 - kr - kb
        v = np.arange(256, dtype=np.float64)
        if full_range:
            yl, cl = v, v - 128.0
        else:
            yl, cl = (v - 16.0) * 255.0 / 219.0, (v - 128.0) * 255.0 / 224.0
        f32 = lambda a: a.astype(np.float32)  # noqa: E731
        self.ty = f32(yl)
        self.rv = f32(2 * (1 - kr) * cl)
        self.gu = f32(-2 * kb * (1 - kb) / kg * cl)
        self.gv = f32(-2 * kr * (1 - kr) / kg * cl)
        self.bu = f32(2 * (1 - kb) * cl)

    def __call__(self, y, u, v, sy: int, sx: int, oy: int = 0, ox: int = 0, out=None) -> np.ndarray:
        """``y`` full resolution; ``u``/``v`` subsampled by (sy, sx); (oy, ox) =
        offset of ``y``'s first pixel inside the first chroma sample. Returns
        BGR uint8 (written into ``out`` if given)."""
        h, w = y.shape
        Y = self.ty[y]

        def up(c):                       # pixel replication of a chroma contribution
            if sy > 1:
                c = np.repeat(c, sy, axis=0)
            if sx > 1:
                c = np.repeat(c, sx, axis=1)
            return c[oy : oy + h, ox : ox + w]

        if out is None:
            out = np.empty((h, w, 3), np.uint8)
        for ch, a in ((2, up(self.rv[v])), (1, up(self.gu[u] + self.gv[v])), (0, up(self.bu[u]))):
            t = Y + a
            np.rint(t, out=t)
            np.clip(t, 0, 255, out=t)
            out[..., ch] = t
        return out


_SUBSAMPLING = {"yuv420p": (2, 2), "yuvj420p": (2, 2), "yuv422p": (1, 2), "yuvj422p": (1, 2),
                "yuv444p": (1, 1), "yuvj444p": (1, 1)}


class _AvReader:
    def __init__(self, path: str, decoder: str, region, threads: int = 0):
        av = _import_av()
        try:
            self.c = av.open(path)
        except Exception as e:
            raise FileNotFoundError(f"Could not open the video: {path} ({e})") from e
        self.s = self.c.streams.video[0]
        self.s.thread_type = "AUTO"
        if threads > 0:
            self.s.codec_context.thread_count = int(threads)   # a share of the cores (parallel videos)
        cc = self.s.codec_context
        self.tb = self.s.time_base
        rate = self.s.average_rate or self.s.guessed_rate
        self.fps = float(rate)
        self._rate = Fraction(rate)
        self.n_frames = int(self.s.frames or 0)
        if not self.n_frames and self.s.duration:
            self.n_frames = int(round(float(self.s.duration * self.tb) * self.fps))
        self.start = self.s.start_time or 0

        first = self._first_frame()
        self.rot = int(round((getattr(first, "rotation", 0) or 0) / 90.0)) % 4
        self.width, self.height = (first.width, first.height) if self.rot % 2 == 0 else (first.height, first.width)
        self.full_range = int(getattr(cc, "color_range", 0) or 0) == 2 or first.format.name.startswith("yuvj")
        if decoder == "auto":
            cs = int(getattr(first, "colorspace", 0) or getattr(cc, "colorspace", 0) or 0)
            # untagged: the FFmpeg/Media Foundation convention (HD -> BT.709)
            self.matrix = _AV_COLORSPACE.get(cs, "bt709" if max(first.width, first.height) >= 720 else "bt601")
        else:
            self.matrix = decoder
        self.conv = YuvToRgb(self.matrix, self.full_range)
        self.region = region
        self._next = None                 # index (0-based) of the next decoded frame
        self._it = None

    # ---- decoding
    def _first_frame(self):
        self.c.seek(0, stream=self.s)
        f = next(self.c.decode(self.s))
        self.c.seek(0, stream=self.s)
        return f

    def _index(self, f) -> int:
        t = (f.pts - self.start) * self.tb if f.pts is not None else f.time
        return int(round(float(t * self._rate)))

    def _decode_from(self, idx: int, mode: str):
        """Iterator of decoded frames positioned so that the next one has index <= idx."""
        if mode == "seek" and idx > 0:
            ts = self.start + int(Fraction(idx) / self._rate / self.tb)
            self.c.seek(ts, stream=self.s, backward=True, any_frame=False)
            it = self.c.decode(self.s)
            f = next(it, None)
            if f is not None and self._index(f) <= idx:
                return f, it
        self.c.seek(0, stream=self.s)            # sequential, or a seek that landed too late
        it = self.c.decode(self.s)
        return next(it, None), it

    def frames(self, k_start, k_end, mode):
        f, it = self._decode_from(k_start - 1, mode)
        while f is not None:
            i = self._index(f)
            if i >= k_end:
                return
            if i >= k_start - 1:
                yield i + 1, self._to_bgr(f)
            f = next(it, None)

    # ---- colour conversion
    def _to_bgr(self, f) -> np.ndarray:
        name = f.format.name
        if name not in _SUBSAMPLING:          # 10-bit, NV12...: let FFmpeg reduce to 8-bit planar
            f = f.reformat(format="yuv444p" if "444" in name else "yuv420p")
            name = f.format.name
        sy, sx = _SUBSAMPLING[name]
        planes = []
        for j, p in enumerate(f.planes[:3]):
            h = f.height if j == 0 else -(-f.height // sy)
            w = f.width if j == 0 else -(-f.width // sx)
            a = np.frombuffer(p, np.uint8).reshape(-1, p.line_size)[:h, :w]
            planes.append(np.rot90(a, self.rot) if self.rot else a)
        if self.rot % 2:                       # rotated by 90°: subsampling axes swap
            sy, sx = sx, sy
        y, u, v = planes
        H, W = y.shape
        out = np.zeros((H, W, 3), np.uint8)
        r = self.region or Region(0, H, 0, W)
        y0, y1, x0, x1 = max(0, r.y0), min(H, r.y1), max(0, r.x0), min(W, r.x1)
        if y1 <= y0 or x1 <= x0:
            return out
        cy0, cx0 = y0 // sy, x0 // sx
        cy1, cx1 = -(-y1 // sy), -(-x1 // sx)
        self.conv(y[y0:y1, x0:x1], u[cy0:cy1, cx0:cx1], v[cy0:cy1, cx0:cx1], sy, sx,
                  y0 - cy0 * sy, x0 - cx0 * sx, out=out[y0:y1, x0:x1])
        return out

    def close(self):
        self.c.close()
