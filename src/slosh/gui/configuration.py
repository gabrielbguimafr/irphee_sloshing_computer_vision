"""Configuration page: edit the .toml of a test series without a text editor.

Left: the settings, grouped like the file (videos and output folder, tank,
regions, detection, reading, output, calibration, runs). Right: a frame of one
of the videos with the two ROIs drawn on it; the ROIs can also be drawn on
the frame with the mouse, and the surface ROI and y_max_search on the ROI
view, where the ROI fills the view (finer).

The file is edited with :class:`slosh.gui.config_doc.ConfigDoc`: comments
and layout of the file are kept, and nothing is written unless the
configuration loads without errors.
"""

from __future__ import annotations

from ..i18n import tr

import copy
import json
import re
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QPointF, QRectF, QRunnable, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import readiness
from ..config import ConfigError, Roi
from ..pipeline import omega_nondim
from ..surface import CHANNELS, describe_mode, parse_mode
from ..video import DECODERS, READ_MODES, decoder_info
from .config_doc import ConfigDoc, rel_path
from .validators import FREQ_RX as FREQ_CODE_RX
from .validators import (DECIMAL_RX, INT_RX, MAX_TEXT, NAME_RX, DecimalSpinBox, NumericDelegate,
                         esc, parse_number, restrict, safe_name)
from .history import History, describe, install_undo_keys, undo_buttons
from .new_series import SeriesBar, report_text, series_values
from .info import with_info
from ..paths import configs_dir, results_dir
from .live import FrameView
from .zoom import ZoomMixin
from .wheel import guard_wheel
from .processing import (
    _remember_config,
    config_candidates,
    output_override,
    set_output_override,
)

ROI_COLORS = {"roi": QColor(255, 140, 0), "roi_dots": QColor(230, 60, 230)}
ROI_NAMES = {"roi": tr("surface ROI"), "roi_dots": tr("dots ROI")}
ZOOM_TIP = tr("Wheel: zoom around the mouse · drag with the right or middle button (or the left one when not "
              "drawing): move · double-click: the whole image")
def keep_precise(shown: float, original, decimals: int):
    """A spin box shows ``decimals`` digits: when its value is just the
    original rounded (not edited), the original keeps its full precision."""
    try:
        if original is not None and round(float(original), decimals) == round(shown, decimals):
            return original
    except (TypeError, ValueError):
        pass
    return shown


SCALE_FROM_TEXT = {
    "walls": tr("walls — tank width / distance between the walls"),
    "dots": tr("dots — dot distance / distance between the dots"),
    "fixed": tr("fixed — the value below"),
    "auto": tr("auto — dots when their distance is given, otherwise walls"),
}
FREQ_RX = re.compile(r"(?<!\d)(\d{4})(d?)(?!\d)")


# =========================================================================
# frame preview with the ROIs
# =========================================================================
class RoiPreview(ZoomMixin, QWidget):
    """A video frame with the ROIs drawn on it; draws a new ROI with the mouse.

    Zoom with the wheel, pan with the middle/right button (``gui.zoom``): the ROI is drawn
    on the enlarged frame."""

    roi_drawn = Signal(str, tuple)       # "roi" | "roi_dots", (y_min, y_max, x_min, x_max) 1-based

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(200, 150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self._img: QImage | None = None
        self.text = tr("Choose a video to see a frame with the ROIs.")
        self.rois: dict[str, tuple[int, int, int, int]] = {}   # 1-based inclusive
        self.extra: list[tuple[int, int, int, int]] = []        # e.g. roi_x_freq of the selected run
        self.draw_mode: str | None = None
        self._drag: tuple[QPointF, QPointF] | None = None
        self._zoom_init()

    def set_image(self, rgb: np.ndarray | None, text: str = ""):
        if rgb is None:
            self._img = None
        else:
            h, w = rgb.shape[:2]
            self._img = QImage(np.ascontiguousarray(rgb).data, w, h, 3 * w, QImage.Format_RGB888).copy()
        self.text = text
        self._zoom_image_changed(self.image_size())
        self.update()

    def image_size(self) -> tuple[int, int] | None:
        return (self._img.width(), self._img.height()) if self._img is not None else None

    def _fit_rect(self) -> QRectF | None:
        if self._img is None:
            return None
        W, H = self._img.width(), self._img.height()
        s = min(self.width() / W, self.height() / H)
        return QRectF((self.width() - W * s) / 2, (self.height() - H * s) / 2, W * s, H * s)

    def _drawing(self) -> bool:
        return bool(self.draw_mode)

    def _target(self) -> QRectF:
        return self.zoomed(self._fit_rect())

    def _to_image(self, p: QPointF) -> tuple[float, float]:
        t = self._target()
        s = t.width() / self._img.width()
        return ((p.x() - t.left()) / s, (p.y() - t.top()) / s)

    def paintEvent(self, _ev):  # noqa: N802 (Qt API)
        p = QPainter(self)
        pal = self.palette()
        p.fillRect(self.rect(), pal.color(QPalette.Base))
        if self._img is None:
            p.setPen(pal.color(QPalette.PlaceholderText))
            p.drawText(self.rect().adjusted(12, 12, -12, -12), Qt.AlignCenter | Qt.TextWordWrap, self.text)
            return
        t = self._target()
        s = t.width() / self._img.width()
        # only the visible part of the frame (a 4K frame zoomed in is many times the widget)
        vis = t.intersected(QRectF(self.rect()))
        if vis.isEmpty():
            return
        src = QRectF((vis.left() - t.left()) / s, (vis.top() - t.top()) / s, vis.width() / s, vis.height() / s)
        p.drawImage(vis, self._img, src)

        def rect(y0, y1, x0, x1):     # 1-based inclusive -> widget
            return QRectF(t.left() + (x0 - 1) * s, t.top() + (y0 - 1) * s, (x1 - x0 + 1) * s, (y1 - y0 + 1) * s)

        for y0, y1, x0, x1 in self.extra:
            p.setPen(QPen(ROI_COLORS["roi"], 1.5, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(rect(y0, y1, x0, x1))
        halo = QColor(0, 0, 0, 170)            # dark outline: the orange ROI stays visible on amber liquid
        for key, r in self.rois.items():
            c = QColor(ROI_COLORS[key])
            p.setPen(QPen(halo, 4.5))
            p.setBrush(Qt.NoBrush)
            p.drawRect(rect(*r))
            p.setPen(QPen(c, 2))
            c.setAlpha(28)
            p.setBrush(c)
            p.drawRect(rect(*r))
            pos = rect(*r).topLeft() + QPointF(4, -4)
            p.setPen(halo)
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                p.drawText(pos + QPointF(dx, dy), ROI_NAMES[key])
            p.setPen(ROI_COLORS[key])
            p.drawText(pos, ROI_NAMES[key])
        if self._drag is not None:
            a, b = self._drag
            p.setPen(QPen(ROI_COLORS[self.draw_mode], 2, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(a, b).normalized())
        if self.text:
            p.setPen(Qt.white)
            p.fillRect(QRectF(0, 0, self.width(), 22), QColor(0, 0, 0, 130))
            p.drawText(QRectF(8, 0, self.width() - 16, 22), Qt.AlignVCenter, self.text)

    def mousePressEvent(self, ev):  # noqa: N802 (Qt API)
        if self._zoom_press(ev):
            return
        if self.draw_mode and self._img is not None and ev.button() == Qt.LeftButton:
            pos = ev.position()
            self._drag = (pos, pos)
            self.update()

    def mouseMoveEvent(self, ev):  # noqa: N802 (Qt API)
        if self._zoom_move(ev):
            return
        if self._drag is not None:
            self._drag = (self._drag[0], ev.position())
            self.update()

    def mouseDoubleClickEvent(self, ev):  # noqa: N802 (Qt API)
        self._drag = None
        self.reset_zoom()

    def mouseReleaseEvent(self, ev):  # noqa: N802 (Qt API)
        if self._zoom_release(ev):
            return
        if self._drag is None:
            return
        a, b = self._drag
        self._drag = None
        (xa, ya), (xb, yb) = self._to_image(a), self._to_image(b)
        W, H = self._img.width(), self._img.height()
        x0, x1 = sorted((min(max(xa, 0), W), min(max(xb, 0), W)))
        y0, y1 = sorted((min(max(ya, 0), H), min(max(yb, 0), H)))
        if x1 - x0 >= 5 and y1 - y0 >= 5:                    # 1-based inclusive pixels
            self.roi_drawn.emit(self.draw_mode, (int(y0) + 1, int(np.ceil(y1)), int(x0) + 1, int(np.ceil(x1))))
        self.update()


class RoiDrawView(ZoomMixin, FrameView):
    """The ROI view (what the processing sees) on which the surface ROI and y_max_search are drawn.

    The surface ROI fills the view, so one pixel of the video is several pixels of the screen: the
    ROI is adjusted more finely than on the whole frame. Coordinates are in ROI pixels (0-based,
    pixel edges), as the detection draws them (``live.paint_frame``). Zoom with the wheel, pan with the
    middle/right button, double-click = the whole ROI again (``gui.zoom``)."""

    rect_drawn = Signal(float, float, float, float)   # x0, y0, x1, y1 in ROI pixels
    row_clicked = Signal(float)                       # row (pixel edge) of the ROI clicked
    hovered = Signal(object)                          # (x, y) in ROI pixels, None outside the image
    draw_cancelled = Signal()                         # Esc

    MIN_SIZE = 3                                      # ROI pixels: a smaller rectangle is a slip

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.draw_mode: str | None = None             # "roi" | "ymax" | None
        self._drag: tuple[QPointF, QPointF] | None = None
        self._hover_row: float | None = None
        self._zoom_init()

    def _fit_rect(self) -> QRectF | None:
        if self._img is None:
            return None
        iw, ih = self._img.width(), self._img.height()
        s = min(self.width() / iw, self.height() / ih)
        return QRectF((self.width() - iw * s) / 2, (self.height() - ih * s) / 2, iw * s, ih * s)

    def _drawing(self) -> bool:
        return bool(self.draw_mode)

    def _frame_area(self) -> QRectF:
        return self.zoomed(QRectF(self.rect()))

    def roi_size(self) -> tuple[float, float] | None:
        """(width, height) of the ROI shown, in ROI pixels."""
        if self._img is None:
            return None
        sc = self._f.get("scale", 1.0) if self._f else 1.0
        return self._img.width() / sc, self._img.height() / sc

    def _geom(self) -> tuple[float, float, float]:
        """ox, oy, widget pixels per ROI pixel (same fit as live.paint_frame)."""
        iw, ih = self._img.width(), self._img.height()
        a = self._frame_area()
        s = min(a.width() / iw, a.height() / ih)
        sc = self._f.get("scale", 1.0) if self._f else 1.0
        return a.left() + (a.width() - iw * s) / 2, a.top() + (a.height() - ih * s) / 2, s * sc

    def to_roi(self, pos: QPointF) -> tuple[float, float]:
        ox, oy, k = self._geom()
        return (pos.x() - ox) / k, (pos.y() - oy) / k

    def to_widget(self, x: float, y: float) -> QPointF:
        ox, oy, k = self._geom()
        return QPointF(ox + x * k, oy + y * k)

    def _clamped(self, pos: QPointF) -> tuple[float, float]:
        w, h = self.roi_size()
        x, y = self.to_roi(pos)
        return min(max(x, 0.0), w), min(max(y, 0.0), h)

    def set_frame(self, f: dict):
        super().set_frame(f)
        self._drag = None
        self._zoom_image_changed((self._img.width(), self._img.height()))

    def set_placeholder(self, text: str, clear: bool = True):
        super().set_placeholder(text, clear)
        if clear:
            self._zoom_image_changed(None)

    def paintEvent(self, ev):  # noqa: N802 (Qt API)
        super().paintEvent(ev)
        if self._img is None or self.draw_mode is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        halo = QColor(0, 0, 0, 170)
        if self.draw_mode == "roi" and self._drag is not None:
            a, b = (self.to_widget(*self._clamped(q)) for q in self._drag)
            r = QRectF(a, b).normalized()
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(halo, 4))
            p.drawRect(r)
            p.setPen(QPen(ROI_COLORS["roi"], 2, Qt.DashLine))
            p.drawRect(r)
        elif self.draw_mode == "ymax" and self._hover_row is not None:
            w, _ = self.roi_size()
            a, b = self.to_widget(0, self._hover_row), self.to_widget(w, self._hover_row)
            p.setPen(QPen(halo, 4))
            p.drawLine(a, b)
            p.setPen(QPen(QColor(255, 255, 255), 2, Qt.DashLine))
            p.drawLine(a, b)

    def mousePressEvent(self, ev):  # noqa: N802 (Qt API)
        if self._zoom_press(ev):
            return
        if self.draw_mode and self._img is not None and ev.button() == Qt.LeftButton:
            if self.draw_mode == "ymax":
                self.row_clicked.emit(self._clamped(ev.position())[1])
            else:
                self._drag = (ev.position(), ev.position())
            self.update()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):  # noqa: N802 (Qt API)
        if self._img is None:
            return super().mouseMoveEvent(ev)
        if self._zoom_move(ev):
            return
        w, h = self.roi_size()
        x, y = self.to_roi(ev.position())
        self.hovered.emit((x, y) if 0 <= x < w and 0 <= y < h else None)
        if self._drag is not None:
            self._drag = (self._drag[0], ev.position())
        self._hover_row = min(max(y, 0.0), h) if self.draw_mode == "ymax" else None
        if self.draw_mode:
            self.update()

    def leaveEvent(self, ev):  # noqa: N802 (Qt API)
        self.hovered.emit(None)
        self._hover_row = None
        self.update()
        super().leaveEvent(ev)

    def mouseDoubleClickEvent(self, ev):  # noqa: N802 (Qt API)
        self._drag = None
        self.reset_zoom()
        super().mouseDoubleClickEvent(ev)

    def mouseReleaseEvent(self, ev):  # noqa: N802 (Qt API)
        if self._zoom_release(ev):
            return
        if self._drag is None:
            return super().mouseReleaseEvent(ev)
        (xa, ya), (xb, yb) = (self._clamped(q) for q in self._drag)
        self._drag = None
        x0, x1 = sorted((xa, xb))
        y0, y1 = sorted((ya, yb))
        if x1 - x0 >= self.MIN_SIZE and y1 - y0 >= self.MIN_SIZE:
            self.rect_drawn.emit(x0, y0, x1, y1)
        self.update()

    def keyPressEvent(self, ev):  # noqa: N802 (Qt API)
        if ev.key() == Qt.Key_Escape and self.draw_mode:
            self._drag = None
            self.draw_cancelled.emit()
            self.update()
            return
        super().keyPressEvent(ev)


class _FrameJob(QRunnable):
    class Signals(QObject):
        done = Signal(int, object, str)

    def __init__(self, token, video, k, decoder):
        super().__init__()
        self.token, self.video, self.k, self.decoder = token, video, k, decoder
        self.signals = self.Signals()

    def run(self):
        try:
            from ..video import VideoSource
            with VideoSource(Path(self.video), self.decoder) as vs:
                got = next(vs.frames(self.k, self.k), None)
                if got is None:
                    raise ValueError(tr("frame {k} does not exist (the video has {n_frames})").format(k=self.k, n_frames=vs.n_frames))
                img, err = (got[1][..., ::-1].copy(), vs.fps), ""
        except Exception as e:  # noqa: BLE001 — shown in the preview
            img, err = None, f"{type(e).__name__}: {e}"
        try:
            self.signals.done.emit(self.token, img, err)
        except RuntimeError:          # the page was closed while the frame was being read
            pass


class _MotionJob(QRunnable):
    """slosh.motion.profile of one video, in a thread (it takes 10–30 s)."""

    class Signals(QObject):
        progress = Signal(int, int, int)            # token, done, total
        done = Signal(int, str, object, str)        # token, video, MotionProfile | None, error

    def __init__(self, token, video, roi, roi_dots):
        super().__init__()
        self.token, self.video, self.roi, self.roi_dots = token, video, roi, roi_dots
        self.cancelled = False
        self.signals = self.Signals()

    def run(self):
        from ..motion import profile
        try:
            prof, err = profile(self.video, self.roi, self.roi_dots, stop=lambda: self.cancelled,
                                progress=lambda d, n: self._emit("progress", self.token, d, n)), ""
        except Exception as e:  # noqa: BLE001 — shown under the table
            prof, err = None, f"{type(e).__name__}: {e}"
        self._emit("done", self.token, str(self.video), prof, err)

    def _emit(self, name, *args):
        try:
            getattr(self.signals, name).emit(*args)
        except RuntimeError:          # the page was closed meanwhile
            self.cancelled = True


# =========================================================================
# the page
# =========================================================================
class ConfigurationPage(QWidget):
    message = Signal(str)
    config_saved = Signal(object)          # Path of the file written
    config_opened = Signal(object)         # Path (to keep Processing on the same file)
    library_requested = Signal()           # the Library… button
    edited = Signal()                      # the form changed (the set-up guide checks it again)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.folder: Path | None = None
        self.doc: ConfigDoc | None = None
        self.dirty = False
        self._filling = False
        self._token = 0
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._jobs: dict[int, _FrameJob] = {}
        self._motion_pool = QThreadPool(self)          # the motion of a video: long, kept apart
        self._motion_pool.setMaxThreadCount(1)
        self._motion_job: _MotionJob | None = None
        self._motion_token = 0
        self._motion: dict[str, object] = {}           # video -> MotionProfile (this session)
        # undo / redo of the form (gui.history): a state after each change, 300 ms after the last key
        self.history = History()
        self._saved_state = None                        # the state of the file on disk (dirty = not this)
        self._restoring = False
        self._record_timer = QTimer(self, singleShot=True, interval=300, timeout=self._record)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 8)
        lay.setSpacing(8)
        lay.addLayout(self._build_file_bar())
        self.banner = QLabel()
        self.banner.setObjectName("mutedText")
        self.banner.setWordWrap(True)
        self.banner.hide()
        lay.addWidget(self.banner)
        # a new configuration: copy the settings of a series already set up (gui.new_series)
        self.series_bar = SeriesBar()
        self.series_bar.hide()
        self.series_bar.copy_requested.connect(self.copy_series)
        lay.addWidget(self.series_bar)

        split = QSplitter(Qt.Horizontal)
        form = QWidget()
        self.form_layout = QVBoxLayout(form)
        self.form_layout.setContentsMargins(0, 0, 8, 0)
        self.form_layout.setSpacing(10)
        groups = (self._build_paths(), self._build_tank_rois(), self._build_detection(),
                  self._build_reading_output(), self._build_calibration(), self._build_runs())
        for g in groups:
            self.form_layout.addWidget(g)
        # the parts of the form each step of the set-up guide points at
        self.sections = {"videos": (groups[0], self.video_edit), "results": (groups[0], self.data_edit),
                         "tank": (groups[1], self.width_spin), "rois": (groups[1], self.roi_spins["roi"]["y_min"]),
                         "runs": (groups[5], self.runs)}
        self.form_layout.addStretch(1)
        # the form follows the width of the panel (combos and texts shrink / wrap)
        for box in form.findChildren(QComboBox):
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(8)
        for lab in form.findChildren(QLabel):
            if len(lab.text()) > 30 or lab is self.filter_label:
                lab.setWordWrap(True)
        guard_wheel(form)                  # scrolling the form never changes a field
        scroll = QScrollArea()
        self.form_scroll = scroll
        scroll.setWidget(form)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        split.addWidget(scroll)
        split.addWidget(self._build_preview())
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([700, 520])
        lay.addWidget(split, 1)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.problems_button = QPushButton(tr("Show the problems"))
        self.problems_button.setToolTip(tr("The list of what keeps the configuration from being saved"))
        self.problems_button.clicked.connect(lambda: self._show_problems_window(self._problems))
        self.problems_button.hide()
        self._problems: list[str] = []
        self.problems_dialog = None
        self._whole_video: list[str] = []         # runs whose empty times became the whole video
        srow = QHBoxLayout()
        srow.addWidget(self.status, 1)
        srow.addWidget(self.problems_button, 0, Qt.AlignTop)
        lay.addLayout(srow)
        self._set_enabled(False)
        self._fill_file_box()
        install_undo_keys(self, form, self.undo, self.redo)
        self._update_undo_buttons()

    # ================================================================ building
    def _build_file_bar(self):
        title = QLabel(tr("Configuration"))
        title.setObjectName("section")
        self.file_box = QComboBox()
        self.file_box.setMinimumWidth(300)
        self.file_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.file_box.activated.connect(lambda i: self.open(self.file_box.itemData(i)))
        self.new_button = QPushButton(tr("New…"))
        self.new_button.setToolTip(tr("Start a new configuration from a template"))
        self.new_button.clicked.connect(lambda: self.new())
        self.open_button = QPushButton(tr("Open…"))
        self.open_button.clicked.connect(self._browse)
        self.reload_button = QPushButton(tr("Revert"))
        self.reload_button.setToolTip(tr("Discard the changes and read the file again"))
        self.reload_button.clicked.connect(lambda: self.doc and self.doc.path and self.open(self.doc.path, force=True))
        self.library_button = QPushButton(tr("Library…"))
        self.library_button.setToolTip(tr("Every saved configuration: open, duplicate (e.g. another depth), "
                                       "import MATLAB parameters, remove"))
        self.library_button.clicked.connect(self.library_requested.emit)
        self.save_as_button = QPushButton(tr("Save as…"))
        self.save_as_button.clicked.connect(self.save_as)
        self.save_button = QPushButton(tr("Save"))
        self.save_button.setObjectName("primary")
        self.save_button.setShortcut("Ctrl+S")
        self.save_button.setToolTip(tr("Check and save the file (Ctrl+S); Processing then uses it"))
        self.save_button.clicked.connect(self.save)
        self.undo_button, self.redo_button = undo_buttons(self, self.undo, self.redo)
        bar = QHBoxLayout()
        bar.addWidget(title)
        bar.addWidget(self.file_box, 1)
        bar.addWidget(self.undo_button)
        bar.addWidget(self.redo_button)
        for b in (self.library_button, self.new_button, self.open_button, self.reload_button, self.save_as_button,
                  self.save_button):
            bar.addWidget(b)
        return bar

    def _group(self, title: str) -> tuple[QGroupBox, QFormLayout]:
        g = QGroupBox(title)
        f = QFormLayout(g)
        f.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        f.setLabelAlignment(Qt.AlignRight)
        return g, f

    def _watch(self, *widgets):
        for w in widgets:
            for sig in ("textChanged", "valueChanged", "toggled", "currentIndexChanged"):
                if hasattr(w, sig):
                    getattr(w, sig).connect(self._changed)
                    break

    @staticmethod
    def _spin(lo, hi, step=1, decimals=None, suffix=""):
        if decimals is None:
            s = QSpinBox()
        else:
            s = DecimalSpinBox()
            s.setDecimals(decimals)
        s.setRange(lo, hi)
        s.setSingleStep(step)
        if suffix:
            s.setSuffix(suffix)
        s.setKeyboardTracking(False)
        return s

    def _path_row(self, edit: QLineEdit, folder: bool, tip: str) -> QWidget:
        b = QToolButton()
        b.setText("…")
        b.setToolTip(tip)
        b.clicked.connect(lambda: self._browse_path(edit, folder))
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(edit, 1)
        h.addWidget(b)
        return w

    def _build_paths(self):
        g, f = self._group(tr("Videos and results"))
        self.name_edit = restrict(QLineEdit(), NAME_RX)
        self.name_edit.setToolTip(tr("Name of the test series (used for the results folder and the figure titles). "
                                  "Letters, digits, spaces and _ - . ( ) + only"))
        f.addRow(tr("Name"), self.name_edit)
        self.description_edit = QLineEdit()
        self.description_edit.setMaxLength(MAX_TEXT)
        self.description_edit.setPlaceholderText(tr("e.g. 0.64 % series, depth 115 mm, amber dye, camera at 1.2 m"))
        self.description_edit.setToolTip(tr("What this configuration is: shown in the configuration library"))
        f.addRow(tr("Description"), self.description_edit)

        # what the processing computes ([analysis])
        self.analysis_boxes = {
            "x_hat": QCheckBox(tr("X̂  horizontal CM")),
            "y_hat": QCheckBox(tr("Ŷ  vertical CM")),
            "rotation": QCheckBox(tr("Rotation θ of the tank")),
        }
        self.analysis_boxes["x_hat"].setToolTip(
            tr("Horizontal centre of mass of the liquid: X̂, the phase lag relative to the tank, crests and troughs, η"))
        self.analysis_boxes["y_hat"].setToolTip(tr("Vertical centre of mass of the liquid: Ŷ"))
        self.analysis_boxes["rotation"].setToolTip(
            tr("Angle θ(t) of the tank from the line of the two dots, relative to its angle at rest: θ̂ and the phase "
            "lag of the CM relative to θ. The CM, the wall amplitudes and η are then computed in the frame of "
            "the tank (walls and centre line turn and move with it).\nOff: the angle is only checked (a warning "
            "in the log when the tank turns more than 0.1°)."))
        arow = QWidget()
        ah = QHBoxLayout(arow)
        ah.setContentsMargins(0, 0, 0, 0)
        for b in self.analysis_boxes.values():
            ah.addWidget(b)
            b.toggled.connect(self._analysis_toggled)
        ah.addStretch(1)
        self.analysis_note = QLabel()
        self.analysis_note.setObjectName("mutedText")
        self.analysis_note.setWordWrap(True)
        self.analysis_note.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)   # the width of the form
        self.analysis_note.setMinimumWidth(380)
        f.addRow(tr("Analyses"), arow)
        f.addRow("", self.analysis_note)
        self._analysis_toggled()

        self.video_edit = QLineEdit()
        self.video_edit.setPlaceholderText(tr("../videos/064_4000_{freq}.mp4"))
        self.video_edit.setToolTip(tr("Video file of each run; {freq} is replaced by the frequency code (0900, 0905…)"))
        pick = QPushButton(tr("Pick a video…"))
        pick.setToolTip(tr("Choose one of the videos: its frequency code becomes {freq}"))
        pick.clicked.connect(self._pick_video)
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.video_edit, 1)
        h.addWidget(pick)
        f.addRow(tr("Videos"), row)

        # ---- where the results go
        self.data_edit = QLineEdit()
        self.figures_edit = QLineEdit()
        self.results_box = QWidget()
        rv = QVBoxLayout(self.results_box)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(4)
        rb = QHBoxLayout()
        choose = QPushButton(tr("Choose folder…"))
        choose.setToolTip(tr("data/ and figures/ are created inside the folder you choose"))
        choose.clicked.connect(self._choose_results_folder)
        default = QPushButton(tr("slosh results/"))
        default.setToolTip(tr("{results_dir}/<name>/data and …/figures").format(results_dir=results_dir()))
        default.clicked.connect(self._default_results_folder)
        self.open_results_button = QPushButton(tr("Open"))
        self.open_results_button.setToolTip(tr("Open the data folder"))
        self.open_results_button.clicked.connect(self._open_results)
        for b in (choose, default, self.open_results_button):
            rb.addWidget(b)
        rb.addStretch(1)
        rv.addLayout(rb)
        f.addRow(tr("Results"), self.results_box)
        f.addRow(tr("  data"), self._path_row(self.data_edit, True, tr("Folder of the .dat files and calibration.json")))
        f.addRow(tr("  figures"), self._path_row(self.figures_edit, True, tr("Folder of the .png figures")))
        self.override_note = QLabel()
        self.override_note.setWordWrap(True)
        self.override_note.setObjectName("mutedText")
        self.override_note.setTextFormat(Qt.RichText)
        self.override_note.linkActivated.connect(self._clear_override)
        f.addRow("", self.override_note)

        self.calib_edit = QLineEdit()
        self.calib_edit.setPlaceholderText(tr("default: <data>/calibration.json"))
        f.addRow(tr("Calibration file"), self._path_row(self.calib_edit, False, tr("calibration.json written by "
                                                                             "`slosh calibrate` (optional)")))
        self._watch(self.name_edit, self.description_edit, self.video_edit, self.data_edit, self.figures_edit, self.calib_edit,
                    *self.analysis_boxes.values())
        self.video_edit.textChanged.connect(self._videos_changed)
        return g

    def _analysis_toggled(self, *_):
        """At least one analysis stays on; the note says what is computed."""
        on = {k for k, b in self.analysis_boxes.items() if b.isChecked()}
        if not on:
            b = self.sender() if self.sender() in self.analysis_boxes.values() else self.analysis_boxes["x_hat"]
            b.blockSignals(True)
            b.setChecked(True)                    # the last one cannot be switched off
            b.blockSignals(False)
            on = {k for k, x in self.analysis_boxes.items() if x.isChecked()}
        if not on & {"x_hat", "y_hat"}:
            text = tr("Only the dots are tracked: the free surface is not detected (much faster).")
        elif "rotation" in on:
            text = (tr("The angle of the tank is measured from the line of the two dots, relative to its angle at "
                    "rest; the CM and η are those of the tank frame."))
        else:
            text = ""
        self.analysis_note.setText(text)
        self.analysis_note.setVisible(bool(text))

    def _build_tank_rois(self):
        g = QGroupBox(tr("Tank and regions (pixels, 1-based, inclusive)"))
        grid = QGridLayout(g)
        self.width_spin = self._spin(0, 100000, 1, 1, " mm")
        self.depth_spin = self._spin(0, 100000, 1, 1, " mm")
        for s, what in ((self.width_spin, tr("inner width of the tank along the motion")),
                        (self.depth_spin, tr("depth of the still water"))):
            s.setSpecialValueText(tr("not set"))             # 0 = not given yet (a new configuration)
            s.setToolTip(tr("Required: {what} (mm)").format(what=what))
        grid.addWidget(QLabel(tr("Tank width")), 0, 0, Qt.AlignRight)
        grid.addWidget(self.width_spin, 0, 1)
        grid.addWidget(QLabel(tr("Water depth")), 0, 2, Qt.AlignRight)
        grid.addWidget(self.depth_spin, 0, 3)
        self._watch(self.width_spin, self.depth_spin)
        self.roi_spins: dict[str, dict[str, QSpinBox]] = {}
        row = 1
        for key, label in (("roi", tr("Surface ROI")), ("roi_dots", tr("Dots ROI"))):
            lab = QLabel(f"<b>{label}</b>")
            lab.setStyleSheet(f"color: {ROI_COLORS[key].name()};")
            grid.addWidget(lab, row, 0, 1, 4)
            spins = {}
            for j, k in enumerate(("y_min", "y_max", "x_min", "x_max")):
                s = self._spin(1, 20000)
                s.valueChanged.connect(self._rois_to_preview)
                self._watch(s)
                spins[k] = s
                r, c = row + 1 + j // 2, 2 * (j % 2)        # y_min y_max / x_min x_max
                grid.addWidget(QLabel(k), r, c, Qt.AlignRight)
                grid.addWidget(s, r, c + 1)
            self.roi_spins[key] = spins
            row += 3
        tip = QLabel(tr("Tip: draw the ROIs on the frame →, and refine the surface ROI on the ROI view tab "
                     "(zoomed in)"))
        tip.setObjectName("mutedText")
        tip.setWordWrap(True)
        grid.addWidget(tip, row, 0, 1, 4)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        return g

    def _build_detection(self):
        g, f = self._group(tr("Surface detection"))
        self.channel_box = QComboBox()
        for ch, desc in CHANNELS.items():
            self.channel_box.addItem(f"{ch} — {tr(desc)}", ch)
        self.channel_box.addItem(tr("M zero crossing (V12)"), "M_zero_cross")
        self.direction_box = QComboBox()
        self.direction_box.addItem(tr("decreases into the liquid (_drop)"), "drop")
        self.direction_box.addItem(tr("increases into the liquid (_rise)"), "rise")
        f.addRow(tr("Filter"), with_info(self.channel_box, "filter", tr("Surface filters"),
                                     lambda: self.channel_box.currentData()))
        f.addRow("", with_info(self.direction_box, "direction", tr("Direction: _drop or _rise")))
        self.filter_label = QLabel()
        self.filter_label.setObjectName("mutedText")
        f.addRow("", self.filter_label)

        self.threshold_check = QCheckBox(tr("custom"))
        self.threshold_spin = self._spin(-1.0, 1.0, 0.0005, 4)
        self.threshold_check.toggled.connect(self.threshold_spin.setEnabled)
        thr_row = QWidget()
        h = QHBoxLayout(thr_row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.threshold_check)
        h.addWidget(self.threshold_spin, 1)
        f.addRow(tr("Threshold"), with_info(thr_row, "threshold", tr("Threshold")))

        self.color_row = QWidget()
        cr = QGridLayout(self.color_row)
        cr.setContentsMargins(0, 0, 0, 0)
        self.liquid_spins = [self._spin(0, 255) for _ in range(3)]
        self.air_spins = [self._spin(0, 255) for _ in range(3)]
        cr.addWidget(QLabel(tr("liquid RGB")), 0, 0)
        cr.addWidget(QLabel(tr("air RGB")), 1, 0)
        for j, sp in enumerate(self.liquid_spins):
            cr.addWidget(sp, 0, 1 + j)
        for j, sp in enumerate(self.air_spins):
            cr.addWidget(sp, 1, 1 + j)
        self.colors_from_cal = QPushButton(tr("From calibration"))
        self.colors_from_cal.setToolTip(tr("Colours measured at rest by `slosh calibrate` (calibration.json)"))
        self.colors_from_cal.clicked.connect(self._colors_from_calibration)
        cr.addWidget(self.colors_from_cal, 0, 4, 2, 1)
        self.color_field = with_info(self.color_row, "colors", tr("Liquid and air colours"))
        f.addRow(tr("Colours"), self.color_field)
        self._detection_form = f

        self.window_spin = self._spin(5, 5000, 10, suffix=" px")
        self.window_spin.setToolTip(tr("Half-height of the search around the previous frame's surface"))
        self.ymax_spin = self._spin(10, 20000, 10, suffix=" px")
        self.ymax_spin.setToolTip(tr("Row (inside the surface ROI) below which the surface is not searched"))
        self.margin_spin = self._spin(0, 500, 1, suffix=" px")
        self.margin_spin.setToolTip(tr("Columns ignored next to each wall (meniscus)"))
        f.addRow(tr("Search window"), with_info(self.window_spin, "search_window", tr("Search window"), stretch=False))
        f.addRow("y_max_search", with_info(self.ymax_spin, "y_max_search", "y_max_search", stretch=False))
        f.addRow(tr("Wall margin"), with_info(self.margin_spin, "wall_margin", tr("Wall margin"), stretch=False))
        self.crest_pct_spin = self._spin(0.0, 49.9, 0.5, 1, " %")
        self.crest_pct_spin.setToolTip(tr("Crest/trough of each frame: % of the columns ignored at each end "
                                       "(V12: 1 %; 0 = plain max/min)"))
        self._watch(self.crest_pct_spin)
        f.addRow(tr("Crest / trough"), with_info(self.crest_pct_spin, "crest_exclude", tr("Crest and trough: outliers left out"),
                                             stretch=False))
        self.y_ref_mode_box = QComboBox()
        self.y_ref_mode_box.addItem(tr("flat — one row for every column (V12)"), "flat")
        self.y_ref_mode_box.addItem(tr("tilted — the line fitted on the rest profile"), "tilted")
        self.y_ref_mode_box.currentIndexChanged.connect(self._schedule_roi_view)
        self._watch(self.y_ref_mode_box)
        f.addRow(tr("Still water"), with_info(self.y_ref_mode_box, "y_ref_mode", tr("Still water: flat or tilted"),
                                          current=lambda: self.y_ref_mode_box.currentData()))
        self.temporal_box = QComboBox()
        self.temporal_box.addItem(tr("robust — no extrapolation at the walls, no lock"), "robust")
        self.temporal_box.addItem(tr("v12 — exactly as MATLAB"), "v12")
        self.temporal_box.currentIndexChanged.connect(self._schedule_roi_view)
        self._watch(self.temporal_box)
        f.addRow(tr("Temporal check"), with_info(self.temporal_box, "temporal_check", tr("Profile filter and jump test"),
                                             current=lambda: self.temporal_box.currentData()))
        self.enhance_check = QCheckBox(tr("enhance (low contrast)"))
        self.enhance_method = QComboBox()
        self.enhance_method.addItems(["tophat", "channel"])
        er = QWidget()
        h = QHBoxLayout(er)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.enhance_check)
        h.addWidget(self.enhance_method)
        h.addStretch(1)
        f.addRow(tr("Dots"), with_info(er, "dot_enhance", tr("Dot enhancement")))
        self._watch(self.channel_box, self.direction_box, self.threshold_check, self.threshold_spin,
                    *self.liquid_spins, *self.air_spins, self.window_spin, self.ymax_spin, self.margin_spin,
                    self.enhance_check, self.enhance_method)
        self.channel_box.currentIndexChanged.connect(self._filter_changed)
        self.direction_box.currentIndexChanged.connect(self._filter_changed)
        return g

    def _build_reading_output(self):
        g, f = self._group(tr("Video reading and outputs"))
        self.decoder_box = QComboBox()
        for d in DECODERS:
            self.decoder_box.addItem(f"{d} — {decoder_info(d)}", d)
        self.decoder_box.setToolTip(tr("auto: colour matrix of the file (= MATLAB). opencv: BT.601 always."))
        self.read_mode_box = QComboBox()
        for m in READ_MODES:
            self.read_mode_box.addItem(m, m)
        self.read_mode_box.setToolTip(tr("seek: jump to t_start (fast). sequential: decode from the start (MATLAB parity)."))
        self.error_box = QComboBox()
        self.error_box.addItem(tr("std — cycle-to-cycle spread"), "std")
        self.error_box.addItem(tr("sem — standard error of the mean"), "sem")
        self.amplitude_box = QComboBox()
        self.amplitude_box.addItem(tr("peaks — mean of the semi-amplitudes (V12)"), "peaks")
        self.amplitude_box.addItem(tr("rms — √2 × RMS"), "rms")
        self.amplitude_box.addItem(tr("harmonic — 1st harmonic at the forcing frequency"), "harmonic")
        self.amplitude_box.setToolTip(tr("How X̂, Ŷ and θ̂ are measured on the steady-state window "
                                      "([output] amplitude_method).\nChanging it makes the processed videos "
                                      "out of date."))
        self.save_eta_check = QCheckBox(tr("profile η(x, t)"))
        self.save_eta_check.setToolTip(tr("Save the full surface profile η(x, t) (large file)"))
        self.save_fig_check = QCheckBox(tr("figures"))
        self.save_fig_check.setToolTip(tr("Save the .png figures"))
        self.prefix_edit = restrict(QLineEdit(), NAME_RX, 40)
        self.prefix_edit.setPlaceholderText(tr("e.g. 064 → cm_x_064_0960.png"))
        self.prefix_edit.setToolTip(tr("Goes into the figure file names: letters, digits, spaces and _ - . ( ) + only"))
        from .processing import jobs_tooltip
        self.jobs_spin = QSpinBox()
        self.jobs_spin.setRange(0, 64)
        self.jobs_spin.setSpecialValueText(tr("auto"))
        self.jobs_spin.setSuffix(tr(" at once"))
        self.jobs_spin.setToolTip(jobs_tooltip() + tr("\n\nSaved in the configuration ([processing] jobs): "
                                  "a number applies on every computer\nthat processes this series; auto adapts "
                                  "to each one."))
        f.addRow(tr("Decoder"), with_info(self.decoder_box, "decoder", tr("Video decoders"),
                                      lambda: self.decoder_box.currentData()))
        f.addRow(tr("Reading"), with_info(self.read_mode_box, "read_mode", tr("Reading mode")))
        f.addRow(tr("Parallel videos"), self.jobs_spin)
        f.addRow(tr("Amplitude"), with_info(self.amplitude_box, "amplitude_method", tr("Amplitude method"),
                                        lambda: self.amplitude_box.currentData()))
        f.addRow(tr("Error bars"), with_info(self.error_box, "error_type", tr("Error bars")))
        ow = QWidget()
        h = QHBoxLayout(ow)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.save_eta_check)
        h.addWidget(self.save_fig_check)
        h.addStretch(1)
        f.addRow(tr("Files"), with_info(ow, "files", tr("Optional outputs")))
        f.addRow(tr("Figure prefix"), self.prefix_edit)
        self._watch(self.decoder_box, self.read_mode_box, self.error_box, self.amplitude_box, self.save_eta_check,
                    self.save_fig_check, self.prefix_edit, self.jobs_spin)
        return g

    def _build_calibration(self):
        g, f = self._group(tr("Calibration (slosh calibrate)"))
        self.wall_video_edit = QLineEdit()
        self.wall_video_edit.setPlaceholderText(tr("first run"))
        self.wall_video_edit.setToolTip(tr("Frequency code (0900) or path of the video where walls and dots are clicked"))
        self.wall_frame_spin = self._spin(1, 10_000_000)
        self.decay_edit = QLineEdit()
        self.decay_edit.setPlaceholderText(tr("the only *_<f>d video next to the runs"))
        self.rest_start_spin = self._spin(0, 1e6, 1, 1, " s")
        self.rest_frames_spin = self._spin(1, 100000)
        self.px_spin = self._spin(1e-6, 100.0, 0.001, 9, " mm/px")
        self.dots_check = QCheckBox(tr("from the dot distance"))
        self.dots_check.setToolTip(tr("Measure the scale from the real distance between the two dots"))
        self.dots_spin = self._spin(0.1, 100000, 1, 2, " mm")
        self.dots_check.toggled.connect(self.dots_spin.setEnabled)
        self.scale_from_box = QComboBox()
        for key, text in SCALE_FROM_TEXT.items():
            self.scale_from_box.addItem(text, key)
        f.addRow(tr("Scale from"), with_info(self.scale_from_box, "scale_from", tr("Scale (mm per pixel)"),
                                         current=lambda: self.scale_from_box.currentData()))
        f.addRow(tr("Wall video"), self.wall_video_edit)
        f.addRow(tr("Wall frame"), self.wall_frame_spin)
        f.addRow(tr("Free-decay video"), self.decay_edit)
        f.addRow(tr("Rest from"), self.rest_start_spin)
        f.addRow(tr("Rest frames"), self.rest_frames_spin)
        f.addRow(tr("Scale"), self.px_spin)
        dr = QWidget()
        h = QHBoxLayout(dr)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.dots_check)
        h.addWidget(self.dots_spin, 1)
        f.addRow("", dr)
        self._watch(self.wall_video_edit, self.wall_frame_spin, self.decay_edit, self.rest_start_spin,
                    self.rest_frames_spin, self.px_spin, self.dots_check, self.dots_spin, self.scale_from_box)
        return g

    def _build_runs(self):
        g = QGroupBox(tr("Runs (steady-state window of each video)"))
        v = QVBoxLayout(g)
        self.runs = QTableWidget(0, 8)
        self.runs.setHorizontalHeaderLabels([tr("Frequency"), "Ω", tr("t start (s)"), tr("t end (s)"),
                                             "y_max_search", "x_min", "x_max", tr("Video")])
        tips = [tr("Code of the video (0900 = 0.900)"), tr("Ω (from the code)"), tr("Start of the steady state"),
                tr("End of the steady state"), tr("Optional: y_max_search for this frequency"),
                tr("Optional: narrower surface ROI for this frequency"), tr("Optional: narrower surface ROI"),
                tr("Whether the video file exists")]
        for c, t in enumerate(tips):
            self.runs.horizontalHeaderItem(c).setToolTip(t)
        self.runs.verticalHeader().setVisible(False)
        self.runs.setSelectionBehavior(QAbstractItemView.SelectRows)
        hdr = self.runs.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(7, QHeaderView.Stretch)
        self.runs.setMinimumHeight(220)
        # each cell only takes what its column means: letters are not typed in
        self._run_delegates = {0: NumericDelegate(FREQ_CODE_RX, self.runs, 4)}
        for c in (2, 3):
            self._run_delegates[c] = NumericDelegate(DECIMAL_RX, self.runs)
        for c in (4, 5, 6):
            self._run_delegates[c] = NumericDelegate(INT_RX, self.runs, 6)
        for c, d in self._run_delegates.items():
            self.runs.setItemDelegateForColumn(c, d)
        self.runs.itemChanged.connect(self._run_item_changed)
        self.runs.currentCellChanged.connect(lambda *_: self._rois_to_preview())
        add = QPushButton(tr("Add"))
        add.clicked.connect(lambda: self._add_run("", "", ""))
        rem = QPushButton(tr("Remove"))
        rem.clicked.connect(self._remove_runs)
        find = QPushButton(tr("Find videos"))
        find.setToolTip(tr("Add a row for every video that matches the pattern and is not listed yet"))
        find.clicked.connect(self._find_videos)
        sort = QPushButton(tr("Sort"))
        sort.clicked.connect(self._sort_runs)
        h = QHBoxLayout()
        for b in (add, rem, find, sort):
            h.addWidget(b)
        h.addStretch(1)
        v.addLayout(h)
        v.addWidget(self.runs)
        v.addWidget(self._build_motion())
        return g

    def _build_motion(self) -> QWidget:
        """Motion of the selected run's video over time: click to set t start / t end."""
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
        from matplotlib.figure import Figure
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 4, 0, 0)
        h = QHBoxLayout()
        self.motion_button = QPushButton(tr("Show the motion over the video"))
        self.motion_button.setToolTip(tr("How much the liquid (surface ROI) and the tank (dots ROI) move along the "
                                      "video of the selected run (10–30 s to compute).\nThe steady state is where "
                                      "the liquid curve is flat, after the start-up and before the motor stops.\n"
                                      "Then: left click = t start, right click = t end of the selected run."))
        self.motion_button.clicked.connect(self.compute_motion)
        self.motion_label = QLabel("")
        self.motion_label.setObjectName("mutedText")
        self.motion_label.setWordWrap(True)
        h.addWidget(self.motion_button)
        h.addWidget(self.motion_label, 1)
        v.addLayout(h)
        self.motion_fig = Figure(figsize=(5, 1.9))
        self.motion_canvas = FigureCanvasQTAgg(self.motion_fig)
        self.motion_canvas.setMinimumHeight(150)
        self.motion_canvas.setVisible(False)
        self.motion_canvas.mpl_connect("button_press_event", self._motion_clicked)
        v.addWidget(self.motion_canvas)
        self.runs.currentCellChanged.connect(lambda *_: self._draw_motion())
        return w

    # ---- motion of a run's video
    def _selected_run(self) -> tuple[int, str, Path | None]:
        r = self.runs.currentRow()
        if r < 0 and self.runs.rowCount():
            r = 0
        it = self.runs.item(r, 0) if r >= 0 else None
        code = it.text().strip() if it else ""
        return r, code, (self._video_of(code) if code else None)

    def _form_roi(self, key: str) -> Roi | None:
        s = self.roi_spins[key]
        try:
            roi = Roi.from_matlab(s["y_min"].value(), s["y_max"].value(), s["x_min"].value(), s["x_max"].value())
        except Exception:  # noqa: BLE001
            return None
        return None if roi == readiness.PLACEHOLDER_ROI or roi.h <= 1 or roi.w <= 1 else roi

    def compute_motion(self):
        _r, code, video = self._selected_run()
        if video is None or not video.is_file():
            self.motion_label.setText(tr("Select a run whose video exists.") if code else tr("Add a run first."))
            return
        if self._motion_job is not None:
            self._motion_job.cancelled = True
        self._motion_token += 1
        job = _MotionJob(self._motion_token, video, self._form_roi("roi"), self._form_roi("roi_dots"))
        job.signals.progress.connect(self._motion_progress)
        job.signals.done.connect(self._motion_done)
        self._motion_job = job
        self.motion_button.setEnabled(False)
        self.motion_label.setText(tr("Reading {name}…").format(name=video.name))
        self._motion_pool.start(job)

    def _motion_progress(self, token, done, total):
        if token == self._motion_token:
            self.motion_label.setText(tr("Reading the video… {done} / {total} key frames").format(done=done, total=total))

    def _motion_done(self, token, video, prof, err):
        if token != self._motion_token:
            return
        self._motion_job = None
        self.motion_button.setEnabled(True)
        if prof is None or not len(prof.t):
            self.motion_label.setText(tr("Could not read the motion: {v}").format(v=err or 'no frames'))
            return
        self._motion[video] = prof
        self._draw_motion()
        QTimer.singleShot(0, lambda: self.form_scroll.ensureWidgetVisible(self.motion_canvas, 0, 10))

    def _draw_motion(self):
        if not hasattr(self, "motion_canvas"):
            return
        r, code, video = self._selected_run()
        prof = self._motion.get(str(video)) if video is not None else None
        self.motion_canvas.setVisible(prof is not None)
        if prof is None:
            if video is not None and self.motion_button.isEnabled():
                self.motion_label.setText(tr("{code}: click to see how the video moves over time").format(code=code)
                                          if video.is_file() else "")
            return
        pal = self.palette()
        fg, bg = pal.color(QPalette.WindowText).name(), pal.color(QPalette.Base).name()
        fig = self.motion_fig
        fig.clear()
        fig.set_facecolor(pal.color(QPalette.Window).name())
        ax = fig.add_subplot(111)
        ax.set_facecolor(bg)
        ax.plot(prof.t, prof.liquid, color=tr("#1f6fd1"), lw=1.2, label=tr("liquid (surface ROI)"))
        ax.plot(prof.t, prof.tank, color="#e07b1a", lw=1.0, alpha=0.8, label=tr("tank (dots ROI)"))
        t0, t1 = self._row_times(r)
        if t0 is not None and t1 is not None and t1 > t0:
            ax.axvspan(t0, t1, color="#2ca02c", alpha=0.2, lw=0, label=f"{code}: {t0:g}–{t1:g} s")
        for t in (t0, t1):
            if t is not None:
                ax.axvline(t, color="#2ca02c", lw=1.2)
        ax.set_xlim(0, max(prof.duration, float(prof.t.max())))
        ax.set_ylim(bottom=0)
        ax.set_xlabel(tr("time (s)"), color=fg, fontsize=8)
        ax.tick_params(colors=fg, labelsize=7)
        for s in ax.spines.values():
            s.set_color(fg)
        leg = ax.legend(fontsize=7, loc="upper right", facecolor=bg, edgecolor=fg, labelcolor=fg)
        leg.get_frame().set_linewidth(0.4)
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            fig.tight_layout(pad=0.4)
        self.motion_canvas.draw_idle()
        self.motion_label.setText(tr("{name} ({duration:.0f} s) — left click: t start, right click: t end of {code}").format(name=Path(str(video)).name, duration=prof.duration, code=code))

    def _row_times(self, r: int) -> tuple[float | None, float | None]:
        out = []
        for c in (2, 3):
            it = self.runs.item(r, c) if r >= 0 else None
            try:
                out.append(float(it.text().strip().replace(",", ".")) if it and it.text().strip() else None)
            except ValueError:
                out.append(None)
        return out[0], out[1]

    def _motion_clicked(self, ev):
        r, code, video = self._selected_run()
        if ev.xdata is None or r < 0 or ev.button not in (1, 3):
            return
        col = 2 if ev.button == 1 else 3
        t = max(0.0, round(float(ev.xdata), 1))
        self.runs.item(r, col).setText(f"{t:g}")              # itemChanged: dirty + redraw
        prof = self._motion.get(str(video))
        if prof is not None and prof.fps:                       # show that moment on the frame
            if self.preview_video.findData(str(video)) >= 0:
                self.preview_video.setCurrentIndex(self.preview_video.findData(str(video)))
            self.preview_tabs.setCurrentIndex(0)
            self.preview_frame.setValue(max(1, int(round(t * prof.fps)) + 1))

    def _build_preview(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(8, 0, 0, 0)
        top = QHBoxLayout()
        self.preview_video = QComboBox()
        self.preview_video.setToolTip(tr("Video shown"))
        self.preview_video.activated.connect(lambda *_: self._load_preview())
        self.preview_frame = self._spin(1, 10_000_000)
        self.preview_frame.setValue(5)
        self.preview_frame.setPrefix(tr("frame "))
        self.preview_frame.valueChanged.connect(lambda *_: self._load_preview())
        top.addWidget(self.preview_video, 1)
        top.addWidget(self.preview_frame)
        v.addLayout(top)
        self.preview_tabs = QTabWidget()
        self.preview_tabs.setDocumentMode(True)
        v.addWidget(self.preview_tabs, 1)

        # tab 1: the whole frame with the ROIs
        frame_tab = QWidget()
        fv = QVBoxLayout(frame_tab)
        fv.setContentsMargins(0, 6, 0, 0)
        self.preview = RoiPreview()
        self.preview.setToolTip(ZOOM_TIP)
        self.preview.roi_drawn.connect(self._roi_drawn)
        fv.addWidget(self.preview, 1)
        dr = QHBoxLayout()
        self.draw_buttons = {}
        for key in ("roi", "roi_dots"):
            b = QPushButton(tr("Draw {ROI_NAMES}").format(ROI_NAMES=ROI_NAMES[key]))
            b.setCheckable(True)
            b.setToolTip(tr("Then drag a rectangle on the frame (zoom in first with the wheel to place it to the pixel)"))
            b.toggled.connect(lambda on, k=key: self._draw_mode(k, on))
            self.draw_buttons[key] = b
            dr.addWidget(b)
        dr.addStretch(1)
        fv.addLayout(dr)
        self.preview_tabs.addTab(frame_tab, tr("Frame and ROIs"))

        # tab 2: what the processing sees (the animation of Processing, on this frame)
        roi_tab = QWidget()
        rv = QVBoxLayout(roi_tab)
        rv.setContentsMargins(0, 6, 0, 0)
        rv.setSpacing(4)
        self.roi_caption = QLabel(" ")
        self.roi_caption.setObjectName("frameCaption")
        self.roi_caption.setWordWrap(True)
        self.roi_view = RoiDrawView()
        self.roi_view.setMinimumSize(160, 100)
        self.roi_view.set_placeholder(tr("The surface ROI with the detection appears here."))
        self.roi_view.setToolTip(tr("Same drawing as the Processing animation: liquid, surface (red), walls (blue), "
                                 "columns used (cyan), still water y_ref (orange), tank centre (green), "
                                 "dots and centre of mass") + "\n" + ZOOM_TIP)
        self.roi_view.rect_drawn.connect(self._roi_view_rect)
        self.roi_view.row_clicked.connect(self._roi_view_row)
        self.roi_view.hovered.connect(self._roi_view_hover)
        self.roi_view.draw_cancelled.connect(lambda: self._roi_view_mode(None, True))
        self._roi_view_geom: dict | None = None      # the ROI shown (set by _update_roi_view)
        # drawing on the zoomed ROI: finer than on the whole frame
        draw = QHBoxLayout()
        self.roi_view_buttons = {}
        for mode, text, tip in (
                ("roi", tr("Draw the surface ROI here"),
                 tr("Drag a rectangle inside this view: it becomes the surface ROI (a pixel of the video is "
                 "bigger here than on the whole frame). Esc cancels, Ctrl+Z undoes.")),
                ("ymax", tr("Set y_max_search here"),
                 tr("Click the row below which the surface is not searched. Esc cancels, Ctrl+Z undoes."))):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setToolTip(tip)
            b.toggled.connect(lambda on, m=mode: self._roi_view_mode(m, on))
            self.roi_view_buttons[mode] = b
            draw.addWidget(b)
        draw.addStretch(1)
        self.roi_cursor = QLabel(" ")
        self.roi_cursor.setObjectName("mutedText")
        self.roi_cursor.setToolTip(tr("Pixel under the pointer, in the coordinates of the video (as the ROI fields)"))
        draw.addWidget(self.roi_cursor)
        opts = QHBoxLayout()
        self.roi_channel_check = QCheckBox(tr("Show the filter channel"))
        self.roi_channel_check.setToolTip(tr("Grey levels of the channel the filter uses (bright = high value): "
                                          "the surface should be a clear edge"))
        self.roi_channel_check.toggled.connect(lambda *_: self._schedule_roi_view(0))
        opts.addWidget(self.roi_channel_check)
        opts.addStretch(1)
        self.roi_info = QLabel()
        self.roi_info.setObjectName("mutedText")
        self.roi_info.setWordWrap(True)
        rv.addWidget(self.roi_caption)
        rv.addWidget(self.roi_view, 1)
        rv.addLayout(draw)
        rv.addLayout(opts)
        rv.addWidget(self.roi_info)
        self.preview_tabs.addTab(roi_tab, tr("ROI view (as processed)"))
        self.preview_tabs.setTabToolTip(1, tr("The detection run on this frame with the settings of the form "
                                           "(also before saving).\nIt imitates the processing once it follows the "
                                           "surface; the Replay of the Processing page shows the real "
                                           "frame-by-frame result."))
        self.preview_tabs.currentChanged.connect(lambda *_: self._schedule_roi_view(0))

        self._preview_img = None
        self._preview_fps = 60.0
        self._cal_cache: tuple | None = None
        self._roi_timer = QTimer(self, singleShot=True, timeout=self._update_roi_view)
        return w

    # ================================================================ files
    def set_folder(self, folder: Path | None):
        self.folder = folder
        self._fill_file_box()

    def _fill_file_box(self):
        cur = self.doc.path if self.doc else None
        self.file_box.blockSignals(True)
        self.file_box.clear()
        paths = config_candidates(self.folder)
        if cur is not None and not any(_same(cur, p) for p in paths):
            paths.insert(0, cur)
        for p in paths:
            self.file_box.addItem(f"{p.name}   —   {p.parent}", p)
        if cur is None:
            self.file_box.insertItem(0, tr("(new configuration — not saved yet)") if self.doc else tr("Choose a configuration…"),
                                     None)
            self.file_box.setCurrentIndex(0)
        else:
            for i in range(self.file_box.count()):
                if self.file_box.itemData(i) is not None and _same(self.file_box.itemData(i), cur):
                    self.file_box.setCurrentIndex(i)
        self.file_box.blockSignals(False)

    def _confirm_discard(self) -> bool:
        """True when there are no unsaved changes, or the user saves/discards them."""
        if not self.dirty:
            return True
        ans = QMessageBox.question(self, tr("Unsaved changes"), tr("The configuration has unsaved changes. Save them?"),
                                   QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if ans == QMessageBox.Save:
            return self.save()
        return ans == QMessageBox.Discard

    def open(self, path, force: bool = False) -> bool:
        if path is None:
            return False
        path = Path(path)
        if self.doc and self.doc.path and _same(self.doc.path, path) and not force and not self.dirty:
            return True
        if not force and not self._confirm_discard():
            self._fill_file_box()
            return False
        try:
            doc = ConfigDoc.load(path)
        except Exception as e:  # noqa: BLE001 — shown to the user
            QMessageBox.warning(self, tr("Configuration"), tr("Could not read {name}:\n{name__}: {e}").format(name=path.name, name__=type(e).__name__, e=e))
            self._fill_file_box()
            return False
        self.doc = doc
        _remember_config(path)
        self.series_bar.hide()
        self._fill(doc.values())
        self._reset_history()
        self._fill_file_box()
        if doc.converted:
            self._banner(tr("This file uses the old (Portuguese) names. It will be saved with the current names "
                         "(its comments are lost in the conversion)."))
        else:
            self._banner("")
        self.config_opened.emit(path)
        self.edited.emit()
        return True

    def new(self, video_pattern: Path | None = None, name: str = "new_test", codes: list[str] | None = None) -> bool:
        """New configuration. With ``video_pattern`` (``…/064_4000_{freq}.mp4``, from
        the Home page) the videos are filled in and every video found becomes a run
        (only ``codes`` when given: the videos selected on Home)."""
        if not self._confirm_discard():
            return False
        name, ok = QInputDialog.getText(self, tr("New configuration"), tr("Name of the test series (e.g. 064_4000):"),
                                        text=name)
        if not ok or not name.strip():
            return False
        name = safe_name(name).replace(" ", "_")
        if not name:
            return False
        self.doc = ConfigDoc.new(name)
        v = self.doc.values()
        v["paths"]["output_data"] = (results_dir() / name / "data").as_posix()
        v["paths"]["output_figures"] = (results_dir() / name / "figures").as_posix()
        if video_pattern is not None:
            v["paths"]["video"] = Path(video_pattern).as_posix()
        self._fill(v)
        self._fill_file_box()
        self._changed()
        self.series_bar.set_candidates(config_candidates(self.folder or (Path(video_pattern).parent
                                                                         if video_pattern is not None else None)))
        if video_pattern is None:
            self._banner(tr("New configuration: fill in the videos, the ROIs and the runs, then Save "
                         "(choose where the .toml goes)."))
            self._reset_history(saved=False)
            return True
        if codes:
            self.add_runs(codes)
        else:
            self._find_videos()
        self._reset_history(saved=False)
        self._banner(tr("New configuration for the videos of {name}: {rowCount} runs listed. Follow the steps of the guide above.").format(name=Path(video_pattern).parent.name, rowCount=self.runs.rowCount()))
        self.edited.emit()
        return True

    def add_runs(self, codes: list[str]) -> list[str]:
        """Adds a row for each code not listed yet (window: the whole video, to change); returns those added."""
        listed = {self.runs.item(r, 0).text().strip() for r in range(self.runs.rowCount()) if self.runs.item(r, 0)}
        added = [c for c in codes if c not in listed]
        for c in added:
            self._add_run(c, *self._full_window(c))
        if added:
            self.runs.setCurrentCell(self.runs.rowCount() - len(added), 2)
            self._status(tr("{len} run(s) added ({join}) with the whole video as their window: change t start and t end to the steady-state window of each video.").format(len=len(added), join=', '.join(added)))
            self.edited.emit()
        return added

    # ================================================================ set-up guide
    def run_codes(self) -> list[str]:
        return [self.runs.item(r, 0).text().strip() for r in range(self.runs.rowCount())
                if self.runs.item(r, 0) and self.runs.item(r, 0).text().strip()]

    def guide_checks(self) -> dict[str, str | None]:
        """What each step of the set-up guide still needs, from the form as it is now
        (None = done). Steps: videos, tank, rois, runs, results, save."""
        out: dict[str, str | None] = {}
        if self.doc is None:
            return {k: tr("No configuration open") for k in ("videos", "tank", "rois", "runs", "results", "save")}
        pat = self.video_edit.text().strip()
        vids = self._existing_videos() if "{freq}" in pat else []
        out["videos"] = (None if any(not c.endswith("d") for c, _ in vids) else
                         tr("Give the video pattern with {freq} (Pick a video…)") if tr("{freq}") not in pat else
                         tr("No video matches the pattern"))
        missing = [n for n, s in (("tank width", self.width_spin), ("water depth", self.depth_spin)) if s.value() <= 0]
        out["tank"] = (None if not missing else tr("Set the tank width and the water depth") if len(missing) == 2
                      else tr("Set the tank width") if missing[0] == "tank width" else tr("Set the water depth"))
        size = None
        if self._preview_img is not None:
            size = (self._preview_img.shape[1], self._preview_img.shape[0])
        elif vids:
            size = readiness.video_size(vids[0][1])
        why = []
        for key, name in (("roi", tr("surface ROI")), ("roi_dots", tr("dots ROI"))):
            s = self.roi_spins[key]
            roi = Roi.from_matlab(s["y_min"].value(), s["y_max"].value(), s["x_min"].value(), s["x_max"].value())
            w = readiness.roi_problem(name, roi, size)
            if w:
                why.append(w)
        msg = "; ".join(why)
        out["rois"] = (msg[0].upper() + msg[1:] + tr(" — draw it on the frame (Draw … buttons)")) if why else None
        rows = []
        for r in range(self.runs.rowCount()):
            code = self.runs.item(r, 0).text().strip() if self.runs.item(r, 0) else ""
            t0, t1 = self._row_times(r)
            if code and (t0 is None or t1 is None or t1 <= t0):
                rows.append(code)
        out["runs"] = (tr("Add at least one run") if not self.run_codes() else
                       tr("t start / t end missing or wrong for {join}").format(join=', '.join(rows[:6])) + ("…" if len(rows) > 6 else "")
                       if rows else None)
        out["results"] = None if self.data_edit.text().strip() else tr("Choose the results folder (data)")
        out["save"] = (tr("Save the configuration (Save)") if self.doc.path is None or self.dirty else None)
        return out

    def focus_section(self, step: str):
        """Scrolls to the part of the form of a guide step and highlights it."""
        for key, (group, _w) in self.sections.items():
            group.setProperty("guide", False)
        if step not in self.sections:
            for group, _w in self.sections.values():
                group.style().unpolish(group)
                group.style().polish(group)
            return
        group, widget = self.sections[step]
        group.setProperty("guide", True)
        for g, _w in self.sections.values():
            g.style().unpolish(g)
            g.style().polish(g)
        self.form_scroll.ensureWidgetVisible(group, 0, 0)
        self.form_scroll.ensureWidgetVisible(widget, 0, 60)
        if step == "rois":
            self.preview_tabs.setCurrentIndex(0)
        if step == "runs" and self.runs.rowCount():
            r = next((r for r in range(self.runs.rowCount()) if None in self._row_times(r)), 0)
            self.runs.setCurrentCell(r, 2)
        widget.setFocus()

    def _browse(self):
        from .processing import library_folder
        start = str(self.folder or library_folder())
        p, _ = QFileDialog.getOpenFileName(self, tr("Configuration file"), start, tr("TOML (*.toml);;All files (*)"))
        if p:
            self.open(Path(p))

    def save(self) -> bool:
        if self.doc is None:
            return False
        if self.doc.path is None:
            return self.save_as()
        return self._save_to(self.doc.path)

    def save_as(self) -> bool:
        if self.doc is None:
            return False
        name = self.name_edit.text().strip() or "config"
        from .processing import library_folder
        start = self.doc.path or (library_folder() / f"{name}.toml")
        p, _ = QFileDialog.getSaveFileName(self, tr("Save configuration"), str(start), tr("TOML (*.toml)"))
        if not p:
            return False
        p = Path(p)
        if p.suffix.lower() != ".toml":
            p = p.with_suffix(".toml")
        old_base = self.doc.path.parent if self.doc.path else None
        if old_base is not None and not _same_dir(old_base, p.parent):
            self._rebase_paths(old_base, p.parent)             # relative paths keep pointing to the same places
        return self._save_to(p)

    def _save_to(self, path: Path) -> bool:
        """Saves only a valid configuration. Every problem is listed at once: the
        bad cells of every run row, then everything the loader finds in the rest
        of the form (a missing value, a value out of range…)."""
        errors: list[str] = []
        self._whole_video = []
        values = self._relative(self._collect(errors), path.parent)
        try:                                   # the rest of the form, checked as `slosh run` reads it
            trial = ConfigDoc(__import__("tomlkit").parse(self.doc.dumps()), self.doc.path)
            trial.update(copy.deepcopy(values))
            trial.validate(path)
        except ConfigError as e:
            errors += e.errors
        except Exception as e:  # noqa: BLE001 — e.g. unreadable text
            errors.append(f"{type(e).__name__}: {e}")
        if errors:
            self._show_errors(errors)
            return False
        self.doc.update(values)
        try:
            self.doc.save(path)
        except Exception as e:  # noqa: BLE001 — shown to the user, the file is not touched
            self._status(tr("Not saved: {e}").format(e=e), error=True)
            QMessageBox.warning(self, tr("Configuration not saved"),
                                tr("The configuration has an error and was NOT saved:\n\n{e}").format(e=e))
            return False
        _remember_config(path)
        self._record_timer.stop()
        before = self._snapshot()                 # the form as it was (the runs as typed)
        self._filling = True
        self._fill(self.doc.values())
        self._filling = False
        self.dirty = False
        self._saved_state = self._snapshot()
        self.series_bar.hide()
        if before != self._saved_state:           # saving normalised something: undo goes back to it
            self.history.push(self._saved_state)
        self._update_undo_buttons()
        self._update_title()
        self._fill_file_box()
        self._banner("")
        self._problems = []
        self.problems_button.hide()
        if self.problems_dialog is not None:
            self.problems_dialog.close()
        whole = self._whole_video
        if whole:
            self._status(tr("Saved: {path}\nThe whole video is the time window of {join}{v}: change t start / t end to the steady-state window when you know it.").format(path=path, join=', '.join(whole[:10]), v=' …' if len(whole) > 10 else ''))
        else:
            self._status(tr("Saved: {path}").format(path=path))
        self.message.emit(tr("Configuration saved: {name}").format(name=path.name))
        self.config_saved.emit(path)
        self.edited.emit()
        return True

    MAX_ERRORS_SHOWN = 20

    def _show_errors(self, errors: list[str]):
        """All the problems that keep the configuration from being saved: the first one in the
        status line under the form, the whole list in a floating window (gui.problems_dialog) that can
        be moved, resized and closed while the form is fixed."""
        n = len(errors)
        self._problems = list(errors)
        head = tr("Not saved: ") + (tr("1 problem") if n == 1 else tr("{n} problems").format(n=n))
        self._status(f"{head} — {errors[0]}" + (tr(" (the list is in its window)") if n > 1 else ""), error=True)
        self.problems_button.show()
        self._show_problems_window(errors)

    def _show_problems_window(self, errors: list[str]):
        if not errors:
            return
        if self.problems_dialog is None:
            from .problems_dialog import ProblemsDialog
            self.problems_dialog = ProblemsDialog(self)
        self.problems_dialog.show_problems(errors)

    # ================================================================ widgets <-> values
    def _set_enabled(self, on: bool):
        for i in range(self.form_layout.count()):
            w = self.form_layout.itemAt(i).widget()
            if w is not None:
                w.setEnabled(on)
        for b in (self.save_button, self.save_as_button, self.reload_button):
            b.setEnabled(on)

    def _fill(self, v: dict):
        self._filling = True
        try:
            self.name_edit.setText(str(v[""]["name"]))
            self.description_edit.setText(str(v[""].get("description", "")))
            for k, b in self.analysis_boxes.items():
                b.setChecked(bool(v.get("analysis", {}).get(k, k != "rotation")))
            self._analysis_toggled()
            p = v["paths"]
            self.video_edit.setText(str(p["video"]))
            self.data_edit.setText(str(p["output_data"]))
            self.figures_edit.setText(str(p["output_figures"]))
            self.calib_edit.setText(str(p["calibration"] or ""))
            self.width_spin.setValue(float(v["tank"]["width_mm"]))
            self.depth_spin.setValue(float(v["tank"]["water_depth_mm"]))
            for key in ("roi", "roi_dots"):
                for k, s in self.roi_spins[key].items():
                    s.setValue(int(v[key][k]))
            d = v["detection"]
            ch, direction = parse_mode(d["filter_mode"])
            if direction == "zero_cross":
                self._select(self.channel_box, "M_zero_cross")
            else:
                self._select(self.channel_box, ch)
                self._select(self.direction_box, direction)
            self.threshold_check.setChecked(d["threshold"] is not None)
            self.threshold_spin.setEnabled(d["threshold"] is not None)
            self.threshold_spin.setValue(float(d["threshold"] or 0.0))
            for spins, key, default in ((self.liquid_spins, "liquid_rgb", (255, 199, 0)),
                                        (self.air_spins, "air_rgb", (255, 250, 183))):
                for s, x in zip(spins, d[key] or default):
                    s.setValue(int(x))
            self.window_spin.setValue(int(d["search_window"]))
            self.ymax_spin.setValue(int(d["y_max_search"]))
            self.margin_spin.setValue(int(d["wall_margin_px"]))
            self.crest_pct_spin.setValue(float(d["crest_trough_exclude_pct"]))
            self.y_ref_mode_box.setCurrentIndex(max(0, self.y_ref_mode_box.findData(str(d.get("y_ref_mode", "flat")))))
            self.temporal_box.setCurrentIndex(
                max(0, self.temporal_box.findData(str(d.get("temporal_check", "robust")))))
            self.enhance_check.setChecked(bool(d["dot_enhance"]))
            self.enhance_method.setCurrentText(str(d["dot_enhance_method"]))
            self._select(self.decoder_box, v["reading"]["decoder"])
            self._select(self.read_mode_box, v["reading"]["mode"])
            jobs = v.get("processing", {}).get("jobs", "auto")
            self.jobs_spin.setValue(0 if str(jobs) == "auto" else int(jobs))
            o = v["output"]
            self._select(self.error_box, o["error_type"])
            self._select(self.amplitude_box, o.get("amplitude_method", "peaks"))
            self.save_eta_check.setChecked(bool(o["save_eta"]))
            self.save_fig_check.setChecked(bool(o["save_figures"]))
            self.prefix_edit.setText(str(o["figure_prefix"]))
            c = v["calibration"]
            self.wall_video_edit.setText(str(c["wall_video"]))
            self.wall_frame_spin.setValue(int(c["wall_frame"]))
            self.decay_edit.setText(str(c["decay_video"]))
            self.rest_start_spin.setValue(float(c["rest_start_s"]))
            self.rest_frames_spin.setValue(int(c["rest_frames"]))
            self.px_spin.setValue(float(c["px_to_mm"]))
            self.dots_check.setChecked(c["dots_distance_mm"] is not None)
            self.dots_spin.setEnabled(c["dots_distance_mm"] is not None)
            self.dots_spin.setValue(float(c["dots_distance_mm"] or 300.0))
            i = self.scale_from_box.findData(str(c.get("scale_from", "auto")))
            self.scale_from_box.setCurrentIndex(max(0, i))

            self.runs.setRowCount(0)
            r = v["runs"]
            ymf = {str(k): x for k, x in v["detection"]["y_max_search_freq"].items()}
            rxf = {str(k): x for k, x in v["roi_x_freq"].items()}
            for f, a, b in zip(r["freq"], r["t_start"], r["t_end"]):
                xs = rxf.get(str(f), ("", ""))
                self._add_run(str(f), a, b, ymf.get(str(f), ""), xs[0], xs[1])
        finally:
            self._filling = False
        self._set_enabled(True)
        self.dirty = False
        self._update_title()
        self._filter_changed()
        self._videos_changed()
        self._update_override_note()
        self._status("")
        self._schedule_roi_view(0)

    @staticmethod
    def _select(box: QComboBox, data):
        i = box.findData(data)
        if i >= 0:
            box.setCurrentIndex(i)

    def filter_mode(self) -> str:
        ch = self.channel_box.currentData()
        return "M_zero_cross" if ch == "M_zero_cross" else f"{ch}_{self.direction_box.currentData()}"

    def _collect(self, errors: list | None = None) -> dict | None:
        """Widgets -> values (same shape as ConfigDoc.values).

        ``errors`` given: every problem of the run table is appended to it (all
        rows, all cells) and the values hold the good rows only. Without it: on
        a problem, the status line lists them all and None is returned."""
        own = errors is None
        errors = [] if own else errors
        v = self._collect_fields()
        d = v["detection"]
        self._collect_runs(v, d, errors)
        if own and errors:
            n = len(errors)
            self._status((tr("1 problem") if n == 1 else tr("{n} problems").format(n=n)) + tr(" in the runs:\n")
                         + "\n".join(f"• {e}" for e in errors[:self.MAX_ERRORS_SHOWN]), error=True)
            return None
        return v

    def _collect_fields(self) -> dict:
        """Every field of the form except the run table."""
        v = self.doc.values()
        v[""]["name"] = self.name_edit.text().strip()
        v[""]["description"] = self.description_edit.text().strip()
        v["analysis"] = {k: b.isChecked() for k, b in self.analysis_boxes.items()}
        p = v["paths"]
        p["video"] = self.video_edit.text().strip()
        p["output_data"] = self.data_edit.text().strip()
        p["output_figures"] = self.figures_edit.text().strip() or p["output_data"]
        p["calibration"] = self.calib_edit.text().strip() or None
        v["tank"]["width_mm"] = self.width_spin.value()
        v["tank"]["water_depth_mm"] = self.depth_spin.value()
        for key in ("roi", "roi_dots"):
            for k, s in self.roi_spins[key].items():
                v[key][k] = s.value()
        d = v["detection"]
        d["filter_mode"] = self.filter_mode()
        d["threshold"] = self.threshold_spin.value() if self.threshold_check.isChecked() else None
        if d["filter_mode"].startswith("color_"):
            d["liquid_rgb"] = [s.value() for s in self.liquid_spins]
            d["air_rgb"] = [s.value() for s in self.air_spins]
        d["search_window"] = self.window_spin.value()
        d["y_max_search"] = self.ymax_spin.value()
        d["wall_margin_px"] = self.margin_spin.value()
        d["crest_trough_exclude_pct"] = self.crest_pct_spin.value()
        d["y_ref_mode"] = self.y_ref_mode_box.currentData()
        d["temporal_check"] = self.temporal_box.currentData()
        d["dot_enhance"] = self.enhance_check.isChecked()
        d["dot_enhance_method"] = self.enhance_method.currentText()
        v["reading"]["decoder"] = self.decoder_box.currentData()
        v["reading"]["mode"] = self.read_mode_box.currentData()
        v.setdefault("processing", {})["jobs"] = self.jobs_spin.value() or "auto"
        o = v["output"]
        o["error_type"] = self.error_box.currentData()
        o["amplitude_method"] = self.amplitude_box.currentData()
        o["save_eta"] = self.save_eta_check.isChecked()
        o["save_figures"] = self.save_fig_check.isChecked()
        o["figure_prefix"] = self.prefix_edit.text().strip()
        c = v["calibration"]
        c["wall_video"] = self.wall_video_edit.text().strip()
        c["wall_frame"] = self.wall_frame_spin.value()
        c["decay_video"] = self.decay_edit.text().strip()
        c["rest_start_s"] = self.rest_start_spin.value()
        c["rest_frames"] = self.rest_frames_spin.value()
        c["px_to_mm"] = keep_precise(self.px_spin.value(), c.get("px_to_mm"), self.px_spin.decimals())
        c["dots_distance_mm"] = self.dots_spin.value() if self.dots_check.isChecked() else None
        c["scale_from"] = self.scale_from_box.currentData()
        return v

    def _collect_runs(self, v: dict, d: dict, errors: list) -> None:
        freqs, t0s, t1s, ymf, rxf = [], [], [], {}, {}
        first_bad = None
        for row in range(self.runs.rowCount()):
            cell = lambda c: (self.runs.item(row, c).text().strip() if self.runs.item(row, c) else "")  # noqa: E731
            f = cell(0)
            if not f and not cell(2) and not cell(3):
                continue                                       # empty row
            bad: list[str] = []

            def num(text, kind, name, required=True):
                try:
                    return parse_number(text, kind, name, lo=1 if kind == "int" else 0, required=required)
                except ValueError as e:
                    bad.append(str(e))
                    return None

            label = f or "?"
            if not re.fullmatch(r"[0-9]{4}", f):
                bad.append(tr("frequency code {f!r} must have 4 digits (0900 = 0.900)").format(f=f[:10]))
            t0_text, t1_text = cell(2), cell(3)
            if (not t0_text or not t1_text) and re.fullmatch(r"[0-9]{4}", f):
                w0, w1 = self._full_window(f)         # times not given: the whole video (changed later)
                if w1 != "":
                    t0_text, t1_text = t0_text or f"{w0:g}", t1_text or f"{w1:g}"
                    self._whole_video.append(f)
            a = num(t0_text, "float", tr("{label}: t start").format(label=label))
            b = num(t1_text, "float", tr("{label}: t end").format(label=label))
            if a is not None and b is not None and b <= a:
                bad.append(tr("{label}: t end ({b:g}) must be after t start ({a:g})").format(label=label, b=b, a=a))
            y = num(cell(4), "int", tr("{label}: y_max_search").format(label=label), required=False)
            x0 = x1 = None
            if cell(5) or cell(6):
                x0 = num(cell(5), "int", tr("{label}: x_min").format(label=label))
                x1 = num(cell(6), "int", tr("{label}: x_max").format(label=label))
                if x0 is not None and x1 is not None and x1 <= x0:
                    bad.append(tr("{label}: x_max ({x1}) must be larger than x_min ({x0})").format(label=label, x1=x1, x0=x0))
            if not bad and f in freqs:
                bad.append(tr("the frequency {f} is listed twice").format(f=f))
            if bad:
                errors += [tr("Runs, row {v}: {e}").format(v=row + 1, e=e) for e in bad]
                first_bad = row if first_bad is None else first_bad
                continue
            if y is not None:
                ymf[f] = y
            if x0 is not None:
                rxf[f] = [x0, x1]
            freqs.append(f)
            t0s.append(a)
            t1s.append(b)
        if first_bad is not None:
            self.runs.selectRow(first_bad)
        v["runs"] = {"freq": freqs, "t_start": t0s, "t_end": t1s}
        d["y_max_search_freq"] = ymf
        v["roi_x_freq"] = rxf

    # ================================================================ a new series from one set up
    def copy_series(self, base: Path, depth_mm: float) -> dict | None:
        """The settings of ``base`` into this new configuration (its name, videos and results folder
        stay); the runs of the frequencies found keep the windows of ``base``. Returns the report."""
        if self.doc is None:
            return None
        try:
            base_values = ConfigDoc.load(base).values()
        except Exception as e:  # noqa: BLE001 — shown to the user
            QMessageBox.warning(self, tr("Copy the settings"), tr("Could not read {name}:\n{e}").format(name=Path(base).name, e=e))
            return None
        codes = self.run_codes() or [c for c, _ in self._existing_videos()]
        self._record_timer.stop()
        self._record()                                   # undo goes back to the form before the copy
        values, rep = series_values(base_values, self._collect_fields(), depth_mm, codes)
        self._fill(values)
        if rep["new"]:
            self.add_runs(rep["new"])
        self.dirty = True
        self._update_title()
        self._record()
        self._banner(report_text(rep, depth_mm))
        self.message.emit(tr("Settings copied from {rep}").format(rep=rep['base']))
        self.edited.emit()
        return rep

    # ================================================================ undo / redo
    def _snapshot(self) -> dict | None:
        """The form as it is: the fields, and the run table cell by cell (rows being typed too)."""
        if self.doc is None:
            return None
        v = self._collect_fields()
        v["runs_raw"] = [[(self.runs.item(r, c).text() if self.runs.item(r, c) else "") for c in (0, 2, 3, 4, 5, 6)]
                         for r in range(self.runs.rowCount())]
        return v

    def _reset_history(self, saved: bool = True):
        self._record_timer.stop()
        state = self._snapshot()
        self.history.reset(state)
        self._saved_state = state if saved else None
        self._update_undo_buttons()

    def _record(self):
        if self.doc is None or self._restoring:
            return
        if self.history.push(self._snapshot()):
            self._update_undo_buttons()

    def _restore(self, state: dict):
        v = copy.deepcopy(state)
        rows = v.pop("runs_raw", [])
        v["runs"] = {"freq": [], "t_start": [], "t_end": []}
        v["detection"]["y_max_search_freq"] = {}
        v["roi_x_freq"] = {}
        self._restoring = True
        try:
            self._fill(v)
            self._filling = True
            for f, a, b, y, x0, x1 in rows:
                self._add_run(f, a, b, y, x0, x1)
            self._filling = False
        finally:
            self._restoring = False
        self.dirty = self._saved_state is None or state != self._saved_state
        self._update_title()
        self._update_undo_buttons()
        self.edited.emit()

    def undo(self):
        if self._record_timer.isActive():          # the last change first
            self._record_timer.stop()
            self._record()
        keys = self.history.undo_keys()
        state = self.history.undo()
        if state is not None:
            self._restore(state)
            self._status(tr("Undone: {describe}").format(describe=describe(keys)) if keys else tr("Undone"))

    def redo(self):
        keys = self.history.redo_keys()
        state = self.history.redo()
        if state is not None:
            self._restore(state)
            self._status(tr("Redone: {describe}").format(describe=describe(keys)) if keys else tr("Redone"))

    def _update_undo_buttons(self):
        if not hasattr(self, "undo_button"):
            return
        for b, can, keys, what in ((self.undo_button, self.history.can_undo(), self.history.undo_keys, "Undo"),
                                   (self.redo_button, self.history.can_redo(), self.history.redo_keys, "Redo")):
            b.setEnabled(can)
            k = keys() if can else []
            b.setToolTip(f"{what} ({'Ctrl+Z' if what == 'Undo' else 'Ctrl+Y'})" + (f": {describe(k)}" if k else ""))

    def _relative(self, v: dict, base: Path) -> dict:
        """Absolute paths chosen with the dialogs -> relative to the file's folder."""
        p = v["paths"]
        for k in ("video", "output_data", "output_figures", "calibration"):
            if p.get(k) and Path(p[k]).is_absolute():
                p[k] = rel_path(p[k], base)
        return v

    def _rebase_paths(self, old: Path, new: Path):
        for e in (self.video_edit, self.data_edit, self.figures_edit, self.calib_edit):
            t = e.text().strip()
            if t and not Path(t).is_absolute():
                e.setText(rel_path((old / t).resolve(), new))

    def showEvent(self, ev):  # noqa: N802 (Qt API)
        super().showEvent(ev)
        self._update_override_note()               # it may have been changed on the Processing page

    # ================================================================ reactions
    def _changed(self, *_):
        if self.doc is not None:
            self._schedule_roi_view()
        if self._filling or self.doc is None:
            return
        if not self._restoring:
            self._record_timer.start()
        if not self.dirty:
            self.dirty = True
            self._update_title()
        self.edited.emit()

    def _update_title(self):
        self.save_button.setText(tr("Save •") if self.dirty else tr("Save"))

    def _banner(self, text: str):
        self.banner.setText(text)
        self.banner.setVisible(bool(text))

    def _status(self, text: str, error: bool = False):
        self.status.setObjectName("errorText" if error else "mutedText")
        self.status.setStyleSheet("")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setText(text)

    def _filter_changed(self, *_):
        is_zero = self.channel_box.currentData() == "M_zero_cross"
        self.direction_box.setEnabled(not is_zero)
        mode = self.filter_mode()
        try:
            self.filter_label.setText(f"{mode}: {describe_mode(mode)}")
        except ValueError:
            self.filter_label.setText(mode)
        self._detection_form.setRowVisible(self.color_field, mode.startswith("color_"))
        self.colors_from_cal.setEnabled(self._calibration_colors() is not None)

    def _base(self) -> Path:
        return self.doc.path.parent if self.doc and self.doc.path else configs_dir()

    def _abs(self, text: str) -> Path | None:
        if not text:
            return None
        q = Path(text)
        return q if q.is_absolute() else (self._base() / q)

    def _calibration_colors(self):
        cal = self._abs(self.calib_edit.text().strip()) or (
            self._abs(self.data_edit.text().strip()) / "calibration.json" if self.data_edit.text().strip() else None)
        if cal is None or not cal.is_file():
            return None
        try:
            rest = json.loads(cal.read_text(encoding="utf-8")).get("rest", {})
        except (OSError, ValueError):
            return None
        if rest.get("liquid_rgb") and rest.get("air_rgb"):
            return rest["liquid_rgb"], rest["air_rgb"]
        return None

    def _colors_from_calibration(self):
        c = self._calibration_colors()
        if c is None:
            return
        for spins, rgb in zip((self.liquid_spins, self.air_spins), c):
            for s, x in zip(spins, rgb):
                s.setValue(int(x))

    # ---- videos
    def _full_window(self, code: str) -> tuple:
        """(0, length of the video) of a run, or ("", "") when its video cannot be read."""
        v = self._video_of(code)
        dur = readiness.video_duration(v) if v is not None and v.is_file() else None
        if not dur:
            return "", ""
        return 0.0, int(dur * 100) / 100          # rounded down: never past the last frame

    def _video_of(self, code: str) -> Path | None:
        pat = self.video_edit.text().strip()
        if not pat or "{freq}" not in pat:
            return None
        return self._abs(pat.replace("{freq}", code))

    def _pick_video(self):
        start = self._video_of("0000")
        p, _ = QFileDialog.getOpenFileName(self, tr("One of the videos of the series"),
                                           str(start.parent if start else self.folder or Path.home()),
                                           tr("Videos (*.mp4 *.avi *.mov *.mkv);;All files (*)"))
        if not p:
            return
        p = Path(p)
        m = list(FREQ_RX.finditer(p.stem))
        if not m:
            QMessageBox.information(self, tr("Video"), tr("No 4-digit frequency code (e.g. 0960) in the file name."))
            return
        last = m[-1]
        stem = p.stem[:last.start()] + "{freq}" + p.stem[last.end():]
        self.video_edit.setText(rel_path(p.with_name(stem + p.suffix), self._base()))
        if self.runs.rowCount() == 0:
            self._find_videos()

    def _videos_changed(self, *_):
        for row in range(self.runs.rowCount()):
            self._update_run_row(row)
        # preview choices: runs whose video exists + the free-decay video
        cur = self.preview_video.currentData()
        self.preview_video.blockSignals(True)
        self.preview_video.clear()
        for code, path in self._existing_videos():
            self.preview_video.addItem(f"{code} — {path.name}", str(path))
        i = self.preview_video.findData(cur)
        self.preview_video.setCurrentIndex(max(0, i))
        self.preview_video.blockSignals(False)
        if self.preview_video.count() and (cur is None or i < 0):
            self._load_preview()
        elif not self.preview_video.count():
            self._token += 1                    # a frame still being read belongs to the previous videos
            self._preview_img = None
            self.preview.set_image(None)
            self.preview.text = (tr("Save the configuration first (relative video paths start at its folder).")
                                 if self.doc and self.doc.path is None and not Path(self.video_edit.text()).is_absolute()
                                 else tr("No video found with this pattern."))

    def _existing_videos(self) -> list[tuple[str, Path]]:
        pat = self._video_of("0000")
        if pat is None or not pat.parent.is_dir():
            return []
        stem = Path(self.video_edit.text().strip()).name
        rx = re.compile(re.escape(stem).replace(re.escape("{freq}"), r"([0-9]{4}d?)") + "$", re.IGNORECASE)
        out = []
        for f in sorted(pat.parent.iterdir()):
            m = rx.match(f.name)
            if m:
                out.append((m.group(1), f))
        return out

    def _find_videos(self):
        listed = {self.runs.item(r, 0).text().strip() for r in range(self.runs.rowCount()) if self.runs.item(r, 0)}
        found = [c for c, _ in self._existing_videos() if not c.endswith("d") and c not in listed]
        for code in found:
            self._add_run(code, *self._full_window(code))
        if found:
            self._status(tr("{len} video(s) added with the whole video as their window: change t start and t end to the steady-state window of each video.").format(len=len(found)))
        else:
            self._status(tr("No new video found with this pattern."))

    # ---- runs table
    def _add_run(self, freq, t0, t1, ymax="", xmin="", xmax=""):
        filling = self._filling
        self._filling = True
        r = self.runs.rowCount()
        self.runs.insertRow(r)
        for c, val in enumerate((freq, "", t0, t1, ymax, xmin, xmax, "")):
            it = QTableWidgetItem("" if val == "" else f"{val:g}" if isinstance(val, float) else str(val))
            if c in (1, 7):
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            self.runs.setItem(r, c, it)
        self._update_run_row(r)
        self._filling = filling
        self._changed()

    def _update_run_row(self, r):
        it = self.runs.item(r, 0)
        if it is None:
            return
        code = it.text().strip()
        filling = self._filling
        self._filling = True
        try:
            om = f"{omega_nondim(code):.3f}" if re.fullmatch(r"\d{4}", code) else ""
            self.runs.item(r, 1).setText(om)
            v = self._video_of(code) if code else None
            cell = self.runs.item(r, 7)
            if v is None:
                cell.setText("")
            elif v.is_file():
                cell.setText(f"✓ {v.name}")
                cell.setForeground(QColor(80, 170, 90))
            else:
                cell.setText(tr("not found: {name}").format(name=v.name))
                cell.setForeground(QColor(220, 140, 40))
            cell.setToolTip(str(v) if v else "")
        finally:
            self._filling = filling

    def _run_item_changed(self, it: QTableWidgetItem):
        if self._filling:
            return
        if it.column() == 0:
            self._update_run_row(it.row())
        if it.column() in (5, 6):
            self._rois_to_preview()
        if it.column() in (0, 2, 3):
            self._draw_motion()
        self._changed()

    def _remove_runs(self):
        rows = sorted({i.row() for i in self.runs.selectedItems()}, reverse=True)
        for r in rows:
            self.runs.removeRow(r)
        if rows:
            self._changed()

    def _sort_runs(self):
        self.runs.sortItems(0)
        self._changed()

    # ---- results folder
    def _browse_path(self, edit: QLineEdit, folder: bool):
        start = str(self._abs(edit.text().strip()) or self._base())
        if folder:
            p = QFileDialog.getExistingDirectory(self, tr("Folder"), start)
        else:
            p, _ = QFileDialog.getOpenFileName(self, tr("File"), start, tr("JSON (*.json);;All files (*)"))
        if p:
            edit.setText(rel_path(p, self._base()) if self.doc and self.doc.path else Path(p).as_posix())

    def _set_results_folder(self, folder: Path):
        conv = (lambda q: rel_path(q, self._base())) if self.doc and self.doc.path else (lambda q: q.as_posix())
        self.data_edit.setText(conv(folder / "data"))
        self.figures_edit.setText(conv(folder / "figures"))

    def _choose_results_folder(self):
        cur = self._abs(self.data_edit.text().strip())
        p = QFileDialog.getExistingDirectory(self, tr("Results folder (data/ and figures/ are created inside)"),
                                             str(cur.parent if cur else results_dir()))
        if p:
            self._set_results_folder(Path(p))

    def _default_results_folder(self):
        name = safe_name(self.name_edit.text()) or "results"
        self._set_results_folder(results_dir() / name)

    def _open_results(self):
        d = self._abs(self.data_edit.text().strip())
        if d is not None and d.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))
        else:
            self.message.emit(tr("The data folder does not exist yet (it is created by the processing)."))

    def _update_override_note(self):
        ov = output_override(self.doc.path) if self.doc and self.doc.path else None
        if ov is None:
            self.override_note.setText("")
            self.override_note.hide()
        else:
            self.override_note.setText(
                tr("⚠ On the Processing page the results of this file are redirected to <b>{esc}</b> (only on this computer). <a href='clear'>Use the folders above</a>").format(esc=esc(ov)))
            self.override_note.show()

    def _clear_override(self, *_):
        if self.doc and self.doc.path:
            set_output_override(self.doc.path, None)
            self._update_override_note()
            self.config_saved.emit(self.doc.path)         # Processing reloads it

    # ---- preview
    def _load_preview(self):
        path = self.preview_video.currentData()
        if not path:
            return
        self._token += 1
        self.preview.set_image(None, "")
        self.preview.text = tr("Reading the frame…")
        job = _FrameJob(self._token, path, self.preview_frame.value(), self.decoder_box.currentData() or "opencv")
        job.setAutoDelete(False)
        self._jobs[self._token] = job           # keeps its signal object alive until it answers
        job.signals.done.connect(self._preview_ready)
        self._pool.start(job)

    def _preview_ready(self, token, img, err):
        job = self._jobs.pop(token, None)
        if token != self._token:
            return                                          # an older request
        if img is None:
            self._preview_img = None
            self.preview.set_image(None)
            self.preview.text = tr("Could not read the frame: {err}").format(err=err)
            self.preview.update()
            self.roi_view.set_placeholder(tr("Could not read the frame: {err}").format(err=err))
            return
        img, self._preview_fps = img
        self._preview_img = img
        self._schedule_roi_view(0)
        h, w = img.shape[:2]
        video = job.video if job is not None else (self.preview_video.currentData() or "")
        self.preview.set_image(img, tr("{name} — frame {value} — {w} × {h} px").format(name=Path(video).name, value=self.preview_frame.value(), w=w, h=h))
        self._rois_to_preview()
        self.edited.emit()                              # the frame size is known: the ROI check can run

    # ---- ROI view
    def _schedule_roi_view(self, delay_ms: int = 400):
        if hasattr(self, "_roi_timer") and self.preview_tabs.currentIndex() == 1:
            self._roi_timer.start(delay_ms)

    def _config_from_form(self):
        """The Config the form describes now (not saved): validated like a saved file."""
        values = self._collect()
        if values is None:
            return None
        base = self._base()
        doc = ConfigDoc(__import__("tomlkit").parse(self.doc.dumps()), self.doc.path)
        doc.update(self._relative(values, base))
        return doc.validate(self.doc.path or base / "unsaved.toml")

    def _calibration_for(self, cfg, notes: list):
        from ..calibration import load_for_config
        src = cfg.calibration if cfg.calibration and Path(cfg.calibration).is_file() else None
        key = (str(src), Path(src).stat().st_mtime if src and Path(src).is_file() else 0,
               cfg.roi.y0, cfg.roi_dots, cfg.dot_enhance)
        if self._cal_cache is not None and self._cal_cache[0] == key:
            return self._cal_cache[1]
        try:
            cal = load_for_config(cfg, log=lambda m: notes.append(m.replace("WARNING: ", "")))
        except FileNotFoundError:
            cal = None
        except ValueError as e:                         # made for other ROIs
            notes.append(str(e))
            cal = None
        self._cal_cache = (key, cal)
        return cal

    def _update_roi_view(self):
        if self.doc is None or self.preview_tabs.currentIndex() != 1:
            return
        if self._preview_img is None:
            self._roi_view_geom = None
            self.roi_view.set_placeholder(tr("Choose a video above: its frame is analysed here."))
            self.roi_caption.setText(" ")
            return
        from .roi_view import detect_one_frame
        notes: list[str] = []
        try:
            cfg = self._config_from_form()
            if cfg is None:
                self.roi_info.setText(tr("Fix the error shown below the form first."))
                return
            cal = self._calibration_for(cfg, notes)
            text = self.preview_video.currentText()
            code = text.split(" — ")[0].strip() if " — " in text else ""
            res = detect_one_frame(self._preview_img, cfg, cal, code, self.preview_frame.value(),
                                   self._preview_fps, self.roi_channel_check.isChecked())
        except Exception as e:  # noqa: BLE001 — shown in the tab
            self._roi_view_geom = None
            self.roi_view.set_placeholder(tr("The detection could not run with these settings:\n{e}").format(e=e))
            self.roi_caption.setText(" ")
            self.roi_info.setText("")
            return
        fc = code.rstrip("d")
        # the ROI shown, to turn what is drawn on it into coordinates of the video
        self._roi_view_geom = {"roi": cfg.roi_for(fc) if fc else cfg.roi, "code": fc,
                               "own_x": bool(fc) and fc in cfg.roi_x_freq,
                               "own_ymax": bool(fc) and fc in cfg.y_max_search_freq}
        self.roi_view.set_frame(res.frame)
        self.roi_caption.setText(res.frame["caption"])
        lines = [tr("Surface found in {v:.0f} % of the columns between the walls").format(v=100 * res.coverage)
                 + (tr(" — try another filter or threshold") if res.coverage < 0.9 else "") + "."]
        if cal is not None:
            lines.append("Dots: " + ", ".join(f"{s} {'found' if ok else 'NOT found'}"
                                              for s, ok in zip(("left", "right"), res.dots_found)) + ".")
        lines += [n[0].upper() + n[1:] + ("" if n.endswith(".") else ".") for n in res.notes + notes]
        self.roi_info.setText("\n".join(lines))

    def _rois_to_preview(self, *_):
        self.preview.rois = {k: tuple(s.value() for s in self.roi_spins[k].values()) for k in ("roi", "roi_dots")}
        self.preview.extra = []
        r = self.runs.currentRow()
        if r >= 0 and self.runs.item(r, 5) and self.runs.item(r, 6):
            try:
                x0, x1 = int(self.runs.item(r, 5).text()), int(self.runs.item(r, 6).text())
                y0, y1 = self.roi_spins["roi"]["y_min"].value(), self.roi_spins["roi"]["y_max"].value()
                self.preview.extra = [(y0, y1, x0, x1)]
            except ValueError:
                pass
        self.preview.update()

    def _draw_mode(self, key, on):
        if on:
            other = "roi_dots" if key == "roi" else "roi"
            self.draw_buttons[other].setChecked(False)
            self.preview.draw_mode = key
            self.preview.setCursor(Qt.CrossCursor)
        elif self.preview.draw_mode == key:
            self.preview.draw_mode = None
            self.preview.unsetCursor()

    # ---------------------------------------------------------------- drawing on the ROI view
    def _roi_view_mode(self, mode, on):
        """``mode``: "roi" | "ymax" (None with on=True: both off, e.g. Esc)."""
        if on and mode is not None and self._roi_view_geom is None:
            self.roi_view_buttons[mode].setChecked(False)
            self._status(tr("Choose a video above first: the ROI is drawn on its frame."))
            return
        if on:
            for m, b in self.roi_view_buttons.items():
                if m != mode and b.isChecked():
                    b.setChecked(False)
            self.roi_view.draw_mode = mode
            if mode is None:
                self.roi_view.unsetCursor()
            else:
                self.roi_view.setCursor(Qt.CrossCursor if mode == "roi" else Qt.SplitVCursor)
                self.roi_view.setFocus()
        elif self.roi_view.draw_mode == mode:
            self.roi_view.draw_mode = None
            self.roi_view.unsetCursor()
        self.roi_view.update()

    def _run_row(self, code: str) -> int:
        for r in range(self.runs.rowCount()):
            it = self.runs.item(r, 0)
            if it is not None and it.text().strip() == code:
                return r
        return -1

    def _set_run_cell(self, r: int, c: int, value) -> None:
        it = self.runs.item(r, c)
        if it is None:
            it = QTableWidgetItem()
            self.runs.setItem(r, c, it)
        it.setText(str(value))

    def _roi_view_rect(self, x0, y0, x1, y1):
        """A rectangle drawn on the ROI view (ROI pixels) becomes the surface ROI."""
        g = self._roi_view_geom
        if g is None:
            return
        roi = g["roi"]
        c0, c1 = int(np.floor(x0 + 1e-6)), int(np.ceil(x1 - 1e-6))
        r0, r1 = int(np.floor(y0 + 1e-6)), int(np.ceil(y1 - 1e-6))
        y_min, y_max = roi.y0 + r0 + 1, roi.y0 + r1            # 1-based inclusive, as the fields
        x_min, x_max = roi.x0 + c0 + 1, roi.x0 + c1
        s = self.roi_spins["roi"]
        kept = self._keep_ymax_rows(y_min)
        s["y_min"].setValue(y_min)
        s["y_max"].setValue(y_max)
        where = ""
        r = self._run_row(g["code"]) if g["own_x"] else -1
        if r >= 0:                    # this frequency has its own x range: that is the one shown
            self._set_run_cell(r, 5, x_min)
            self._set_run_cell(r, 6, x_max)
            where = tr(" (x: the range of {g} only, in the runs table)").format(g=g['code'])
        else:
            s["x_min"].setValue(x_min)
            s["x_max"].setValue(x_max)
        self.roi_view_buttons["roi"].setChecked(False)
        self._status(tr("Surface ROI: y {y_min}–{y_max}, x {x_min}–{x_max}{where}, drawn on the ROI view{kept} (Ctrl+Z undoes it; remember to Save; the calibration must be redone when the ROIs change).").format(y_min=y_min, y_max=y_max, x_min=x_min, x_max=x_max, where=where, kept=kept))
        self._schedule_roi_view(0)

    def _keep_ymax_rows(self, new_y_min: int) -> str:
        """Before the surface ROI gets a new top (a ROI drawn with the mouse): y_max_search counts rows
        from the top of the ROI, so it is moved by the same amount and keeps its row of the video (the
        general one and those of the frequencies in the runs table). A value of the whole ROI height
        or more means "the whole ROI" and is kept. Returns what changed, for the status line."""
        s = self.roi_spins["roi"]
        old_top = s["y_min"].value()
        old_h = s["y_max"].value() - old_top + 1
        shift = new_y_min - old_top
        if shift == 0:
            return ""

        def moved(v: int) -> int:
            return v if v >= old_h else max(10, v - shift)

        changed = []
        v = self.ymax_spin.value()
        if moved(v) != v:
            self.ymax_spin.setValue(moved(v))
            changed.append(tr("y_max_search {v} → {moved} (still row {v2} of the video)").format(v=v, moved=moved(v), v2=old_top + v))
        n = 0
        for r in range(self.runs.rowCount()):
            it = self.runs.item(r, 4)
            if it is not None and it.text().strip().isdigit():
                v = int(it.text())
                if moved(v) != v:
                    self._set_run_cell(r, 4, moved(v))
                    n += 1
        if n:
            changed.append(tr("the y_max_search of {n} frequencies too").format(n=n) if n != 1
                           else tr("the y_max_search of 1 frequency too"))
        return ("; " + ", ".join(changed)) if changed else ""

    def _roi_view_row(self, y):
        """A row clicked on the ROI view becomes y_max_search (rows from the top of the ROI)."""
        g = self._roi_view_geom
        if g is None:
            return
        row = max(10, min(int(round(y)), g["roi"].h))
        r = self._run_row(g["code"]) if g["own_ymax"] else -1
        if r >= 0:
            self._set_run_cell(r, 4, row)
            where = tr(" for {g} (runs table)").format(g=g['code'])
        else:
            self.ymax_spin.setValue(row)
            where = ""
        self.roi_view_buttons["ymax"].setChecked(False)
        self._status(tr("y_max_search{where}: {row} px from the top of the surface ROI (row {v} of the video). Ctrl+Z undoes it.").format(where=where, row=row, v=g['roi'].y0 + row))
        self._schedule_roi_view(0)

    def _roi_view_hover(self, pt):
        g = self._roi_view_geom
        if pt is None or g is None:
            self.roi_cursor.setText(" ")
            return
        x, y = int(np.floor(pt[0])), int(np.floor(pt[1]))
        self.roi_cursor.setText(tr("x {v}, y {v2}  ·  row {v3} of the ROI").format(v=g['roi'].x0 + x + 1, v2=g['roi'].y0 + y + 1, v3=y + 1))

    def _roi_drawn(self, key, r):
        kept = self._keep_ymax_rows(r[0]) if key == "roi" else ""
        for s, val in zip(self.roi_spins[key].values(), r):
            s.setValue(val)
        self.draw_buttons[key].setChecked(False)
        self._status(tr("{ROI_NAMES}: y {r}–{r2}, x {r3}–{r4}{kept} (Ctrl+Z undoes it; remember to Save; the calibration must be redone when the ROIs change).").format(ROI_NAMES=ROI_NAMES[key], r=r[0], r2=r[1], r3=r[2], r4=r[3], kept=kept))


def _same(a, b) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return str(a) == str(b)


def _same_dir(a: Path, b: Path) -> bool:
    return _same(a, b)
