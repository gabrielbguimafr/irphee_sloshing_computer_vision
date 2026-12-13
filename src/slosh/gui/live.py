"""Live widgets of the Processing page: frame animation and CM traces.

Both draw with QPainter (no Matplotlib) so they keep up with the processing
and follow the light/dark theme.
"""

from __future__ import annotations

from ..i18n import tr

from collections import deque

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

# same colours as the MATLAB / Matplotlib display (slosh.viewer)
WALL_BLUE = QColor(80, 180, 255)
CYAN = QColor(0, 220, 220)
ORANGE = QColor(255, 128, 0)
GREEN = QColor(0, 255, 0)
GREY = QColor(128, 128, 128)
ROI_MID = QColor(0, 0, 0, 80)   # centre of the ROI: faint dark grey, so it is not taken for the tank centre
MAGENTA = QColor(230, 0, 230)   # tank centre at rest: saturated, visible on the amber liquid
RED = QColor(255, 0, 0)
CM_BLUE = QColor(30, 90, 255)


class FrameView(QWidget):
    """Shows the last frame sent by the worker, with the detection drawn on top
    (same elements as V12's MOSTRAR_FRAMES, see ``slosh.viewer``)."""

    double_clicked = Signal()
    step_requested = Signal(int)     # ← / → (×10 with Shift): replay one frame back / forward

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(240, 160)
        self.setFocusPolicy(Qt.ClickFocus)
        self._img: QImage | None = None
        self._f: dict | None = None
        self.placeholder = tr("The animation appears here while a video is processed.")

    def set_placeholder(self, text: str, clear: bool = True):
        self.placeholder = text
        if clear:
            self._img, self._f = None, None
        self.update()

    def set_frame(self, f: dict):
        self._img = frame_qimage(f)
        self._f = f
        self.update()

    def has_frame(self) -> bool:
        return self._img is not None

    def keyPressEvent(self, ev):  # noqa: N802 (Qt API)
        step = {Qt.Key_Left: -1, Qt.Key_Right: 1}.get(ev.key())
        if step is None:
            return super().keyPressEvent(ev)
        self.step_requested.emit(step * (10 if ev.modifiers() & Qt.ShiftModifier else 1))

    def mouseDoubleClickEvent(self, ev):  # noqa: N802 (Qt API)
        self.double_clicked.emit()
        super().mouseDoubleClickEvent(ev)

    # ------------------------------------------------------------------ paint
    def paintEvent(self, _ev):  # noqa: N802 (Qt API)
        p = QPainter(self)
        pal = self.palette()
        p.fillRect(self.rect(), pal.color(QPalette.Base))
        if self._img is None:
            p.setPen(pal.color(QPalette.PlaceholderText))
            p.drawText(self.rect().adjusted(20, 20, -20, -20), Qt.AlignCenter | Qt.TextWordWrap, self.placeholder)
            return
        paint_frame(p, self._frame_area(), self._img, self._f)

    def _frame_area(self) -> QRectF:
        """Where the frame is fitted (the widget; a zoomed view returns a larger area)."""
        return QRectF(self.rect())


def frame_qimage(f: dict) -> QImage:
    a = np.ascontiguousarray(f["image"])
    h, w = a.shape[:2]
    # .copy(): the QImage must own its pixels (the array is released afterwards)
    return QImage(a.data, w, h, 3 * w, QImage.Format_RGB888).copy()


def paint_frame(p: QPainter, area: QRectF, img: QImage, f: dict, overlay: bool = True) -> None:
    """Draws the frame ``img`` and its detection ``f`` fitted (aspect kept) in
    ``area``. Shared by the animation and the replay export."""
    iw, ih = img.width(), img.height()
    s = min(area.width() / iw, area.height() / ih)
    ox, oy = area.left() + (area.width() - iw * s) / 2, area.top() + (area.height() - ih * s) / 2
    target = QRectF(ox, oy, iw * s, ih * s)
    p.save()
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.drawImage(target, img)
    if overlay:
        _paint_overlay(p, target, ox, oy, s, iw, f)
    p.restore()


def _paint_overlay(p, target, ox, oy, s, iw, f):
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setClipRect(target)

    # coordinates arrive in ROI pixels; the image may be reduced ("scale")
    k = s * f.get("scale", 1.0)
    X = lambda x: ox + (x + 0.5) * k   # noqa: E731 — pixel centre -> widget
    Y = lambda y: oy + (y + 0.5) * k   # noqa: E731
    prof = f["profile"]

    # liquid painted in a translucent colour, from the surface down to
    # y_max (same as slosh.viewer.liquid_overlay)
    y_max = f["y_max"]
    liquid = QPainterPath()
    c = 0
    while c < prof.size:
        if not np.isfinite(prof[c]):
            c += 1
            continue
        start = c
        liquid.moveTo(ox + start * k, oy + y_max * k)
        while c < prof.size and np.isfinite(prof[c]):
            top = min(max(np.floor(prof[c] + 0.5), 0), y_max)
            liquid.lineTo(ox + c * k, oy + top * k)
            liquid.lineTo(ox + (c + 1) * k, oy + top * k)
            c += 1
        liquid.lineTo(ox + c * k, oy + y_max * k)
        liquid.closeSubpath()
    color = QColor(*f.get("liquid_color", (255, 180, 0)))
    color.setAlphaF(f.get("liquid_alpha", 0.55))
    p.setRenderHint(QPainter.Antialiasing, False)
    p.fillPath(liquid, color)
    p.setRenderHint(QPainter.Antialiasing, True)

    # rotation analysis: the lines of the tank lean with it (x = x0 − tan φ · (y − line_row))
    lean = float(np.tan(f.get("tilt", 0.0) or 0.0))
    row = f.get("line_row", f["y_ref"])
    row = row if row is not None and np.isfinite(row) else 0.0
    y_top, y_bot = -0.5, target.height() / k - 0.5          # ROI rows at the top / bottom of the image

    def vline(x, color, style=Qt.SolidLine, width=1.2, tank=True):
        if x is None or not np.isfinite(x):
            return
        p.setPen(QPen(color, width, style))
        d = lean if tank else 0.0
        p.drawLine(QPointF(X(x - d * (y_top - row)), Y(y_top)), QPointF(X(x - d * (y_bot - row)), Y(y_bot)))

    vline(f["wall_l"], WALL_BLUE)
    vline(f["wall_r"], WALL_BLUE)
    vline(f["col_l"], CYAN)
    vline(f["col_r"], CYAN)
    vline(iw / f.get("scale", 1.0) / 2, ROI_MID, Qt.DotLine, 1, tank=False)
    vline(f["rest_center"], MAGENTA, Qt.DotLine, 1.8, tank=False)     # the centre at rest: laboratory
    vline(f["mid"], GREEN, Qt.DashLine, 1.5)

    if np.isfinite(f["y_ref"]):                  # (no calibration yet: no still-water line)
        # row y_ref at the ROI centre; inclined with the tilted still water
        slope, c = f.get("y_ref_slope", 0.0), (iw / f.get("scale", 1.0) - 1) / 2
        p.setPen(QPen(ORANGE, 2, Qt.DashLine))
        p.drawLine(QPointF(target.left(), Y(f["y_ref"] - slope * (c + 0.5))),
                   QPointF(target.right(), Y(f["y_ref"] + slope * (c + 0.5))))

    # surface profile (red), broken where it is NaN
    path = QPainterPath()
    pen_down = False
    for c in range(prof.size):
        v = prof[c]
        if np.isfinite(v):
            pt = QPointF(X(c), Y(v))
            path.lineTo(pt) if pen_down else path.moveTo(pt)
            pen_down = True
        else:
            pen_down = False
    p.setPen(QPen(RED, 2))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)

    dots = f["dots"]
    if f.get("dots_line") and len(dots) == 2 and dots[0][0] != dots[1][0]:
        # the "invisible line" of the dots: its angle relative to rest is θ
        (xa, ya), (xb, yb) = dots
        sl = (yb - ya) / (xb - xa)
        x0, x1 = -0.5, target.width() / k - 0.5
        p.setPen(QPen(GREEN, 1.2, Qt.DashLine))
        p.drawLine(QPointF(X(x0), Y(ya + sl * (x0 - xa))), QPointF(X(x1), Y(ya + sl * (x1 - xa))))

    r = max(3.0, 6 * k)
    p.setPen(QPen(GREEN, 2))
    for x, y in dots:
        p.drawEllipse(QPointF(X(x), Y(y)), r, r)
    cx, cy = f["cm"]
    if np.isfinite(cx) and np.isfinite(cy):
        p.setPen(QPen(Qt.white, 1.5))
        p.setBrush(CM_BLUE)
        p.drawEllipse(QPointF(X(cx), Y(cy)), max(4.0, 7 * k), max(4.0, 7 * k))


class TracePlot(QWidget):
    """Strip chart of one CM component over the last ``window_s`` seconds.

    Live: the window ends at the newest sample. Replay (``show_replay``): the
    window is centred on the replayed frame, marked by a cursor; the part
    after it is drawn fainter. Clicking or dragging on the plot asks to go to
    that time (``seek_requested``).
    """

    seek_requested = Signal(float)
    REPLAY_BEFORE = 0.6          # fraction of the window before the cursor

    def __init__(self, title: str, color: QColor, window_s: float = 10.0, parent=None):
        super().__init__(parent)
        self.title = title
        self.color = QColor(color)
        self.window_s = window_s
        self.t: deque = deque()
        self.v: deque = deque()
        self._replay = None          # (t, v, t_cursor) while replaying
        self._x_map = None           # (t0, left, width) of the last paint, for clicks
        self.setMinimumHeight(40)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tr("Click or drag to go to that instant of the recording"))

    def clear(self):
        self.t.clear()
        self.v.clear()
        self._replay = None
        self.update()

    def show_replay(self, t, v, t_cursor: float):
        self._replay = (np.asarray(t, float), np.asarray(v, float), float(t_cursor))
        self.update()

    def show_live(self):
        if self._replay is not None:
            self._replay = None
            self.update()

    @property
    def replaying(self) -> bool:
        return self._replay is not None

    def _seek(self, ev):
        if self._x_map is None:
            return
        t0, left, width = self._x_map
        x = ev.position().x() if hasattr(ev, "position") else ev.x()
        if width > 0:
            self.seek_requested.emit(t0 + (x - left) / width * self.window_s)

    def mousePressEvent(self, ev):  # noqa: N802 (Qt API)
        if ev.button() == Qt.LeftButton:
            self._seek(ev)

    def mouseMoveEvent(self, ev):  # noqa: N802 (Qt API)
        if ev.buttons() & Qt.LeftButton:
            self._seek(ev)

    def extend(self, t, v):
        self.t.extend(t)
        self.v.extend(v)
        if self.t:
            t_min = self.t[-1] - self.window_s
            while self.t and self.t[0] < t_min:
                self.t.popleft()
                self.v.popleft()
        self.update()

    def paintEvent(self, _ev):  # noqa: N802 (Qt API)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pal = self.palette()
        text = pal.color(QPalette.WindowText)
        faint = QColor(text)
        faint.setAlphaF(0.16)
        muted = QColor(text)
        muted.setAlphaF(0.62)
        p.fillRect(self.rect(), pal.color(QPalette.Base))
        p.setPen(QPen(faint, 1))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))

        font = QFont(self.font())
        font.setPointSizeF(max(7.5, font.pointSizeF() - 0.5))
        p.setFont(font)
        fm = p.fontMetrics()
        left, right, top, bottom = 52, 10, fm.height() + 8, fm.height() + 6
        plot = QRectF(left, top, self.width() - left - right, self.height() - top - bottom)

        if self._replay is not None:
            t, v, tc = self._replay
        else:
            t = np.fromiter(self.t, float, len(self.t))
            v = np.fromiter(self.v, float, len(self.v))
            tc = None
        ok = np.isfinite(v)
        if tc is not None and t.size:          # value at the cursor
            j = int(np.argmin(np.abs(t - tc)))
            last = v[j]
        else:
            last = v[ok][-1] if ok.any() else np.nan
        p.setPen(text)
        p.drawText(QPointF(8, fm.ascent() + 4), self.title)
        if np.isfinite(last):
            p.setPen(self.color)
            p.drawText(QRectF(0, 2, self.width() - 10, fm.height() + 4), Qt.AlignRight | Qt.AlignVCenter,
                       f"{last:+.2f} mm")
        if plot.width() < 20 or plot.height() < 10:
            return

        # symmetric range around zero (the CM oscillates around its mean)
        amp = float(np.nanmax(np.abs(v[ok]))) if ok.any() else 1.0
        amp = max(0.5, amp * 1.15)
        if tc is not None:
            t0 = tc - self.REPLAY_BEFORE * self.window_s
            t1 = t0 + self.window_s
        else:
            t1 = t[-1] if t.size else self.window_s
            t0 = t1 - self.window_s
        self._x_map = (t0, plot.left(), plot.width())
        sx = lambda x: plot.left() + (x - t0) / self.window_s * plot.width()  # noqa: E731
        sy = lambda y: plot.center().y() - y / amp * plot.height() / 2       # noqa: E731

        p.setPen(QPen(faint, 1, Qt.DashLine))
        p.drawLine(QPointF(plot.left(), sy(0)), QPointF(plot.right(), sy(0)))
        p.setPen(QPen(faint, 1))
        p.drawLine(QPointF(plot.left(), plot.top()), QPointF(plot.left(), plot.bottom()))
        p.setPen(muted)
        for y in (amp, 0.0, -amp):
            p.drawText(QRectF(0, sy(y) - fm.height() / 2, left - 6, fm.height()),
                       Qt.AlignRight | Qt.AlignVCenter, f"{y:+.1f}" if y else "0")
        p.drawText(QRectF(plot.left(), plot.bottom() + 2, plot.width(), fm.height()),
                   Qt.AlignLeft, f"{max(t0, 0):.1f} s")
        p.drawText(QRectF(plot.left(), plot.bottom() + 2, plot.width(), fm.height()),
                   Qt.AlignRight, f"{t1:.1f} s")

        p.setClipRect(plot)
        if t.size >= 2:
            def path_of(mask):
                path = QPainterPath()
                pen_down = False
                for ti, vi, m in zip(t, v, mask):
                    if m and np.isfinite(vi):
                        pt = QPointF(sx(ti), sy(vi))
                        path.lineTo(pt) if pen_down else path.moveTo(pt)
                        pen_down = True
                    else:
                        pen_down = False
                return path

            if tc is None:
                p.setPen(QPen(self.color, 1.6))
                p.drawPath(path_of(np.ones(t.size, bool)))
            else:                               # past solid, future faint (joined at the cursor)
                faint_c = QColor(self.color)
                faint_c.setAlphaF(0.35)
                p.setPen(QPen(faint_c, 1.4))
                p.drawPath(path_of(t >= tc - 1e-9 - (t[1] - t[0])))
                p.setPen(QPen(self.color, 1.6))
                p.drawPath(path_of(t <= tc + 1e-9))
        if tc is not None:                      # cursor of the replayed frame
            cur = QColor(text)
            cur.setAlphaF(0.8)
            p.setPen(QPen(cur, 1.2))
            p.drawLine(QPointF(sx(tc), plot.top()), QPointF(sx(tc), plot.bottom()))
            if np.isfinite(last):
                p.setPen(QPen(Qt.white, 1.2))
                p.setBrush(self.color)
                p.drawEllipse(QPointF(sx(tc), sy(last)), 3.5, 3.5)
