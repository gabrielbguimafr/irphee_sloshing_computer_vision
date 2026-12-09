"""Processing page: choose a configuration, queue one or more videos and run
them with live feedback.

Layout::

    ┌ configuration ─────────────────────────────────────────────────────┐
    ├ queue (left) ───────────┬ live (right) ────────────────────────────┤
    │ videos, tick = to run   │ frame animation                          │
    │ waiting/running/done…   │ CM X / CM Y traces                       │
    │ log                     │ file, frames left, speed, queue progress │
    ├ bar: CM X · CM Y · animation · frames per video · Start/Pause/Stop ┤
"""

from __future__ import annotations

from ..i18n import N_, tr

import json
import sys
import time
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QKeySequence, QPalette, QTextDocument
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDockWidget,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStyle,
    QStyleOptionSlider,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import readiness
from ..calibration import load_for_config
from ..config import Config, load_config
from ..filenames import find_processed
from ..paths import configs_dir, example_configs_dir, prepare_output
from ..pipeline import omega_nondim
from ..quality import warnings_of
from ..surface import describe_mode
from ..video import decoder_info
from .jobs import JobQueue, queue_time_left
from .live import FrameView, TracePlot
from .error_panel import ErrorPanel
from .notify import TaskbarProgress, finished_text, notify_finished
from .replay import SessionCache
from .summary import QueueSummaryDialog
from .worker import ProcessingWorker

MAX_RECENT_CONFIGS = 8

STATE_TEXT = {
    "idle": tr("Not selected"),
    "waiting": tr("Waiting"),
    "running": tr("Running"),
    "done": tr("Done"),
    "failed": tr("Failed"),
    "stopped": tr("Stopped — restarts from the beginning"),
    "missing": tr("Video not found"),
}
TRACE_X = QColor(60, 140, 230)
TRACE_Y = QColor(230, 130, 40)
TRACE_TANK = QColor(90, 170, 90)
TRACE_ANGLE = QColor(160, 90, 210)
LAYOUT_VERSION = 4          # bump when the panels change (old saved layouts are then ignored)
TRACE_KEYS = ("cm_x", "tank", "angle", "cm_y")   # the strip charts under the animation, top to bottom
MIN_TRACE_DOCK = 82                      # px per trace panel (title + a readable plot) when three are shown
LAYOUT_KEY = "processing/layout"


def _settings() -> QSettings:
    return QSettings("slosh", "slosh-gui")


class JumpSlider(QSlider):
    """A click on the track goes straight to that point (Qt only steps a page)
    and the handle can be dragged on from there."""

    def mousePressEvent(self, ev):  # noqa: N802 (Qt API)
        if ev.button() == Qt.LeftButton and self.maximum() > self.minimum():
            opt = QStyleOptionSlider()
            self.initStyleOption(opt)
            st = self.style()
            handle = st.subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, self)
            pos = ev.position().toPoint()
            if not handle.contains(pos):
                groove = st.subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderGroove, self)
                span = max(1, groove.width() - handle.width())
                x = pos.x() - groove.x() - handle.width() // 2
                self.setValue(QStyle.sliderValueFromPosition(self.minimum(), self.maximum(),
                                                             min(max(x, 0), span), span, opt.upsideDown))
        super().mousePressEvent(ev)


class WrapBar(QFrame):
    """Two groups of controls on one line, or on two lines when the window is too narrow for both:
    a check box or a button is never squeezed until its text is cut (1920 × 1080 at 125 %)."""

    def __init__(self, left: QWidget, right: QWidget, parent=None):
        super().__init__(parent)
        self.left, self.right = left, right
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(4, 6, 4, 6)
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(6)
        self.two_rows: bool | None = None
        self._place(False)

    def _place(self, two: bool) -> None:
        if two == self.two_rows:
            return
        self.two_rows = two
        g = self.grid
        g.removeWidget(self.left)
        g.removeWidget(self.right)
        g.addWidget(self.left, 0, 0, Qt.AlignLeft | Qt.AlignVCenter)
        if two:
            g.addWidget(self.right, 1, 0, Qt.AlignRight | Qt.AlignVCenter)
            g.setColumnStretch(0, 1)
            g.setColumnStretch(1, 0)
        else:
            g.addWidget(self.right, 0, 1, Qt.AlignRight | Qt.AlignVCenter)
            g.setColumnStretch(0, 0)
            g.setColumnStretch(1, 1)
        self.updateGeometry()

    def one_row_width(self) -> int:
        m = self.grid.contentsMargins()
        return (self.left.sizeHint().width() + self.right.sizeHint().width()
                + self.grid.horizontalSpacing() + m.left() + m.right())

    def minimumSizeHint(self):  # noqa: N802 (Qt API)
        s = super().minimumSizeHint()
        m = self.grid.contentsMargins()
        s.setWidth(max(self.left.minimumSizeHint().width(), self.right.minimumSizeHint().width())
                   + m.left() + m.right())
        return s

    def resizeEvent(self, ev):  # noqa: N802 (Qt API)
        self._place(self.one_row_width() > ev.size().width())
        super().resizeEvent(ev)


def recent_configs() -> list[str]:
    v = _settings().value("recent_configs", [])
    v = [v] if isinstance(v, str) else list(v or [])
    return [p for p in v if Path(p).is_file()]


def library_folder() -> Path:
    """Folder of the configuration library (default: configs/ of the workspace, :mod:`slosh.paths`)."""
    v = _settings().value("library/folder", "")
    p = Path(v) if v else configs_dir()
    return p if p.is_dir() else configs_dir()


def set_library_folder(folder: Path | None) -> None:
    _settings().setValue("library/folder", str(folder) if folder else "")


def _remember_config(p: Path) -> None:
    lst = [str(p)] + [q for q in recent_configs() if Path(q) != p]
    _settings().setValue("recent_configs", lst[:MAX_RECENT_CONFIGS])


# ---- output folder chosen in the interface (one per configuration file)
OUTPUT_KEY = "processing/output_folders"


def _key(p: Path) -> str:
    return str(Path(p).resolve()).lower() if sys.platform == "win32" else str(Path(p).resolve())


def output_override(cfg_path: Path) -> Path | None:
    """Output folder chosen for this configuration in the interface (None = the file's own)."""
    try:
        d = json.loads(str(_settings().value(OUTPUT_KEY, "{}")))
    except (TypeError, ValueError):
        return None
    v = d.get(_key(cfg_path))
    return Path(v) if v else None


def set_output_override(cfg_path: Path, folder: Path | None) -> None:
    try:
        d = json.loads(str(_settings().value(OUTPUT_KEY, "{}")))
    except (TypeError, ValueError):
        d = {}
    if folder is None:
        d.pop(_key(cfg_path), None)
    else:
        d[_key(cfg_path)] = str(folder)
    _settings().setValue(OUTPUT_KEY, json.dumps(d))


def folder_has_videos(folder: Path) -> bool:
    """True when ``folder`` has frequency videos (``<prefix>_<freq>.mp4``)."""
    from .scan import list_folder, summarize
    try:
        return bool(summarize(folder, list_folder(folder)).videos_freq)
    except OSError:
        return False


def _same_dir(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def config_matches_folder(path: Path, folder: Path) -> bool:
    """True when the videos of the config are in ``folder``."""
    try:
        cfg = load_config(path)
    except Exception:  # noqa: BLE001 — an invalid file simply does not match
        return False
    return any(_same_dir(r.video.parent, folder) for r in cfg.runs[:1])


def config_candidates(folder: Path | None) -> list[Path]:
    """Configs to offer: the open folder (and its parent), recently used ones
    and the ones shipped with the repository. Those whose videos are in the
    open folder come first."""
    found: list[Path] = []
    dirs = [folder, folder.parent] if folder else []
    for d in dirs:
        try:
            found += sorted(d.glob("*.toml"))
        except OSError:
            pass
    found += [Path(p) for p in recent_configs()]
    for lib in dict.fromkeys([library_folder(), configs_dir(), example_configs_dir()]):   # library, then examples
        if lib is not None and lib.is_dir():
            found += sorted(p for p in lib.glob("*.toml") if not p.name.startswith("."))
    unique: list[Path] = []
    for p in found:
        if p.is_file() and not any(_same_dir(p, q) for q in unique):
            unique.append(p)
    if folder:
        unique.sort(key=lambda p: not config_matches_folder(p, folder))   # stable: matches first
    return unique


def jobs_tooltip() -> str:
    from ..parallel import plan_jobs
    from ..resources import detect
    try:
        res = detect()
        auto = plan_jobs(64, "auto", res)
        here = tr('\n\nThis computer: {describe}.\n"auto" = {describe2}.').format(describe=res.describe(), describe2=auto.describe())
    except Exception:  # noqa: BLE001
        here = ""
    return (tr("Videos processed at the same time, each in its own process (auto = from the cores and the\n"
            "memory of this computer; 1 = one after the other). The results are the same.\n"
            "Double-click a running video in the queue to show it in the animation.\n"
            "`slosh bench <config>` measures the best number for this computer.") + here)


def quality_text(q: dict) -> str:
    """Information panel: 'ok' or the warnings of the video being processed."""
    warn = warnings_of(q)
    if warn:
        return "⚠ " + "; ".join(warn)
    n = int(q.get("frames", 0))
    return tr("ok so far") if n >= 60 else "…"


def _hms(s: float) -> str:
    s = max(0, int(round(s)))
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# =========================================================================
class ProcessingPage(QWidget):
    running_changed = Signal(bool)
    message = Signal(str)            # text for the status bar
    results_saved = Signal(object, str, str)   # output folder, config name, frequency
    show_results_requested = Signal()
    edit_requested = Signal(object)  # Path of the config to open on the Configuration page
    create_requested = Signal(object)  # folder (or None): start the set-up guide for a new configuration
    fix_requested = Signal(object, str)  # config path, guide step that fixes what is missing

    def __init__(self, parent=None):
        super().__init__(parent)
        self.folder: Path | None = None
        self.cfg: Config | None = None
        self.cfg_path: Path | None = None
        self.queue = JobQueue()
        self.worker: ProcessingWorker | None = None
        # replay: every frame of the animation goes to a temporary cache that
        # is deleted when the program closes (see slosh.gui.replay)
        self.cache = SessionCache()
        import atexit
        atexit.register(self.cache.clear)        # also if the window is not closed normally
        self._recs: list = []                    # recordings listed in rec_box
        self._live = True                        # follow the frame being processed
        self._setting_slider = False
        self._filling = False
        self._job_info: dict = {}
        self._pcts: dict = {}                  # queue index -> % of every running video
        self._speeds: dict = {}                # queue index -> (frames done, frames, frames/s) of every running video
        self._fps = float("nan")               # frame rate of the videos (time left of the waiting ones)
        self._failures = False                 # a video failed in this run (red taskbar progress)
        self.taskbar = TaskbarProgress(self)
        self.summary_dialog: QueueSummaryDialog | None = None
        self._problems: list = []              # what the configuration still misses (slosh.readiness)
        self._outdated: dict[str, list[str]] = {}   # freq -> settings changed since it was processed

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 0)
        lay.setSpacing(8)
        lay.addLayout(self._build_config_bar())
        self.config_info = QHBoxLayout()
        self.config_info.setSpacing(8)
        info = QWidget()
        info.setLayout(self.config_info)
        lay.addWidget(info)
        # the failures, explained, with the buttons that fix them (gui.error_panel)
        self.error_panel = ErrorPanel()
        self.error_panel.action.connect(self._error_action)
        lay.addWidget(self.error_panel)

        # The animation is the centre of an inner QMainWindow; queue, log, CM
        # traces and information are dock panels around it: they can be
        # resized (down to a few px), moved, stacked as tabs, closed and opened
        # again (Panels menu in the bottom bar). The layout is remembered.
        self.dock_host = QMainWindow()
        self.dock_host.setWindowFlags(Qt.Widget)
        self.dock_host.setDockOptions(QMainWindow.AnimatedDocks | QMainWindow.AllowNestedDocks
                                      | QMainWindow.AllowTabbedDocks)
        self.dock_host.setCorner(Qt.TopLeftCorner, Qt.LeftDockWidgetArea)
        self.dock_host.setCorner(Qt.BottomLeftCorner, Qt.LeftDockWidgetArea)
        self.dock_host.setCentralWidget(self._build_animation())
        self.docks: dict[str, QDockWidget] = {}
        self._dock("queue", tr("Queue"), self._build_queue())
        self._dock("log", tr("Log"), self._build_log())
        self.trace_x = TracePlot(tr("CM X — horizontal (mm)"), TRACE_X)
        self.trace_y = TracePlot(tr("CM Y — vertical (mm)"), TRACE_Y)
        self.trace_tank = TracePlot(tr("Tank — position (mm)"), TRACE_TANK)
        self.trace_angle = TracePlot(tr("Tank — angle θ (°)"), TRACE_ANGLE)
        self._rotation = False                  # the configuration has the rotation analysis on
        self._dock("cm_x", tr("CM X"), self.trace_x)
        self._dock("tank", tr("Tank"), self.trace_tank)
        self._dock("angle", tr("Angle θ"), self.trace_angle)
        self._dock("cm_y", tr("CM Y"), self.trace_y)
        for trace in self.traces():
            trace.seek_requested.connect(self._replay_seek_time)
        self._dock("info", tr("Information"), self._build_info())
        self._focus_saved: list[str] | None = None    # panels hidden by "Animation only"
        self._trace_room: int | None = None    # height of the traces before CM Y was turned on
        self._layout_ready = False
        self._saving_layout = False
        self._default_layout()
        lay.addWidget(self.dock_host, 1)
        lay.addWidget(self._build_bottom_bar())

        self._restore_options()
        self._restore_layout()
        self._update_buttons()
        self._show_idle_info()

    # ================================================================ layout
    def _build_config_bar(self):
        st = self.style()
        self.config_box = QComboBox()
        self.config_box.setMinimumWidth(360)
        self.config_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.config_box.activated.connect(lambda i: self.load_config(self.config_box.itemData(i)))
        self.browse_button = QPushButton(tr("Browse…"))
        self.browse_button.clicked.connect(self._browse_config)
        self.reload_button = QPushButton(st.standardIcon(QStyle.SP_BrowserReload), "")
        self.reload_button.setToolTip(tr("Reload the configuration (after editing it)"))
        self.reload_button.clicked.connect(lambda: self.cfg_path and self.load_config(self.cfg_path))
        self.form_button = QPushButton(tr("Edit…"))
        self.form_button.setToolTip(tr("Edit this configuration on the Configuration page"))
        self.form_button.clicked.connect(lambda: self.cfg_path and self.edit_requested.emit(self.cfg_path))
        self.edit_button = QPushButton(tr("Open in editor"))
        self.edit_button.setToolTip(tr("Open the .toml file in the default text editor"))
        self.edit_button.clicked.connect(
            lambda: self.cfg_path and QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.cfg_path))))
        title = QLabel(tr("Configuration"))
        title.setObjectName("section")
        bar = QHBoxLayout()
        bar.addWidget(title)
        bar.addWidget(self.config_box, 1)
        bar.addWidget(self.reload_button)
        bar.addWidget(self.browse_button)
        bar.addWidget(self.form_button)
        bar.addWidget(self.edit_button)
        return bar

    def _build_queue(self) -> QWidget:
        self.count_label = QLabel()
        self.count_label.setObjectName("mutedText")
        self.count_label.setWordWrap(True)          # long counts wrap: the panel can be narrow
        self.count_label.setMinimumWidth(10)

        self.all_button = QPushButton(tr("All"))
        self.all_button.setToolTip(tr("Tick every video whose file exists"))
        self.all_button.clicked.connect(lambda: self._check_where(lambda j: True))
        self.none_button = QPushButton(tr("None"))
        self.none_button.clicked.connect(lambda: self._check_where(lambda j: False))
        self.new_button = QPushButton(tr("Not processed"))
        self.new_button.setToolTip(tr("Tick only the videos without results in the output folder"))
        self.new_button.clicked.connect(lambda: self._check_where(lambda j: not self._has_results(j.freq)))
        self.outdated_button = QPushButton(tr("Outdated"))
        self.outdated_button.setToolTip(tr("Tick only the videos processed with other settings than the "
                                        "configuration has now"))
        self.outdated_button.clicked.connect(self.tick_outdated)
        self.outdated_button.setEnabled(False)
        sel = QHBoxLayout()
        sel.setSpacing(4)
        sel.addWidget(QLabel(tr("Select:")))
        sel.addWidget(self.all_button)
        sel.addWidget(self.none_button)
        sel.addWidget(self.new_button)
        sel.addWidget(self.outdated_button)
        sel.addStretch(1)
        for b in (self.all_button, self.none_button, self.new_button, self.outdated_button):
            b.setMinimumWidth(10)
        self._select_row = sel          # the default width of the Queue panel fits it (in every language)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels([tr("Video"), "Ω", tr("Status")])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setTextElideMode(Qt.ElideMiddle)
        hdr = self.tree.header()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.Interactive)
        hdr.resizeSection(2, 150)
        hdr.setMinimumSectionSize(30)
        self.tree.itemChanged.connect(self._item_changed)
        self.tree.itemDoubleClicked.connect(self._tree_clicked)

        top = QWidget()
        t = QVBoxLayout(top)
        t.setContentsMargins(4, 4, 4, 4)
        t.setSpacing(4)
        t.addWidget(self.count_label)
        t.addLayout(sel)
        self.tree.setMinimumSize(120, 40)
        t.addWidget(self.tree, 1)
        return top

    def _build_log(self) -> QWidget:
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        self.log_view.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.log_view.setMinimumHeight(30)
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.Monospace)
        mono.setPointSizeF(9)
        self.log_view.setFont(mono)
        return self.log_view

    def _build_animation(self) -> QWidget:
        self.caption = QLabel(" ")
        self.caption.setTextFormat(Qt.PlainText)
        self.caption.setObjectName("frameCaption")
        self.caption.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.frame_view = FrameView()
        self.frame_view.setMinimumSize(160, 100)
        self.frame_view.setToolTip(tr("Double-click: animation only / show the panels again"))
        self.frame_view.double_clicked.connect(self.toggle_focus)
        self.frame_view.step_requested.connect(self._replay_step)
        anim = QWidget()
        a = QVBoxLayout(anim)
        a.setContentsMargins(4, 0, 4, 0)
        a.setSpacing(4)
        a.addWidget(self.caption)
        a.addWidget(self.frame_view, 1)
        a.addWidget(self._build_replay_bar())
        return anim

    def _build_replay_bar(self) -> QWidget:
        st = self.style()
        bar = QWidget()
        h = QHBoxLayout(bar)
        h.setContentsMargins(0, 0, 0, 2)
        h.setSpacing(4)

        def tool(icon, tip, slot, repeat=False):
            b = QToolButton()
            b.setIcon(st.standardIcon(icon))
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.setAutoRepeat(repeat)
            b.clicked.connect(slot)
            return b

        self.rec_box = QComboBox()
        self.rec_box.setToolTip(tr("Videos recorded in this session. The recordings are temporary: "
                                "they are deleted when the program closes."))
        self.rec_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.rec_box.setMinimumContentsLength(8)
        self.rec_box.activated.connect(self._replay_choose)
        self.prev_button = tool(QStyle.SP_MediaSeekBackward, tr("Previous frame (← on the animation; "
                                "Shift+← = 10 frames)"), lambda: self._replay_step(-1), True)
        self.play_button = tool(QStyle.SP_MediaPlay, tr("Play / pause the recording"), self._replay_play_clicked)
        self.play_button.setCheckable(True)
        self.next_button = tool(QStyle.SP_MediaSeekForward, tr("Next frame (→ on the animation; "
                                "Shift+→ = 10 frames)"), lambda: self._replay_step(1), True)
        self.replay_slider = JumpSlider(Qt.Horizontal)
        self.replay_slider.setMinimumWidth(60)
        self.replay_slider.setPageStep(30)
        self.replay_slider.setToolTip(tr("Go back or forward in the recorded frames"))
        self.replay_slider.valueChanged.connect(self._replay_slider_changed)
        self.replay_label = QLabel(tr("no recording"))
        self.replay_label.setObjectName("frameCaption")
        self.replay_label.setMinimumWidth(10)
        self.speed_box = QComboBox()
        for x in (0.1, 0.25, 0.5, 1.0, 2.0, 4.0):
            self.speed_box.addItem(f"{x:g}×", x)
        self.speed_box.setCurrentIndex(3)
        self.speed_box.setToolTip(tr("Playback speed (1× = real time of the video)"))
        self.speed_box.currentIndexChanged.connect(self._replay_speed_changed)
        self.live_button = QToolButton()
        self.live_button.setText(tr("● Live"))
        self.live_button.setCheckable(True)
        self.live_button.setChecked(True)
        self.live_button.setObjectName("liveButton")
        self.live_button.setToolTip(tr("Follow the frame being processed"))
        self.live_button.clicked.connect(lambda: self._set_live(True))
        self.export_button = tool(QStyle.SP_DialogSaveButton, tr("Export the recording as a video (.mp4) or the\n"
                                  "current frame as a PNG (also in File → Export replay…)"), self.export_replay)
        self.clear_cache_button = tool(QStyle.SP_TrashIcon, tr("Delete the finished recordings now "
                                       "(they are also deleted when the program closes)"), self._replay_clear)
        for w in (self.rec_box, self.prev_button, self.play_button, self.next_button):
            h.addWidget(w)
        h.addWidget(self.replay_slider, 1)
        for w in (self.replay_label, self.speed_box, self.live_button, self.export_button, self.clear_cache_button):
            h.addWidget(w)

        self._play_timer = QTimer(self, timeout=self._replay_tick)
        self._refresh_timer = QTimer(self, interval=300, timeout=self._replay_refresh)
        self._refresh_timer.start()
        self._replay_refresh()
        return bar

    def _build_info(self) -> QWidget:
        box = QFrame()
        box.setObjectName("infoBox")
        g = QGridLayout(box)
        g.setContentsMargins(12, 10, 12, 10)
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(5)
        self.info: dict[str, QLabel] = {}
        # (key, label, row, column); column 1 = left pair, 3 = right pair, span = whole row
        cells = [("state", N_("State"), 0, 1, True),
                 ("video", N_("Video"), 1, 1, False), ("queue", N_("Queue"), 1, 3, False),
                 ("frequency", N_("Frequency"), 2, 1, True),
                 ("frames", N_("Frame"), 3, 1, True),
                 ("remaining", N_("Remaining"), 4, 1, False), ("speed", N_("Speed"), 4, 3, False),
                 ("quality", N_("Quality"), 5, 1, True),
                 ("last", N_("Last result"), 6, 1, True)]
        for key, name, r, c, span in cells:
            k = QLabel(tr(name))
            k.setObjectName("mutedText")
            v = QLabel("—")
            v.setTextFormat(Qt.PlainText)                 # video names, messages: never HTML
            v.setWordWrap(span)                           # whole-row values wrap instead of being cut
            v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            v.setMinimumWidth(10)
            g.addWidget(k, r, c - 1, Qt.AlignRight | Qt.AlignTop)
            g.addWidget(v, r, c, 1, 3 if span else 1)
            self.info[key] = v
        self.info["video"].setObjectName("infoStrong")
        self.video_bar = QProgressBar()
        self.video_bar.setRange(0, 1000)
        self.video_bar.setFormat(tr("This video: %p%"))
        self.queue_bar = QProgressBar()
        self.queue_bar.setRange(0, 1000)
        self.queue_bar.setFormat(tr("Queue: %p%"))
        self.info["quality"].setWordWrap(True)
        self.info["quality"].setToolTip(
            tr("Frames of this video where a dot was rebuilt from the other, no dot was found, the surface\n"
            "was lost or the previous profile was kept. Above the limits the video is marked ⚠ in the queue."))
        g.addWidget(self.video_bar, 7, 0, 1, 2)
        g.addWidget(self.queue_bar, 7, 2, 1, 2)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)
        # in a scroll area: the panel can be made smaller than its contents
        scroll = QScrollArea()
        scroll.setWidget(box)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setMinimumHeight(30)
        return scroll

    # ================================================================ panels
    def _dock(self, key: str, title: str, widget: QWidget) -> QDockWidget:
        d = QDockWidget(title, self.dock_host)
        d.setObjectName(f"dock_{key}")                    # needed by saveState/restoreState
        d.setFeatures(QDockWidget.DockWidgetClosable | QDockWidget.DockWidgetMovable)
        d.setWidget(widget)
        d.toggleViewAction().setText(title)
        d.toggleViewAction().toggled.connect(self._panel_toggled)
        d.dockLocationChanged.connect(self._schedule_save)
        self.docks[key] = d
        return d

    def _default_layout(self):
        """Queue and log on the left (full height), CM traces and information
        under the animation."""
        h, D = self.dock_host, self.docks
        for d in D.values():
            h.removeDockWidget(d)
        h.addDockWidget(Qt.LeftDockWidgetArea, D["queue"])
        h.splitDockWidget(D["queue"], D["log"], Qt.Vertical)
        h.addDockWidget(Qt.BottomDockWidgetArea, D["cm_x"])
        h.splitDockWidget(D["cm_x"], D["info"], Qt.Horizontal)
        h.splitDockWidget(D["cm_x"], D["tank"], Qt.Vertical)
        h.splitDockWidget(D["tank"], D["angle"], Qt.Vertical)
        h.splitDockWidget(D["angle"], D["cm_y"], Qt.Vertical)
        for k, d in D.items():
            d.setVisible(k != "angle" or self._angle_wanted())
        self._default_sizes_pending = True
        if self.isVisible():
            self._default_sizes()

    def _default_sizes(self):
        """Proportions of the default layout (only meaningful once the page has a size)."""
        self._default_sizes_pending = False
        h, D = self.dock_host, self.docks
        W, H = max(h.width(), 800), max(h.height(), 500)
        row = self._select_row.sizeHint().width() + 24 if hasattr(self, "_select_row") else 0
        h.resizeDocks([D["queue"]], [max(int(0.30 * W), min(row, int(0.45 * W)))], Qt.Horizontal)
        h.resizeDocks([D["queue"], D["log"]], [int(0.62 * H), int(0.38 * H)], Qt.Vertical)
        rest = int(0.70 * W)
        h.resizeDocks([D["cm_x"], D["info"]], [int(0.58 * rest), int(0.42 * rest)], Qt.Horizontal)
        shown = [D[k] for k in TRACE_KEYS if not D[k].isHidden()]
        if shown:      # room for three readable traces, so CM Y fits without taking from the animation
            room = max(int(0.28 * H), max(3, len(shown)) * MIN_TRACE_DOCK)
            h.resizeDocks(shown, [room // len(shown)] * len(shown), Qt.Vertical)

    def traces(self):
        return (self.trace_x, self.trace_tank, self.trace_angle, self.trace_y)

    def _angle_wanted(self) -> bool:
        """The angle trace is shown with the rotation analysis on (and its box ticked)."""
        return self._rotation and (not hasattr(self, "show_angle") or self.show_angle.isChecked())

    def _trace_height(self) -> int:
        return sum(self.docks[k].height() for k in TRACE_KEYS if not self.docks[k].isHidden())

    def _balance_traces(self, total: int):
        """The visible traces share ``total`` px equally: turning CM Y on takes
        its room from CM X and Tank, turning it off gives it back to them. Each
        keeps a readable height (:data:`MIN_TRACE_DOCK`); only what does not fit
        is taken from the animation, and it is given back when CM Y goes off."""
        shown = [self.docks[k] for k in TRACE_KEYS if not self.docks[k].isHidden()]
        if not shown or total <= 0 or not self.isVisible():
            return
        if self._trace_room is None:
            self._trace_room = total                   # the room the user had: restored later
        room = max(self._trace_room, MIN_TRACE_DOCK * len(shown))
        if len(shown) <= 2:
            room = self._trace_room                    # back to what it was
            self._trace_room = None
        self.dock_host.resizeDocks(shown, [room // len(shown)] * len(shown), Qt.Vertical)

    def showEvent(self, ev):  # noqa: N802 (Qt API)
        super().showEvent(ev)
        if self._default_sizes_pending:
            QTimer.singleShot(0, self._default_sizes)

    def reset_layout(self):
        self._focus_saved = None
        self._default_layout()
        self._sync_panel_options()
        self.save_layout()

    def toggle_focus(self):
        """Animation only: hides every panel; again: shows the same panels back."""
        if self._focus_saved is None:
            shown = [k for k, d in self.docks.items() if not d.isHidden()]
            if not shown:
                return
            self._focus_saved = shown
            for k in shown:
                self.docks[k].hide()
        else:
            keys, self._focus_saved = self._focus_saved, None
            for k in keys:
                self.docks[k].show()
        self.focus_action.setChecked(self._focus_saved is not None)

    def _panel_toggled(self, on: bool):
        if not hasattr(self, "focus_action") or self._saving_layout:   # building the page / saving
            return
        if on and self._focus_saved is not None:      # a panel opened by hand ends the focus mode
            self._focus_saved = None
            self.focus_action.setChecked(False)
        self._sync_panel_options()
        self._schedule_save()

    def _sync_panel_options(self):
        """The CM X / Tank / CM Y tick boxes of the bottom bar follow their panels."""
        for box, key in self._trace_boxes():
            if key == "angle" and not self._rotation:
                continue                               # hidden for the configuration, not by the user
            # the action is updated before the panel itself is shown/hidden
            on = self.docks[key].toggleViewAction().isChecked()
            if box.isChecked() != on and self._focus_saved is None:
                box.blockSignals(True)
                box.setChecked(on)
                box.blockSignals(False)

    def _schedule_save(self):
        if self._layout_ready:
            if not hasattr(self, "_save_timer"):
                self._save_timer = QTimer(self, singleShot=True, interval=400, timeout=self.save_layout)
            self._save_timer.start()

    def save_layout(self):
        """Remembers sizes and positions of the panels (not the "animation only" state)."""
        # Qt stores the panels of a hidden page as closed: save only while visible
        if not self._layout_ready or not self.isVisible():
            return
        hidden = self._focus_saved
        self._saving_layout = True                     # the panels shown for a moment are not "opened by hand"
        try:
            if hidden is not None:                     # save the layout as it was before
                for k in hidden:
                    self.docks[k].setVisible(True)
            state = self.dock_host.saveState(LAYOUT_VERSION)
            if hidden is not None:
                for k in hidden:
                    self.docks[k].setVisible(False)
        finally:
            self._saving_layout = False
        _settings().setValue(LAYOUT_KEY, state)

    def _restore_layout(self):
        st = _settings().value(LAYOUT_KEY)
        if isinstance(st, (QByteArray, bytes)) and st:
            if self.dock_host.restoreState(QByteArray(st), LAYOUT_VERSION):
                self._default_sizes_pending = False
                if all(d.isHidden() for d in self.docks.values()):
                    self._default_layout()             # a layout saved with no panel at all: start over
        if not self._angle_wanted():
            self.docks["angle"].hide()                 # saved with a rotation configuration
        self._sync_panel_options()
        self._layout_ready = True


    def _build_bottom_bar(self) -> QWidget:
        # what is shown (left) and what to do (right): one line, or two on a narrow window
        view_group, action_group = QWidget(), QWidget()
        h = QHBoxLayout(view_group)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        a = QHBoxLayout(action_group)
        a.setContentsMargins(0, 0, 0, 0)
        a.setSpacing(10)
        self.show_x = QCheckBox(tr("CM X motion"))
        self.show_x.setToolTip(tr("Live trace of the horizontal centre of mass (CM X panel)"))
        self.show_y = QCheckBox(tr("CM Y motion"))
        self.show_y.setToolTip(tr("Live trace of the vertical centre of mass (CM Y panel). With it on, CM X, Tank\n"
                               "and CM Y share the room the traces had: the animation keeps its size."))
        self.show_tank = QCheckBox(tr("Tank motion"))
        self.show_tank.setToolTip(tr("Live trace of the tank position (Tank panel): the forcing, measured from the dots"))
        self.show_angle = QCheckBox(tr("Tank angle"))
        self.show_angle.setToolTip(tr("Live trace of the tank angle θ (Angle θ panel), from the line of the dots.\n"
                                   "Only with the rotation analysis on ([analysis] rotation in the configuration)."))
        self.show_anim = QCheckBox(tr("Frame animation"))
        self.show_anim.setToolTip(tr("Show the detection frame by frame (like MATLAB's MOSTRAR_FRAMES).\n"
                                  "Can be switched on and off while processing."))
        for c in (self.show_x, self.show_tank, self.show_angle, self.show_y, self.show_anim):
            c.toggled.connect(self._options_changed)

        self.max_frames = QSpinBox()
        self.max_frames.setRange(0, 1_000_000)
        self.max_frames.setSingleStep(100)
        self.max_frames.setSpecialValueText(tr("all"))
        self.max_frames.setToolTip(tr("Frames per video: a limit for a quick test (all = the whole time window\n"
                                   "of the configuration). Results of a limited run are saved as usual."))
        self.max_frames.valueChanged.connect(self._options_changed)
        self.record_box = QCheckBox(tr("Replay"))
        self.record_box.setToolTip(tr("Record every frame of the animation in a temporary folder, to go back and\n"
                                   "forward with the slider under it (~40 MB per 1800-frame video, ~3 ms per\n"
                                   "frame). The recordings are deleted when the program closes."))
        self.record_box.toggled.connect(self._options_changed)
        # videos at the same time: [processing] jobs of the configuration (Configuration page);
        # jobs_override = this session only (One video at a time, after a memory error)
        self.jobs_override: int | None = None

        self.start_button = QPushButton(tr("Start"))
        self.start_button.setObjectName("primary")
        self.start_button.setCursor(Qt.PointingHandCursor)
        self.start_button.clicked.connect(self.start)
        self.pause_button = QPushButton(tr("Pause"))
        self.pause_button.setCheckable(True)
        self.pause_button.toggled.connect(self._pause_toggled)
        self.step_button = QPushButton(tr("Next frame"))
        self.step_button.setToolTip(tr("While paused: process one frame and pause again"))
        self.step_button.clicked.connect(lambda: self.worker and self.worker.request_step())
        self.stop_button = QPushButton(tr("Stop"))
        self.stop_button.setToolTip(tr("Interrupt the current video (nothing is saved for it). "
                                    "Videos already finished keep their results."))
        self.stop_button.clicked.connect(self.stop)
        self.results_button = QPushButton(tr("Show results"))
        self.results_button.setToolTip(tr("Open the Results page (it is updated after every finished video)"))
        self.results_button.clicked.connect(self.show_results_requested.emit)
        self.results_button.setEnabled(False)
        self.summary_button = QPushButton(tr("Summary"))
        self.summary_button.setToolTip(tr("The summary of the last run: results, quality warnings and failures "
                                       "of every video"))
        self.summary_button.clicked.connect(lambda: self.show_summary())
        self.summary_button.setEnabled(False)
        self.history_button = QPushButton(tr("History…"))
        self.history_button.setToolTip(tr("Every video processed in the results folder: who, when, with which "
                                       "configuration and slosh version (processing_history.jsonl)"))
        self.history_button.clicked.connect(self.show_history)
        self.notify_box = QCheckBox(tr("Notify"))
        self.notify_box.setToolTip(tr("When the queue ends and the window is not in front: a Windows notification\n"
                                   "and the taskbar button flashes. The taskbar button always shows the progress."))
        self.notify_box.toggled.connect(self._options_changed)

        # Panels menu: open/close each panel, animation only, default layout
        self.panels_button = QToolButton()
        self.panels_button.setText(tr("Panels"))
        self.panels_button.setToolTip(tr("Open or close the panels around the animation.\n"
                                      "Drag a panel by its title to move it, or drop it on another one "
                                      "to stack them as tabs; drag the borders to resize."))
        self.panels_button.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.panels_button)
        for d in self.docks.values():
            menu.addAction(d.toggleViewAction())
        menu.addSeparator()
        self.focus_action = QAction(tr("Animation only"), self, checkable=True)
        self.focus_action.setShortcut(QKeySequence("F11"))
        self.focus_action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        self.focus_action.setToolTip(tr("Hide every panel (F11 or double-click on the animation); again to show them"))
        self.focus_action.triggered.connect(lambda _on: self.toggle_focus())
        self.addAction(self.focus_action)
        menu.addAction(self.focus_action)
        reset = menu.addAction(tr("Restore the default layout"))
        reset.triggered.connect(self.reset_layout)
        self.panels_button.setMenu(menu)

        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setObjectName("barSeparator")
        h.addWidget(self.panels_button)
        h.addWidget(QLabel(tr("Show:")))
        h.addWidget(self.show_x)
        h.addWidget(self.show_tank)
        h.addWidget(self.show_angle)
        h.addWidget(self.show_y)
        h.addWidget(self.show_anim)
        h.addWidget(sep)
        frames_label = QLabel(tr("Frames:"))
        frames_label.setToolTip(self.max_frames.toolTip())
        h.addWidget(frames_label)
        h.addWidget(self.max_frames)
        h.addWidget(self.record_box)
        h.addWidget(self.notify_box)
        for b in (self.history_button, self.summary_button, self.results_button, self.start_button,
                  self.pause_button, self.step_button, self.stop_button):
            a.addWidget(b)
        bar = WrapBar(view_group, action_group)
        bar.setObjectName("bottomBar")
        self.bottom_bar = bar
        return bar

    # ================================================================ options
    def _restore_options(self):
        s = _settings()
        b = lambda k, d: str(s.value(k, d)).lower() in ("true", "1")  # noqa: E731
        for c, k, default in ((self.show_x, "processing/show_cm_x", True),
                              (self.show_tank, "processing/show_tank", True),
                              (self.show_angle, "processing/show_angle", True),
                              (self.show_y, "processing/show_cm_y2", False),   # off by default (new key)
                              (self.show_anim, "processing/animation", True),
                              (self.record_box, "processing/replay", True),
                              (self.notify_box, "processing/notify", True)):
            c.blockSignals(True)
            c.setChecked(b(k, default))
            c.blockSignals(False)
        self._apply_view_options()

    def _options_changed(self, *_):
        s = _settings()
        s.setValue("processing/show_cm_x", self.show_x.isChecked())
        s.setValue("processing/show_cm_y2", self.show_y.isChecked())
        s.setValue("processing/show_tank", self.show_tank.isChecked())
        s.setValue("processing/show_angle", self.show_angle.isChecked())
        s.setValue("processing/animation", self.show_anim.isChecked())
        s.setValue("processing/replay", self.record_box.isChecked())
        s.setValue("processing/notify", self.notify_box.isChecked())
        self._apply_view_options()

    def _trace_boxes(self):
        return ((self.show_x, "cm_x"), (self.show_tank, "tank"), (self.show_angle, "angle"), (self.show_y, "cm_y"))

    def _apply_view_options(self):
        total, changed = self._trace_height(), False
        self.show_angle.setEnabled(self._rotation)
        for box, key in self._trace_boxes():
            d = self.docks[key]
            want = box.isChecked() and (key != "angle" or self._rotation)
            if d.isHidden() == want:
                if self._focus_saved is not None and want:
                    self.toggle_focus()                   # leaving "animation only"
                d.setVisible(want)
                changed = True
        if changed and total > 0:
            QTimer.singleShot(0, lambda: self._balance_traces(total))
        anim = self.show_anim.isChecked()
        if self.worker is not None:
            self.worker.sink.enabled = anim
        if not anim:
            self.frame_view.set_placeholder(tr("Frame animation is off.\nTick “Frame animation” in the bar "
                                            "below to see the detection (it can be done while processing)."))
            self.caption.setText(" ")
        elif not self.frame_view.has_frame():
            self.frame_view.set_placeholder(tr("The animation appears here while a video is processed."))

    # ================================================================ config
    def set_folder(self, folder: Path | None):
        """Called when the Home page opens/navigates a folder.

        The configuration whose videos are in the folder is loaded. A folder of
        videos that no configuration uses leaves Processing empty (with *Create a
        configuration*): a configuration of other videos is never loaded on its
        own. A folder without videos keeps the current configuration; at start-up
        the one used last time is loaded (never an example of the repository)."""
        self.folder = Path(folder) if folder else None
        if self.is_running():
            return
        self._fill_config_box()
        if self.folder is None:
            if self.cfg is None:
                last = next(iter(recent_configs()), None)
                if last is not None:
                    self.load_config(Path(last))
                else:
                    self.unload()
            return
        want = next((p for p in self._config_paths() if config_matches_folder(p, self.folder)), None)
        if want is not None:
            if self.cfg_path is None or not _same_dir(want, self.cfg_path) or self.cfg is None:
                self.load_config(want)
            else:
                self._select_in_box(self.cfg_path)
        elif folder_has_videos(self.folder):
            self.unload()                           # the current configuration is about other videos
        else:
            self._select_in_box(self.cfg_path)

    def unload(self):
        """No configuration: empty queue, *Create a configuration* in the bar."""
        if self.is_running():
            return
        self.cfg, self.cfg_path = None, None
        self.queue = JobQueue()
        self._problems = []
        self._fill_config_box()
        self._fill_tree()
        self._fill_config_info()
        self._update_buttons()

    def tick(self, codes) -> int:
        """Ticks exactly the runs ``codes`` in the queue (videos that exist); returns how many."""
        codes = {str(c) for c in codes}
        self._check_where(lambda j: j.freq in codes)
        return sum(1 for j in self.queue.jobs if j.checked)

    def _config_paths(self) -> list[Path]:
        return [self.config_box.itemData(i) for i in range(self.config_box.count())
                if self.config_box.itemData(i) is not None]

    def _fill_config_box(self, extra: Path | None = None):
        paths = config_candidates(self.folder)
        for p in (extra, self.cfg_path):
            if p is not None and not any(_same_dir(p, q) for q in paths):
                paths.insert(0, p)
        self.config_box.blockSignals(True)
        self.config_box.clear()
        if not paths:
            self.config_box.addItem(tr("No configuration found — use Browse…"), None)
        elif self.cfg_path is None:
            self.config_box.addItem(tr("— no configuration loaded: choose one, or create one —"), None)
        for p in paths:
            match = bool(self.folder) and config_matches_folder(p, self.folder)
            self.config_box.addItem(f"{p.name}    —    {p.parent}" + (tr("    (videos in this folder)") if match else ""), p)
            self.config_box.setItemData(self.config_box.count() - 1, str(p), Qt.ToolTipRole)
        self.config_box.blockSignals(False)

    def _select_in_box(self, path: Path | None):
        for i in range(self.config_box.count()):
            d = self.config_box.itemData(i)
            if d is not None and path is not None and _same_dir(d, path):
                self.config_box.setCurrentIndex(i)
                return

    def _browse_config(self):
        start = str(self.cfg_path.parent if self.cfg_path else (self.folder or Path.home()))
        p, _ = QFileDialog.getOpenFileName(self, tr("Open configuration"), start, tr("slosh configuration (*.toml)"))
        if p:
            self.load_config(Path(p))

    def load_config(self, path):
        if path is None or self.is_running():
            return
        path = Path(path)
        try:
            cfg = load_config(path)
        except Exception as e:  # noqa: BLE001 — shown to the user
            self.cfg, self.cfg_path = None, path
            self.queue = JobQueue()
            self._fill_config_box(path)
            self._select_in_box(path)
            self._fill_tree()
            self._fill_config_info(error=tr("Could not read {name}: {name__}: {e}").format(name=path.name, name__=type(e).__name__, e=e))
            self._update_buttons()
            return
        override = output_override(path)
        if override is not None:
            cfg.set_output_folder(override)
        if self.cfg is not None and (path != self.cfg_path or cfg.jobs != self.cfg.jobs):
            self.jobs_override = None             # another series, or Parallel videos changed: the file decides
        self.cfg, self.cfg_path = cfg, path
        if self._rotation != cfg.analysis_rotation:       # the angle trace follows the configuration
            self._rotation = cfg.analysis_rotation
            self._apply_view_options()
        _remember_config(path)
        self.queue = JobQueue(cfg.runs)
        self.error_panel.clear()
        self._find_outdated()
        self._fill_config_box(path)
        self._select_in_box(path)
        self._fill_tree()
        self._fill_config_info()
        self._update_buttons()
        self.log(f"Configuration: {path}")
        if override is not None:
            self.log(f"Results saved in the folder chosen here: {override} (data/ and figures/)")
        if cfg.legacy_keys:
            self.log("Note: this config file uses old names. They still work, but please rename:\n    "
                     + "\n    ".join(cfg.legacy_keys))

    def _has_results(self, freq: str) -> bool:
        return self.cfg is not None and find_processed(self.cfg.output_data, freq) is not None

    # ---- results processed with other settings (slosh.provenance)
    def _find_outdated(self):
        self._outdated = {}
        if self.cfg is not None:
            from ..provenance import outdated
            try:
                self._outdated = outdated(self.cfg, [j.freq for j in self.queue.jobs if self._has_results(j.freq)])
            except Exception as e:  # noqa: BLE001 — never keeps the page from loading
                self.log(f"(could not compare with the settings of the results: {e})")
        if hasattr(self, "outdated_button"):
            n = len(self._outdated)
            self.outdated_button.setText(tr("Outdated ({n})").format(n=n) if n else tr("Outdated"))
            self.outdated_button.setEnabled(bool(n))

    # ---- failures explained, with what fixes them (slosh.errors, gui.error_panel)
    def _show_error(self, key: str, who: str, msg: str):
        from ..errors import advise
        from ..video import DECODERS
        job = self._job_of(key)
        exists = Path(job.run.video).is_file() if job is not None else None
        adv = advise(msg, exists)
        current = (job.decoder if job is not None and job.decoder else self.cfg.decoder) if self.cfg else ""
        self.error_panel.add(key, who, adv, msg, [d for d in DECODERS if d != current])
        self.log(f"  → {who}: {adv.title}. {adv.text}")

    def _job_of(self, freq: str):
        return next((j for j in self.queue.jobs if j.freq == freq), None)

    def _error_action(self, action: str, key: str, extra=None):
        job = self._job_of(key)
        i = self.queue.jobs.index(job) if job is not None else None
        retry = lambda: i is not None and self.queue.set_checked(i, True)  # noqa: E731
        if action == "reveal" and job is not None:
            from .reveal import reveal
            p = Path(job.run.video)
            while not p.exists() and p != p.parent:
                p = p.parent
            reveal(p)
        elif action == "decoder" and job is not None and extra:
            job.decoder = str(extra)
            retry()
            self.error_panel.remove(key)
            self.message.emit(tr("{freq} will be processed with the decoder {extra} (this video only): press Start").format(freq=job.freq, extra=extra))
        elif action == "retry":
            retry()
            self.error_panel.remove(key)
        elif action == "skip":
            self.error_panel.remove(key)
        elif action in ("runs", "rois", "calibration"):
            self.fix_requested.emit(self.cfg_path, action)
        elif action == "one_at_a_time":
            self.jobs_override = 1
            retry()
            self.error_panel.remove(key)
            self._fill_config_info()
            self.message.emit(tr("One video at a time for this session: press Start (to keep it, set Parallel "
                              "videos = 1 on the Configuration page)"))
        elif action == "results_folder":
            self._choose_output()
        elif action == "log":
            self.docks["log"].show()
            self.docks["log"].raise_()
            from PySide6.QtGui import QTextCursor
            self.log_view.moveCursor(QTextCursor.End)
            self.log_view.find(f"ERROR in {job.name}" if job is not None else "Calibration",
                               QTextDocument.FindBackward)
        elif action == "copy":
            from PySide6.QtGui import QGuiApplication
            from .. import __version__
            row = self.error_panel.rows.get(key)
            what = job.message if job is not None else ""
            QGuiApplication.clipboard().setText(
                tr("{v}\n{v2}\nslosh {version__}").format(v=job.run.video if job is not None else key, v2=what or (row[1].title if row else ''), version__=__version__))
            self.message.emit(tr("Error copied"))
        self._refresh_tree()

    def show_history(self):
        """Every video processed in the results folder (slosh.runlog)."""
        if self.cfg is None:
            return
        from .history_dialog import HistoryDialog
        HistoryDialog(self.cfg.output_data, self.cfg.name, self).exec()

    def outdated_text(self, freq: str) -> str:
        from ..gui.history import describe
        return describe(self._outdated.get(freq, []), 5)

    def tick_outdated(self):
        """Ticks only the videos whose results were made with other settings."""
        self._check_where(lambda j: j.freq in self._outdated)

    def _chip(self, text, state="", tip="") -> QLabel:
        c = QLabel(text)
        c.setTextFormat(Qt.PlainText)                     # names and paths of the configuration
        c.setObjectName("chip")
        c.setProperty("state", state)
        c.setToolTip(tip)
        return c

    def _fill_config_info(self, error: str = ""):
        self.output_button = None                     # rebuilt below (the old one is deleted)
        while self.config_info.count():
            it = self.config_info.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()
        if error:
            lab = QLabel(error)
            lab.setTextFormat(Qt.PlainText)
            lab.setObjectName("errorText")
            lab.setWordWrap(True)
            self.config_info.addWidget(lab, 1)
            return
        cfg = self.cfg
        if cfg is None:
            self._problems = []
            has_videos = self.folder is not None and folder_has_videos(self.folder)
            self.config_info.addWidget(self._chip(
                tr("No configuration uses the videos of {name}").format(name=self.folder.name) if has_videos else
                tr("No configuration loaded"), "warn",
                tr("A video is processed only with a configuration: its runs (time windows), the tank, the ROIs and "
                "the calibration.")))
            create = QPushButton(tr("Create a configuration…"))
            create.setObjectName("primary")
            create.setToolTip(tr("Step-by-step guide: videos, tank, ROIs, time windows, results folder, calibration"))
            create.clicked.connect(lambda: self.create_requested.emit(self.folder if has_videos else None))
            self.config_info.addWidget(create)
            self.config_info.addWidget(QLabel(tr("or choose one in the list above (Browse… for any .toml)")))
            self.config_info.addStretch(1)
            return
        n = len(self.queue)
        missing = self.queue.count("missing")
        self.config_info.addWidget(self._chip(
            (tr('{n} runs') if n != 1 else tr('{n} run')).format(n=n) + ((tr(' · {missing} videos not found') if missing != 1 else tr(' · {missing} video not found')).format(missing=missing) if missing else
                                                 tr(" · all videos found")),
            "warn" if missing else "ok", cfg.video_pattern))
        if self._outdated:
            n = len(self._outdated)
            stale = QPushButton((tr('{n} videos outdated — tick them') if n != 1 else tr('{n} video outdated — tick it')).format(n=n))
            stale.setObjectName("linkButton")
            stale.setCursor(Qt.PointingHandCursor)
            stale.setToolTip(tr("Processed with other settings than the configuration has now:\n")
                             + "\n".join(f"{f}: {self.outdated_text(f)}" for f in sorted(self._outdated))
                             + tr("\n\nClick to tick them (Start processes them again)."))
            stale.clicked.connect(self.tick_outdated)
            self.config_info.addWidget(stale)
        cal_ok, cal_tip, suspect = self._check_calibration(cfg)
        text = (tr("Calibration problem") if not cal_ok else tr("Calibration suspect") if suspect else tr("Calibration OK"))
        self.config_info.addWidget(self._chip(text, "ok" if cal_ok and not suspect else "warn", cal_tip))
        par = (tr("{jobs_override} at once (this session)").format(jobs_override=self.jobs_override) if self.jobs_override else
               "auto" if str(cfg.jobs) == "auto" else tr("{jobs} at once").format(jobs=cfg.jobs))
        self.config_info.addWidget(self._chip(tr("{filter_mode} · decoder {decoder} · depth {water_depth_mm:g} mm · amplitude: {amplitude_method} · errors: {error_type} · parallel {par}").format(filter_mode=cfg.filter_mode, decoder=cfg.decoder, water_depth_mm=cfg.water_depth_mm, amplitude_method=cfg.amplitude_method, error_type=cfg.error_type, par=par), "",
                                              tr("Surface filter: {describe_mode}\nVideo decoder: {decoder_info}\n\nVideos at the same time: {par} — Parallel videos on the Configuration page ([processing] jobs).\n").format(describe_mode=describe_mode(cfg.filter_mode), decoder_info=decoder_info(cfg.decoder), par=par) + jobs_tooltip()))
        override = output_override(self.cfg_path) if self.cfg_path else None
        shown = override if override is not None else cfg.output_data
        out = QPushButton(tr("Results: {name}").format(name=shown.name))
        out.setObjectName("linkButton")
        out.setCursor(Qt.PointingHandCursor)
        out.setToolTip((tr("Folder chosen here (not the one in the .toml)\n") if override is not None else
                        tr("Folders of the configuration file\n"))
                       + tr("Data: {output_data}\nFigures: {output_figures}").format(output_data=cfg.output_data, output_figures=cfg.output_figures)
                       + ("" if cfg.save_figures else tr("\n(save_figures = false: no figures)"))
                       + tr("\nCalibration: {calibration}").format(calibration=cfg.calibration)
                       + tr("\nClick to open the data folder."))
        out.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(cfg.output_data)))
                            if cfg.output_data.is_dir() else self.message.emit(tr("The output folder does not exist yet.")))
        self.config_info.addWidget(out)

        self.output_button = QToolButton()
        self.output_button.setText(tr("Results folder…"))
        self.output_button.setToolTip(tr("Where the results of this configuration are saved (now: {shown}).\nChoose another folder (data/ and figures/ are created inside), or go back to the folders written in the configuration file.\nThe videos and the configuration are not changed.").format(shown=shown))
        self.output_button.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.output_button)
        menu.addAction(tr("Save the results in another folder…"), self._choose_output)
        reset = menu.addAction(tr("Save the results in the folders of the configuration file"),
                               lambda: self._set_output(None))
        reset.setEnabled(override is not None)
        self.output_button.setMenu(menu)
        self.output_button.setEnabled(not self.is_running())
        self.config_info.addWidget(self.output_button)
        self._problems = readiness.check(cfg)
        if self._problems:
            lab = QLabel(tr("Not ready: ") + readiness.summary(self._problems))
            lab.setObjectName("notReady")
            lab.setTextFormat(Qt.PlainText)
            lab.setWordWrap(True)
            lab.setMinimumWidth(120)
            lab.setToolTip(tr("A video is processed only with a complete configuration:\n\n")
                           + "\n".join(f"• {p.text}" + (f"\n   ({p.detail})" if p.detail else "")
                                        for p in self._problems))
            self.config_info.addWidget(lab, 1)
            step = self._problems[0].step
            fix = QPushButton(tr("Fix: {STEP_TITLES} →").format(STEP_TITLES=readiness.STEP_TITLES[step]))
            fix.setObjectName("primary")
            fix.setToolTip(tr("Opens the set-up guide at the step that fixes it"))
            path = self.cfg_path
            fix.clicked.connect(lambda: self.fix_requested.emit(path, step))
            self.config_info.addWidget(fix)
        else:
            self.config_info.addStretch(1)

    def _choose_output(self):
        start = output_override(self.cfg_path) or (self.cfg.output_data.parent if self.cfg else Path.home())
        d = QFileDialog.getExistingDirectory(
            self, tr("Folder for the results (data/ and figures/ are created inside)"), str(start))
        if d:
            self._set_output(Path(d))

    def _set_output(self, folder: Path | None):
        if self.cfg_path is None or self.is_running():
            return
        set_output_override(self.cfg_path, folder)
        self.load_config(self.cfg_path)              # applies it (paths, calibration, queue states)
        self.message.emit(tr("Results will be saved in {folder}").format(folder=folder) if folder else
                          tr("Results will be saved in the folders of the configuration file"))

    @staticmethod
    def _check_calibration(cfg: Config) -> tuple[bool, str, bool]:
        """(usable, tooltip, suspect): suspect = the check of the files (slosh.calcheck) found
        something; the Calibration page checks it on a frame too."""
        notes: list[str] = []
        try:
            cal = load_for_config(cfg, log=notes.append)
        except Exception as e:  # noqa: BLE001
            return False, str(e), False
        from ..calcheck import check_calibration
        try:
            from ..calibration import read_calibration_file
            chk = check_calibration(cfg, cal, read_calibration_file(cfg.calibration))
            found = [f"{'⚠' if f.level == 'warn' else '·'} {f.text}" for f in chk.findings if f.level != "ok"]
            suspect = chk.status == "suspect"
        except Exception as e:  # noqa: BLE001
            found, suspect = [tr("(not checked: {e})").format(e=e)], False
        tip = "\n".join([cal.source.replace(" + ", "\n"), f"px_to_mm = {cal.px_to_mm:.6f}", *notes])
        if found:
            tip += tr("\n\nCheck of the calibration:\n") + "\n".join(found)
            if suspect:
                tip += tr("\n\nThe Calibration page shows it over a frame; make it again there.")
        return True, tip, suspect

    # ================================================================ queue
    def _fill_tree(self):
        self._filling = True
        self.tree.clear()
        for i, j in enumerate(self.queue.jobs):
            om = omega_nondim(j.freq)
            it = QTreeWidgetItem([j.name, f"{om:.3f}" if om == om else j.freq, ""])
            it.setData(0, Qt.UserRole, i)
            it.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            self.tree.addTopLevelItem(it)
        self._filling = False
        self._refresh_tree()

    def _status_colors(self) -> dict[str, QColor]:
        dark = self.palette().color(QPalette.Window).lightness() < 128
        ok, warn, err = ("#6cc070", "#e0a030", "#ff7b72") if dark else ("#1e7d32", "#9a6400", "#c62828")
        text = self.palette().color(QPalette.WindowText)
        muted = QColor(text)
        muted.setAlphaF(0.55)
        return {"idle": muted, "waiting": text, "running": self.palette().color(QPalette.Highlight),
                "done": QColor(ok), "failed": QColor(err), "stopped": QColor(warn), "missing": QColor(warn),
                "warning": QColor(warn)}

    def _refresh_tree(self, running_pct: float | None = None):
        colors = self._status_colors()
        self._filling = True
        order = 0
        for r in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(r)
            j = self.queue.jobs[it.data(0, Qt.UserRole)]
            # videos can be added to / removed from the queue while it runs,
            # except the one being processed
            flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
            if j.state not in ("missing", "running"):
                flags |= Qt.ItemIsUserCheckable
            it.setFlags(flags)
            it.setCheckState(0, Qt.Checked if j.checked else Qt.Unchecked)
            text = STATE_TEXT[j.state]
            if j.state in ("waiting", "stopped"):
                order += 1
                text = f"{text}  #{order}" if j.state == "waiting" else text
                if j.state == "waiting" and j.freq in self._outdated:
                    text += tr(" · outdated")
            elif j.state == "running":
                pct = self._pcts.get(it.data(0, Qt.UserRole), running_pct)
                text = tr("Running") if pct is None else tr("Running  {pct:.0f} %").format(pct=pct)
                if self.worker is not None and self.worker.parallel and it.data(0, Qt.UserRole) == self._followed():
                    text += "  ◉"                 # the one shown in the animation
            elif j.state == "idle" and j.freq in self._outdated:
                text = tr("Not selected · outdated")
            elif j.state == "idle" and self._has_results(j.freq):
                text = tr("Not selected · has results")
            warn = (j.state in ("running", "done") and bool(j.warnings)
                    or j.state in ("idle", "waiting") and j.freq in self._outdated)
            if warn:
                text += "  ⚠"
            it.setText(2, text)
            it.setForeground(2, colors["warning"] if warn else colors[j.state])
            f = it.font(0)
            f.setBold(j.state == "running")
            for c in range(3):
                it.setFont(c, f)
            tip = (tr("{video}\nTime window: {t_start:g}–{t_end:g} s").format(video=j.run.video, t_start=j.run.t_start, t_end=j.run.t_end)
                   + (tr("\nDecoder {decoder} for this video").format(decoder=j.decoder) if j.decoder else "")
                   + (f"\n\n{j.message}" if j.message else "")
                   + (tr("\n\n⚠ Quality:\n") + "\n".join(f"  • {w}" for w in j.warnings)
                      if j.warnings and j.state in ("running", "done") else "")
                   + (tr("\n\nOutdated: processed with other settings ({outdated_text})").format(outdated_text=self.outdated_text(j.freq))
                      if j.freq in self._outdated and j.state in ("idle", "waiting") else ""))
            for c in range(3):
                it.setToolTip(c, tip)
        self._filling = False
        self._update_counts()

    def changeEvent(self, ev):  # noqa: N802 (Qt API)
        # theme switched: the status colours of the queue depend on the palette
        if ev.type() == QEvent.PaletteChange and hasattr(self, "tree"):
            self._refresh_tree(self._running_pct())
        super().changeEvent(ev)

    def _update_counts(self):
        q = self.queue
        parts = []
        for state, text in (("running", N_("{n} running")), ("waiting", N_("{n} waiting")),
                            ("stopped", N_("{n} stopped")), ("done", N_("{n} done")), ("failed", N_("{n} failed"))):
            n = q.count(state)
            if n:
                parts.append(tr(text).format(n=n))
        left = self._time_left() if self.is_running() else float("nan")
        if left == left:
            parts.append(tr("about {hms} left").format(hms=_hms(left)))
        self.count_label.setText(" · ".join(parts) if parts else tr("{len} videos, none selected").format(len=len(q)))
        self._update_buttons()

    def _item_changed(self, it: QTreeWidgetItem, col: int):
        if self._filling or col != 0:
            return
        i = it.data(0, Qt.UserRole)
        self.queue.set_checked(i, it.checkState(0) == Qt.Checked)
        self._refresh_tree(self._running_pct())

    def _check_where(self, predicate):
        self.queue.check_where(predicate)
        self._refresh_tree(self._running_pct())

    def _running_pct(self) -> float | None:
        p = self._job_info.get("progress")
        return 100 * p["done"] / max(1, p["total"]) if p else None

    def _followed(self) -> int | None:
        return self._job_info.get("index")

    def follow(self, i: int):
        """Shows running video ``i`` in the animation, the CM traces and Information."""
        w = self.worker
        if w is None or self.queue.jobs[i].state != "running":
            return
        w.follow(i)
        if w.followed != i:
            return
        j = self.queue.jobs[i]
        self._job_info = {"index": i, "job": j}
        for trace in self.traces():
            trace.clear()
        if self.show_anim.isChecked() and self._live:      # the last frame stays until the new video's arrives
            self.frame_view.set_placeholder(tr("Following {name}…").format(name=j.name), clear=False)
        self.info["video"].setText(j.name)
        self.info["video"].setToolTip(str(j.run.video))
        self.info["frequency"].setText(tr("Ω = {omega_nondim:.3f}  ·  window {t_start:g}–{t_end:g} s").format(omega_nondim=omega_nondim(j.freq), t_start=j.run.t_start, t_end=j.run.t_end))
        rec = self._current_rec()
        if rec in self._recs:
            self.rec_box.setCurrentIndex(self._recs.index(rec))
        self._refresh_tree()

    def _tree_clicked(self, it, _col):
        if self.worker is not None and self.worker.parallel:
            self.follow(it.data(0, Qt.UserRole))

    # ================================================================ run
    def is_running(self) -> bool:
        return self.worker is not None and self.worker.isRunning()

    def start(self):
        if self.is_running() or self.cfg is None:
            return
        if self._problems:                        # never processed with an incomplete configuration
            self.message.emit(tr("Not ready: ") + readiness.summary(self._problems))
            return
        if self.queue.remaining() == 0:
            self.message.emit(tr("Nothing to process: tick one or more videos in the queue."))
            return
        try:                                      # before minutes of processing: can the results be written?
            made = prepare_output(self.cfg.output_data, self.cfg.output_figures if self.cfg.save_figures else None)
        except OSError as e:
            self.log(f"Not started: {e}")
            QMessageBox.warning(self, tr("Processing not started"),
                                tr("{e}\n\nChoose another folder (Results folder… next to Results) or fix the [paths] of the configuration.").format(e=e))
            return
        for d in made:
            self.log(f"Created the result folder {d}")
        self.queue.new_session()
        from .. import runlog
        runlog.new_run()                          # the lines of this queue in the history: one run
        self._speeds, self._fps, self._failures = {}, float("nan"), False
        self._replay_pause()
        self._live = True                         # a new run follows the processing
        self.live_button.setChecked(True)
        self._job_info = {}
        self._pcts = {}
        w = ProcessingWorker(self.cfg, self.queue, max_frames=self.max_frames.value() or None,
                             animation=self.show_anim.isChecked(), cache=self.cache,
                             keep_recordings=self.record_box.isChecked(),
                             jobs=self.jobs_override or self.cfg.jobs, parent=self)
        w.recording.connect(self._replay_add)
        w.log.connect(self.log)
        w.job_started.connect(self._job_started)
        w.progress.connect(self._progress)
        w.frame.connect(self._frame)
        w.job_finished.connect(self._job_finished)
        w.setup_failed.connect(self._setup_failed)
        w.finished.connect(self._worker_finished)
        self.worker = w
        n = self.queue.remaining()
        self.log(f"=== Start: {n} video{'s' if n != 1 else ''}"
                 + (f" (limited to {self.max_frames.value()} frames each)" if self.max_frames.value() else ""))
        self.pause_button.setChecked(False)
        w.start()
        self.taskbar.set(0.0)
        self.info["state"].setText(tr("Starting…"))
        self._update_buttons()
        self.running_changed.emit(True)

    def stop(self):
        if self.is_running():
            self.worker.request_stop()
            self.info["state"].setText(tr("Stopping…"))
            self.stop_button.setEnabled(False)

    def request_stop(self):
        """Stop without waiting (the window waits for the end before closing)."""
        if self.is_running():
            self.worker.set_paused(False)
            self.stop()

    def stop_and_wait(self, timeout_ms: int = 30000) -> bool:
        """Stops the worker and waits for it (used when the window closes)."""
        if not self.is_running():
            return True
        self.worker.request_stop()
        self.worker.set_paused(False)
        return self.worker.wait(timeout_ms)

    def _pause_toggled(self, on: bool):
        if self.worker is not None:
            self.worker.set_paused(on)
        self.pause_button.setText(tr("Resume") if on else tr("Pause"))
        if self.is_running():
            self.info["state"].setText(tr("Paused") if on else tr("Running"))
            self.taskbar.set(self.queue_bar.value() / 1000, self._taskbar_state())
        self._update_buttons()

    def _update_buttons(self):
        running = self.is_running()
        self.start_button.setEnabled(not running and self.cfg is not None and self.queue.remaining() > 0
                                     and not self._problems)
        n = self.queue.remaining()
        self.start_button.setText(tr("Start ({n})").format(n=n) if n and not running else tr("Start"))
        self.start_button.setToolTip(tr("Not ready: ") + "; ".join(p.text for p in self._problems) if self._problems
                                     else tr("Process the ticked videos"))
        self.pause_button.setEnabled(running)
        self.step_button.setEnabled(running and self.pause_button.isChecked()
                                    and not (self.worker is not None and self.worker.parallel))
        self.stop_button.setEnabled(running and not (self.worker and self.worker.stop_requested))
        for w in (self.config_box, self.browse_button, self.reload_button, self.max_frames):
            w.setEnabled(not running)
        if hasattr(self, "history_button"):
            self.history_button.setEnabled(self.cfg is not None)
        if getattr(self, "output_button", None) is not None:
            self.output_button.setEnabled(not running)

    # ---------------------------------------------------------------- worker signals
    def log(self, text: str):
        self.log_view.appendPlainText(text)

    def _setup_failed(self, text: str):
        self.log(text)
        self.message.emit(text)
        self._show_error("setup", tr("Processing not started"), text)
        # the jobs taken so far were not started: put them back
        for i, j in enumerate(self.queue.jobs):
            if j.state == "running":
                self.queue.finish(i, "stopped")

    def _job_started(self, i: int):
        self._pcts[i] = 0.0
        if self.worker is not None and self.worker.parallel and self._followed() is not None:
            self._refresh_tree()                  # another video runs next to the one shown
            self._update_queue_info(0.0)
            return
        j = self.queue.jobs[i]
        self._job_info = {"index": i, "job": j}
        if self._live:
            for trace in self.traces():
                trace.clear()
        else:                     # keep showing the replay; the live samples start over underneath
            for trace in self.traces():
                trace.t.clear()
                trace.v.clear()
        if self.show_anim.isChecked() and self._live:
            self.frame_view.set_placeholder(tr("Opening {name}…").format(name=j.name))
            self.caption.setText(" ")
        self.info["state"].setText(tr("Paused") if self.pause_button.isChecked() else tr("Running"))
        self.info["video"].setText(j.name)
        self.info["video"].setToolTip(str(j.run.video))
        self.info["frequency"].setText(tr("Ω = {omega_nondim:.3f}  ·  window {t_start:g}–{t_end:g} s").format(omega_nondim=omega_nondim(j.freq), t_start=j.run.t_start, t_end=j.run.t_end))
        for k in ("frames", "remaining", "speed", "quality"):
            self.info[k].setText("…")
        self.video_bar.setValue(0)
        self._update_queue_info(0.0)
        self._refresh_tree(0.0)
        self.message.emit(tr("Processing {name}").format(name=j.name))

    def _progress(self, p: dict):
        i = p.get("index")
        self._pcts[i] = 100 * p["done"] / max(1, p["total"])
        self._speeds[i] = (p["done"], p["total"], p["speed"])
        if p.get("fps_video"):
            self._fps = float(p["fps_video"])
        q = p.get("quality")
        if q is not None and i is not None and self.queue.jobs[i].state == "running":
            self.queue.jobs[i].warnings = warnings_of(q)        # live: ⚠ in the queue
        if i is not None and i != self._followed():
            self._update_queue_info(None)
            self._refresh_tree()                  # only its % in the queue
            return
        self._job_info["progress"] = p
        self.trace_x.extend(p["t"], p["cm_x"])
        self.trace_y.extend(p["t"], p["cm_y"])
        self.trace_tank.extend(p["t"], p.get("tank", [float("nan")] * len(p["t"])))
        self.trace_angle.extend(p["t"], p.get("angle", [float("nan")] * len(p["t"])))
        frac = p["done"] / max(1, p["total"])
        left = p["total"] - p["done"]
        eta = left / p["speed"] if p["speed"] > 0 else float("nan")
        j = self._job_info.get("job")
        if j is not None and p["f_exc"] == p["f_exc"]:
            self.info["frequency"].setText(
                tr("Ω = {omega_nondim:.3f}  ·  f = {p:.3f} Hz  ·  window {t_start:g}–{t_end:g} s").format(omega_nondim=omega_nondim(j.freq), p=p['f_exc'], t_start=j.run.t_start, t_end=j.run.t_end))
        self.info["frames"].setText(tr("{p:,}  ·  {p2:,} of {p3:,} in the window (frames {p4:,}–{p5:,}, {p6:.0f} fps)").format(p=p['k'], p2=p['done'], p3=p['total'], p4=p['frame_start'], p5=p['frame_end'], p6=p['fps_video']))
        self.info["remaining"].setText(tr("{left:,} frames  ·  about {v}").format(left=left, v=_hms(eta) if eta == eta else '—'))
        self.info["speed"].setText(tr("{p:.1f} frames/s  ·  elapsed {hms}").format(p=p['speed'], hms=_hms(p['elapsed'])))
        if q is not None:
            self.info["quality"].setText(quality_text(q))
        if p["paused"]:
            self.info["state"].setText(tr("Paused at frame {p:,}").format(p=p['k']))
        self.video_bar.setValue(int(1000 * frac))
        self._update_queue_info(frac)
        self._refresh_tree(100 * frac)

    def _time_left(self) -> float:
        """Seconds until the queue ends (NaN before the first speed is known)."""
        q = self.queue
        running = {i: s for i, s in self._speeds.items() if q.jobs[i].state == "running"}
        waiting = [j for j in q.jobs if j.state in ("waiting", "stopped")]
        return queue_time_left(running, waiting, self._fps, self.max_frames.value() or None)

    def _taskbar_state(self) -> str:
        return "paused" if self.pause_button.isChecked() else "error" if self._failures else "normal"

    def _update_queue_info(self, frac: float | None):
        q = self.queue
        left = self._time_left()
        tail = ""
        if left == left:
            ends = time.strftime("%H:%M", time.localtime(time.time() + left))
            tail = tr("  ·  queue: about {hms} left (ends ~{ends})").format(hms=_hms(left), ends=ends)
        if self.worker is not None and self.worker.parallel:
            running, after = q.count("running"), q.remaining()
            done = q.finished_this_session
            total = done + running + after
            share = sum(self._pcts.get(i, 0.0) for i, j in enumerate(q.jobs) if j.state == "running") / 100
            self.info["queue"].setText(tr("{running} running at once  ·  {done} done  ·  {after} waiting").format(running=running, done=done, after=after) + tail)
            self.queue_bar.setValue(int(1000 * (done + share) / max(1, total)))
        else:
            if frac is None:
                frac = self._pcts.get(self._followed(), 0.0) / 100
            before = q.finished_this_session
            after = q.remaining()
            total = before + 1 + after
            self.info["queue"].setText(tr("video {v} of {total}  ·  {after} after this one").format(v=before + 1, total=total, after=after) + tail)
            self.queue_bar.setValue(int(1000 * (before + frac) / max(1, total)))
        self.queue_bar.setFormat(tr("Queue: %p%  ·  {hms} left").format(hms=_hms(left)) if left == left else tr("Queue: %p%"))
        self.taskbar.set(self.queue_bar.value() / 1000, self._taskbar_state())

    def _frame(self, f: dict):
        if f.get("index", self._followed()) != self._followed():
            if self.worker is not None:
                self.worker.sink.busy = False
            return
        if self.show_anim.isChecked() and self._live:
            self.frame_view.set_frame(f)
            self.caption.setText(f["caption"])
            if "rec_index" in f and self._current_rec() is self._replay_rec():
                self._set_slider(f["rec_index"], f["rec_index"])
                self._replay_label_for(f["rec_index"], f["k"])
        if self.worker is not None:
            self.worker.sink.busy = False

    # ================================================================ replay
    def _current_rec(self):
        """Recording of the video being processed / followed (None when idle)."""
        return self.worker.current_recording() if self.worker is not None else None

    def _replay_rec(self):
        i = self.rec_box.currentIndex()
        return self._recs[i] if 0 <= i < len(self._recs) else None

    def _replay_add(self, rec):
        self._recs.append(rec)
        self.rec_box.addItem(rec.label)
        if self._live:                           # the video shown (several may run at once)
            cur = self._current_rec()
            self.rec_box.setCurrentIndex(self._recs.index(cur) if cur in self._recs else len(self._recs) - 1)
        self._replay_refresh()

    def _set_slider(self, value: int, maximum: int | None = None):
        self._setting_slider = True
        if maximum is not None:
            self.replay_slider.setMaximum(max(0, maximum))
        self.replay_slider.setValue(value)
        self._setting_slider = False

    def _set_live(self, on: bool):
        can = on and self.worker is not None and self._current_rec() is not None
        self._live = bool(can)
        self.live_button.setChecked(self._live)
        if self._live:
            for trace in self.traces():
                trace.show_live()
            self._replay_pause()
            cur = self._current_rec()
            if cur in self._recs:
                self.rec_box.setCurrentIndex(self._recs.index(cur))
            self._set_slider(max(0, cur.count - 1), cur.count - 1)

    def _replay_refresh(self):
        """Every 300 ms: drop deleted recordings, update the range and the buttons."""
        if not hasattr(self, "record_box"):           # still building the page
            return
        for i in reversed(range(len(self._recs))):
            if self._recs[i].deleted:
                del self._recs[i]
                self.rec_box.removeItem(i)
        rec = self._replay_rec()
        n = rec.count if rec is not None else 0
        if not self._live and rec is not None:
            self._set_slider(self.replay_slider.value(), n - 1)
        for w in (self.replay_slider, self.prev_button, self.play_button, self.next_button, self.speed_box):
            w.setEnabled(n > 0)
        for i, r in enumerate(self._recs):             # "· stopped (partial)" once a video is interrupted
            if self.rec_box.itemText(i) != r.label:
                self.rec_box.setItemText(i, r.label)
        self.rec_box.setEnabled(bool(self._recs))
        self.live_button.setEnabled(self.worker is not None and self._current_rec() is not None)
        if self.worker is None and self._live:
            self._live = False
            self.live_button.setChecked(False)
        running = self._current_rec()
        self.clear_cache_button.setEnabled(any(r is not running for r in self._recs))
        self.export_button.setEnabled(any(r.count for r in self._recs))
        if rec is None:
            self.replay_label.setText(tr("no recording") if self.record_box.isChecked() else tr("recording off"))
        mb = self.cache.bytes / 1e6
        self.rec_box.setToolTip(tr("Videos recorded in this session ({mb:.0f} MB in a temporary folder).\nThe recordings are deleted when the program closes.").format(mb=mb))

    def _replay_label_for(self, i: int, k: int):
        rec = self._replay_rec()
        n = rec.count if rec is not None else 0
        fps = rec.fps if rec is not None and rec.fps else 60.0
        self.replay_label.setText(tr("{v}/{n}  ·  frame {k}  ·  {v2:.2f} s").format(v=i + 1, n=n, k=k, v2=k / fps))

    def _replay_show(self, i: int):
        rec = self._replay_rec()
        f = rec.frame(i) if rec is not None else None
        if f is None:
            return
        self.frame_view.set_frame(f)
        self.caption.setText(tr("REPLAY  |  ") + f.get("caption", ""))
        self._replay_label_for(i, f["k"])
        # CM traces: the same instant, window centred on it
        w = self.trace_x.window_s
        t, cx, cy, tank = rec.trace_window(i, TracePlot.REPLAY_BEFORE * w, (1 - TracePlot.REPLAY_BEFORE) * w)
        tc = rec.t[i]
        self.trace_x.show_replay(t, cx, tc)
        self.trace_y.show_replay(t, cy, tc)
        self.trace_tank.show_replay(t, tank, tc)
        ta, angle = rec.angle_window(i, TracePlot.REPLAY_BEFORE * w, (1 - TracePlot.REPLAY_BEFORE) * w)
        self.trace_angle.show_replay(ta, angle, tc)

    def _replay_seek_time(self, t: float):
        """Click on a CM trace: go to that instant of the recording shown."""
        rec = self._replay_rec()
        if rec is None or not rec.count:
            return
        self._replay_pause()
        self._set_live(False)
        i = rec.index_of_t(t)
        self._set_slider(i, rec.count - 1)
        self._replay_show(i)

    def _replay_slider_changed(self, i: int):
        if self._setting_slider:
            return
        self._set_live(False)
        self._replay_show(i)

    def _replay_step(self, step: int):
        rec = self._replay_rec()
        if rec is None or not rec.count:
            return
        self._replay_pause()
        v = max(0, min(rec.count - 1, self.replay_slider.value() + step))
        self._set_live(False)
        self._set_slider(v, rec.count - 1)
        self._replay_show(v)

    def _replay_choose(self, _i: int):
        rec = self._replay_rec()
        if rec is None:
            return
        if rec is self._current_rec() and self._live:
            return
        self._set_live(False)
        self._set_slider(max(0, rec.count - 1), rec.count - 1)
        self._replay_show(max(0, rec.count - 1))

    # ---- from the Results page: a point of a response curve
    def _same_output(self, folder) -> bool:
        if self.cfg is None:
            return False
        try:
            return Path(folder).resolve() == Path(self.cfg.output_data).resolve()
        except OSError:
            return False

    def replay_index(self, folder, freq: str) -> int | None:
        """Index of the last complete recording of ``freq`` whose results are in ``folder``."""
        if not self._same_output(folder):
            return None
        label = f"{self.cfg.name} · {freq}"
        for i in reversed(range(len(self._recs))):
            r = self._recs[i]
            if r.label == label and not getattr(r, "partial", False) and r.count and not r.deleted:
                return i
        return None

    def show_replay(self, folder, freq: str) -> bool:
        """Shows that recording in the replay (from its first frame)."""
        i = self.replay_index(folder, freq)
        if i is None:
            return False
        self._set_live(False)
        self.rec_box.setCurrentIndex(i)
        rec = self._recs[i]
        self._set_slider(0, rec.count - 1)
        self._replay_show(0)
        return True

    def video_of(self, folder, freq: str) -> Path | None:
        """The video file of ``freq`` when ``folder`` holds the results of the configuration loaded."""
        if not self._same_output(folder):
            return None
        run = next((r for r in self.cfg.runs if r.freq == freq), None)
        return run.video if run is not None and Path(run.video).is_file() else None

    # ---- playback
    def _replay_play_clicked(self, on: bool):
        if not on:
            return self._replay_pause()
        rec = self._replay_rec()
        if rec is None or not rec.count:
            self.play_button.setChecked(False)
            return
        self._set_live(False)
        if self.replay_slider.value() >= rec.count - 1 and rec.finished:
            self._set_slider(0, rec.count - 1)       # at the end: play from the start
        self.play_button.setIcon(self.style().standardIcon(QStyle.SP_MediaPause))
        self._replay_speed_changed()
        self._play_timer.start()

    def _replay_pause(self):
        self._play_timer.stop()
        self.play_button.setChecked(False)
        self.play_button.setIcon(self.style().standardIcon(QStyle.SP_MediaPlay))

    def _replay_speed_changed(self, *_):
        rec = self._replay_rec()
        rate = (rec.fps if rec is not None and rec.fps else 60.0) * self.speed_box.currentData()
        interval = max(16.0, 1000.0 / rate)            # at most ~60 redraws per second
        self._play_step = max(1, round(rate * interval / 1000.0))
        self._play_timer.setInterval(int(round(interval)))

    def _replay_tick(self):
        rec = self._replay_rec()
        if rec is None:
            return self._replay_pause()
        v = self.replay_slider.value() + self._play_step
        if v > rec.count - 1:
            if rec.finished or rec.deleted:
                v = rec.count - 1
                self._replay_pause()
            else:
                return                                 # caught up with the processing: wait
        self._set_slider(v, rec.count - 1)
        self._replay_show(v)

    def _replay_clear(self):
        running = self._current_rec()
        for r in list(self.cache.recordings):
            if r is not running:
                self.cache.remove(r)
        self._replay_pause()
        self._replay_refresh()
        if self._replay_rec() is None:
            self.frame_view.set_placeholder(tr("The animation appears here while a video is processed."))
            self.caption.setText(" ")
            for trace in self.traces():
                trace.show_live()

    def export_replay(self):
        """Dialog to save a recording as a video (or the current frame as a PNG)."""
        recs = [r for r in self._recs if r.count and not r.deleted]
        if not recs:
            self.message.emit(tr("Nothing to export: process a video with \"Replay\" checked first."))
            return
        from .export_dialog import ExportDialog
        rec = self._replay_rec()
        current = recs.index(rec) if rec in recs else len(recs) - 1
        frame = self.replay_slider.value() if rec in recs else 0
        self._replay_pause()
        folder = self.cfg.output_figures if self.cfg is not None else None
        dlg = ExportDialog(recs, current, frame, folder, speed=self.speed_box.currentData(),
                           window_s=self.trace_x.window_s, parent=self)
        if dlg.exec() and dlg.output is not None:
            self.message.emit(tr("Saved {output}").format(output=dlg.output))
            self.log(f"Replay exported: {dlg.output}")

    def shutdown(self):
        """Called when the program closes: deletes the replay cache."""
        self._play_timer.stop()
        self.cache.clear()

    def _job_finished(self, i: int, state: str, msg: str):
        j = self.queue.jobs[i]
        if state == "done":
            self.info["last"].setText(f"{j.freq}:  {msg}")
            self.log(f"  {j.freq} done — {msg}")
            self.results_button.setEnabled(True)
            if self.cfg is not None:
                self.results_saved.emit(self.cfg.output_data, self.cfg.name, j.freq)
        elif state == "failed":
            self.info["last"].setText(tr("{freq}:  FAILED — {msg}").format(freq=j.freq, msg=msg))
            self._failures = True
            self._show_error(j.freq, j.name, msg)
        if state == "done":
            self.error_panel.remove(j.freq)
        if state == "done" and self._outdated.pop(j.freq, None) is not None:
            n = len(self._outdated)
            self.outdated_button.setText(tr("Outdated ({n})").format(n=n) if n else tr("Outdated"))
            self.outdated_button.setEnabled(bool(n))
        self._pcts.pop(i, None)
        self._speeds.pop(i, None)
        if self._followed() == i:
            self._job_info = {}
            w = self.worker
            if w is not None and w.parallel and w.followed is not None and w.followed != i:
                self.follow(w.followed)            # show another running video
        self._refresh_tree()

    def _worker_finished(self):
        w = self.worker
        self.worker = None
        self.pause_button.setChecked(False)
        q = self.queue
        done, failed = q.count("done"), q.count("failed")
        if w is not None and w.stop_reason == "stopped":
            text = tr("Stopped. Start processes the ticked videos again (an interrupted one restarts from its beginning).")
        elif w is not None and w.stop_reason == "error":
            text = (tr("Processing ended with an error (see the log): {done} done").format(done=done)
                    + (tr(", {failed} failed").format(failed=failed) if failed else ""))
        else:
            text = tr("Queue finished: {done} done").format(done=done) + (tr(", {failed} failed (see the log)").format(failed=failed) if failed else "")
        self.log(f"=== {text}")
        self.message.emit(text)
        self._speeds = {}
        self._show_idle_info(text)
        self._refresh_tree()
        self.taskbar.clear()
        self.queue_bar.setFormat(tr("Queue: %p%"))
        stopped = w is not None and w.stop_reason == "stopped"
        error = w is not None and w.stop_reason == "error"
        self._summary_title = (tr("Processing stopped") if stopped else tr("Processing ended with an error (see the log)")
                               if error else tr("Queue finished"))
        self.summary_button.setEnabled(bool(q.session))
        if q.session:
            if self.notify_box.isChecked():
                title, body = finished_text(done, failed, stopped, error)
                warn = sum(q.jobs[i].state == "done" and bool(q.jobs[i].warnings) for i in q.session)
                if warn:
                    body += tr(" · {warn} with quality warnings").format(warn=warn)
                self._notify(title, body, failed=bool(failed or error))
            if not stopped and self._summary_wanted():
                self.show_summary()
        self.running_changed.emit(False)

    # ---------------------------------------------------------------- end of the queue
    def _notify(self, title: str, text: str, failed: bool = False):
        notify_finished(self.window(), title, text, failed=failed)

    @staticmethod
    def _summary_wanted() -> bool:
        return str(_settings().value("processing/summary", True)).lower() in ("true", "1")

    def show_summary(self):
        """The summary of the last run (results, quality warnings, failures); not modal."""
        if not self.queue.session:
            return
        if self.summary_dialog is not None:
            self.summary_dialog.close()
            self.summary_dialog.deleteLater()
        d = QueueSummaryDialog(self.queue, getattr(self, "_summary_title", "Last run"), self,
                               show_again=self._summary_wanted())
        d.show_results.connect(self.show_results_requested.emit)
        d.again.toggled.connect(lambda on: _settings().setValue("processing/summary", on))
        self.summary_dialog = d
        d.show()

    def _show_idle_info(self, state: str = tr("Idle — tick videos in the queue and press Start")):
        self.info["state"].setText(state)
        for k in ("video", "frequency", "frames", "remaining", "speed", "queue", "quality"):
            self.info[k].setText("—")
        self.video_bar.setValue(0)
        self.queue_bar.setValue(1000 if state.startswith("Queue finished") else 0)
        self._update_buttons()
