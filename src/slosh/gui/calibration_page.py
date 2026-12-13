"""Calibration page: walls, dots, scale and still-water row of a setup.

The interface of ``slosh calibrate`` (``slosh.calibrate``), on the frame:

1. a frame with the tank at rest is shown (zoom with the wheel, pan by
   dragging);
2. the user marks the inner edge of each wall and the centre of each dot
   (clicks can snap to the dot centre / the wall edge) — and, only if wanted,
   the still-water surface;
3. the scale comes from the walls (tank width / wall distance), the dots or a
   fixed value, and is shown live while marking;
4. *Run* detects the rest state on the free-decay video in a thread (tank
   centre, dots at rest, ``y_ref`` with the algorithm of the processing),
   and the result is compared with the calibration in use;
5. *Save* writes ``calibration.json`` (+ the check image) where the
   configuration expects it, and the settings used to ``[calibration]`` of the
   ``.toml`` (comments kept).

*Clear calibration…* moves ``calibration.json`` and its check image to the
recycle bin and empties the points, to start again from nothing. The settings
of ``[calibration]`` and the copies in ``history/`` (the calibrations that
processed videos used) stay.
"""

from __future__ import annotations

from ..i18n import tr

import copy
import re
from pathlib import Path

import numpy as np
from PySide6.QtCore import QFile, QPointF, QRectF, QSettings, Qt, QThread, QThreadPool, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import calibrate as C
from ..config import Config, load_config
from .history import History, describe, install_undo_keys, undo_buttons
from .info import with_info
from .validators import DecimalSpinBox, esc
from .wheel import guard_wheel

# the four points of calibrar_paredes.m + the optional still-water point
POINTS = [
    ("left_wall", tr("Left wall"), tr("inner edge of the LEFT wall")),
    ("right_wall", tr("Right wall"), tr("inner edge of the RIGHT wall")),
    ("left_dot", tr("Left dot"), tr("centre of the LEFT dot")),
    ("right_dot", tr("Right dot"), tr("centre of the RIGHT dot")),
    ("surface", tr("Still water"), tr("still-water surface (only when marked by hand)")),
]
WALL_C, DOT_C, SURF_C = QColor(0, 200, 255), QColor(255, 60, 255), QColor(255, 140, 0)
INUSE_C, SEEN_C = QColor(30, 60, 220), QColor(60, 230, 90)      # the calibration in use / what the frame shows
ROI_C, ROI_DOTS_C, PROFILE_C, CENTRE_C = QColor(255, 140, 0), QColor(230, 60, 230), QColor(40, 110, 255), QColor(0, 200, 0)


def _settings() -> QSettings:
    return QSettings("slosh", "slosh-gui")


def free_decay_videos(cfg: Config) -> list[Path]:
    """Videos next to the runs whose code ends with "d" (free decay)."""
    try:
        folder = cfg.video_for("0000").parent
    except Exception:  # noqa: BLE001
        return []
    stem = Path(cfg.video_pattern).name
    rx = re.compile(re.escape(stem).replace(re.escape("{freq}"), r"[0-9]{4}d") + "$", re.IGNORECASE)
    return sorted(p for p in folder.glob("*") if rx.match(p.name)) if folder.is_dir() else []


def _qimage(rgb: np.ndarray) -> QImage:
    a = np.ascontiguousarray(rgb)
    h, w = a.shape[:2]
    return QImage(a.data, w, h, 3 * w, QImage.Format_RGB888).copy()


def _pen(color, width=1.5, style=Qt.SolidLine) -> QPen:
    p = QPen(QColor(color), width, style)
    p.setCosmetic(True)                      # same width at every zoom
    return p


# =========================================================================
# zoomable frame
# =========================================================================
class FrameCanvas(QGraphicsView):
    """A video frame with the ROIs and the marked points.

    Wheel = zoom around the mouse; drag with the middle/right button (or the
    left one when no point is being marked) = pan. Coordinates are full-frame
    pixels (the pixel centre of column c is at x = c + 0.5 in the scene, so
    a 0-based pixel coordinate x is drawn at x + 0.5).
    """

    clicked = Signal(float, float)           # 0-based full-frame pixel coordinates
    hovered = Signal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setBackgroundBrush(QColor(30, 30, 30))
        self.setMouseTracking(True)
        self.setMinimumSize(300, 240)
        self.pix = QGraphicsPixmapItem()
        self.pix.setTransformationMode(Qt.FastTransformation)     # sharp pixels when zoomed in
        self.scene().addItem(self.pix)
        self.rest_pix = QGraphicsPixmapItem()                      # rest frame (ROI only), over the frame
        self.rest_pix.setTransformationMode(Qt.FastTransformation)
        self.rest_pix.setVisible(False)
        self.scene().addItem(self.rest_pix)
        self.marking = False                                       # a point tool is active
        self._pan = None
        self._items: dict[str, list[QGraphicsItem]] = {}

    # ---- image
    def set_image(self, rgb: np.ndarray | None):
        if rgb is None:
            self.pix.setPixmap(QPixmap())
            return
        first = self.pix.pixmap().isNull()
        self.pix.setPixmap(QPixmap.fromImage(_qimage(rgb)))
        self.scene().setSceneRect(QRectF(self.pix.pixmap().rect()).adjusted(-200, -200, 200, 200))
        if first:
            self.fit(QRectF(self.pix.pixmap().rect()))

    def set_rest_image(self, rgb: np.ndarray | None, x0: int = 0, y0: int = 0):
        if rgb is None:
            self.rest_pix.setPixmap(QPixmap())
            return
        self.rest_pix.setPixmap(QPixmap.fromImage(_qimage(rgb)))
        self.rest_pix.setPos(x0, y0)

    def fit(self, rect: QRectF):
        self.fitInView(rect.adjusted(-20, -20, 20, 20), Qt.KeepAspectRatio)

    # ---- overlay items
    def set_group(self, key: str, items: list[QGraphicsItem]):
        for it in self._items.pop(key, []):
            self.scene().removeItem(it)
        for it in items:
            self.scene().addItem(it)
        self._items[key] = items

    # ---- mouse
    def wheelEvent(self, ev):  # noqa: N802 (Qt API)
        steps = ev.angleDelta().y() / 120            # one notch = 120; touchpads send fractions
        if not steps:
            return
        s0 = self.transform().m11()
        f = min(max(1.25 ** steps, 0.02 / s0), 60 / s0)
        if abs(f - 1) < 1e-6:
            return
        # keep the point under the wheel where it is (Qt's AnchorUnderMouse uses
        # the last mouse move, which a wheel without a move does not update)
        at = ev.position().toPoint()
        before = self.mapToScene(at)
        self.scale(f, f)
        centre = self.mapToScene(self.viewport().rect().center())
        self.centerOn(centre + (before - self.mapToScene(at)))

    def mousePressEvent(self, ev):  # noqa: N802 (Qt API)
        if ev.button() in (Qt.MiddleButton, Qt.RightButton) or (ev.button() == Qt.LeftButton and not self.marking):
            self._pan = ev.position()
            self.setCursor(Qt.ClosedHandCursor)
            return
        if ev.button() == Qt.LeftButton and not self.pix.pixmap().isNull():
            p = self.mapToScene(ev.position().toPoint())
            self.clicked.emit(p.x() - 0.5, p.y() - 0.5)

    def mouseMoveEvent(self, ev):  # noqa: N802 (Qt API)
        if self._pan is not None:
            d = ev.position() - self._pan
            self._pan = ev.position()
            self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - d.x()))
            self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - d.y()))
            return
        p = self.mapToScene(ev.position().toPoint())
        self.hovered.emit(p.x() - 0.5, p.y() - 0.5)

    def mouseReleaseEvent(self, ev):  # noqa: N802 (Qt API)
        if self._pan is not None:
            self._pan = None
            self.setCursor(Qt.CrossCursor if self.marking else Qt.ArrowCursor)

    def set_marking(self, on: bool):
        self.marking = on
        self.setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)


def _marker(x, y, color, kind: str) -> QGraphicsItem:
    """Constant-size cross / circle at (x, y) (0-based px)."""
    path = QPainterPath()
    r = 9
    path.moveTo(-r, 0); path.lineTo(r, 0); path.moveTo(0, -r); path.lineTo(0, r)  # noqa: E702
    if kind == "dot":
        path.addEllipse(QPointF(0, 0), 7, 7)
    it = QGraphicsPathItem(path)
    it.setPen(_pen(color, 2))
    it.setPos(x + 0.5, y + 0.5)
    it.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
    it.setZValue(10)
    return it


def _label(text, x, y, color) -> QGraphicsItem:
    t = QGraphicsSimpleTextItem(text)
    t.setBrush(QBrush(QColor(color)))
    t.setPos(x + 0.5, y + 0.5)
    t.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
    t.setZValue(11)
    return t


# =========================================================================
# calibration thread
# =========================================================================
class _Cancelled(Exception):
    pass


class CalibrationRun(QThread):
    """calibrate_walls + calibrate_rest (+ still water by hand) off the UI thread."""

    log = Signal(str)
    progress = Signal(str, int, int)
    finished_run = Signal(object, str)           # CalibrationResult | None, error text

    def __init__(self, cfg, frame_rgb, picks, video, frame, decay, y_ref_row=None, parent=None):
        super().__init__(parent)
        self.cfg, self.frame_rgb, self.picks = cfg, frame_rgb, picks
        self.video, self.frame, self.decay, self.y_ref_row = video, frame, decay, y_ref_row
        self.cancel = False

    def _progress(self, stage, i, n):
        if self.cancel:
            raise _Cancelled()
        self.progress.emit(stage, i, n)

    def run(self):
        try:
            log = self.log.emit
            log(f"Walls and dots: {Path(self.video).name}, frame {self.frame}")
            walls = C.calibrate_walls(self.frame_rgb, self.cfg, self.picks, log, str(self.video), self.frame)
            log("Rest state (free-decay video):")
            rest = C.calibrate_rest(self.decay, self.cfg, walls, log, self._progress)
            if self.y_ref_row is not None:
                C.set_still_water_row(rest, self.y_ref_row, log)
            self.finished_run.emit(C.CalibrationResult(self.cfg, walls, rest), "")
        except _Cancelled:
            self.finished_run.emit(None, "cancelled")
        except Exception as e:  # noqa: BLE001 — shown to the user
            self.finished_run.emit(None, f"{type(e).__name__}: {e}")


# =========================================================================
# the page
# =========================================================================
class CalibrationPage(QWidget):
    message = Signal(str)
    calibration_saved = Signal(object, object)       # config path, calibration path
    calibration_cleared = Signal(object)             # config path (its calibration files were removed)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg: Config | None = None
        self.cfg_path: Path | None = None
        self.frame_rgb: np.ndarray | None = None
        self.frame_source: tuple[Path, int] | None = None
        self.points: dict[str, tuple[float, float] | None] = {k: None for k, *_ in POINTS}
        self.result: C.CalibrationResult | None = None
        self.result_saved = False
        self.run_thread: CalibrationRun | None = None
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._jobs: dict = {}
        self._token = 0
        self.decay_source = None              # tests: a frame source instead of the decay video file
        self.current = None                   # calibration in use (for the comparison)
        self.current_doc = None
        self.check = None                     # slosh.calcheck.CalibrationCheck of the calibration in use
        # undo / redo of the points and choices (gui.history)
        self.history = History()
        self._restoring = False
        self._record_timer = QTimer(self, singleShot=True, interval=300, timeout=self._record)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 8)
        lay.setSpacing(8)
        lay.addLayout(self._build_top_bar())
        self.banner = QLabel()
        self.banner.setWordWrap(True)
        self.banner.setObjectName("mutedText")
        lay.addWidget(self.banner)
        self.check_label = QLabel()
        self.check_label.setWordWrap(True)
        self.check_label.setTextFormat(Qt.RichText)
        self.check_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.check_label.hide()
        lay.addWidget(self.check_label)

        split = QSplitter(Qt.Horizontal)
        side = QWidget()
        sv = QVBoxLayout(side)
        sv.setContentsMargins(0, 0, 8, 0)
        sv.setSpacing(10)
        for g in (self._build_frame_group(), self._build_points_group(), self._build_scale_group(),
                  self._build_water_group(), self._build_centre_group(), self._build_run_group()):
            sv.addWidget(g)
        sv.addStretch(1)
        guard_wheel(side)
        scroll = QScrollArea()
        scroll.setWidget(side)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # never narrower than its content (longer in some languages): there is no horizontal scroll bar
        bar = scroll.style().pixelMetric(QStyle.PM_ScrollBarExtent)
        scroll.setMinimumWidth(max(360, side.minimumSizeHint().width() + bar + 2))
        split.addWidget(scroll)
        split.addWidget(self._build_view())
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 5)
        split.setSizes([470, 1000])
        lay.addWidget(split, 1)
        self._set_enabled(False)
        install_undo_keys(self, side, self.undo, self.redo)
        for w in (self.dots_mm, self.fixed_mm, self.rest_frames):
            w.valueChanged.connect(self._schedule_record)
        for b in (self.scale_walls, self.scale_dots, self.scale_fixed, self.water_detect, self.water_manual,
                  self.centre_dots, self.centre_walls):
            b.toggled.connect(lambda on: on and self._schedule_record())

    # ================================================================ building
    def _build_top_bar(self):
        title = QLabel(tr("Calibration"))
        title.setObjectName("section")
        self.config_box = QComboBox()
        self.config_box.setMinimumWidth(280)
        self.config_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.config_box.activated.connect(lambda i: self.load_config(self.config_box.itemData(i)))
        browse = QPushButton(tr("Browse…"))
        browse.clicked.connect(self._browse_config)
        self.state_label = QLabel()
        self.state_label.setObjectName("chip")
        self.save_button = QPushButton(tr("Save calibration"))
        self.save_button.setObjectName("primary")
        self.save_button.setToolTip(tr("Write calibration.json (+ check image) where the configuration expects it"))
        self.save_button.clicked.connect(self.save)
        self.save_button.setEnabled(False)
        self.clear_button = QPushButton(tr("Clear calibration…"))
        self.clear_button.setToolTip(tr("Move calibration.json and its check image to the recycle bin and empty the "
                                        "points, to calibrate again from nothing"))
        self.clear_button.clicked.connect(self.clear_calibration)
        self.clear_button.setEnabled(False)
        self.undo_button, self.redo_button = undo_buttons(self, self.undo, self.redo)
        bar = QHBoxLayout()
        bar.addWidget(title)
        bar.addWidget(self.config_box, 1)
        bar.addWidget(browse)
        bar.addWidget(self.undo_button)
        bar.addWidget(self.redo_button)
        bar.addWidget(self.state_label)
        bar.addWidget(self.clear_button)
        bar.addWidget(self.save_button)
        return bar

    def _group(self, title):
        g = QGroupBox(title)
        f = QFormLayout(g)
        f.setLabelAlignment(Qt.AlignRight)
        f.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        return g, f

    def _build_frame_group(self):
        g, f = self._group(tr("1. Frame with the tank at rest"))
        self.video_box = QComboBox()
        self.video_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.video_box.setMinimumContentsLength(14)
        self.video_box.currentIndexChanged.connect(self._schedule_frame)
        self.frame_spin = QSpinBox()
        self.frame_spin.setRange(1, 10_000_000)
        self.frame_spin.setValue(5)
        self.frame_spin.setKeyboardTracking(False)
        self.frame_spin.valueChanged.connect(self._schedule_frame)
        f.addRow(tr("Video"), self.video_box)
        f.addRow(tr("Frame"), self.frame_spin)
        hint = QLabel(tr("The motor must be stopped and the liquid still (V12: frame 5 of the first run)."))
        hint.setObjectName("mutedText")
        hint.setWordWrap(True)
        f.addRow(hint)
        return g

    def _build_points_group(self):
        g = QGroupBox(tr("2. Mark the points on the frame"))
        grid = QGridLayout(g)
        grid.setColumnStretch(1, 1)
        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(False)
        self.tool_buttons: dict[str, QToolButton] = {}
        self.point_labels: dict[str, QLabel] = {}
        for row, (key, name, tip) in enumerate(POINTS):
            b = QToolButton()
            b.setText(name)
            b.setCheckable(True)
            b.setToolTip(tr("Then click the {tip} on the frame").format(tip=tip))
            b.setMinimumWidth(96)
            b.toggled.connect(lambda on, k=key: self._tool_toggled(k, on))
            self.tool_group.addButton(b)
            lab = QLabel("—")
            lab.setObjectName("mutedText")
            clear = QToolButton()
            clear.setText("×")
            clear.setAutoRaise(True)
            clear.setToolTip(tr("Remove this point"))
            clear.clicked.connect(lambda _=False, k=key: self.set_point(k, None))
            grid.addWidget(b, row, 0)
            grid.addWidget(lab, row, 1)
            grid.addWidget(clear, row, 2)
            self.tool_buttons[key], self.point_labels[key] = b, lab
        self.snap_dots = QCheckBox(tr("Snap dots to their centre"))
        self.snap_dots.setChecked(True)
        self.snap_walls = QCheckBox(tr("Snap walls to the edge"))
        grid.addWidget(with_info(self.snap_dots, "snap", tr("Snapping the clicks")), len(POINTS), 0, 1, 3)
        grid.addWidget(self.snap_walls, len(POINTS) + 1, 0, 1, 3)
        hint = QLabel(tr("Choose a point, then click it on the frame (the next missing point is chosen "
                      "automatically). Wheel = zoom · drag = move the image · F = fit the ROI."))
        hint.setObjectName("mutedText")
        hint.setWordWrap(True)
        grid.addWidget(hint, len(POINTS) + 2, 0, 1, 3)
        return g

    def _build_scale_group(self):
        g = QGroupBox(tr("3. Scale (mm per pixel)"))
        v = QVBoxLayout(g)
        self.scale_group = QButtonGroup(self)
        self.scale_walls = QRadioButton(tr("Walls"))
        self.scale_dots = QRadioButton(tr("Dots"))
        self.scale_fixed = QRadioButton(tr("Fixed"))
        for i, b in enumerate((self.scale_walls, self.scale_dots, self.scale_fixed)):
            self.scale_group.addButton(b, i)
            b.toggled.connect(self._update_scale)
        self.scale_walls.setChecked(True)
        self.scale_walls.setToolTip(tr("Tank width ([tank] width_mm) divided by the distance between the inner walls"))
        self.scale_dots.setToolTip(tr("Real distance between the dots divided by their distance in pixels"))
        self.scale_fixed.setToolTip(tr("The value typed on the right ([calibration] px_to_mm)"))
        self.width_label = QLabel()
        self.width_label.setObjectName("mutedText")
        self.width_label.setWordWrap(True)
        self.dots_mm = DecimalSpinBox()
        self.dots_mm.setRange(0.1, 100000)
        self.dots_mm.setDecimals(2)
        self.dots_mm.setSuffix(tr(" mm"))
        self.dots_mm.setValue(300.0)
        self.dots_mm.valueChanged.connect(self._update_scale)
        self.fixed_mm = DecimalSpinBox()
        self.fixed_mm.setRange(1e-6, 100)
        self.fixed_mm.setDecimals(9)
        self.fixed_mm.setSingleStep(0.001)
        self.fixed_mm.setSuffix(tr(" mm/px"))
        self.fixed_mm.valueChanged.connect(self._update_scale)
        v.addWidget(with_info(self.scale_walls, "scale_from", tr("Scale (mm per pixel)"),
                              current=lambda: self.scale_mode()))
        v.addWidget(self.width_label)
        h = QHBoxLayout()
        h.addWidget(self.scale_dots, 1)
        h.addWidget(self.dots_mm)
        v.addLayout(h)
        h = QHBoxLayout()
        h.addWidget(self.scale_fixed, 1)
        h.addWidget(self.fixed_mm)
        v.addLayout(h)
        self.scale_label = QLabel()
        self.scale_label.setWordWrap(True)
        self.scale_label.setTextFormat(Qt.RichText)
        v.addWidget(self.scale_label)
        return g

    def _build_water_group(self):
        g, f = self._group(tr("4. Still-water surface (y_ref) and rest state"))
        self.water_detect = QRadioButton(tr("Detect at rest (recommended)"))
        self.water_manual = QRadioButton(tr("Mark by hand on the frame"))
        self.water_detect.setToolTip(tr("Detected on the last frames of the free-decay video with the algorithm of "
                                     "the processing"))
        self.water_detect.setChecked(True)
        self.water_manual.toggled.connect(self._water_mode_changed)
        f.addRow(with_info(self.water_detect, "still_water", tr("Still-water row"),
                           current=lambda: "manual" if self.water_manual.isChecked() else "detected"))
        f.addRow(self.water_manual)
        self.decay_box = QComboBox()
        self.decay_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.decay_box.setMinimumContentsLength(10)
        self.decay_box.setToolTip(tr("Video with the motor stopped: its last frames give the tank centre, the dots "
                                  "at rest and the still-water row"))
        self.rest_frames = QSpinBox()
        self.rest_frames.setRange(5, 100000)
        self.rest_frames.setValue(180)
        self.rest_frames.setToolTip(tr("Number of frames at the end of the free-decay video (liquid at rest)"))
        f.addRow(tr("Free-decay video"), self.decay_box)
        f.addRow(tr("Rest frames"), self.rest_frames)
        return g

    def _build_centre_group(self):
        g = QGroupBox(tr("5. Tank centre (origin of the horizontal CM)"))
        v = QVBoxLayout(g)
        self.centre_group = QButtonGroup(self)
        self.centre_dots = QRadioButton(tr("Between the dots (V12)"))
        self.centre_walls = QRadioButton(tr("Between the walls"))
        for i, b in enumerate((self.centre_dots, self.centre_walls)):
            self.centre_group.addButton(b, i)
            b.toggled.connect(self._update_centre)
        self.centre_dots.setChecked(True)
        self.centre_dots.setToolTip(tr("Mid-point of the two dots tracked on the tank (right when the dots are "
                                    "symmetric about the tank centre)"))
        self.centre_walls.setToolTip(tr("Mid-point of the two inner walls: the dot mid-point plus the constant "
                                     "shift (offset left + offset right) / 2"))
        v.addWidget(with_info(self.centre_dots, "tank_center", tr("Tank centre"), current=lambda: self.centre_mode()))
        v.addWidget(self.centre_walls)
        self.centre_label = QLabel()
        self.centre_label.setWordWrap(True)
        self.centre_label.setTextFormat(Qt.RichText)
        v.addWidget(self.centre_label)
        h = QHBoxLayout()
        h.addStretch(1)
        self.centre_save = QPushButton(tr("Save the choice to the .toml"))
        self.centre_save.setToolTip(tr("Writes [calibration] tank_center now. No new calibration is needed: the "
                                    "tracking and the walls stay the same, only the origin of the CM moves."))
        self.centre_save.clicked.connect(self.save_centre_choice)
        h.addWidget(self.centre_save)
        v.addLayout(h)
        return g

    def _build_run_group(self):
        g = QGroupBox(tr("6. Run and check"))
        v = QVBoxLayout(g)
        h = QHBoxLayout()
        self.run_button = QPushButton(tr("Run calibration"))
        self.run_button.setToolTip(tr("Walls and templates from the points, then the rest state from the "
                                   "free-decay video. Nothing is written until you save."))
        self.run_button.clicked.connect(self.run)
        self.cancel_button = QPushButton(tr("Cancel"))
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self._cancel)
        h.addWidget(self.run_button, 1)
        h.addWidget(self.cancel_button)
        v.addLayout(h)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        v.addWidget(self.progress)
        self.result_label = QLabel(tr("Mark the four points, then run."))
        self.result_label.setWordWrap(True)
        self.result_label.setTextFormat(Qt.RichText)
        self.result_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.result_label)
        self.write_config = QCheckBox(tr("Also write the settings to the .toml"))
        self.write_config.setChecked(True)
        self.write_config.setToolTip(tr("Video, frame, free-decay video, rest frames and scale, so that "
                                     "`slosh calibrate` and the next session start from the same choices"))
        v.addWidget(self.write_config)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.log_view.setMinimumHeight(140)
        self.log_view.setObjectName("log")
        v.addWidget(self.log_view)
        return g

    def _build_view(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.show_rest = QCheckBox(tr("Show the first rest frame (decay video) inside the ROI"))
        self.show_rest.setEnabled(False)
        self.show_rest.toggled.connect(lambda on: self.canvas.rest_pix.setVisible(on))
        self.show_in_use = QCheckBox(tr("Calibration in use"))
        self.show_in_use.setChecked(True)
        self.show_in_use.setToolTip(tr("Draw the calibration in use over the frame (dark blue, dashed): walls, dots at "
                                    "rest, still water, centre;\nin green, where the frame shows them. Checked on "
                                    "every frame shown: ok / suspect above."))
        self.show_in_use.toggled.connect(lambda _on: self._draw_check())
        fit_roi = QPushButton(tr("Fit ROI (F)"))
        fit_roi.clicked.connect(self.fit_roi)
        fit_all = QPushButton(tr("Whole frame"))
        fit_all.clicked.connect(lambda: self.canvas.fit(QRectF(self.canvas.pix.pixmap().rect())))
        bar.addWidget(self.show_rest)
        bar.addWidget(self.show_in_use)
        bar.addStretch(1)
        bar.addWidget(fit_roi)
        bar.addWidget(fit_all)
        v.addLayout(bar)
        self.canvas = FrameCanvas()
        self.canvas.clicked.connect(self._clicked)
        self.canvas.hovered.connect(self._hovered)
        v.addWidget(self.canvas, 1)
        self.coord_label = QLabel(" ")
        self.coord_label.setObjectName("frameCaption")
        v.addWidget(self.coord_label)
        return w

    # ================================================================ config
    def set_configs(self, paths: list[Path], current: Path | None = None):
        """Fills the list of configurations (the same as on Processing)."""
        self.config_box.blockSignals(True)
        self.config_box.clear()
        for p in paths:
            self.config_box.addItem(f"{Path(p).name}  —  {Path(p).parent}", str(p))
        if current is not None:
            i = self.config_box.findData(str(current))
            if i < 0:
                self.config_box.addItem(f"{Path(current).name}  —  {Path(current).parent}", str(current))
                i = self.config_box.count() - 1
            self.config_box.setCurrentIndex(i)
        self.config_box.blockSignals(False)

    def _browse_config(self):
        start = str(self.cfg_path.parent) if self.cfg_path else ""
        p, _ = QFileDialog.getOpenFileName(self, tr("Open configuration"), start, tr("slosh configuration (*.toml)"))
        if p:
            self.load_config(p)

    def load_config(self, path, output_folder: Path | None = None) -> bool:
        """Opens a configuration; ``output_folder`` = the folder Processing redirects it to."""
        if path is None or self._running():
            return False
        if self.result is not None and not self.result_saved and not self._confirm_discard():
            return False
        path = Path(path)
        try:
            cfg = load_config(path)
            if output_folder is not None:
                cfg.set_output_folder(output_folder)
        except Exception as e:  # noqa: BLE001 — shown to the user
            self.cfg, self.cfg_path = None, path
            self.banner.setText(tr("<b>{esc}</b> could not be read: {esc2}").format(esc=esc(path.name), esc2=esc(e)))
            self._set_enabled(False)
            return False
        self.cfg, self.cfg_path = cfg, path
        self.set_configs([Path(self.config_box.itemData(i)) for i in range(self.config_box.count())], path)
        self.result, self.result_saved = None, False
        self.canvas.set_rest_image(None)
        self.show_rest.setChecked(False)
        self.show_rest.setEnabled(False)
        self.log_view.clear()
        self.progress.setValue(0)
        self._fill_from_config()
        self._set_enabled(True)
        return True

    def _fill_from_config(self):
        cfg = self.cfg
        cp = cfg.calib
        # videos: the runs, then the free-decay ones
        self.video_box.blockSignals(True)
        self.video_box.clear()
        decays = free_decay_videos(cfg)
        for r in cfg.runs:
            self.video_box.addItem(f"{r.freq} — {r.video.name}" + ("" if r.video.is_file() else tr("  (missing)")),
                                   str(r.video))
        for p in decays:
            self.video_box.addItem(tr("{name}  (free decay)").format(name=p.name), str(p))
        try:
            wv = cfg.wall_video()
            i = self.video_box.findData(str(wv))
            if i < 0:
                self.video_box.addItem(wv.name, str(wv))
                i = self.video_box.count() - 1
            self.video_box.setCurrentIndex(i)
        except ValueError:
            pass
        self.video_box.blockSignals(False)
        self.frame_spin.blockSignals(True)
        self.frame_spin.setValue(cp.wall_frame)
        self.frame_spin.blockSignals(False)

        self.decay_box.clear()
        for p in decays:
            self.decay_box.addItem(p.name, str(p))
        try:
            dv = cfg.decay_video()
            i = self.decay_box.findData(str(dv))
            if i < 0:
                self.decay_box.addItem(dv.name, str(dv))
                i = self.decay_box.count() - 1
            self.decay_box.setCurrentIndex(i)
        except ValueError:
            pass
        self.rest_frames.setValue(cp.rest_frames)

        self.dots_mm.setValue(cp.dots_distance_mm or 300.0)
        self.fixed_mm.setValue(cp.px_to_mm)
        mode = {"walls": self.scale_walls, "dots": self.scale_dots, "fixed": self.scale_fixed}.get(
            cp.scale_from, self.scale_walls)                  # auto: walls (or dots), shown as such
        mode.setChecked(True)
        self.width_label.setText(tr("Tank width {tank_width_mm:g} mm ([tank] width_mm) ÷ distance between the inner walls").format(tank_width_mm=cfg.tank_width_mm))
        (self.centre_walls if cp.tank_center == "walls" else self.centre_dots).setChecked(True)

        # points of the calibration in use (to redo or check it)
        for k in self.points:
            self.points[k] = None
        self.water_detect.setChecked(True)
        self.current = self._current_calibration()
        self.run_check()                                # the files only; the frame when it is read
        if self.current_doc is not None:
            w = self.current_doc.get("walls") or {}
            picks = w.get("picks_global") or {}
            for k in ("left_wall", "right_wall", "left_dot", "right_dot"):
                if picks.get(k):
                    self.points[k] = (float(picks[k][0]), float(picks[k][1]))
            rest = self.current_doc.get("rest") or {}
            if rest.get("y_ref_source") == "manual":
                self.water_manual.setChecked(True)
                self.points["surface"] = ((cfg.roi.x0 + cfg.roi.x1) / 2, cfg.roi.y0 + float(rest["y_ref_roi"]))
            if w.get("video") and Path(w["video"]).is_file() and w.get("frame"):
                i = self.video_box.findData(str(Path(w["video"])))
                if i >= 0:
                    self.video_box.setCurrentIndex(i)
                self.frame_spin.setValue(int(w["frame"]))
        self._refresh_points()
        self._draw_rois()
        self._update_state()
        self._update_centre()
        self._schedule_frame()
        self._next_tool()
        self.history.reset(self._state())
        self._update_undo_buttons()

    # ================================================================ undo / redo
    def _state(self) -> dict:
        """The points and the choices of the page (what undo / redo give back)."""
        return {"points": dict(self.points), "scale": self.scale_mode(), "dots_mm": self.dots_mm.value(),
                "fixed_mm": self.fixed_mm.value(), "water": "manual" if self.water_manual.isChecked() else "detect",
                "centre": self.centre_mode(), "rest_frames": self.rest_frames.value()}

    def _schedule_record(self, *_):
        if self.cfg is not None and not self._restoring:
            self._record_timer.start()

    def _record(self):
        if self.cfg is None or self._restoring:
            return
        if self.history.push(self._state()):
            self._update_undo_buttons()

    def _restore(self, st: dict):
        self._restoring = True
        try:
            widgets = (self.scale_walls, self.scale_dots, self.scale_fixed, self.water_detect, self.water_manual,
                       self.centre_dots, self.centre_walls, self.dots_mm, self.fixed_mm, self.rest_frames)
            for w in widgets:
                w.blockSignals(True)
            {"walls": self.scale_walls, "dots": self.scale_dots, "fixed": self.scale_fixed}[st["scale"]].setChecked(True)
            (self.water_manual if st["water"] == "manual" else self.water_detect).setChecked(True)
            (self.centre_walls if st["centre"] == "walls" else self.centre_dots).setChecked(True)
            self.dots_mm.setValue(st["dots_mm"])
            self.fixed_mm.setValue(st["fixed_mm"])
            self.rest_frames.setValue(st["rest_frames"])
            for w in widgets:
                w.blockSignals(False)
            self.points = dict(st["points"])
            self._invalidate_result()
            self._water_mode_changed()
            self._refresh_points()
            self._update_scale()
            self._update_centre()
            self._next_tool()
        finally:
            self._restoring = False
        self._update_undo_buttons()

    def undo(self):
        if self._running():
            return
        if self._record_timer.isActive():
            self._record_timer.stop()
            self._record()
        keys = self.history.undo_keys()
        st = self.history.undo()
        if st is not None:
            self._restore(st)
            self.message.emit(tr("Undone: {describe}").format(describe=describe(keys)) if keys else tr("Undone"))

    def redo(self):
        if self._running():
            return
        keys = self.history.redo_keys()
        st = self.history.redo()
        if st is not None:
            self._restore(st)
            self.message.emit(tr("Redone: {describe}").format(describe=describe(keys)) if keys else tr("Redone"))

    def _update_undo_buttons(self):
        for b, can, keys, what in ((self.undo_button, self.history.can_undo(), self.history.undo_keys, "Undo"),
                                   (self.redo_button, self.history.can_redo(), self.history.redo_keys, "Redo")):
            b.setEnabled(can)
            k = keys() if can else []
            b.setToolTip(f"{what} ({'Ctrl+Z' if what == 'Undo' else 'Ctrl+Y'})" + (f": {describe(k)}" if k else ""))

    def _current_calibration(self):
        """(Calibration in use or None); keeps the raw file in ``current_doc``."""
        self.current_doc = None
        cfg = self.cfg
        if cfg.calibration is not None and Path(cfg.calibration).is_file():
            from ..calibration import load_calibration, read_calibration_file
            try:
                self.current_doc = read_calibration_file(cfg.calibration)
                return load_calibration(cfg.calibration)
            except Exception:  # noqa: BLE001
                return None
        return None                       # MATLAB files: comparison only, never the calibration in use

    def calibration_files(self) -> list[Path]:
        """The files of the calibration of this configuration that exist (calibration.json, its check image)."""
        if self.cfg is None:
            return []
        cal = Path(self.cfg.calibration) if self.cfg.calibration else Path(self.cfg.output_data) / "calibration.json"
        return [p for p in (cal, cal.with_name(cal.stem + "_check.png")) if p.is_file()]

    def clear_calibration(self) -> bool:
        """Removes the calibration of this configuration (to the recycle bin) and empties the points."""
        if self.cfg is None or self._running():
            return False
        files = self.calibration_files()
        if not files:
            return False
        title = tr("Clear calibration")
        ans = QMessageBox.question(
            self, title,
            tr("Remove the calibration of {name}?\n\n{files}\n\nThe files go to the recycle bin (they can be "
               "restored from there) and the points marked on the frame are emptied. The settings of "
               "[calibration] in the configuration (video, frame, scale) stay, and so do the copies in history/ of "
               "the calibrations used by videos already processed. Processing needs a new calibration.")
            .format(name=self.cfg.name, files="\n".join(str(p) for p in files)))
        if ans != QMessageBox.Yes:
            return False
        left = [p for p in files if not QFile.moveToTrash(str(p))]
        if left:
            ans = QMessageBox.question(
                self, title,
                tr("These files could not be moved to the recycle bin:\n\n{files}\n\nDelete them permanently? "
                   "This cannot be undone.").format(files="\n".join(str(p) for p in left)))
            if ans != QMessageBox.Yes:
                self._after_clear(cleared=len(left) < len(files))
                return False
            for p in left:
                try:
                    p.unlink()
                except OSError as e:
                    QMessageBox.warning(self, title, tr("Could not delete {p}:\n{e}").format(p=p, e=e))
                    self._after_clear(cleared=False)
                    return False
        self._after_clear(cleared=True)
        return True

    def _after_clear(self, cleared: bool):
        """The page after the files were removed: no calibration in use, no points, no result."""
        self.result, self.result_saved = None, False
        self.save_button.setEnabled(False)
        self.result_label.setText(tr("Mark the four points, then run."))
        self.canvas.set_group("result", [])
        self.canvas.set_rest_image(None)
        self.show_rest.setChecked(False)
        self.show_rest.setEnabled(False)
        if cleared:
            for k in self.points:
                self.points[k] = None
            self.water_detect.setChecked(True)
        self.current = self._current_calibration()
        self.run_check()
        self._refresh_points()
        self._next_tool()
        self._record()
        if cleared:
            msg = tr("Calibration of {name} cleared: mark the points and run it again.").format(name=self.cfg.name)
            self.log_view.appendPlainText(msg)
            self.message.emit(msg)
        self.calibration_cleared.emit(self.cfg_path)

    def _update_state(self):
        cfg = self.cfg
        self.clear_button.setEnabled(bool(self.calibration_files()) and not self._running())
        if cfg is None:
            self.state_label.setText("")
            self.banner.setText(tr("Choose the configuration of the test series to calibrate."))
            return
        where = Path(cfg.calibration) if cfg.calibration else None
        if self.current is None:
            self.state_label.setText(tr("No calibration yet"))
            self.state_label.setProperty("state", "warn")
            self.state_label.setToolTip("")
        elif self.current_doc is None:
            self.state_label.setText(tr("MATLAB calibration in use"))
            self.state_label.setProperty("state", "")
        elif self.check is not None and self.check.status == "suspect":
            self.state_label.setText(tr("Calibration in use: suspect"))
            self.state_label.setProperty("state", "warn")
            self.state_label.setToolTip("\n".join(f"• {t}" for t in self.check.warnings()))
        else:
            self.state_label.setText(tr("Calibration in use: ok") if self.check is not None and self.check.with_frame
                                     else tr("Calibration found"))
            self.state_label.setProperty("state", "ok")
            self.state_label.setToolTip("")
        self.state_label.style().unpolish(self.state_label)
        self.state_label.style().polish(self.state_label)
        self.banner.setText(tr("<b>{esc}</b> — the calibration is saved to <code>{esc2}</code>. It is made once per setup (camera, lighting, depth).").format(esc=esc(cfg.name), esc2=esc(where)))

    def _set_enabled(self, on: bool):
        for w in (self.video_box, self.frame_spin, self.run_button, self.decay_box, self.rest_frames,
                  *self.tool_buttons.values(), self.scale_walls, self.scale_dots, self.scale_fixed,
                  self.dots_mm, self.fixed_mm, self.water_detect, self.water_manual,
                  self.centre_dots, self.centre_walls):
            w.setEnabled(on)
        if on:
            self._water_mode_changed()
            self._update_scale()
            self._update_centre()
        else:
            self.centre_save.setEnabled(False)

    # ================================================================ frame
    def _schedule_frame(self, *_):
        video = self.video_box.currentData()
        if not video or self.cfg is None:
            return
        from .configuration import _FrameJob
        self._token += 1
        job = _FrameJob(self._token, video, self.frame_spin.value(), self.cfg.decoder)
        job.setAutoDelete(False)
        self._jobs[self._token] = job
        job.signals.done.connect(self._frame_loaded)
        self.coord_label.setText(tr("Reading frame {value} of {name}…").format(value=self.frame_spin.value(), name=Path(video).name))
        self._pool.start(job)

    def _frame_loaded(self, token, img, err):
        self._jobs.pop(token, None)
        if token != self._token:
            return
        if img is None:
            self.coord_label.setText(tr("The frame could not be read: {err}").format(err=err))
            self.canvas.set_image(None)
            self.frame_rgb = None
            return
        self.set_frame(img[0], Path(self.video_box.currentData()), self.frame_spin.value())

    def set_frame(self, rgb: np.ndarray, video: Path, k: int):
        first = self.frame_rgb is None
        self.frame_rgb, self.frame_source = rgb, (Path(video), int(k))
        self.canvas.set_image(rgb)
        if first:
            self.fit_roi()
        self.coord_label.setText(tr("{name} — frame {k} — {shape} × {shape2} px").format(name=Path(video).name, k=k, shape=rgb.shape[1], shape2=rgb.shape[0]))
        self.run_check()

    # ================================================================ the calibration in use, checked
    def run_check(self):
        """Checks the calibration in use (slosh.calcheck) on the frame shown and draws it."""
        self.check = None
        if self.cfg is not None and self.current is not None and self.current_doc is not None:
            from ..calcheck import check_calibration
            try:
                self.check = check_calibration(self.cfg, self.current, self.current_doc, self.frame_rgb)
            except Exception as e:  # noqa: BLE001 — a check never breaks the page
                self.log_view.appendPlainText(tr("(calibration not checked: {e})").format(e=e))
        self._show_check()
        self._draw_check()
        self._update_state()

    def _show_check(self):
        chk = self.check
        if chk is None:
            self.check_label.hide()
            return
        color = {"warn": "#d0802a", "info": "", "ok": "#3fa451"}
        lines = []
        for f in chk.findings:
            mark = {"warn": "⚠", "info": "·", "ok": "✓"}[f.level]
            txt = f"{mark} {esc(f.text)}"
            lines.append(f"<span style='color:{color[f.level]}'>{txt}</span>" if color[f.level] else txt)
        where = (tr("on {esc}, frame {frame_source}").format(esc=esc(self.frame_source[0].name), frame_source=self.frame_source[1]) if chk.with_frame
                 and self.frame_source else tr("from the files"))
        head = (tr("<b>Calibration in use: suspect</b>") if chk.status == "suspect" else tr("<b>Calibration in use: ok</b>"))
        tail = (tr(" — make the calibration again below (mark the four points, run, save).")
                if chk.status == "suspect" else "")
        self.check_label.setText(tr("{head} ({where}){tail}<br>").format(head=head, where=where, tail=tail) + "<br>".join(lines))
        self.check_label.show()

    def _draw_check(self):
        chk = self.check
        items = []
        if chk is not None and self.show_in_use.isChecked() and self.cfg is not None:
            roi = self.cfg.roi
            for x in chk.walls_x:
                ln = QGraphicsLineItem(x + 0.5, roi.y0, x + 0.5, roi.y0 + roi.h)
                ln.setPen(_pen(INUSE_C, 1.2, Qt.DashLine))
                items.append(ln)
            if chk.centre_x is not None:
                ln = QGraphicsLineItem(chk.centre_x + 0.5, roi.y0, chk.centre_x + 0.5, roi.y0 + roi.h)
                ln.setPen(_pen(INUSE_C, 1.0, Qt.DotLine))
                items.append(ln)
            if chk.y_ref_row is not None:
                ln = QGraphicsLineItem(chk.walls_x[0], chk.y_ref_row + 0.5, chk.walls_x[1], chk.y_ref_row + 0.5)
                ln.setPen(_pen(INUSE_C, 1.4, Qt.DashLine))
                items += [ln, _label(tr("calibration in use"), chk.walls_x[0] + 6, chk.y_ref_row + 4, INUSE_C)]
            for x, y in chk.dots:
                items.append(_marker(x, y, INUSE_C, "dot"))
            for x in chk.walls_seen:
                if x is not None and chk.y_ref_row is not None:
                    items.append(_marker(x, chk.y_ref_row, SEEN_C, "wall"))
            for p in chk.dots_seen:
                if p is not None:
                    items.append(_marker(p[0], p[1], SEEN_C, "dot"))
            if chk.surface_row is not None:
                ln = QGraphicsLineItem(chk.walls_x[0], chk.surface_row + 0.5, chk.walls_x[1], chk.surface_row + 0.5)
                ln.setPen(_pen(SEEN_C, 1.0, Qt.DotLine))
                items.append(ln)
        self.canvas.set_group("in_use", items)

    def fit_roi(self):
        if self.cfg is None or self.canvas.pix.pixmap().isNull():
            return
        r = self.cfg.roi
        self.canvas.fit(QRectF(r.x0, r.y0, r.w, r.h))

    def keyPressEvent(self, ev):  # noqa: N802 (Qt API)
        if ev.key() == Qt.Key_F:
            self.fit_roi()
        elif ev.key() == Qt.Key_Escape:
            self._uncheck_tools()
        else:
            super().keyPressEvent(ev)

    def _draw_rois(self):
        cfg = self.cfg
        items = []
        for r, c, name in ((cfg.roi, ROI_C, tr("surface ROI")), (cfg.roi_dots, ROI_DOTS_C, tr("dots ROI"))):
            it = QGraphicsRectItem(QRectF(r.x0, r.y0, r.w, r.h))
            it.setPen(_pen(c, 1.5, Qt.DashLine))
            items.append(it)
            items.append(_label(name, r.x0, r.y0 - 1, c))
        self.canvas.set_group("rois", items)

    # ================================================================ points
    def _tool_toggled(self, key, on):
        if on:
            for k, b in self.tool_buttons.items():
                if k != key and b.isChecked():
                    b.blockSignals(True)
                    b.setChecked(False)
                    b.blockSignals(False)
        self.canvas.set_marking(any(b.isChecked() for b in self.tool_buttons.values()))

    def _uncheck_tools(self):
        for b in self.tool_buttons.values():
            b.blockSignals(True)
            b.setChecked(False)
            b.blockSignals(False)
        self.canvas.set_marking(False)

    def active_tool(self) -> str | None:
        return next((k for k, b in self.tool_buttons.items() if b.isChecked()), None)

    def _next_tool(self):
        order = ["left_wall", "right_wall", "left_dot", "right_dot"]
        if self.water_manual.isChecked():
            order.append("surface")
        missing = next((k for k in order if self.points[k] is None), None)
        if missing is None:
            self._uncheck_tools()
        else:
            self.tool_buttons[missing].setChecked(True)

    def _clicked(self, x, y):
        key = self.active_tool()
        if key is None or self.frame_rgb is None:
            return
        note = ""
        if key.endswith("_dot") and self.snap_dots.isChecked():
            x2, y2, ok = C.refine_dot(self.frame_rgb, x, y, self.cfg)
            if ok:
                x, y = x2, y2
            else:
                note = tr(" (no dark dot found near the click: kept as clicked)")
        elif key.endswith("_wall") and self.snap_walls.isChecked():
            x2, ok = C.refine_wall(self.frame_rgb, x, y)
            x = x2 if ok else x
        self.set_point(key, (x, y))
        name = dict((k, n) for k, n, _ in POINTS)[key]
        self.message.emit(tr("{name}: x = {x:.1f}, y = {y:.1f} px{note}").format(name=name, x=x, y=y, note=note))
        self._next_tool()

    def set_point(self, key: str, xy):
        self.points[key] = None if xy is None else (float(xy[0]), float(xy[1]))
        self._invalidate_result()
        self._refresh_points()
        if not self._restoring and self.cfg is not None:
            self._record_timer.stop()
            self._record()                                # a click: one step of its own

    def _refresh_points(self):
        cfg = self.cfg
        items = []
        for key, name, _ in POINTS:
            p = self.points[key]
            lab = self.point_labels[key]
            if p is None:
                lab.setText("—" if key != "surface" or self.water_manual.isChecked() else tr("not used"))
                continue
            x, y = p
            if key == "surface":
                lab.setText(tr("row {y:.0f}  (ROI row {v:.0f})").format(y=y, v=y - cfg.roi.y0))
                line = QGraphicsLineItem(cfg.roi.x0, y + 0.5, cfg.roi.x0 + cfg.roi.w, y + 0.5)
                line.setPen(_pen(SURF_C, 1.8, Qt.DashLine))
                items += [line, _label(tr("still water (by hand)"), cfg.roi.x0 + 4, y - 18, SURF_C)]
                continue
            lab.setText(f"x = {x:.1f}, y = {y:.1f}")
            if key.endswith("_wall"):
                line = QGraphicsLineItem(x + 0.5, cfg.roi.y0, x + 0.5, cfg.roi.y0 + cfg.roi.h)
                line.setPen(_pen(WALL_C, 1.2))
                items += [line, _marker(x, y, WALL_C, "wall"), _label(name, x + 4, y + 8, WALL_C)]
            else:
                items += [_marker(x, y, DOT_C, "dot"), _label(name, x + 6, y + 8, DOT_C)]
        for x, name, style in self._centres():
            line = QGraphicsLineItem(x + 0.5, cfg.roi.y0, x + 0.5, cfg.roi.y0 + cfg.roi.h)
            line.setPen(_pen(CENTRE_C, 1.2, style))
            items += [line, _label(name, x + 4, cfg.roi.y0 + 6, CENTRE_C)]
        self.canvas.set_group("points", items)
        self._update_scale()
        self._update_centre()

    def _hovered(self, x, y):
        if self.cfg is None or self.frame_rgb is None:
            return
        r = self.cfg.roi
        H, W = self.frame_rgb.shape[:2]
        if not (0 <= x < W and 0 <= y < H):
            return
        tool = self.active_tool()
        what = tr("  ·  click = {dict}").format(dict=dict((k, t) for k, _, t in POINTS)[tool]) if tool else ""
        self.coord_label.setText(tr("x = {x:.1f}, y = {y:.1f} px (frame)  ·  ROI column {v:.0f}, row {v2:.0f}{what}").format(x=x, y=y, v=x - r.x0, v2=y - r.y0, what=what))

    def _water_mode_changed(self, *_):
        if not hasattr(self, "run_button"):             # still building the page
            return
        manual = self.water_manual.isChecked()
        self.tool_buttons["surface"].setEnabled(manual and self.cfg is not None)
        if not manual and self.tool_buttons["surface"].isChecked():
            self._uncheck_tools()
        self._invalidate_result()
        if self.cfg is not None:
            self._refresh_points()

    # ================================================================ tank centre
    def centre_mode(self) -> str:
        return "walls" if self.centre_walls.isChecked() else "dots"

    def _centres(self) -> list[tuple[float, str, object]]:
        """Mid-points of the dots and of the walls marked on the frame: (x, label, line style);
        the one used is drawn solid."""
        out = []
        dl, dr = self.points["left_dot"], self.points["right_dot"]
        lw, rw = self.points["left_wall"], self.points["right_wall"]
        walls = self.centre_mode() == "walls"
        if dl and dr:
            out.append(((dl[0] + dr[0]) / 2, tr("centre (dots)"), Qt.DashLine if walls else Qt.SolidLine))
        if lw and rw:
            out.append(((lw[0] + rw[0]) / 2, tr("centre (walls)"), Qt.SolidLine if walls else Qt.DashLine))
        return out

    def centre_shift_px(self) -> tuple[float | None, str]:
        """Walls mid-point − dots mid-point (px) and where it comes from: the
        points marked on the frame, else the calibration in use."""
        dl, dr = self.points["left_dot"], self.points["right_dot"]
        lw, rw = self.points["left_wall"], self.points["right_wall"]
        if dl and dr and lw and rw:
            return (lw[0] + rw[0]) / 2 - (dl[0] + dr[0]) / 2, tr("points on the frame")
        if self.current is not None:
            return self.current.center_shift("walls"), tr("calibration in use")
        return None, ""

    def _update_centre(self, *_):
        if not hasattr(self, "centre_label"):           # still building the page
            return
        if self.cfg is None:
            self.centre_label.setText("")
            self.centre_save.setEnabled(False)
            return
        d, src = self.centre_shift_px()
        if d is None:
            text = tr("Mark the walls and the dots to compare the two centres.")
        else:
            px = self.current.px_to_mm if self.current is not None else self.cfg.calib.px_to_mm
            text = (tr("Walls mid-point − dots mid-point: <b>{d:+.1f} px</b> ({v:+.2f} mm), {src}. ").format(d=d, v=d * px, src=src)
                    + (tr("The dots are symmetric about the walls: both choices give the same CM.")
                       if abs(d) < 0.75 else
                       tr("Only the raw CM, the CM marker and the left/right amplitudes change; X̂, Ŷ and the "
                       "phase do not (the mean of the CM is removed).")))
        saved = self.cfg.calib.tank_center
        if self.centre_mode() != saved:
            text += tr("<br><span style='color:#d0802a'>The .toml has <b>{saved}</b>: save the choice.</span>").format(saved=saved)
        self.centre_label.setText(text)
        self.centre_save.setEnabled(self.cfg_path is not None and self.centre_mode() != saved)
        if getattr(self, "result", None) is not None:
            self._show_result()                         # the centre drawn with the result

    def save_centre_choice(self):
        """Writes [calibration] tank_center to the .toml (comments kept)."""
        if self.cfg is None or self.cfg_path is None:
            return
        from .config_doc import ConfigDoc
        try:
            doc = ConfigDoc.load(self.cfg_path)
            doc.update({"calibration": {"tank_center": self.centre_mode()}})
            doc.save()
        except Exception as e:  # noqa: BLE001 — shown to the user
            QMessageBox.warning(self, tr("Tank centre"), tr("Could not write {name}:\n{e}").format(name=self.cfg_path.name, e=e))
            return
        self.cfg.calib.tank_center = self.centre_mode()
        self.message.emit(tr("Tank centre: {centre_mode} — written to {name}. Process the videos again to use it.").format(centre_mode=self.centre_mode(), name=self.cfg_path.name))
        self._update_centre()

    # ================================================================ scale
    def scale_mode(self) -> str:
        return "dots" if self.scale_dots.isChecked() else "fixed" if self.scale_fixed.isChecked() else "walls"

    def _update_scale(self, *_):
        if not hasattr(self, "scale_label"):            # still building the page
            return
        if self.cfg is None:
            self.scale_label.setText("")
            return
        self.dots_mm.setEnabled(self.scale_dots.isChecked())
        self.fixed_mm.setEnabled(self.scale_fixed.isChecked())
        lw, rw = self.points["left_wall"], self.points["right_wall"]
        ld, rd = self.points["left_dot"], self.points["right_dot"]
        vals = {"fixed": self.fixed_mm.value()}
        lines = []
        if lw and rw and rw[0] > lw[0] and not self.cfg.tank_width_mm > 0:
            lines.append(tr("Walls: the tank width is not set in the configuration ([tank] width_mm)"))
        elif lw and rw and rw[0] > lw[0]:
            d = rw[0] - lw[0]
            vals["walls"] = self.cfg.tank_width_mm / d
            lines.append(tr("Walls {d:.1f} px apart → <b>{vals:.6f}</b> mm/px").format(d=d, vals=vals['walls']))
        else:
            lines.append(tr("Walls: mark both inner edges"))
        if ld and rd:
            d = abs(rd[0] - ld[0])
            vals["dots"] = self.dots_mm.value() / d if d else np.nan
            lines.append(tr("Dots {d:.1f} px apart → {vals:.6f} mm/px (for {value:g} mm)").format(d=d, vals=vals['dots'], value=self.dots_mm.value()))
        mode = self.scale_mode()
        used = vals.get(mode)
        if used:
            others = [f"{k} {100 * (v / used - 1):+.2f} %" for k, v in vals.items() if k != mode and np.isfinite(v)]
            lines.append(tr("Used: <b>{mode}</b>").format(mode=mode) + (tr(" — the others differ by {join}").format(join=', '.join(others)) if others else ""))
        self.scale_label.setText("<br>".join(lines))
        self._invalidate_result()

    # ================================================================ run
    def _running(self) -> bool:
        return self.run_thread is not None and self.run_thread.isRunning()

    def missing(self) -> list[str]:
        need = ["left_wall", "right_wall", "left_dot", "right_dot"]
        if self.water_manual.isChecked():
            need.append("surface")
        names = dict((k, n) for k, n, _ in POINTS)
        out = [names[k] for k in need if self.points[k] is None]
        if self.frame_rgb is None:
            out.insert(0, tr("the frame"))
        return out

    def run_config(self) -> Config:
        """The configuration with the choices of the page (not written to disk)."""
        cfg = copy.deepcopy(self.cfg)
        cp = cfg.calib
        cp.scale_from = self.scale_mode()
        cp.tank_center = self.centre_mode()
        cp.dots_distance_mm = self.dots_mm.value() if self.scale_dots.isChecked() else cfg.calib.dots_distance_mm
        from .configuration import keep_precise
        cp.px_to_mm = keep_precise(self.fixed_mm.value(), self.cfg.calib.px_to_mm, self.fixed_mm.decimals())
        cp.rest_frames = self.rest_frames.value()
        if self.decay_box.currentData():
            cp.decay_video = self.decay_box.currentData()
        if self.frame_source:
            cp.wall_video, cp.wall_frame = str(self.frame_source[0]), self.frame_source[1]
        return cfg

    def run(self):
        if self.cfg is None or self._running():
            return
        miss = self.missing()
        if miss:
            QMessageBox.information(self, tr("Calibration"), tr("Still missing: ") + ", ".join(miss) + ".")
            return
        lw, rw = self.points["left_wall"], self.points["right_wall"]
        if rw[0] <= lw[0]:
            QMessageBox.warning(self, tr("Calibration"), tr("The right wall must be to the right of the left wall."))
            return
        cfg = self.run_config()
        decay = self.decay_source or (Path(self.decay_box.currentData()) if self.decay_box.currentData() else None)
        if decay is None:
            QMessageBox.warning(self, tr("Calibration"), tr("Choose the free-decay video."))
            return
        picks = C.WallPicks(lw, rw, self.points["left_dot"], self.points["right_dot"])
        y_row = None
        if self.water_manual.isChecked():
            y_row = self.points["surface"][1] - cfg.roi.y0
        self.log_view.clear()
        self.progress.setValue(0)
        self.result, self.result_saved = None, False
        self.run_thread = CalibrationRun(cfg, self.frame_rgb, picks, self.frame_source[0], self.frame_source[1],
                                         decay, y_row, self)
        self.run_thread.log.connect(self.log_view.appendPlainText)
        self.run_thread.progress.connect(self._progress)
        self.run_thread.finished_run.connect(self._finished)
        self.run_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.save_button.setEnabled(False)
        self.result_label.setText(tr("Running…"))
        self.run_thread.start()

    def _progress(self, stage, i, n):
        half = 0 if stage == "dots" else 50
        self.progress.setValue(half + int(50 * i / max(n, 1)))
        self.progress.setFormat((tr("Dots at rest") if stage == "dots" else tr("Still-water surface")) + f"  {i}/{n}")

    def _cancel(self):
        if self._running():
            self.run_thread.cancel = True

    def _finished(self, result, err):
        self.run_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        if result is None:
            self.progress.setValue(0)
            self.progress.setFormat("")
            self.result_label.setText(tr("Cancelled.") if err == "cancelled" else tr("<b>Failed</b>: {err}").format(err=err))
            if err != "cancelled":
                self.log_view.appendPlainText(tr("FAILED: {err}").format(err=err))
            return
        self.progress.setValue(100)
        self.progress.setFormat(tr("Done"))
        self.result = result
        self.save_button.setEnabled(True)
        self._show_result()
        self.message.emit(tr("Calibration ready: check the values and the image, then save."))

    def _invalidate_result(self):
        if getattr(self, "result", None) is not None and not self._running():
            self.result = None
            self.save_button.setEnabled(False)
            self.result_label.setText(tr("Something changed: run the calibration again."))
            self.canvas.set_group("result", [])

    def _show_result(self):
        r, cfg = self.result, self.result.cfg
        rest, walls, roi = r.rest, r.walls, cfg.roi
        cur = self.current

        def row(name, new, old=None, fmt="{:.2f}"):
            o = "" if old is None else fmt.format(old)
            d = ""
            if old is not None:
                try:
                    d = f"{new - old:+.4g}"
                except TypeError:
                    d = ""
            return f"<tr><td>{name}</td><td><b>{fmt.format(new)}</b></td><td>{o}</td><td>{d}</td></tr>"

        n = rest.frame_end - rest.frame_start + 1
        y_note = tr("by hand") if rest.y_ref_source == "manual" else tr("detected")
        html = (tr("<table cellspacing='0' cellpadding='2'>"
                "<tr><td></td><td><b>new</b></td><td>in use</td><td>diff</td></tr>")
                + row(tr("y_ref (ROI row, {y_note})").format(y_note=y_note), rest.y_ref, cur.y_ref if cur else None, "{:.0f}")
                + row(tr("tank centre at rest (px)"), rest.center_x, cur.rest_center_x if cur else None)
                + row(tr("left wall offset (px)"), walls.offset_l, cur.offset_l if cur else None, "{:+d}")
                + row(tr("right wall offset (px)"), walls.offset_r, cur.offset_r if cur else None, "{:+d}")
                + row(tr("scale ({scale_from}, mm/px)").format(scale_from=rest.scale_from), rest.px_to_mm, cur.px_to_mm if cur else None, "{:.6f}")
                + row(tr("walls − dots centre (px)"), (walls.offset_l + walls.offset_r) / 2,
                      cur.center_shift("walls") if cur else None, "{:+.1f}")
                + "</table>")
        extra = [tr("Both dots found in <b>{n_both_dots}/{n}</b> rest frames ({dot_method}).").format(n_both_dots=rest.n_both_dots, n=n, dot_method=rest.dot_method)]
        if rest.y_ref_source == "manual":
            extra.append(tr("Detected y_ref would be {y_ref_detected} ({v:+d} px from the one marked).").format(y_ref_detected=rest.y_ref_detected, v=rest.y_ref - rest.y_ref_detected))
        if rest.still_water_line is not None:
            tilt = rest.still_water_line[1] * (rest.col_r - rest.col_l)
            extra.append(tr('Still water in the image: <b>{tilt:+.1f} px</b> from the left to the right wall ({degrees:+.2f}°) — used when [detection] y_ref_mode = "tilted".').format(tilt=tilt, degrees=np.degrees(np.arctan(rest.still_water_line[1]))))
        if rest.liquid_rgb is not None:
            extra.append(tr("Colours at rest: liquid {list}, air {list2}.").format(list=list(rest.liquid_rgb), list2=list(rest.air_rgb)))
        if rest.n_both_dots < 0.8 * n:
            extra.append(tr("<span style='color:#d0802a'><b>Few rest frames with both dots</b>: check the dots ROI "
                         "and the templates.</span>"))
        self.result_label.setText(html + tr("<br>") + "<br>".join(extra))

        # drawing: median profile, y_ref, centre at rest, columns used
        items = []
        prof = rest.mean_profile
        path = QPainterPath()
        down = False
        for c in range(prof.size):
            if np.isfinite(prof[c]):
                pt = QPointF(roi.x0 + c + 0.5, roi.y0 + prof[c] + 0.5)
                path.lineTo(pt) if down else path.moveTo(pt)
                down = True
            else:
                down = False
        pi = QGraphicsPathItem(path)
        pi.setPen(_pen(PROFILE_C, 1.6))
        items.append(pi)
        y = roi.y0 + rest.y_ref + 0.5
        line = QGraphicsLineItem(roi.x0, y, roi.x0 + roi.w, y)
        line.setPen(_pen(SURF_C, 1.8, Qt.DashLine))
        items += [line, _label(tr("y_ref = {y_ref}").format(y_ref=rest.y_ref), roi.x0 + roi.w - 140, rest.y_ref + roi.y0 - 20, SURF_C)]
        if rest.still_water_line is not None:           # the tilted still water (y_ref_mode = "tilted")
            row_c, slope = rest.still_water_line
            x0, x1 = roi.x0 + rest.col_l, roi.x0 + rest.col_r
            y0, y1 = (roi.y0 + row_c + slope * (x - rest.center_x) for x in (x0, x1))
            tl = QGraphicsLineItem(x0 + 0.5, y0 + 0.5, x1 + 0.5, y1 + 0.5)
            tl.setPen(_pen(QColor(255, 220, 0), 1.4, Qt.DotLine))
            items += [tl, _label(tr("tilted still water"), x0 + 6, y0 + 6, QColor(255, 220, 0))]
        shift = (walls.offset_l + walls.offset_r) / 2 if self.centre_mode() == "walls" else 0.0
        cx = rest.center_x + shift + 0.5                # tank centre at rest, as used for the CM
        cl = QGraphicsLineItem(cx, roi.y0, cx, roi.y0 + roi.h)
        cl.setPen(_pen(CENTRE_C, 1.4))
        items.append(cl)
        for c in (rest.col_l, rest.col_r):
            ln = QGraphicsLineItem(roi.x0 + c + 0.5, roi.y0, roi.x0 + c + 0.5, roi.y0 + roi.h)
            ln.setPen(_pen(QColor(0, 220, 220), 1, Qt.DotLine))
            items.append(ln)
        self.canvas.set_group("result", items)
        if rest.roi_image is not None:
            self.canvas.set_rest_image(rest.roi_image, roi.x0, roi.y0)
            self.show_rest.setEnabled(True)

    # ================================================================ save
    def save(self):
        if self.result is None or self.cfg is None:
            return
        cfg = self.cfg
        if not (cfg.tank_width_mm > 0 and cfg.water_depth_mm > 0):
            QMessageBox.warning(self, tr("Save calibration"), tr("The tank width and the water depth of the configuration "
                                "are not set: set them on the Configuration page (Tank and regions), save, then "
                                "calibrate."))
            return
        out = Path(cfg.calibration) if cfg.calibration else Path(cfg.output_data) / "calibration.json"
        if out.is_file():
            ans = QMessageBox.question(self, tr("Save calibration"),
                                       tr("{name} already exists in {parent}. Replace it?\n\nThe videos already processed keep their results; process them again to use the new calibration.").format(name=out.name, parent=out.parent))
            if ans != QMessageBox.Yes:
                return
        try:
            path = self.result.save(out)
            try:
                img = self.result.save_check_image(out.with_name(out.stem + "_check.png"))
            except Exception as e:  # noqa: BLE001 — the image is only a check
                img = None
                self.log_view.appendPlainText(tr("(check image not written: {e})").format(e=e))
            if self.write_config.isChecked() and self.cfg_path is not None:
                self._write_config_settings()
        except Exception as e:  # noqa: BLE001 — shown to the user
            QMessageBox.warning(self, tr("Save calibration"), tr("Could not save:\n{e}").format(e=e))
            return
        self.result_saved = True
        self.log_view.appendPlainText(tr("Saved: {path}").format(path=path) + (tr("\nCheck image: {img}").format(img=img) if img else ""))
        self.message.emit(tr("Calibration saved: {path}").format(path=path))
        self.current = self._current_calibration()
        self.run_check()
        self.calibration_saved.emit(self.cfg_path, path)

    def _write_config_settings(self):
        """The choices of the page into [calibration] of the .toml (comments kept)."""
        from .config_doc import ConfigDoc
        doc = ConfigDoc.load(self.cfg_path)
        rc = self.result.cfg.calib
        base = self.cfg_path.parent
        vals = {"calibration": {
            "wall_video": self._as_code_or_path(rc.wall_video, base),
            "wall_frame": rc.wall_frame,
            "decay_video": self._as_code_or_path(rc.decay_video, base),
            "rest_frames": rc.rest_frames,
            "px_to_mm": rc.px_to_mm,
            "scale_from": rc.scale_from,
            "tank_center": self.centre_mode(),
        }}
        if rc.scale_from == "dots":
            vals["calibration"]["dots_distance_mm"] = rc.dots_distance_mm
        doc.update(vals)
        doc.save()
        out = Path(self.cfg.output_data)              # keep a folder redirected by Processing
        cfg = load_config(self.cfg_path)
        if out != Path(cfg.output_data):
            cfg.set_output_folder(out.parent)
        self.cfg = cfg

    def _as_code_or_path(self, spec: str, base: Path) -> str:
        """A video of the series as its frequency code ("0900", "1000d"), else a relative path."""
        if not spec:
            return ""
        p = Path(spec)
        for code in [r.freq for r in self.cfg.runs] + [m.group(1) for m in
                                                          (re.search(r"(\d{4}d)\.[^.]+$", x.name)
                                                           for x in free_decay_videos(self.cfg)) if m]:
            try:
                if self.cfg.video_for(code).resolve() == p.resolve():
                    return code
            except OSError:
                continue
        from .config_doc import rel_path
        return rel_path(p, base)

    def _confirm_discard(self) -> bool:
        if self.result is None or self.result_saved:
            return True
        ans = QMessageBox.question(self, tr("Calibration not saved"),
                                   tr("The calibration that was run has not been saved. Discard it?"))
        return ans == QMessageBox.Yes

    def confirm_close(self) -> bool:
        """Before the window closes: a calibration run but not saved? (asked
        first; a calibration still running is cancelled afterwards, see
        :meth:`request_stop`)."""
        return self._confirm_discard()

    def is_running(self) -> bool:
        return self._running()

    def request_stop(self):
        """Cancels a running calibration without waiting (the window waits)."""
        if self._running():
            self.run_thread.cancel = True
