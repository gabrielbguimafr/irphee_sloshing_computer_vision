"""Export of a replay recording as a video / PNG (slosh.gui.export, Qt offscreen)."""

import os

import numpy as np
import pytest

pytest.importorskip("PySide6")
av = pytest.importorskip("av")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from slosh.gui.export import ExportOptions, export_recording, frame_indices, frame_step_and_fps, render_one  # noqa: E402
from slosh.gui.replay import Recording  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _rec(tmp_path, n=30, fps=60.0):
    rec = Recording(tmp_path / "r", "test · 0900", fps)
    for k in range(1, n + 1):
        img = np.full((50, 61, 3), 90, np.uint8)
        img[25:, :, 2] = 200
        rec.add({"k": k, "fps": fps, "image": img, "scale": 0.5, "liquid_color": (255, 180, 0),
                 "liquid_alpha": 0.5, "profile": np.full(122, 50.0 + k), "y_ref": 50.0, "y_max": 100,
                 "mid": 61, "col_l": 3, "col_r": 118, "wall_l": 2, "wall_r": 119, "rest_center": 61.0,
                 "dots": [(10.0, 5.0)], "cm": (61.0, 70.0), "caption": f"frame {k}",
                 "cm_mm": (np.sin(k / 5), np.cos(k / 5))})
    rec.finished = True
    return rec


def test_step_and_rate():
    assert frame_step_and_fps(60, 1) == (1, 60)
    assert frame_step_and_fps(60, 0.25) == (1, 15)
    assert frame_step_and_fps(60, 4) == (4, 60)          # faster: frames skipped, 60 fps kept
    assert frame_step_and_fps(240, 1) == (4, 60)
    assert list(frame_indices(30, ExportOptions(first=5, last=9), 60)) == [5, 6, 7, 8, 9]
    assert list(frame_indices(30, ExportOptions(speed=2.0), 60)) == list(range(0, 30, 2))


def test_export_mp4(app, tmp_path):
    rec = _rec(tmp_path)
    out = tmp_path / "out" / "replay.mp4"
    n = export_recording(rec, out, ExportOptions(first=2, last=21, speed=0.5))
    assert n == 20 and out.is_file() and not list(out.parent.glob("*.part*"))
    with av.open(str(out)) as c:
        s = c.streams.video[0]
        frames = list(c.decode(s))
        assert len(frames) == 20 and float(s.average_rate) == pytest.approx(30)
        assert s.width % 2 == 0 and s.height % 2 == 0 and s.height > 50   # frame + caption + traces


def test_cancel_leaves_nothing(app, tmp_path):
    rec = _rec(tmp_path)
    out = tmp_path / "c.mp4"
    assert export_recording(rec, out, ExportOptions(), lambda d, n: d < 5) == 0
    assert not out.exists() and not list(tmp_path.glob("*.part*"))


def test_png_frame_sizes(app, tmp_path):
    rec = _rec(tmp_path)
    plain = render_one(rec, 3, ExportOptions(caption=False, traces=False, scale=2.0))
    assert (plain.width(), plain.height()) == (122, 100)
    full = render_one(rec, 3, ExportOptions(scale=2.0))
    assert full.width() == 122 and full.height() > 100 + 2 * 80
    assert plain.save(str(tmp_path / "f.png"))


def test_dialog_range_and_export(app, tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings

    from slosh.gui import export_dialog
    monkeypatch.setattr(export_dialog, "_settings", lambda: QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    rec = _rec(tmp_path)
    d = export_dialog.ExportDialog([rec], 0, frame=9, folder=tmp_path, speed=2.0)
    assert d.last.value() == 30 and d.speed.currentData() == 2.0
    assert d.path.text().endswith("test_0900_replay.mp4")
    assert "15 frames" in d.info.text()
    d.first.setValue(31)                              # clamped to the maximum
    d.last.setValue(10)
    assert not d.export_button.isEnabled()
    d.first.setValue(1)
    d.path.setText(str(tmp_path / "x"))               # no suffix: .mp4 added
    d._export()
    assert d.output == tmp_path / "x.mp4" and d.output.is_file()


def test_long_caption_fits_the_width(app, tmp_path):
    rec = _rec(tmp_path)
    img = render_one(rec, 0, ExportOptions(traces=False))
    assert img is not None and img.width() < 100                   # narrow: the caption is shrunk / elided


def test_wheel_does_not_change_an_unfocused_field(app):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QComboBox, QScrollArea, QVBoxLayout, QWidget

    from slosh.gui.wheel import guard_wheel
    form = QWidget()
    box = QComboBox(form)
    box.addItems(["a", "b", "c"])
    QVBoxLayout(form).addWidget(box)
    guard_wheel(form)
    ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, -120), Qt.NoButton,
                     Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(box, ev)
    assert box.currentIndex() == 0


def test_slider_click_jumps_to_the_point(app):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    from slosh.gui.processing import JumpSlider
    s = JumpSlider(Qt.Horizontal)
    s.setRange(0, 400)
    s.resize(400, 20)
    s.show()
    QApplication.processEvents()
    p = QPointF(300, 10)
    QApplication.sendEvent(s, QMouseEvent(QMouseEvent.MouseButtonPress, p, p, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    QApplication.sendEvent(s, QMouseEvent(QMouseEvent.MouseButtonRelease, p, p, Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
    assert 270 <= s.value() <= 330                               # not one page step (30)
    s.hide()
