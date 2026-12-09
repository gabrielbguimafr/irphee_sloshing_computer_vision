"""Export of a replay recording as a video file (or one frame as a PNG).

The recording of the session cache (:mod:`slosh.gui.replay`) is drawn again
frame by frame exactly as the animation shows it — the same
:func:`slosh.gui.live.paint_frame` — optionally with the caption and the
CM X / Y traces under it, and encoded with PyAV (H.264 in an ``.mp4``; MPEG-4
Part 2 when H.264 is not available or for ``.avi``).

The export file is written next to its final name and renamed at the end, so
a cancelled or failed export leaves nothing behind. The drawing uses Qt
widgets (the traces), so it runs in the UI thread; ``progress`` lets the
caller keep the window responsive and cancel.
"""

from __future__ import annotations

from ..i18n import tr

import math
import os
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPalette
from PySide6.QtWidgets import QApplication

from .live import TracePlot, frame_qimage, paint_frame

MAX_OUTPUT_FPS = 60.0           # faster playback skips frames instead of raising the frame rate
CAPTION_H = 26
TRACE_X = QColor(60, 140, 230)            # same colours as the Processing page
TRACE_Y = QColor(230, 130, 40)


@dataclass
class ExportOptions:
    first: int = 0               # first recorded frame (index in the recording)
    last: int = -1               # last one, inclusive (-1 = the last recorded)
    speed: float = 1.0           # 1 = real time of the video
    scale: float = 1.0           # size of the frame relative to the recorded image
    overlay: bool = True         # surface, walls, dots, CM drawn on top
    caption: bool = True         # text line under the frame
    traces: bool = True          # CM X / Y strip charts under the frame
    window_s: float = 10.0       # time span of the traces
    quality: int = 18            # H.264 CRF (lower = better, bigger)


def _even(x: float) -> int:
    return max(2, int(round(x / 2)) * 2)


def frame_step_and_fps(fps: float, speed: float) -> tuple[int, float]:
    """(every how many recorded frames one is written, output frame rate)."""
    rate = max(1e-3, (fps or 60.0) * speed)
    step = max(1, math.ceil(rate / MAX_OUTPUT_FPS - 1e-9))
    return step, rate / step


def frame_indices(count: int, opts: ExportOptions, fps: float) -> range:
    last = count - 1 if opts.last < 0 else min(opts.last, count - 1)
    first = max(0, min(opts.first, last))
    step, _ = frame_step_and_fps(fps, opts.speed)
    return range(first, last + 1, step) if count else range(0)


class FrameRenderer:
    """Draws recorded frames as they appear in the export."""

    def __init__(self, rec, opts: ExportOptions, image_size: tuple[int, int]):
        self.rec, self.opts = rec, opts
        iw, ih = image_size
        self.w = _even(iw * opts.scale)
        self.frame_h = int(round(ih * self.w / iw))
        self.trace_h = max(80, int(round(self.w * 0.18))) if opts.traces else 0
        self.h = _even(self.frame_h + (CAPTION_H if opts.caption else 0) + 2 * self.trace_h)
        self.palette = QApplication.palette()
        self.traces = []
        if opts.traces:
            for title, color in ((tr("CM X — horizontal (mm)"), TRACE_X), (tr("CM Y — vertical (mm)"), TRACE_Y)):
                tp = TracePlot(title, color, opts.window_s)
                tp.setAttribute(Qt.WA_DontShowOnScreen, True)
                tp.resize(self.w, self.trace_h)
                self.traces.append(tp)

    def render(self, i: int) -> QImage | None:
        f = self.rec.frame(i)
        if f is None:
            return None
        img = QImage(self.w, self.h, QImage.Format_RGB888)
        img.fill(self.palette.color(QPalette.Base))
        p = QPainter(img)
        paint_frame(p, QRectF(0, 0, self.w, self.frame_h), frame_qimage(f), f, self.opts.overlay)
        y = self.frame_h
        if self.opts.caption:
            p.fillRect(QRectF(0, y, self.w, CAPTION_H), self.palette.color(QPalette.Window))
            p.setPen(self.palette.color(QPalette.WindowText))
            text = f.get("caption", "")
            avail = self.w - 16
            font = QFont(p.font())
            font.setPixelSize(13)
            width = QFontMetricsF(font).horizontalAdvance(text)
            if width > avail:                        # smaller letters first, then "…" at the end
                font.setPixelSize(max(9, int(13 * avail / width)))
                text = QFontMetricsF(font).elidedText(text, Qt.ElideRight, avail)
            p.setFont(font)
            p.drawText(QRectF(8, y, avail, CAPTION_H), Qt.AlignVCenter | Qt.AlignLeft, text)
            y += CAPTION_H
        if self.traces:
            w = self.opts.window_s
            t, cx, cy = self.rec.cm_window(i, TracePlot.REPLAY_BEFORE * w, (1 - TracePlot.REPLAY_BEFORE) * w)
            tc = self.rec.t[i]
            for tp, v in zip(self.traces, (cx, cy)):
                tp.show_replay(t, v, tc)
                tp.render(p, QPoint(0, y))
                y += self.trace_h
        p.end()
        return img

    def close(self):
        for tp in self.traces:
            tp.deleteLater()
        self.traces = []


def qimage_to_rgb(img: QImage) -> np.ndarray:
    img = img.convertToFormat(QImage.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    a = np.frombuffer(img.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)
    return a[:, : 3 * w].reshape(h, w, 3).copy()


def _open_stream(container, rate: Fraction, w: int, h: int, crf: int, avi: bool):
    codecs = ["mpeg4"] if avi else ["libx264", "mpeg4"]
    last_err = None
    for c in codecs:
        try:
            s = container.add_stream(c, rate=rate)
        except Exception as e:                       # codec not in this FFmpeg build
            last_err = e
            continue
        s.width, s.height, s.pix_fmt = w, h, "yuv420p"
        if c == "libx264":
            s.options = {"crf": str(crf), "preset": "medium"}
        else:
            s.bit_rate = int(w * h * float(rate) * 0.25)
        return s
    raise RuntimeError(tr("no video encoder available ({last_err})").format(last_err=last_err))


def export_recording(rec, path: Path, opts: ExportOptions, progress=None) -> int:
    """Writes the frames of ``rec`` chosen by ``opts`` to ``path``.

    ``progress(done, total)`` is called after each frame; returning False
    cancels (nothing is left on disk). Returns the number of frames written.
    """
    import av

    path = Path(path)
    idx = frame_indices(rec.count, opts, rec.fps)
    if not len(idx):
        raise ValueError(tr("the recording has no frames in that range"))
    first = rec.frame(idx[0])
    if first is None:
        raise ValueError(tr("the recording was deleted"))
    h0, w0 = first["image"].shape[:2]
    renderer = FrameRenderer(rec, opts, (w0, h0))
    _, out_fps = frame_step_and_fps(rec.fps, opts.speed)
    rate = Fraction(out_fps).limit_denominator(1001)
    tmp = path.with_name(path.stem + ".part" + path.suffix)
    path.parent.mkdir(parents=True, exist_ok=True)
    container = av.open(str(tmp), "w")
    n = 0
    ok = False
    try:
        stream = _open_stream(container, rate, renderer.w, renderer.h, opts.quality,
                              path.suffix.lower() == ".avi")
        for j, i in enumerate(idx):
            img = renderer.render(i)
            if img is not None:
                frame = av.VideoFrame.from_ndarray(qimage_to_rgb(img), format="rgb24")
                for pkt in stream.encode(frame):
                    container.mux(pkt)
                n += 1
            if progress is not None and progress(j + 1, len(idx)) is False:
                return 0
        for pkt in stream.encode():
            container.mux(pkt)
        ok = n > 0
    finally:
        container.close()
        renderer.close()
        if ok:
            os.replace(tmp, path)
        else:
            try:
                tmp.unlink()
            except OSError:
                pass
    return n


def render_one(rec, i: int, opts: ExportOptions) -> QImage | None:
    """One frame as the export draws it (for "Save frame as PNG")."""
    f = rec.frame(i)
    if f is None:
        return None
    h, w = f["image"].shape[:2]
    r = FrameRenderer(rec, opts, (w, h))
    try:
        return r.render(i)
    finally:
        r.close()
