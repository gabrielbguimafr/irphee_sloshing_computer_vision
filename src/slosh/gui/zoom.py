"""Zoom and pan for the frame views of the Configuration page (same gestures as the calibration).

Wheel = zoom around the mouse; drag with the middle or right button (or the left one when
nothing is being drawn) = pan; double-click = the whole image again. A rectangle is then
drawn on the enlarged image, so it can be placed to the pixel.

The view keeps a map from the fitted image (the whole image in the widget, aspect kept) to
the screen: ``screen = fitted · zoom + shift``. The widget computes its geometry from
:meth:`ZoomMixin.zoomed` of its fitted rectangle and everything else (drawing, mouse to
pixels) follows.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt

MAX_ZOOM = 40.0          # ×40 on the fitted image: one video pixel is many screen pixels
STEP = 1.25              # per wheel notch, as the calibration


class ZoomMixin:
    """For a QWidget that draws one image fitted in itself. The widget implements
    ``_fit_rect() -> QRectF | None`` (the image fitted in the widget, None without image)
    and ``_drawing() -> bool`` (the left button draws: it does not pan)."""

    def _zoom_init(self) -> None:
        self._z = 1.0
        self._shift = QPointF(0.0, 0.0)
        self._pan: QPointF | None = None
        self._zoom_size = None             # size of the image the zoom was set on

    # ---- geometry
    def zoom(self) -> float:
        return self._z

    def zoomed(self, r: QRectF) -> QRectF:
        """``r`` (fitted, widget coordinates) where the zoom puts it on the screen."""
        z, s = self._z, self._shift
        return QRectF(r.left() * z + s.x(), r.top() * z + s.y(), r.width() * z, r.height() * z)

    def reset_zoom(self) -> None:
        self._z, self._shift, self._pan = 1.0, QPointF(0.0, 0.0), None
        self.update()

    def _zoom_image_changed(self, size) -> None:
        """A new image: the zoom stays on an image of the same size (another frame), else resets."""
        if size != self._zoom_size:
            self._zoom_size = size
            self.reset_zoom()

    def _clamp(self) -> None:
        """The image never leaves the widget: it covers it, or is centred where it is smaller."""
        fit = self._fit_rect()
        if fit is None or self._z <= 1.0:
            self._z, self._shift = 1.0, QPointF(0.0, 0.0)
            return
        r = self.zoomed(fit)
        sx, sy = self._shift.x(), self._shift.y()
        for size, lo, length, axis in ((self.width(), r.left(), r.width(), 0),
                                       (self.height(), r.top(), r.height(), 1)):
            if length <= size:
                new = (size - length) / 2
            else:
                new = min(max(lo, size - length), 0.0)
            if axis == 0:
                sx += new - lo
            else:
                sy += new - lo
        self._shift = QPointF(sx, sy)

    def zoom_at(self, pos: QPointF, factor: float) -> None:
        """Zoom by ``factor`` keeping the point under ``pos`` where it is."""
        z = min(max(self._z * factor, 1.0), MAX_ZOOM)
        q = (pos - self._shift) / self._z                   # the fitted point under the mouse
        self._shift = pos - q * z
        self._z = z
        self._clamp()
        self.update()

    # ---- events (the widget calls these first and stops when they return True)
    def wheelEvent(self, ev):  # noqa: N802 (Qt API)
        steps = ev.angleDelta().y() / 120                   # one notch = 120; touchpads send fractions
        if not steps or self._fit_rect() is None:
            ev.ignore()                                     # no image: the page scrolls
            return
        self.zoom_at(ev.position(), STEP ** steps)
        ev.accept()

    def _zoom_press(self, ev) -> bool:
        b = ev.button()
        if self._fit_rect() is None:
            return False
        if b in (Qt.MiddleButton, Qt.RightButton) or (b == Qt.LeftButton and not self._drawing() and self._z > 1):
            self._pan = ev.position()
            self.setCursor(Qt.ClosedHandCursor)
            return True
        return False

    def _zoom_move(self, ev) -> bool:
        if self._pan is None:
            return False
        self._shift += ev.position() - self._pan
        self._pan = ev.position()
        self._clamp()
        self.update()
        return True

    def _zoom_release(self, _ev) -> bool:
        if self._pan is None:
            return False
        self._pan = None
        self.unsetCursor()
        return True

    def resizeEvent(self, ev):  # noqa: N802 (Qt API)
        self._clamp()
        super().resizeEvent(ev)
