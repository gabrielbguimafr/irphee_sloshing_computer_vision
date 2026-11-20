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

from pathlib import Path

from PySide6.QtCore import QEvent, QSettings, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStyle,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..calibration import load_for_config
from ..config import Config, load_config
from ..filenames import find_series
from ..pipeline import omega_nondim
from ..surface import describe_mode
from ..video import decoder_info
from .jobs import JobQueue
from .live import FrameView, TracePlot
from .worker import ProcessingWorker

MAX_RECENT_CONFIGS = 8
# configs shipped with the repository (exists in an editable install / a clone)
REPO_CONFIGS = Path(__file__).resolve().parents[3] / "configs"

STATE_TEXT = {
    "idle": "Not selected",
    "waiting": "Waiting",
    "running": "Running",
    "done": "Done",
    "failed": "Failed",
    "stopped": "Stopped — will resume",
    "missing": "Video not found",
}
TRACE_X = QColor(60, 140, 230)
TRACE_Y = QColor(230, 130, 40)


def _settings() -> QSettings:
    return QSettings("slosh", "slosh-gui")


def recent_configs() -> list[str]:
    v = _settings().value("recent_configs", [])
    v = [v] if isinstance(v, str) else list(v or [])
    return [p for p in v if Path(p).is_file()]


def _remember_config(p: Path) -> None:
    lst = [str(p)] + [q for q in recent_configs() if Path(q) != p]
    _settings().setValue("recent_configs", lst[:MAX_RECENT_CONFIGS])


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
    if REPO_CONFIGS.is_dir():
        found += sorted(REPO_CONFIGS.glob("*.toml"))
    unique: list[Path] = []
    for p in found:
        if p.is_file() and not any(_same_dir(p, q) for q in unique):
            unique.append(p)
    if folder:
        unique.sort(key=lambda p: not config_matches_folder(p, folder))   # stable: matches first
    return unique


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

    def __init__(self, parent=None):
        super().__init__(parent)
        self.folder: Path | None = None
        self.cfg: Config | None = None
        self.cfg_path: Path | None = None
        self.queue = JobQueue()
        self.worker: ProcessingWorker | None = None
        self._filling = False
        self._job_info: dict = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 0)
        lay.setSpacing(8)
        lay.addLayout(self._build_config_bar())
        self.config_info = QHBoxLayout()
        self.config_info.setSpacing(8)
        info = QWidget()
        info.setLayout(self.config_info)
        lay.addWidget(info)

        split = QSplitter(Qt.Horizontal)
        split.addWidget(self._build_queue())
        split.addWidget(self._build_live())
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        split.setSizes([470, 760])
        lay.addWidget(split, 1)
        lay.addWidget(self._build_bottom_bar())

        self._restore_options()
        self._update_buttons()
        self._show_idle_info()

    # ================================================================ layout
    def _build_config_bar(self):
        st = self.style()
        self.config_box = QComboBox()
        self.config_box.setMinimumWidth(360)
        self.config_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.config_box.activated.connect(lambda i: self.load_config(self.config_box.itemData(i)))
        self.browse_button = QPushButton("Browse…")
        self.browse_button.clicked.connect(self._browse_config)
        self.reload_button = QPushButton(st.standardIcon(QStyle.SP_BrowserReload), "")
        self.reload_button.setToolTip("Reload the configuration (after editing it)")
        self.reload_button.clicked.connect(lambda: self.cfg_path and self.load_config(self.cfg_path))
        self.edit_button = QPushButton("Open in editor")
        self.edit_button.setToolTip("Open the .toml file in the default text editor")
        self.edit_button.clicked.connect(
            lambda: self.cfg_path and QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.cfg_path))))
        title = QLabel("Configuration")
        title.setObjectName("section")
        bar = QHBoxLayout()
        bar.addWidget(title)
        bar.addWidget(self.config_box, 1)
        bar.addWidget(self.reload_button)
        bar.addWidget(self.browse_button)
        bar.addWidget(self.edit_button)
        return bar

    def _build_queue(self) -> QWidget:
        title = QLabel("Queue")
        title.setObjectName("section")
        self.count_label = QLabel()
        self.count_label.setObjectName("mutedText")
        head = QHBoxLayout()
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.count_label)

        self.all_button = QPushButton("All")
        self.all_button.setToolTip("Tick every video whose file exists")
        self.all_button.clicked.connect(lambda: self._check_where(lambda j: True))
        self.none_button = QPushButton("None")
        self.none_button.clicked.connect(lambda: self._check_where(lambda j: False))
        self.new_button = QPushButton("Not yet processed")
        self.new_button.setToolTip("Tick only the videos without results in the output folder")
        self.new_button.clicked.connect(lambda: self._check_where(lambda j: not self._has_results(j.freq)))
        sel = QHBoxLayout()
        sel.addWidget(QLabel("Select:"))
        sel.addWidget(self.all_button)
        sel.addWidget(self.none_button)
        sel.addWidget(self.new_button)
        sel.addStretch(1)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Video", "Ω", "Status"])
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
        hdr.resizeSection(2, 170)
        self.tree.itemChanged.connect(self._item_changed)

        log_title = QLabel("Log")
        log_title.setObjectName("section")
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        self.log_view.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.Monospace)
        mono.setPointSizeF(9)
        self.log_view.setFont(mono)

        top = QWidget()
        t = QVBoxLayout(top)
        t.setContentsMargins(0, 0, 0, 0)
        t.addLayout(head)
        t.addLayout(sel)
        t.addWidget(self.tree, 1)
        bottom = QWidget()
        b = QVBoxLayout(bottom)
        b.setContentsMargins(0, 0, 0, 0)
        b.addWidget(log_title)
        b.addWidget(self.log_view, 1)
        split = QSplitter(Qt.Vertical)
        split.addWidget(top)
        split.addWidget(bottom)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        return split

    def _build_live(self) -> QWidget:
        self.caption = QLabel(" ")
        self.caption.setObjectName("frameCaption")
        self.caption.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.frame_view = FrameView()
        anim = QWidget()
        a = QVBoxLayout(anim)
        a.setContentsMargins(0, 0, 0, 0)
        a.setSpacing(4)
        a.addWidget(self.caption)
        a.addWidget(self.frame_view, 1)

        self.trace_x = TracePlot("CM X — horizontal (mm)", TRACE_X)
        self.trace_y = TracePlot("CM Y — vertical (mm)", TRACE_Y)
        self.traces = QWidget()
        tr = QVBoxLayout(self.traces)
        tr.setContentsMargins(0, 0, 0, 0)
        tr.setSpacing(6)
        tr.addWidget(self.trace_x)
        tr.addWidget(self.trace_y)

        # information
        box = QFrame()
        box.setObjectName("infoBox")
        g = QGridLayout(box)
        g.setContentsMargins(12, 10, 12, 10)
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(5)
        self.info: dict[str, QLabel] = {}
        # (key, label, row, column); column 1 = left pair, 3 = right pair, span = whole row
        cells = [("state", "State", 0, 1, True),
                 ("video", "Video", 1, 1, False), ("queue", "Queue", 1, 3, False),
                 ("frequency", "Frequency", 2, 1, True),
                 ("frames", "Frame", 3, 1, True),
                 ("remaining", "Remaining", 4, 1, False), ("speed", "Speed", 4, 3, False),
                 ("last", "Last result", 5, 1, True)]
        for key, name, r, c, span in cells:
            k = QLabel(name)
            k.setObjectName("mutedText")
            v = QLabel("—")
            v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            v.setMinimumWidth(10)
            g.addWidget(k, r, c - 1, Qt.AlignRight | Qt.AlignTop)
            g.addWidget(v, r, c, 1, 3 if span else 1)
            self.info[key] = v
        self.info["video"].setObjectName("infoStrong")
        self.video_bar = QProgressBar()
        self.video_bar.setRange(0, 1000)
        self.video_bar.setFormat("This video: %p%")
        self.queue_bar = QProgressBar()
        self.queue_bar.setRange(0, 1000)
        self.queue_bar.setFormat("Queue: %p%")
        g.addWidget(self.video_bar, 6, 0, 1, 2)
        g.addWidget(self.queue_bar, 6, 2, 1, 2)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)

        split = QSplitter(Qt.Vertical)
        split.addWidget(anim)
        split.addWidget(self.traces)
        split.addWidget(box)
        split.setStretchFactor(0, 5)
        split.setStretchFactor(1, 2)
        split.setStretchFactor(2, 0)
        split.setSizes([560, 190, 190])
        split.setChildrenCollapsible(False)
        return split

    def _build_bottom_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("bottomBar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(4, 6, 4, 6)
        h.setSpacing(14)
        self.show_x = QCheckBox("CM X motion")
        self.show_x.setToolTip("Live trace of the horizontal centre of mass")
        self.show_y = QCheckBox("CM Y motion")
        self.show_y.setToolTip("Live trace of the vertical centre of mass")
        self.show_anim = QCheckBox("Frame animation")
        self.show_anim.setToolTip("Show the detection frame by frame (like MATLAB's MOSTRAR_FRAMES).\n"
                                  "Can be switched on and off while processing.")
        for c in (self.show_x, self.show_y, self.show_anim):
            c.toggled.connect(self._options_changed)

        self.max_frames = QSpinBox()
        self.max_frames.setRange(0, 1_000_000)
        self.max_frames.setSingleStep(100)
        self.max_frames.setSpecialValueText("whole window")
        self.max_frames.setToolTip("Limit the frames per video for a quick test (0 = the whole time window\n"
                                   "of the configuration). Results of a limited run are saved as usual.")
        self.max_frames.valueChanged.connect(self._options_changed)

        self.start_button = QPushButton("Start")
        self.start_button.setObjectName("primary")
        self.start_button.setCursor(Qt.PointingHandCursor)
        self.start_button.clicked.connect(self.start)
        self.pause_button = QPushButton("Pause")
        self.pause_button.setCheckable(True)
        self.pause_button.toggled.connect(self._pause_toggled)
        self.step_button = QPushButton("Next frame")
        self.step_button.setToolTip("While paused: process one frame and pause again")
        self.step_button.clicked.connect(lambda: self.worker and self.worker.request_step())
        self.stop_button = QPushButton("Stop")
        self.stop_button.setToolTip("Interrupt the current video (nothing is saved for it). "
                                    "Videos already finished keep their results.")
        self.stop_button.clicked.connect(self.stop)
        self.results_button = QPushButton("Show results")
        self.results_button.setToolTip("Open the Results page (it is updated after every finished video)")
        self.results_button.clicked.connect(self.show_results_requested.emit)
        self.results_button.setEnabled(False)

        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setObjectName("barSeparator")
        h.addWidget(QLabel("Show:"))
        h.addWidget(self.show_x)
        h.addWidget(self.show_y)
        h.addWidget(self.show_anim)
        h.addWidget(sep)
        h.addWidget(QLabel("Frames per video:"))
        h.addWidget(self.max_frames)
        h.addStretch(1)
        h.addWidget(self.results_button)
        h.addWidget(self.start_button)
        h.addWidget(self.pause_button)
        h.addWidget(self.step_button)
        h.addWidget(self.stop_button)
        return bar

    # ================================================================ options
    def _restore_options(self):
        s = _settings()
        b = lambda k, d: str(s.value(k, d)).lower() in ("true", "1")  # noqa: E731
        for c, k in ((self.show_x, "processing/show_cm_x"), (self.show_y, "processing/show_cm_y"),
                     (self.show_anim, "processing/animation")):
            c.blockSignals(True)
            c.setChecked(b(k, True))
            c.blockSignals(False)
        self._apply_view_options()

    def _options_changed(self, *_):
        s = _settings()
        s.setValue("processing/show_cm_x", self.show_x.isChecked())
        s.setValue("processing/show_cm_y", self.show_y.isChecked())
        s.setValue("processing/animation", self.show_anim.isChecked())
        self._apply_view_options()

    def _apply_view_options(self):
        self.trace_x.setVisible(self.show_x.isChecked())
        self.trace_y.setVisible(self.show_y.isChecked())
        self.traces.setVisible(self.show_x.isChecked() or self.show_y.isChecked())
        anim = self.show_anim.isChecked()
        if self.worker is not None:
            self.worker.sink.enabled = anim
        if not anim:
            self.frame_view.set_placeholder("Frame animation is off.\nTick “Frame animation” in the bar "
                                            "below to see the detection (it can be done while processing).")
            self.caption.setText(" ")
        elif not self.frame_view.has_frame():
            self.frame_view.set_placeholder("The animation appears here while a video is processed.")

    # ================================================================ config
    def set_folder(self, folder: Path | None):
        """Called when the Home page opens/navigates a folder."""
        self.folder = Path(folder) if folder else None
        if self.is_running():
            return
        self._fill_config_box()
        want = None
        if self.folder:
            want = next((p for p in self._config_paths() if config_matches_folder(p, self.folder)), None)
        if want is None and self.cfg_path is not None:
            want = self.cfg_path
        if want is None:
            want = next(iter(self._config_paths()), None)
        if want is not None and (self.cfg_path is None or not _same_dir(want, self.cfg_path)
                                 or self.cfg is None):
            self.load_config(want)
        else:
            self._select_in_box(self.cfg_path)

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
            self.config_box.addItem("No configuration found — use Browse…", None)
        for p in paths:
            match = bool(self.folder) and config_matches_folder(p, self.folder)
            self.config_box.addItem(f"{p.name}    —    {p.parent}" + ("    (videos in this folder)" if match else ""), p)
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
        p, _ = QFileDialog.getOpenFileName(self, "Open configuration", start, "slosh configuration (*.toml)")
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
            self._fill_config_info(error=f"Could not read {path.name}: {type(e).__name__}: {e}")
            self._update_buttons()
            return
        self.cfg, self.cfg_path = cfg, path
        _remember_config(path)
        self.queue = JobQueue(cfg.runs)
        self._fill_config_box(path)
        self._select_in_box(path)
        self._fill_tree()
        self._fill_config_info()
        self._update_buttons()
        self.log(f"Configuration: {path}")
        if cfg.legacy_keys:
            self.log("Note: this config file uses old names. They still work, but please rename:\n    "
                     + "\n    ".join(cfg.legacy_keys))

    def _has_results(self, freq: str) -> bool:
        return self.cfg is not None and find_series(self.cfg.output_data, "cm_x", freq) is not None

    def _chip(self, text, state="", tip="") -> QLabel:
        c = QLabel(text)
        c.setObjectName("chip")
        c.setProperty("state", state)
        c.setToolTip(tip)
        return c

    def _fill_config_info(self, error: str = ""):
        while self.config_info.count():
            it = self.config_info.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()
        if error:
            lab = QLabel(error)
            lab.setObjectName("errorText")
            lab.setWordWrap(True)
            self.config_info.addWidget(lab, 1)
            return
        cfg = self.cfg
        if cfg is None:
            self.config_info.addWidget(self._chip("Choose a configuration (.toml) to fill the queue", "warn"))
            self.config_info.addStretch(1)
            return
        n = len(self.queue)
        missing = self.queue.count("missing")
        self.config_info.addWidget(self._chip(
            f"{n} run{'s' if n != 1 else ''}" + (f" · {missing} video{'s' if missing != 1 else ''} not found" if missing else
                                                 " · all videos found"),
            "warn" if missing else "ok", cfg.video_pattern))
        cal_ok, cal_tip = self._check_calibration(cfg)
        self.config_info.addWidget(self._chip("Calibration OK" if cal_ok else "Calibration problem",
                                              "ok" if cal_ok else "warn", cal_tip))
        self.config_info.addWidget(self._chip(f"{cfg.filter_mode} · decoder {cfg.decoder} · "
                                              f"depth {cfg.water_depth_mm:g} mm · errors: {cfg.error_type}", "",
                                              f"Surface filter: {describe_mode(cfg.filter_mode)}\n"
                                              f"Video decoder: {decoder_info(cfg.decoder)}"))
        out = QPushButton(f"Output: {cfg.output_data.name}")
        out.setObjectName("linkButton")
        out.setCursor(Qt.PointingHandCursor)
        out.setToolTip(f"Data: {cfg.output_data}\nFigures: {cfg.output_figures}"
                       + ("" if cfg.save_figures else "\n(save_figures = false: no figures)")
                       + "\nClick to open the data folder.")
        out.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(cfg.output_data)))
                            if cfg.output_data.is_dir() else self.message.emit("The output folder does not exist yet."))
        self.config_info.addWidget(out)
        self.config_info.addStretch(1)

    @staticmethod
    def _check_calibration(cfg: Config) -> tuple[bool, str]:
        notes: list[str] = []
        try:
            cal = load_for_config(cfg, log=notes.append)
        except Exception as e:  # noqa: BLE001
            return False, str(e)
        return True, "\n".join([cal.source.replace(" + ", "\n"), f"px_to_mm = {cal.px_to_mm:.6f}", *notes])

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
                "done": QColor(ok), "failed": QColor(err), "stopped": QColor(warn), "missing": QColor(warn)}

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
            elif j.state == "running" and running_pct is not None:
                text = f"Running  {running_pct:.0f} %"
            elif j.state == "idle" and self._has_results(j.freq):
                text = "Not selected · has results"
            it.setText(2, text)
            it.setForeground(2, colors[j.state])
            f = it.font(0)
            f.setBold(j.state == "running")
            for c in range(3):
                it.setFont(c, f)
            tip = (f"{j.run.video}\nTime window: {j.run.t_start:g}–{j.run.t_end:g} s"
                   + (f"\n\n{j.message}" if j.message else ""))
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
        for state, name in (("running", "running"), ("waiting", "waiting"), ("stopped", "stopped"),
                            ("done", "done"), ("failed", "failed")):
            n = q.count(state)
            if n:
                parts.append(f"{n} {name}")
        self.count_label.setText(" · ".join(parts) if parts else f"{len(q)} videos, none selected")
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

    # ================================================================ run
    def is_running(self) -> bool:
        return self.worker is not None and self.worker.isRunning()

    def start(self):
        if self.is_running() or self.cfg is None:
            return
        if self.queue.remaining() == 0:
            self.message.emit("Nothing to process: tick one or more videos in the queue.")
            return
        self.queue.finished_this_session = 0
        self._job_info = {}
        w = ProcessingWorker(self.cfg, self.queue, max_frames=self.max_frames.value() or None,
                             animation=self.show_anim.isChecked(), parent=self)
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
        self.info["state"].setText("Starting…")
        self._update_buttons()
        self.running_changed.emit(True)

    def stop(self):
        if self.is_running():
            self.worker.request_stop()
            self.info["state"].setText("Stopping…")
            self.stop_button.setEnabled(False)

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
        self.pause_button.setText("Resume" if on else "Pause")
        if self.is_running():
            self.info["state"].setText("Paused" if on else "Running")
        self._update_buttons()

    def _update_buttons(self):
        running = self.is_running()
        self.start_button.setEnabled(not running and self.cfg is not None and self.queue.remaining() > 0)
        n = self.queue.remaining()
        self.start_button.setText(f"Start ({n})" if n and not running else "Start")
        self.pause_button.setEnabled(running)
        self.step_button.setEnabled(running and self.pause_button.isChecked())
        self.stop_button.setEnabled(running and not (self.worker and self.worker.stop_requested))
        for w in (self.config_box, self.browse_button, self.reload_button, self.max_frames):
            w.setEnabled(not running)

    # ---------------------------------------------------------------- worker signals
    def log(self, text: str):
        self.log_view.appendPlainText(text)

    def _setup_failed(self, text: str):
        self.log(text)
        self.message.emit(text)
        # the jobs taken so far were not started: put them back
        for i, j in enumerate(self.queue.jobs):
            if j.state == "running":
                self.queue.finish(i, "stopped")

    def _job_started(self, i: int):
        j = self.queue.jobs[i]
        self._job_info = {"index": i, "job": j}
        self.trace_x.clear()
        self.trace_y.clear()
        if self.show_anim.isChecked():
            self.frame_view.set_placeholder(f"Opening {j.name}…")
        self.caption.setText(" ")
        self.info["state"].setText("Paused" if self.pause_button.isChecked() else "Running")
        self.info["video"].setText(j.name)
        self.info["video"].setToolTip(str(j.run.video))
        self.info["frequency"].setText(f"Ω = {omega_nondim(j.freq):.3f}  ·  window {j.run.t_start:g}–{j.run.t_end:g} s")
        for k in ("frames", "remaining", "speed"):
            self.info[k].setText("…")
        self.video_bar.setValue(0)
        self._update_queue_info(0.0)
        self._refresh_tree(0.0)
        self.message.emit(f"Processing {j.name}")

    def _progress(self, p: dict):
        self._job_info["progress"] = p
        self.trace_x.extend(p["t"], p["cm_x"])
        self.trace_y.extend(p["t"], p["cm_y"])
        frac = p["done"] / max(1, p["total"])
        left = p["total"] - p["done"]
        eta = left / p["speed"] if p["speed"] > 0 else float("nan")
        j = self._job_info.get("job")
        if j is not None and p["f_exc"] == p["f_exc"]:
            self.info["frequency"].setText(
                f"Ω = {omega_nondim(j.freq):.3f}  ·  f = {p['f_exc']:.3f} Hz  ·  "
                f"window {j.run.t_start:g}–{j.run.t_end:g} s")
        self.info["frames"].setText(f"{p['k']:,}  ·  {p['done']:,} of {p['total']:,} in the window "
                                    f"(frames {p['frame_start']:,}–{p['frame_end']:,}, {p['fps_video']:.0f} fps)")
        self.info["remaining"].setText(f"{left:,} frames  ·  about {_hms(eta) if eta == eta else '—'}")
        self.info["speed"].setText(f"{p['speed']:.1f} frames/s  ·  elapsed {_hms(p['elapsed'])}")
        if p["paused"]:
            self.info["state"].setText(f"Paused at frame {p['k']:,}")
        self.video_bar.setValue(int(1000 * frac))
        self._update_queue_info(frac)
        self._refresh_tree(100 * frac)

    def _update_queue_info(self, frac: float):
        q = self.queue
        before = q.finished_this_session
        after = q.remaining()
        total = before + 1 + after
        self.info["queue"].setText(f"video {before + 1} of {total}  ·  {after} after this one")
        self.queue_bar.setValue(int(1000 * (before + frac) / max(1, total)))

    def _frame(self, f: dict):
        if self.show_anim.isChecked():
            self.frame_view.set_frame(f)
            self.caption.setText(f["caption"])
        if self.worker is not None:
            self.worker.sink.busy = False

    def _job_finished(self, i: int, state: str, msg: str):
        j = self.queue.jobs[i]
        if state == "done":
            self.info["last"].setText(f"{j.freq}:  {msg}")
            self.log(f"  {j.freq} done — {msg}")
            self.results_button.setEnabled(True)
            if self.cfg is not None:
                self.results_saved.emit(self.cfg.output_data, self.cfg.name, j.freq)
        elif state == "failed":
            self.info["last"].setText(f"{j.freq}:  FAILED — {msg}")
        self._job_info = {}
        self._refresh_tree()

    def _worker_finished(self):
        w = self.worker
        self.worker = None
        self.pause_button.setChecked(False)
        q = self.queue
        done, failed = q.count("done"), q.count("failed")
        if w is not None and w.stop_reason == "stopped":
            text = "Stopped. Start resumes the videos still ticked."
        else:
            text = f"Queue finished: {done} done" + (f", {failed} failed (see the log)" if failed else "")
        self.log(f"=== {text}")
        self.message.emit(text)
        self._show_idle_info(text)
        self._refresh_tree()
        self.running_changed.emit(False)

    def _show_idle_info(self, state: str = "Idle — tick videos in the queue and press Start"):
        self.info["state"].setText(state)
        for k in ("video", "frequency", "frames", "remaining", "speed", "queue"):
            self.info[k].setText("—")
        self.video_bar.setValue(0)
        self.queue_bar.setValue(1000 if state.startswith("Queue finished") else 0)
        self._update_buttons()
