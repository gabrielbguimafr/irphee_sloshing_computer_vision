"""Zoom and pan of the frame views of the Configuration page (gui.zoom), Qt offscreen."""

import os

import numpy as np
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module")
def app():
    QSettings.setDefaultFormat(QSettings.IniFormat)
    yield QApplication.instance() or QApplication([])


def wheel(w, pos, notches):
    p = QPointF(*pos)
    QApplication.sendEvent(w, QWheelEvent(p, p, QPoint(0, 0), QPoint(0, int(120 * notches)), Qt.NoButton,
                                          Qt.NoModifier, Qt.NoScrollPhase, False))


def mouse(w, kind, pos, button=Qt.LeftButton):
    p = QPointF(*pos)
    t = {"press": QMouseEvent.MouseButtonPress, "move": QMouseEvent.MouseMove,
         "release": QMouseEvent.MouseButtonRelease, "double": QMouseEvent.MouseButtonDblClick}[kind]
    buttons = Qt.NoButton if kind == "release" else button
    QApplication.sendEvent(w, QMouseEvent(t, p, p, button if kind != "move" else Qt.NoButton, buttons,
                                          Qt.NoModifier))


def preview(app):
    from slosh.gui.configuration import RoiPreview
    w = RoiPreview()
    w.resize(400, 300)
    w.set_image(np.zeros((300, 400, 3), np.uint8))     # fitted 1:1: widget px = image px
    return w


def test_wheel_zooms_around_the_mouse(app):
    w = preview(app)
    before = w._to_image(QPointF(100, 80))
    wheel(w, (100, 80), 2)
    assert w.zoom() == pytest.approx(1.5625)
    assert w._to_image(QPointF(100, 80)) == pytest.approx(before)       # the point under the mouse stays
    wheel(w, (100, 80), -10)
    assert w.zoom() == 1.0 and w._target().topLeft() == QPointF(0, 0)  # never smaller than the whole frame


def test_draw_a_roi_on_the_zoomed_frame(app):
    w = preview(app)
    wheel(w, (0, 0), 10)                                                # ×9.3 at the top-left corner
    z = w.zoom()
    got = []
    w.roi_drawn.connect(lambda k, r: got.append((k, r)))
    w.draw_mode = "roi"
    mouse(w, "press", (z * 10, z * 20))                                 # image pixel (10, 20)
    mouse(w, "move", (z * 30, z * 40))
    mouse(w, "release", (z * 30, z * 40))
    assert got == [("roi", (21, 40, 11, 30))]                           # 1-based (y0, y1, x0, x1)


def test_pan_and_double_click(app):
    w = preview(app)
    wheel(w, (200, 150), 4)
    a = w._to_image(QPointF(200, 150))
    mouse(w, "press", (200, 150), Qt.RightButton)
    mouse(w, "move", (150, 150), Qt.RightButton)
    mouse(w, "release", (150, 150), Qt.RightButton)
    b = w._to_image(QPointF(200, 150))
    assert b[0] - a[0] == pytest.approx(50 / w.zoom()) and b[1] == pytest.approx(a[1])
    mouse(w, "press", (0, 0), Qt.RightButton)                           # far past the edge: stops there
    mouse(w, "move", (5000, 5000), Qt.RightButton)
    mouse(w, "release", (5000, 5000), Qt.RightButton)
    assert w._target().topLeft() == QPointF(0, 0)
    w.set_image(np.zeros((300, 400, 3), np.uint8))                      # another frame, same size: kept
    assert w.zoom() > 1
    w.rois = {"roi": (10, 200, 20, 380)}
    w.grab()                                                            # paints the visible part, zoomed
    mouse(w, "double", (10, 10))
    assert w.zoom() == 1.0
    wheel(w, (10, 10), 3)
    w.set_image(np.zeros((200, 400, 3), np.uint8))                      # another size: the whole image
    assert w.zoom() == 1.0


def test_roi_view_zoom(app):
    from slosh.gui.configuration import RoiDrawView
    v = RoiDrawView()
    v.resize(400, 200)
    v._img = None
    f = {"image": np.zeros((100, 200, 3), np.uint8)}
    from slosh.gui.live import frame_qimage
    v._img, v._f = frame_qimage(f), f                                   # fitted ×2: one ROI px = 2 widget px
    v._zoom_image_changed((200, 100))
    assert v.to_roi(QPointF(100, 50)) == pytest.approx((50, 25))
    wheel(v, (100, 50), 3)
    assert v.to_roi(QPointF(100, 50)) == pytest.approx((50, 25))        # under the mouse: the same pixel
    assert v.to_roi(QPointF(102, 50))[0] - 50 == pytest.approx(1 / v.zoom())
    got = []
    v.rect_drawn.connect(lambda *r: got.append(r))
    v.draw_mode = "roi"
    mouse(v, "press", (100, 50))
    mouse(v, "move", (100 + 20 * v.zoom(), 50 + 10 * v.zoom()))
    mouse(v, "release", (100 + 20 * v.zoom(), 50 + 10 * v.zoom()))
    assert got and got[0] == pytest.approx((50, 25, 60, 30))            # 10 × 5 ROI px, drawn to the pixel
    mouse(v, "double", (10, 10))
    assert v.zoom() == 1.0
