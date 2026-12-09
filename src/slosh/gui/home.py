"""Home page: open an experiment folder, see where the series stands and what is inside.

With no folder open, Home is the laboratory at a glance (gui.lab_panel): every
series with its progress and curve, what to do in each, the recent activity, the
depths compared, and the recent folders.

The *Videos* tab shows the videos as pictures (their first frame, gui.thumbs), each
with Ω and its state: ✓ processed, ⚠ something to look at, ○ not processed yet.

A folder of a series opens on the *Overview* tab (gui.series_panel): the series,
its response curves, the next step, what is pending and the last processing.
The *Files* tab is the browser of the folder (videos, calibration, results).
"""

from __future__ import annotations

from ..i18n import tr

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QFileInfo,
    QFileSystemWatcher,
    QObject,
    QRunnable,
    QSettings,
    QSize,
    QSortFilterProxyModel,
    Qt,
    QThreadPool,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QPainter,
    QPixmap,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPalette,
    QShortcut,
    QStandardItem,
    QStandardItemModel,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QBoxLayout,
    QComboBox,
    QFileDialog,
    QFileIconProvider,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QScrollArea,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .manual import TOOLTIP as MANUAL_TOOLTIP
from .manual import open_manual
from .naming import Misnamed, misnamed_videos, rename_videos, series_pattern
from .preview import PLOTTABLE_KINDS, PreviewPanel
from .progress import DONE, PARTIAL, Step, experiment_progress, video_status
from .recent import FolderDigest, digest_of, digest_text, digest_tip, dump_digests, load_digests
from .scan import CALIBRATION_FILES, CATEGORIES, Entry, FolderSummary, human_size, list_folder, summarize
from .lab_panel import LabPanel
from .planner_panel import PlannerPanel
from .series_panel import SeriesPanel

ROLE_ENTRY = Qt.UserRole        # Entry object (column 0)
ROLE_SORT = Qt.UserRole + 1     # raw value used for sorting
ROLE_DIGEST = Qt.UserRole + 2   # recent folders: the line under the folder
MAX_RECENT = 8
COLUMNS = ["Name", "Type", "Ω", "Config", "Result", "Size", "Modified"]
COL_CONFIG, COL_RESULT = 3, 4   # videos: in the configuration of the folder? already a result (its date)?


def _settings() -> QSettings:
    return QSettings("slosh", "slosh-gui")


def recent_folders() -> list[str]:
    s = _settings()
    v = s.value("recent_folders")
    if v is None:
        v = s.value("recentes", [])  # key used by earlier (Portuguese) versions
    v = [v] if isinstance(v, str) else list(v or [])
    return [p for p in v if Path(p).is_dir()]


def _remember_folder(p: Path) -> None:
    lst = [str(p)] + [q for q in recent_folders() if Path(q) != p]
    _settings().setValue("recent_folders", lst[:MAX_RECENT])
    import time
    d = folder_digests().get(str(p)) or FolderDigest()
    d.opened = time.time()
    _save_digest(str(p), d)


def folder_digests() -> dict[str, FolderDigest]:
    """Summary of each recent folder, as Home last read it (see recent.py)."""
    return load_digests(_settings().value("recent_info", ""))


def _save_digest(path: str, d: FolderDigest) -> None:
    keep = [q for q in (_settings().value("recent_folders") or [])]
    keep = [keep] if isinstance(keep, str) else keep
    all_ = folder_digests()
    all_[path] = d
    _settings().setValue("recent_info", dump_digests(all_, keep))


class _RecentDelegate(QStyledItemDelegate):
    """Two lines per recent folder: name — path, and its summary (muted)."""

    PAD = 7

    def sizeHint(self, option, index):  # noqa: N802 (Qt API)
        fm = QFontMetrics(option.font)
        return QSize(200, 2 * fm.height() + 2 * self.PAD + 3)

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        widget = opt.widget
        style = widget.style() if widget else QApplication.style()
        text, opt.text = opt.text, ""
        icon = QIcon(opt.icon)              # a copy: opt.icon is the option's own field in PySide
        opt.icon = QIcon()
        style.drawControl(QStyle.CE_ItemViewItem, opt, painter, widget)     # background, selection, focus
        r = opt.rect.adjusted(8, self.PAD, -8, -self.PAD)
        size = opt.decorationSize
        if size.width() <= 0 or size.height() <= 0:            # the list sets no icon size: the style's
            n = style.pixelMetric(QStyle.PM_SmallIconSize, opt, widget)
            size = QSize(n, n)
        if not icon.isNull():
            icon.paint(painter, r.left(), r.top() + (r.height() - size.height()) // 2, size.width(), size.height())
            r.setLeft(r.left() + size.width() + 8)
        selected = bool(opt.state & QStyle.State_Selected)
        pal = opt.palette
        color = pal.color(QPalette.HighlightedText if selected else QPalette.Text)
        muted = QColor(color)
        muted.setAlphaF(0.85 if selected else 0.6)
        fm = QFontMetrics(opt.font)
        h = fm.height()
        painter.save()
        painter.setPen(color)
        painter.setFont(opt.font)
        painter.drawText(r.left(), r.top(), r.width(), h, Qt.AlignLeft | Qt.AlignVCenter,
                         fm.elidedText(text, Qt.ElideMiddle, r.width()))
        small = QFont(opt.font)
        painter.setFont(small)
        painter.setPen(muted)
        line = index.data(ROLE_DIGEST) or ""
        painter.drawText(r.left(), r.top() + h + 3, r.width(), h, Qt.AlignLeft | Qt.AlignVCenter,
                         QFontMetrics(small).elidedText(line, Qt.ElideRight, r.width()))
        painter.restore()



# =========================================================================
class _Filter(QSortFilterProxyModel):
    """Filters by category and text; folders always come before files."""

    def __init__(self):
        super().__init__()
        self.category = ""   # "" = all
        self.search = ""
        self.setSortRole(ROLE_SORT)

    def set_filter(self, category: str, search: str):
        # Qt >= 6.10 deprecates invalidateFilter(); use the new API when available
        new_api = hasattr(self, "beginFilterChange")
        if new_api:
            self.beginFilterChange()
        self.category, self.search = category, search
        if new_api:
            self.endFilterChange()
        else:
            self.invalidateFilter()

    def _entry(self, row, parent) -> Entry:
        return self.sourceModel().index(row, 0, parent).data(ROLE_ENTRY)

    def filterAcceptsRow(self, row, parent):  # noqa: N802 (Qt API)
        e = self._entry(row, parent)
        if self.category and e.category != self.category:
            return False
        return not self.search or self.search in e.name.lower()

    def lessThan(self, a, b):  # noqa: N802
        ea, eb = a.siblingAtColumn(0).data(ROLE_ENTRY), b.siblingAtColumn(0).data(ROLE_ENTRY)
        if ea.is_folder != eb.is_folder:
            # folders first whatever the sort order
            return ea.is_folder if self.sortOrder() == Qt.AscendingOrder else eb.is_folder
        va, vb = a.data(ROLE_SORT), b.data(ROLE_SORT)
        if va is None or vb is None:
            return (va is None) < (vb is None)
        return va < vb


class _ThumbJob(QRunnable):
    """The picture of one video (gui.thumbs), made in a thread."""

    class Signals(QObject):
        done = Signal(int, str, str)          # token, video, picture ("" when it could not be made)

    def __init__(self, token: int, video: Path, decoder: str):
        super().__init__()
        self.token, self.video, self.decoder = token, Path(video), decoder
        self.signals = self.Signals()

    def run(self):
        from .thumbs import make_thumb
        try:
            out = str(make_thumb(self.video, self.decoder))
        except Exception:  # noqa: BLE001 — the tile keeps its placeholder
            out = ""
        try:
            self.signals.done.emit(self.token, str(self.video), out)
        except RuntimeError:
            pass


THUMB_W, THUMB_H = 240, 135


class _LabJob(QRunnable):
    """The laboratory overview (gui.lab_data), read in a thread: Home never waits for it."""

    class Signals(QObject):
        done = Signal(int, object, str)

    def __init__(self, token: int, paths, override):
        super().__init__()
        self.token, self.paths, self.override = token, list(paths), override
        self.signals = self.Signals()

    def run(self):
        from .lab_data import lab_overview
        try:
            lab, err = lab_overview(self.paths, self.override), ""
        except Exception as e:  # noqa: BLE001 — shown on the page
            lab, err = None, f"{type(e).__name__}: {e}"
        try:
            self.signals.done.emit(self.token, lab, err)
        except RuntimeError:                    # Home was closed meanwhile
            pass


# =========================================================================
class _ColumnsScroll(QScrollArea):
    """The start page: plan and folders side by side when they fit, else the plan above (small screens)."""

    def __init__(self, box, first, second):
        super().__init__()
        self._box, self._first, self._second = box, first, second

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.fit()

    def fit(self):
        """Also when the content changes width (the series of the laboratory, read in a thread)."""
        m = self._box.contentsMargins()
        need = (sum(max(w.minimumSizeHint().width(), w.minimumWidth()) for w in (self._first, self._second))
                + self._box.spacing() + m.left() + m.right())
        want = QBoxLayout.LeftToRight if self.viewport().width() >= need else QBoxLayout.TopToBottom
        if self._box.direction() != want:
            self._box.setDirection(want)


class HomePage(QWidget):
    folder_changed = Signal(object)     # current Path (or None)
    message = Signal(str)               # text for the status bar
    show_in_results = Signal(object)    # Path of a .dat file or folder to plot
    process_requested = Signal(object, object)  # folder, codes of the selected videos (empty = whole folder)
    decay_requested = Signal(object, object)    # folder, Paths of the free-decay videos (Damping page)
    step_requested = Signal(str, object)        # progress strip: step name, configuration of the folder (or None)
    progress_changed = Signal(list)             # the steps of the strip (progress.Step), [] without videos
    tick_requested = Signal(object, list)       # overview: configuration, codes to tick on Processing
    results_view_requested = Signal(object, str)   # overview: results folder, key of the Results view
    compare_requested = Signal(list)            # start page: [(results folder, label)] on the Results page
    new_series_requested = Signal(object, object)  # base configuration, folder of the videos of the new series

    def __init__(self, parent=None):
        super().__init__(parent)
        self.root: Path | None = None
        self.current: Path | None = None
        self._items: list[Entry] = []
        self._summary: FolderSummary | None = None
        self.progress_steps: list[Step] = []
        self.progress_config: Path | None = None
        self.overview = None                # series_data.SeriesOverview of the folder shown (None: not a series)
        self._tab_pending = False           # a folder just opened: choose Overview / Files once
        self.pattern = None                 # <prefix>{freq}<ext> of the series (naming.Pattern)
        # configuration in use elsewhere (Processing): preferred when its videos are in the folder
        self.config_source = None
        self._icons = QFileIconProvider()
        # start page: the laboratory overview, read in a thread (gui.lab_data)
        self.lab_configs = None             # () -> configurations to show (default: processing.config_candidates)
        self.lab = None
        self._lab_pool = QThreadPool(self)
        self._lab_pool.setMaxThreadCount(1)
        self._lab_token = 0
        self._lab_jobs: dict[int, _LabJob] = {}
        self._lab_timer = QTimer(self, singleShot=True, interval=300, timeout=self.refresh_lab)
        # Videos tab: pictures made one at a time, only when the tab is shown (gui.thumbs)
        self._thumb_pool = QThreadPool(self)
        self._thumb_pool.setMaxThreadCount(1)
        self._thumb_token = 0
        self._thumb_jobs: dict = {}
        self._thumbs_started = False
        self._thumb_failed: set[str] = set()     # pictures that could not be made (path, size, date): not again

        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(lambda _p: self._refresh_timer.start())
        self._refresh_timer = QTimer(self)   # groups several quick changes in the folder
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(400)
        self._refresh_timer.timeout.connect(self.refresh)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_welcome())
        self.stack.addWidget(self._build_browser())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.stack)

        QTimer.singleShot(0, self.refresh_lab)
        QShortcut(QKeySequence(Qt.Key_Backspace), self.table, activated=self.go_up)
        QShortcut(QKeySequence("Ctrl+Shift+C"), self.table, activated=self.copy_paths)

    # ------------------------------------------------------------------ layout
    def _build_welcome(self) -> QWidget:
        w = QWidget()
        card = QWidget()
        card.setObjectName("card")
        c = QVBoxLayout(card)
        c.setSpacing(12)
        t = QLabel(tr("slosh"))
        t.setObjectName("bigTitle")
        s = QLabel(tr("Liquid sloshing analysis with computer vision."))
        s.setObjectName("mutedText")
        s.setWordWrap(True)
        # the first step, said plainly: everything starts from the folder of the videos
        start = QFrame()
        start.setObjectName("infoBox")
        sl = QVBoxLayout(start)
        sl.setContentsMargins(14, 10, 14, 12)
        sl.setSpacing(6)
        self.start_title = QLabel(tr("Start here: open the folder of the videos"))
        self.start_title.setObjectName("infoStrong")
        self.start_text = QLabel(
            tr("Choose the folder that holds the videos of a series (.mp4, .avi, .mov…), "
            "for example …\\0_64_por_cento\\4000. Home then shows its videos, calibration and "
            "results, and the next step to take. You can also drop the folder on the window."))
        self.start_text.setObjectName("mutedText")
        self.start_text.setWordWrap(True)
        bt = QPushButton(tr("Open the videos folder…"))
        bt.setObjectName("primary")
        bt.setCursor(Qt.PointingHandCursor)
        bt.setToolTip(tr("Choose the folder with the videos of a series (Ctrl+O)"))
        bt.clicked.connect(self.choose_folder)
        self.open_button = bt
        self.welcome_manual_button = QPushButton(tr("Manual (PDF)"))
        self.welcome_manual_button.setToolTip(MANUAL_TOOLTIP)
        self.welcome_manual_button.setCursor(Qt.PointingHandCursor)
        self.welcome_manual_button.clicked.connect(lambda: open_manual(self))
        buttons = QHBoxLayout()
        buttons.addWidget(bt)
        buttons.addWidget(self.welcome_manual_button)
        buttons.addStretch(1)
        sl.addWidget(self.start_title)
        sl.addWidget(self.start_text)
        sl.addLayout(buttons)
        self.recent_label = QLabel(tr("Recent folders"))
        self.recent_label.setObjectName("section")
        self.lab_panel = LabPanel()
        self.lab_panel.open_requested.connect(self._open_card)
        self.lab_panel.next_requested.connect(self._card_next)
        self.lab_panel.action.connect(
            lambda c, a, codes: self._act(a, codes, c.config, c.folder, c.output, c.name))
        self.lab_panel.compare_requested.connect(self.compare_requested.emit)
        self.lab_panel.shortcut.connect(self.do_shortcut)
        self.recent_list = QListWidget()
        self.recent_list.setObjectName("recentList")
        self.recent_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.recent_list.setTextElideMode(Qt.ElideMiddle)   # C:\Users\…\1465
        self.recent_list.setItemDelegate(_RecentDelegate(self.recent_list))   # + videos, processed, opened
        self.recent_list.itemActivated.connect(lambda it: self.open_folder(it.data(Qt.UserRole)))
        self.recent_list.setMinimumHeight(120)
        self.recent_list.setMaximumHeight(260)
        c.addWidget(t)
        c.addWidget(s)
        c.addSpacing(6)
        c.addWidget(start)
        c.addSpacing(10)
        c.addWidget(self.lab_panel)
        c.addSpacing(6)
        c.addWidget(self.recent_label)
        c.addWidget(self.recent_list)
        c.addStretch(1)
        card.setMaximumWidth(1500)

        # left: plan the runs (f₁ and the frequency of each Ω for the hexapod), no folder needed
        plan_card = QWidget()
        plan_card.setObjectName("card")
        pc = QVBoxLayout(plan_card)
        pc.setSpacing(10)
        plan_title = QLabel(tr("Plan the runs"))
        plan_title.setObjectName("section")
        plan_text = QLabel(tr("Before recording: f₁ of the tank and the frequency to set on the hexapod "
                              "for each Ω."))
        plan_text.setObjectName("mutedText")
        plan_text.setWordWrap(True)
        self.planner = PlannerPanel(remember=True)
        self.planner.message.connect(self.message.emit)
        pc.addWidget(plan_title)
        pc.addWidget(plan_text)
        pc.addWidget(self.planner, 1)
        # (no fixed minimum: L and h on one line need what they need, in every language)
        plan_card.setMaximumWidth(620)
        self.plan_card = plan_card

        inner = QWidget()
        h = QBoxLayout(QBoxLayout.LeftToRight, inner)
        h.setContentsMargins(24, 18, 24, 18)
        h.setSpacing(24)
        h.addWidget(plan_card, 10)
        h.addWidget(card, 20)
        scroll = _ColumnsScroll(h, plan_card, card)
        self.start_scroll = scroll
        scroll.setWidget(inner)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        self.start_columns = h
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(scroll)
        self._fill_recent()
        return w

    # ------------------------------------------------------------------ the laboratory (start page)
    def refresh_lab(self):
        """Reads every series again in a thread (on start, when going back to the start page, and when
        a result, calibration or configuration is saved while it is shown)."""
        if self.lab_configs is not None:
            paths = list(self.lab_configs())
        else:
            from .processing import config_candidates
            paths = config_candidates(None)
        from .processing import output_override
        self._lab_token += 1
        job = _LabJob(self._lab_token, paths, output_override)
        job.setAutoDelete(False)
        self._lab_jobs[self._lab_token] = job
        job.signals.done.connect(self._lab_done)
        self._lab_pool.start(job)

    def _lab_done(self, token, lab, err):
        self._lab_jobs.pop(token, None)
        if token != self._lab_token:
            return
        if lab is None:
            self.lab_panel.status.setText(tr("The series could not be read: {err}").format(err=err))
            self.lab_panel.status.show()
            return
        self.lab = lab
        self.lab_panel.show_lab(lab)
        QTimer.singleShot(0, self.start_scroll.fit)       # its table may need the whole width

    def wait_lab(self, timeout_ms: int = 30000) -> bool:
        """Tests: waits for the series to be read and shown."""
        import time
        t0 = time.time()
        while self._lab_jobs and time.time() - t0 < timeout_ms / 1000:
            QApplication.processEvents()
            time.sleep(0.01)
        QApplication.processEvents()
        return not self._lab_jobs

    def show_start(self):
        """Back to the start page (the laboratory), read again."""
        self.stack.setCurrentIndex(0)
        self._fill_recent()
        self.refresh_lab()

    def _open_card(self, c):
        if c.folder is not None:
            self.open_folder(c.folder)
        elif c.output is not None:
            self.results_view_requested.emit(c.output, "r_cm_x")       # only its results on this computer

    def _card_next(self, c):
        ov = c.overview
        if ov is None or ov.next_step is None:
            return
        from .series_data import codes_of
        tick = codes_of(ov, "missing")
        if ov.next_step.name == "Processing" and tick:
            self.tick_requested.emit(c.config, list(tick))
        else:
            self.step_requested.emit(ov.next_step.name, c.config)

    def _act(self, action: str, codes: list, cfg, folder, output, title: str = ""):
        """The button of a pending item (of the series shown, or of a card of the start page)."""
        if action == "tick" and cfg is not None:
            self.tick_requested.emit(cfg, list(codes))
        elif action in ("configuration", "calibration"):
            self.step_requested.emit(action.capitalize(), cfg)
        elif action == "add" and folder is not None:
            self.process_requested.emit(folder, list(codes))
        elif action == "rename" and folder is not None:
            if self.current is None or Path(self.current) != Path(folder):
                self.open_folder(folder)
            self.open_rename()
        elif action == "history" and output is not None:
            from .history_dialog import HistoryDialog
            self._exec_dialog(HistoryDialog(output, title, self))

    # ------------------------------------------------------------------ shortcuts of a series (idea 4)
    def series_card(self):
        """The series shown on the Overview tab, as a card of the start page (for its shortcuts)."""
        from .lab_data import SeriesCard
        ov = self.overview
        if ov is None:
            return None
        return SeriesCard(ov.title, self.progress_config, self.current, ov.output, done=len(ov.processed),
                          overview=ov)

    def do_shortcut(self, c, key: str):
        """A shortcut of lab_data.shortcuts, for the card ``c`` (start page or the series shown)."""
        from .series_data import codes_of
        ov = c.overview
        if key == "open":
            self._open_card(c)
        elif key == "results" and c.output is not None:
            self.results_view_requested.emit(c.output, "r_cm_x")
        elif key in ("process_left", "process_outdated") and c.config is not None:
            codes = codes_of(ov, "missing" if key == "process_left" else "outdated")
            if codes:
                self.tick_requested.emit(c.config, codes)
        elif key == "last_run" and c.output is not None:
            self.show_last_run(c.output, c.name)
        elif key == "history" and c.output is not None:
            from .history_dialog import HistoryDialog
            self._exec_dialog(HistoryDialog(c.output, c.name, self))
        elif key == "export" and c.output is not None:
            self.export_figures(c.output, c.name)
        elif key == "new_series" and c.config is not None:
            start = Path(c.folder).parent if c.folder is not None else Path(c.config).parent
            folder = self._ask_folder(tr("Folder of the videos of the new series (settings of {name})").format(name=c.name), start)
            if folder:
                self.new_series_requested.emit(Path(c.config), Path(folder))
        elif key == "folder" and c.output is not None:
            self._open_url(QUrl.fromLocalFile(str(c.output)))

    def show_last_run(self, output, title: str = ""):
        """The summary of the end of the queue, again, from the processing history (slosh.runlog)."""
        from .. import runlog
        from .summary import QueueSummaryDialog, history_rows
        run = runlog.last_run(runlog.read(output))
        if not run:
            self.message.emit(tr("Nothing processed yet in {output}").format(output=output))
            return None
        when = run[-1].get("when", "")
        try:
            when = datetime.fromisoformat(when).strftime("%d/%m/%Y %H:%M")
        except (TypeError, ValueError):
            pass
        who = run[-1].get("user", "")
        dlg = QueueSummaryDialog(None, tr("{title} — last run").format(title=title) + (f" ({who})" if who else ""), self,
                                 rows=history_rows(run), when=when)
        dlg.show_results.connect(lambda: self.results_view_requested.emit(Path(output), "r_cm_x"))
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        self._show_dialog(dlg)
        return dlg

    def export_figures(self, output, title: str = "") -> list:
        """Every response curve of a series as figures, with the style of Save figure."""
        from .figure_export import ExportDialog
        from .series_export import export_series_figures
        dlg = ExportDialog(self)
        dlg.setWindowTitle(tr("Export the figures of {title}").format(title=title) if title else tr("Export the figures"))
        if not self._exec_dialog(dlg):
            return []
        dlg.remember()
        style = dlg.style()
        start = Path(output).parent / "figures"
        folder = self._ask_folder(tr("Save the figures in"), start if start.is_dir() else Path(output).parent)
        if not folder:
            return []
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            saved = export_series_figures(Path(output), Path(folder), style, title or None)
        except Exception as e:  # noqa: BLE001 — shown to the user
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, tr("Export the figures"), f"{type(e).__name__}: {e}")
            return []
        QApplication.restoreOverrideCursor()
        self.message.emit((tr('{len} figures saved in {folder}') if len(saved) != 1 else tr('{len} figure saved in {folder}')).format(len=len(saved), folder=folder))
        return saved

    def _ask_folder(self, title: str, start: Path) -> str:
        return QFileDialog.getExistingDirectory(self, title, str(start))      # replaced in the tests

    @staticmethod
    def _show_dialog(dlg):
        dlg.show()                            # not modal; replaced in the tests

    @staticmethod
    def _open_url(url: QUrl):
        QDesktopServices.openUrl(url)         # replaced in the tests

    def _build_browser(self) -> QWidget:
        w = QWidget()
        st = self.style()

        # path bar
        self.up_button = QPushButton(st.standardIcon(QStyle.SP_FileDialogToParent), "")
        self.up_button.setToolTip(tr("Parent folder (Backspace)"))
        self.up_button.clicked.connect(self.go_up)
        self.refresh_button = QPushButton(st.standardIcon(QStyle.SP_BrowserReload), "")
        self.refresh_button.setToolTip(tr("Refresh (F5)"))
        self.refresh_button.clicked.connect(self.refresh)
        self.path_label = QLabel()
        self.path_label.setTextFormat(Qt.PlainText)
        self.path_label.setObjectName("pathLabel")
        self.path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.explorer_button = QPushButton(tr("Show in file explorer"))
        self.explorer_button.clicked.connect(
            lambda: self.current and QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.current))))
        self.start_button = QPushButton(tr("‹ All series"))
        self.start_button.setToolTip(tr("Back to the start page: every series of the laboratory"))
        self.start_button.clicked.connect(self.show_start)
        other = QPushButton(tr("Open another folder…"))
        other.clicked.connect(self.choose_folder)
        self.manual_button = QPushButton(tr("Manual"))
        self.manual_button.setToolTip(MANUAL_TOOLTIP)
        self.manual_button.clicked.connect(lambda: open_manual(self))
        self.process_button = QPushButton(tr("Process all videos of the folder  →"))
        self.process_button.setObjectName("primary")
        self.process_button.setCursor(Qt.PointingHandCursor)
        self.process_button.clicked.connect(self._process_clicked)
        bar = QHBoxLayout()
        bar.addWidget(self.start_button)
        bar.addWidget(self.up_button)
        bar.addWidget(self.refresh_button)
        bar.addWidget(self.path_label, 1)
        bar.addWidget(self.explorer_button)
        bar.addWidget(other)
        bar.addWidget(self.manual_button)
        bar.addWidget(self.process_button)

        # progress of the experiment: Configuration → Calibration → Processed n/N → Damping → Duffing
        self.progress_box = QHBoxLayout()
        self.progress_box.setContentsMargins(0, 2, 0, 2)
        self.progress_box.setSpacing(6)
        self.progress_bar = QWidget()
        self.progress_bar.setObjectName("progressBar")
        self.progress_bar.setLayout(self.progress_box)
        self.progress_bar.hide()

        # experiment summary
        self.summary_box = QHBoxLayout()
        self.summary_box.setSpacing(8)
        summary = QWidget()
        summary.setLayout(self.summary_box)

        # videos outside <prefix>_<freq>.mp4: no configuration finds them
        self.names_label = QLabel()
        self.names_label.setObjectName("chip")
        self.names_label.setProperty("state", "warn")
        self.names_label.setTextFormat(Qt.PlainText)
        self.names_label.setMinimumHeight(24)        # border-radius 11 px: rounded only from 22 px up
        self.names_button = QPushButton(tr("Rename to the pattern…"))
        self.names_button.setToolTip(tr("Shows each video with the name proposed; nothing is renamed before you "
                                     "confirm"))
        self.names_button.clicked.connect(lambda: self.open_rename())
        nb = QHBoxLayout()
        nb.setContentsMargins(0, 0, 0, 0)
        nb.addWidget(self.names_label)
        nb.addWidget(self.names_button)
        nb.addStretch(1)
        self.names_bar = QWidget()
        self.names_bar.setLayout(nb)
        self.names_bar.hide()
        self.misnamed: list[Misnamed] = []

        # filters
        self.category_box = QComboBox()
        self.category_box.addItem(tr("All types"), "")
        for c in CATEGORIES:
            self.category_box.addItem(tr(c), c)
        self.category_box.currentIndexChanged.connect(self._apply_filter)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(tr("Search by name…"))
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMaxLength(200)
        self.search_edit.textChanged.connect(self._apply_filter)
        self.count_label = QLabel()
        self.count_label.setObjectName("mutedText")
        filters = QHBoxLayout()
        filters.addWidget(QLabel(tr("Show:")))
        filters.addWidget(self.category_box)
        filters.addWidget(self.search_edit, 1)
        filters.addWidget(self.count_label)

        # table + preview
        self.model = QStandardItemModel(0, len(COLUMNS))
        self.model.setHorizontalHeaderLabels(COLUMNS)
        self.proxy = _Filter()
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        # several rows: Ctrl+click, Shift+click, Ctrl+A (the preview shows the row clicked last)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.ElideMiddle)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.Interactive)   # "Type": fixed, user-adjustable width
        hdr.resizeSection(1, 190)
        for i in range(2, len(COLUMNS)):
            hdr.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        hdr.setMinimumSectionSize(48)
        self.table.selectionModel().currentRowChanged.connect(self._selected)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._update_process_button())
        # activated = double click or Enter: open the folder / the file
        self.table.activated.connect(lambda _i: self._activate_current())
        # right click (or the Menu key): Process, Show in Results, file explorer, Copy path
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._row_menu)

        self.preview = PreviewPanel()
        self.preview.results_requested.connect(self.show_in_results.emit)
        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.table)
        split.addWidget(self.preview)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([760, 440])

        files = QWidget()
        fl = QVBoxLayout(files)
        fl.setContentsMargins(0, 6, 0, 0)
        fl.addWidget(summary)
        fl.addWidget(self.names_bar)
        fl.addLayout(filters)
        fl.addWidget(split, 1)

        # overview of the series (gui.series_panel)
        self.series_panel = SeriesPanel()
        self.series_panel.action.connect(self._series_action)
        self.series_panel.next_requested.connect(self._series_next)
        self.series_panel.results_requested.connect(
            lambda view: self.overview is not None and self.overview.output is not None
            and self.results_view_requested.emit(self.overview.output, view))
        self.series_panel.history_requested.connect(self._series_history)
        self.series_panel.shortcut.connect(lambda key: (c := self.series_card()) is not None
                                           and self.do_shortcut(c, key))
        scroll = QScrollArea()
        scroll.setWidget(self.series_panel)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.grid = QListWidget()
        self.grid.setObjectName("videoGrid")
        self.grid.setViewMode(QListWidget.IconMode)
        self.grid.setIconSize(QSize(THUMB_W, THUMB_H))
        self.grid.setGridSize(QSize(THUMB_W + 24, THUMB_H + 58))
        self.grid.setResizeMode(QListWidget.Adjust)
        self.grid.setMovement(QListWidget.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setWordWrap(True)
        self.grid.setSpacing(6)
        self.grid.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.grid.itemSelectionChanged.connect(self._grid_selected)
        self.grid.itemDoubleClicked.connect(
            lambda it: QDesktopServices.openUrl(QUrl.fromLocalFile(str(it.data(ROLE_ENTRY).path))))
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._grid_menu)
        self.grid_hint = QLabel(tr("Double-click: open the video · right click: Process, Show in Results… · "
                                "✓ processed  ⚠ to look at (hover)  ○ not processed yet"))
        self.grid_hint.setObjectName("mutedText")
        videos = QWidget()
        vl = QVBoxLayout(videos)
        vl.setContentsMargins(0, 6, 0, 0)
        vl.addWidget(self.grid_hint)
        vl.addWidget(self.grid, 1)

        self.folder_planner = PlannerPanel(with_state=True)
        self.folder_planner.message.connect(self.message.emit)
        plan_page = QWidget()
        pl = QVBoxLayout(plan_page)
        pl.setContentsMargins(0, 8, 0, 0)
        pl.addWidget(self.folder_planner)

        self.tabs.addTab(scroll, tr("Overview"))
        self.tabs.addTab(videos, tr("Videos"))
        self.tabs.addTab(files, tr("Files"))
        self.tabs.addTab(plan_page, tr("Plan"))
        self.tabs.setTabToolTip(0, tr("Where the series stands: curves, next step, what is pending, last processing"))
        self.tabs.setTabToolTip(1, tr("The videos as pictures (first frame), with Ω and their state"))
        self.tabs.setTabToolTip(2, tr("The files of the folder: videos, calibration, results"))
        self.tabs.setTabToolTip(3, tr("The frequency to set on the hexapod for each Ω, with the tank of the "
                                      "series; which runs are recorded and which are missing"))
        self.tabs.currentChanged.connect(lambda _i: (self._emphasis(), self._start_thumbs()))

        lay = QVBoxLayout(w)
        lay.addLayout(bar)
        lay.addWidget(self.progress_bar)
        lay.addWidget(self.tabs, 1)
        return w

    # ------------------------------------------------------------------ plan of the series
    def _fill_planner(self, s, cfg):
        """The Plan tab: the tank of the configuration (else the inputs of the start page), the names
        of the series, its Ω, and which runs have a video / a result."""
        if cfg is not None:
            width, depth = cfg.tank_width_mm, cfg.water_depth_mm
        else:
            width, depth = self.planner.width_box.value(), self.planner.depth_box.value()
        pat = self.pattern
        prefix = pat.prefix if pat is not None else (s.folder.name + "_")
        ext = pat.ext if pat is not None else ".mp4"
        recorded = {v.freq for v in s.videos_freq if v.freq}
        processed = set(self.overview.processed) if self.overview is not None else set()
        if self.folder_planner.property("folder") != str(s.folder):     # another folder: its own Ω
            self.folder_planner.setProperty("folder", str(s.folder))
            self.folder_planner.omegas_edit.blockSignals(True)
            self.folder_planner.omegas_edit.clear()
            self.folder_planner.omegas_edit.blockSignals(False)
        self.folder_planner.set_series(width, depth, prefix, ext, s.omegas, recorded, processed)

    # ------------------------------------------------------------------ overview of the series
    def _fill_overview(self, s, path, cfg):
        from .series_data import series_overview
        try:
            self.overview = series_overview(s, path, cfg, self.progress_steps, self.misnamed)
        except Exception as e:  # noqa: BLE001 — the overview never keeps the folder from opening
            self.overview = None
            self.message.emit(tr("Overview not available: {name__}: {e}").format(name__=type(e).__name__, e=e))
        if self.overview is not None:
            from .lab_data import shortcuts
            self.series_panel.show_overview(self.overview)
            self.series_panel.set_shortcuts(shortcuts(self.series_card(), here=True))
        self._show_tabs()

    def _show_tabs(self):
        series = self.overview is not None
        self.tabs.setTabVisible(0, series)
        # Plan: for a folder of frequency videos (the start page plans without a folder)
        self.tabs.setTabVisible(3, bool(self._summary is not None and self._summary.videos_freq))
        self._mark_grid()
        if not series:
            self.tabs.setCurrentIndex(2)
        elif self._tab_pending:
            self.tabs.setCurrentIndex(0)
        self._tab_pending = False
        self._emphasis()

    def show_files(self):
        self.tabs.setCurrentIndex(2)

    # ------------------------------------------------------------------ Videos tab
    def _placeholder(self, text: str = "") -> QIcon:
        pm = QPixmap(THUMB_W, THUMB_H)
        pm.fill(QColor(self.palette().color(QPalette.Base)))
        if text:
            p = QPainter(pm)
            c = QColor(self.palette().color(QPalette.WindowText))
            c.setAlphaF(0.45)
            p.setPen(c)
            p.drawText(pm.rect(), Qt.AlignCenter, text)
            p.end()
        return QIcon(pm)

    def _tile_for(self, pic: Path | str | None):
        """Tiles shaped like the videos (a folder of portrait videos gets tall tiles)."""
        if not pic:
            return
        pm = QPixmap(str(pic))
        if pm.isNull() or pm.height() == 0:
            return
        long_side = 230
        if pm.width() >= pm.height():
            size = QSize(long_side, round(long_side * pm.height() / pm.width()))
        else:
            size = QSize(round(long_side * pm.width() / pm.height()), long_side)
        if size != self.grid.iconSize():
            self.grid.setIconSize(size)
            self.grid.setGridSize(QSize(max(size.width(), 150) + 24, size.height() + 58))

    def _fill_grid(self):
        """One tile per video of the folder (frequency videos by Ω, then the free decay)."""
        from .thumbs import cached
        self._thumb_token += 1
        self._thumbs_started = False
        self.grid.clear()
        vids = [e for e in self._items if e.kind in ("video_freq", "video_decay")]
        vids.sort(key=lambda e: (e.kind != "video_freq", e.omega if e.omega is not None else 9, e.name))
        wait, bad = self._placeholder("…"), self._placeholder(tr("could not be read"))
        from .thumbs import thumb_path
        for e in vids:
            it = QListWidgetItem(e.name)
            it.setData(ROLE_ENTRY, e)
            pic = cached(e.path)
            if pic is not None:
                self._tile_for(pic)
            failed = pic is None and str(thumb_path(e.path)) in self._thumb_failed
            it.setIcon(QIcon(QPixmap(str(pic))) if pic is not None else bad if failed else wait)
            it.setData(Qt.UserRole + 3, pic is not None or failed)
            self.grid.addItem(it)
        self.tabs.setTabVisible(1, bool(vids))
        self._mark_grid()
        self._start_thumbs()

    def _mark_grid(self):
        """Ω, ✓ / ⚠ / ○ and the reason on each tile (from the overview of the series)."""
        from .series_data import video_mark
        colors = self._status_colors()
        for k in range(self.grid.count()):
            it = self.grid.item(k)
            e = it.data(ROLE_ENTRY)
            if e.kind == "video_decay":
                it.setText(tr("{v} · free decay").format(v=e.freq or e.name))
                it.setToolTip(tr("{path}\nVideo with the motor stopped: the damping (Damping page)").format(path=e.path))
                continue
            mark, why = video_mark(self.overview, e.freq) if e.freq else ("", "")
            om = f"Ω {e.omega:.3f}" if e.omega is not None else e.name
            it.setText(f"{e.freq} · {om}  {mark}".strip())
            it.setToolTip(f"{e.path}" + (f"\n\n{mark} {why}" if why else ""))
            it.setForeground(QBrush(colors[PARTIAL] if mark == "⚠" else colors[DONE] if mark == "✓" else colors[""]))
            it.setData(Qt.UserRole + 4, mark)

    def _start_thumbs(self):
        """Makes the missing pictures, only while the Videos tab is shown (decoding 4K takes time)."""
        if self._thumbs_started or self.tabs.currentIndex() != 1 or not self.isVisible():
            return
        self._thumbs_started = True
        decoder = "opencv"
        for k in range(self.grid.count()):
            it = self.grid.item(k)
            if it.data(Qt.UserRole + 3):
                continue
            job = _ThumbJob(self._thumb_token, it.data(ROLE_ENTRY).path, decoder)
            job.setAutoDelete(False)
            self._thumb_jobs[str(it.data(ROLE_ENTRY).path)] = job
            job.signals.done.connect(self._thumb_done)
            self._thumb_pool.start(job)

    def _thumb_done(self, token: int, video: str, pic: str):
        self._thumb_jobs.pop(video, None)
        if token != self._thumb_token:
            return
        for k in range(self.grid.count()):
            it = self.grid.item(k)
            if str(it.data(ROLE_ENTRY).path) == video:
                self._tile_for(pic)
                if not pic:
                    from .thumbs import thumb_path
                    self._thumb_failed.add(str(thumb_path(video)))
                it.setIcon(QIcon(QPixmap(pic)) if pic else self._placeholder(tr("could not be read")))
                it.setData(Qt.UserRole + 3, bool(pic))
                return

    def wait_thumbs(self, timeout_ms: int = 60000) -> bool:
        """Tests: waits for the pictures being made."""
        import time
        t0 = time.time()
        while self._thumb_jobs and time.time() - t0 < timeout_ms / 1000:
            QApplication.processEvents()
            time.sleep(0.01)
        QApplication.processEvents()
        return not self._thumb_jobs

    def _grid_selected(self):
        """The tiles selected are the rows selected: Process acts on them."""
        names = {it.data(ROLE_ENTRY).name for it in self.grid.selectedItems()}
        sm = self.table.selectionModel()
        sm.blockSignals(True)
        sm.clearSelection()
        for r in range(self.proxy.rowCount()):
            i = self.proxy.index(r, 0)
            if i.data(ROLE_ENTRY).name in names:
                sm.select(i, sm.SelectionFlag.Select | sm.SelectionFlag.Rows)
        sm.blockSignals(False)
        self._update_process_button()

    def _grid_menu(self, pos):
        it = self.grid.itemAt(pos)
        if it is None:
            return
        if not it.isSelected():
            self.grid.setCurrentItem(it)
            self.grid.clearSelection()
            it.setSelected(True)
        self._exec_menu(self.row_menu(it.data(ROLE_ENTRY)), self.grid.viewport().mapToGlobal(pos))

    def _emphasis(self):
        """One main button at a time: the next step on Overview, Process (the selection) on Files."""
        files = self.tabs.currentIndex() != 0 or self.overview is None
        b = self.process_button
        if (b.objectName() == "primary") != files:
            b.setObjectName("primary" if files else "")
            b.style().unpolish(b)
            b.style().polish(b)

    def _series_next(self):
        ov = self.overview
        if ov is None or ov.next_step is None:
            return
        from .series_data import codes_of
        tick = codes_of(ov, "missing")
        if ov.next_step.name == "Processing" and tick and self.progress_config is not None:
            self.tick_requested.emit(self.progress_config, list(tick))
        else:
            self.step_requested.emit(ov.next_step.name, self.progress_config)

    def _series_action(self, action: str, codes: list):
        ov = self.overview
        self._act(action, codes, self.progress_config, self.current, ov.output if ov else None,
                  ov.title if ov else "")

    def _series_history(self):
        if self.overview is None or self.overview.output is None:
            return
        from .history_dialog import HistoryDialog
        self._exec_dialog(HistoryDialog(self.overview.output, self.overview.title, self))

    @staticmethod
    def _exec_dialog(dlg) -> int:
        return dlg.exec()                     # replaced in the tests

    # ------------------------------------------------------------------ folders
    def choose_folder(self):
        start = str(self.current or (recent_folders() or [str(Path.home())])[0])
        p = QFileDialog.getExistingDirectory(self, tr("Open the folder of the videos of a series"), start)
        if p:
            self.open_folder(p)

    def open_folder(self, folder, select: str | None = None):
        """Opens ``folder``; ``select``: name of a row to select in it (a dropped file)."""
        folder = Path(folder)
        if not folder.is_dir():
            self.message.emit(tr("Folder not found: {folder}").format(folder=folder))
            self._fill_recent()
            return
        self.root = folder
        _remember_folder(folder)
        self._fill_recent()
        self.navigate(folder)
        self.stack.setCurrentIndex(1)
        if select:
            self._select_name(select)
            self.show_files()                  # a dropped file: shown selected among the files

    def navigate(self, folder: Path):
        if self.current is not None and str(self.current) in self._watcher.directories():
            self._watcher.removePath(str(self.current))
        self.current = Path(folder)
        self._watcher.addPath(str(self.current))
        self._tab_pending = True
        self.search_edit.clear()
        self.refresh()
        self.folder_changed.emit(self.current)

    def go_up(self):
        if self.current is not None and self.current.parent != self.current:
            previous = self.current.name
            self.navigate(self.current.parent)
            self._select_name(previous)

    def refresh(self):
        if self.current is None:
            return
        sel = self._current_entry()
        sel_name = sel.name if sel else None
        try:
            self._items = list_folder(self.current)
        except OSError as e:
            self.message.emit(tr("Could not read the folder: {e}").format(e=e))
            self._items = []
        self._fill_table()
        self._fill_grid()
        self._summary = summarize(self.current, self._items)
        self._fill_summary(self._summary)
        self._fill_progress()
        self.path_label.setText(str(self.current))
        self.up_button.setEnabled(self.current.parent != self.current)
        if sel_name:
            self._select_name(sel_name)
        else:
            self.preview.clear()

    # ------------------------------------------------------------------ table
    def _fill_table(self):
        self.table.setSortingEnabled(False)
        self.model.removeRows(0, self.model.rowCount())
        for e in self._items:
            name = QStandardItem(self._icons.icon(QFileInfo(str(e.path))), e.name)
            name.setData(e, ROLE_ENTRY)
            name.setData(e.name.lower(), ROLE_SORT)
            name.setToolTip(str(e.path))
            kind = QStandardItem(e.label)
            kind.setData(e.label, ROLE_SORT)
            if e.omega is not None:
                om = QStandardItem(f"{e.omega:.3f}")
                om.setData(e.omega, ROLE_SORT)
            elif e.kind == "video_decay":
                om = QStandardItem(tr("free decay"))
                om.setData(9.0, ROLE_SORT)
            else:
                om = QStandardItem("")
                om.setData(None, ROLE_SORT)
            size = QStandardItem(human_size(e.size))
            size.setData(e.size, ROLE_SORT)
            size.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            mod = QStandardItem(datetime.fromtimestamp(e.modified).strftime("%Y-%m-%d %H:%M") if e.modified else "")
            mod.setData(e.modified, ROLE_SORT)
            in_cfg, result = QStandardItem(""), QStandardItem("")      # filled by _fill_status
            in_cfg.setData(None, ROLE_SORT)
            result.setData(None, ROLE_SORT)
            self.model.appendRow([name, kind, om, in_cfg, result, size, mod])
        self.table.setSortingEnabled(True)
        self._update_count()

    def _apply_filter(self):
        self.proxy.set_filter(self.category_box.currentData(), self.search_edit.text().strip().lower())
        self._update_count()

    def _update_count(self):
        n, total = self.proxy.rowCount(), self.model.rowCount()
        self.count_label.setText(tr("{n} of {total} items").format(n=n, total=total) if n != total else tr("{total} items").format(total=total))

    def _current_entry(self) -> Entry | None:
        if not hasattr(self, "table"):
            return None
        i = self.table.currentIndex()
        return i.siblingAtColumn(0).data(ROLE_ENTRY) if i.isValid() else None

    def _select_name(self, name: str):
        for r in range(self.proxy.rowCount()):
            i = self.proxy.index(r, 0)
            if i.data(ROLE_ENTRY).name == name:
                self.table.setCurrentIndex(i)
                self.table.scrollTo(i)
                return

    def _selected(self, current, _previous):
        e = current.siblingAtColumn(0).data(ROLE_ENTRY) if current.isValid() else None
        if e is None:
            self.preview.clear()
        else:
            self.preview.show_entry(e)
        self._update_process_button()

    def selected_codes(self) -> list[str]:
        """Frequency codes of the selected frequency videos (empty: none selected)."""
        if not hasattr(self, "table"):
            return []
        out = []
        for i in self.table.selectionModel().selectedRows(0):
            e = i.data(ROLE_ENTRY)
            if e is not None and e.kind == "video_freq" and e.freq:
                out.append(e.freq)
        return out

    def selected_decays(self) -> list[Path]:
        """Free-decay videos (…d) among the selected rows."""
        if not hasattr(self, "table"):
            return []
        return [i.data(ROLE_ENTRY).path for i in self.table.selectionModel().selectedRows(0)
                if i.data(ROLE_ENTRY) is not None and i.data(ROLE_ENTRY).kind == "video_decay"]

    def _folder_decays(self) -> list[Path]:
        return [e.path for e in self._items if e.kind == "video_decay"]

    def _process_clicked(self):
        """Frequency videos go to Processing; free-decay videos only (selected, or the only
        videos of the folder) go to the Damping page, where they are processed."""
        if self.current is None:
            return
        codes, decays = self.selected_codes(), self.selected_decays()
        has_freq = any(e.kind == "video_freq" for e in self._items)
        if not codes and (decays or not has_freq):
            self.decay_requested.emit(self.current, decays or self._folder_decays())
        else:
            self.process_requested.emit(self.current, codes)

    def _update_process_button(self):
        if not hasattr(self, "process_button") or not self.process_button.isEnabled():
            return
        sel = [i.data(ROLE_ENTRY) for i in self.table.selectionModel().selectedRows(0)]
        vids = [e for e in sel if e is not None and e.kind == "video_freq"]
        decays = [e for e in sel if e is not None and e.kind == "video_decay"]
        has_freq = any(e.kind == "video_freq" for e in self._items)
        note = (tr("\n\nFree-decay videos (…d) are not processed here but on the Damping page: ")
                + ", ".join(e.name for e in decays) if decays and vids else "")
        if not vids and (decays or not has_freq):
            names = decays or [e for e in self._items if e.kind == "video_decay"]
            self.process_button.setText(tr("Process {name} in Damping  →").format(name=names[0].name) if len(names) == 1 else
                                        tr("Process {len} free-decay videos in Damping  →").format(len=len(names)))
            self.process_button.setToolTip(tr("A free-decay video (…d: the motor stops) gives the damping, not a "
                                           "point of the response curve: it is processed on the Damping page, "
                                           "with the configuration of the series."))
            return
        if len(vids) == 1:
            self.process_button.setText(tr("Process {name}  →").format(name=vids[0].name))
            self.process_button.setToolTip(tr("Process the selected video, ticked in the queue (if the configuration "
                                           "does not list it, the set-up guide adds it and asks for its time window)")
                                           + note)
        elif vids:
            self.process_button.setText(tr("Process {len} selected videos  →").format(len=len(vids)))
            self.process_button.setToolTip(tr("Process the selected videos, ticked in the queue:\n")
                                           + ", ".join(e.name for e in vids[:12]) + (" …" if len(vids) > 12 else "")
                                           + tr("\n(Ctrl+click / Shift+click to change the selection)") + note)
        else:
            self.process_button.setText(tr("Process all videos of the folder  →"))
            self.process_button.setToolTip(tr("Every frequency video of this folder, ticked in the queue (also those "
                                           "already processed). Select videos in the table (Ctrl+click, "
                                           "Shift+click, Ctrl+A) to process only those."))

    # ------------------------------------------------------------------ right-click menu
    def selected_entries(self) -> list[Entry]:
        """Entries of the selected rows, in the order of the table."""
        if not hasattr(self, "table"):
            return []
        rows = sorted(self.table.selectionModel().selectedRows(0), key=lambda i: i.row())
        return [i.data(ROLE_ENTRY) for i in rows if i.data(ROLE_ENTRY) is not None]

    def _row_menu(self, pos):
        i = self.table.indexAt(pos)
        if not i.isValid():
            return
        sm = self.table.selectionModel()
        if not sm.isRowSelected(i.row(), i.parent()):          # right click outside the selection: that row only
            sm.setCurrentIndex(i, sm.SelectionFlag.ClearAndSelect | sm.SelectionFlag.Rows)
        self._exec_menu(self.row_menu(i.siblingAtColumn(0).data(ROLE_ENTRY)), self.table.viewport().mapToGlobal(pos))

    @staticmethod
    def _exec_menu(menu: QMenu, where):
        menu.exec(where)                      # replaced in the tests

    def _result_targets(self, entries: list[Entry]) -> list[Path]:
        """What *Show in Results* sends: .dat files and folders, and the data folder of the
        videos that already have a result."""
        out: list[Path] = []
        _path, cfg = getattr(self, "_status", (None, None))
        for e in entries:
            if e.kind in PLOTTABLE_KINDS:
                out.append(e.path)
            elif e.kind in ("video_freq", "video_decay") and cfg is not None and e.freq:
                from ..filenames import find_processed
                found = find_processed(cfg.output_data, e.freq)
                if found is not None:
                    out.append(found.parent)
        return list(dict.fromkeys(out))

    def row_menu(self, entry: Entry) -> QMenu:
        """The menu of the selected rows (``entry``: the row clicked)."""
        sel = self.selected_entries() or [entry]
        n = len(sel)
        m = QMenu(self)
        videos = [e for e in sel if e.kind in ("video_freq", "video_decay")]
        # the button already follows the selection: "Process 064_4000_0900.mp4", "Process 3 selected videos"…
        proc = m.addAction(self.process_button.text().replace("  →", "") if videos else tr("Process"))
        proc.setEnabled(bool(videos) and self.process_button.isEnabled())
        proc.setToolTip(self.process_button.toolTip() if videos else tr("Select videos to process them"))
        proc.triggered.connect(self._process_clicked)
        bad = [m for m in (self._misnamed_of(e) for e in sel) if m is not None]
        if bad:
            a = m.addAction(tr("Rename to the pattern…") if len(bad) == 1 else tr("Rename {len} videos to the pattern…").format(len=len(bad)))
            a.setToolTip("\n".join(f"{b.name}: {b.reason}" for b in bad))
            a.triggered.connect(lambda: self.open_rename(bad))

        targets = self._result_targets(sel)
        res = m.addAction(tr("Show in Results"))
        res.setEnabled(bool(targets))
        res.setToolTip("\n".join(map(str, targets)) if targets else
                       tr("Only result files (.dat), folders and videos that already have a result"))
        res.triggered.connect(lambda: [self.show_in_results.emit(t) for t in targets])
        m.addSeparator()

        from .reveal import reveal
        a = m.addAction(tr("Open in file explorer"))
        a.setToolTip(tr("Shows {name} in the file manager").format(name=entry.name))
        a.triggered.connect(lambda: reveal(entry.path))
        a = m.addAction(tr("Copy path") if n == 1 else tr("Copy {n} paths").format(n=n))
        a.setShortcut(QKeySequence("Ctrl+Shift+C"))
        a.triggered.connect(lambda: self.copy_paths(sel))
        m.setToolTipsVisible(True)
        return m

    # ------------------------------------------------------------------ names outside the pattern
    def _misnamed_of(self, e: Entry | None) -> Misnamed | None:
        if e is None:
            return None
        return next((m for m in self.misnamed if m.path == e.path), None)

    def _check_names(self):
        """Videos whose names keep them out of every configuration (warning + Config column)."""
        path, cfg = getattr(self, "_status", (None, None))
        s = self._summary
        if s is None:
            self.misnamed = []
        else:
            self.pattern = series_pattern(s.videos_freq, cfg.video_pattern if cfg is not None else None,
                                          path.name if path is not None else "")
            found = misnamed_videos(self._items, self.pattern)
            # no series in the folder: only the names that clearly are a frequency video
            self.misnamed = found if self.pattern is not None else [m for m in found if m.suggestion]
        bad = self.misnamed
        if not bad:
            self.names_bar.hide()
            return
        what = f"{self.pattern.text}" if self.pattern is not None else "<prefix>_<freq>.mp4"
        names = ", ".join(m.name for m in bad[:3]) + (" …" if len(bad) > 3 else "")
        self.names_label.setText((tr('{len} videos outside the pattern {what} — no configuration finds them: {names}') if len(bad) > 1 else tr('{len} video outside the pattern {what} — no configuration finds it: {names}')).format(len=len(bad), what=what, names=names))
        self.names_label.setToolTip("\n".join(f"{m.name}: {m.reason}" + (f"  →  {m.suggestion}" if m.suggestion
                                                                          else f"  ({m.note})")
                                              for m in bad))
        self.names_button.setText(tr("Rename to the pattern…"))
        self.names_bar.show()

    def open_rename(self, only: list[Misnamed] | None = None):
        """The dialog of the videos outside the pattern; renames what the user confirms."""
        if self.current is None or not (only or self.misnamed):
            return
        from .rename_dialog import RenameDialog
        dlg = RenameDialog(self.current, only or self.misnamed, [e.name for e in self._items],
                           getattr(self, "pattern", None), self)
        if not self._exec_rename_dialog(dlg):         # exec(): 1 = accepted
            return
        pairs = dlg.pairs()
        if not pairs:
            return
        done, errors = rename_videos(self.current, pairs)
        if done:
            self.message.emit(tr("Renamed {done} → {done2}").format(done=done[0][0], done2=done[0][1]) if len(done) == 1 else
                              tr("Renamed {len} videos to the pattern").format(len=len(done)))
        self.refresh()
        self.folder_changed.emit(self.current)          # Processing reads the videos of the folder again
        if done:
            self._select_name(done[0][1])
        if errors:
            self._show_errors(tr("Some videos were not renamed:\n\n") + "\n".join(errors))

    @staticmethod
    def _exec_rename_dialog(dlg) -> int:
        return dlg.exec()                     # replaced in the tests

    def _show_errors(self, text: str):
        QMessageBox.warning(self, tr("Rename videos"), text)

    def copy_paths(self, entries: list[Entry] | None = None):
        """Full paths of the selected rows to the clipboard, one per line."""
        entries = entries if entries is not None else self.selected_entries()
        if not entries:
            return
        QGuiApplication.clipboard().setText("\n".join(str(e.path) for e in entries))
        self.message.emit(tr("Copied: {path}").format(path=entries[0].path) if len(entries) == 1 else tr("Copied {len} paths").format(len=len(entries)))

    def _activate_current(self):
        e = self._current_entry()
        if e is None:
            return
        if e.is_folder:
            self.navigate(e.path)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(e.path)))

    # ------------------------------------------------------------------ summary
    def _chip(self, text: str, state: str = "", tip: str = "") -> QLabel:
        c = QLabel(text)
        c.setTextFormat(Qt.PlainText)
        c.setObjectName("chip")
        c.setProperty("state", state)
        if tip:
            c.setToolTip(tip)
        return c

    def _fill_summary(self, s: FolderSummary):
        while self.summary_box.count():
            it = self.summary_box.takeAt(0)
            if it.widget():
                it.widget().hide()          # hidden now; deleteLater only runs on the next cycle
                it.widget().deleteLater()

        nv = len(s.videos_freq)
        self.process_button.setEnabled(bool(nv or s.videos_decay))
        self.process_button.setText(tr("Process all videos of the folder  →"))
        self.process_button.setToolTip(
            (tr('Open the Processing page with the configuration of the {nv} videos of this folder (or create one for them)') if nv > 1 else tr('Open the Processing page with the configuration of the {nv} video of this folder (or create one for them)')).format(nv=nv) if nv else tr("No frequency videos (<prefix>_<freq>.mp4) in this folder"))
        self._update_process_button()
        if nv:
            om = s.omegas
            self.summary_box.addWidget(self._chip(
                (tr('{nv} frequency videos · Ω {om:.3f}–{om2:.3f}') if nv > 1 else tr('{nv} frequency video · Ω {om:.3f}–{om2:.3f}')).format(nv=nv, om=om[0], om2=om[-1]), "ok",
                "\n".join(f"{v.name}  (Ω = {v.omega:.3f})" for v in s.videos_freq)))
        else:
            self.summary_box.addWidget(self._chip(tr("No frequency videos in this folder")))

        if s.videos_decay:
            self.summary_box.addWidget(self._chip(
                tr("Free decay: {name}").format(name=s.videos_decay[0].name), "ok",
                tr("Video with the motor switched off, used by the rest calibration.")))
        elif nv:
            self.summary_box.addWidget(self._chip(
                tr("No free-decay video"), "warn",
                tr("Expected: <prefix>_<freq>d.mp4 (motor off at the end), used by the calibration.")))

        if s.calibration_complete:
            where = {p.parent.name for p in s.calibration.values()}
            self.summary_box.addWidget(self._chip(
                tr("Calibration found") + (tr(" in {join}").format(join=', '.join(sorted(where))) if where != {s.folder.name} else ""),
                "ok", "\n".join(str(p) for p in s.calibration.values())))
        elif s.calibration:
            missing = [n for n in CALIBRATION_FILES if n not in s.calibration]
            self.summary_box.addWidget(self._chip(tr("Incomplete calibration: missing {join}").format(join=', '.join(missing)), "warn"))
        elif nv:
            self.summary_box.addWidget(self._chip(
                tr("No calibration"), "warn", tr("Searched in this folder and in its direct sub-folders.")))

        if s.result_folders:
            names = [p.name if p != s.folder else tr("this folder") for p in s.result_folders]
            if len(names) > 2:                  # the chip row has a fixed width: the full list is in the tooltip
                names = names[:2] + [f"+{len(names) - 2}"]
            self.summary_box.addWidget(self._chip(
                tr("Results in: {join}").format(join=', '.join(names)), "", "\n".join(str(p) for p in s.result_folders)))
        if s.configs:
            self.summary_box.addWidget(self._chip(
                (tr('{len} .toml configs') if len(s.configs) > 1 else tr('{len} .toml config')).format(len=len(s.configs)), "",
                "\n".join(p.name for p in s.configs)))
        self.summary_box.addStretch(1)

    # ------------------------------------------------------------------ progress
    def _folder_config(self, folder: Path) -> Path | None:
        """The configuration whose videos are in ``folder``: the one Processing uses if
        it is one of them, else the first one offered."""
        from .processing import config_candidates, config_matches_folder
        cur = self.config_source() if self.config_source is not None else None
        if cur is not None and config_matches_folder(Path(cur), folder):
            return Path(cur)
        return next((p for p in config_candidates(folder) if config_matches_folder(p, folder)), None)

    def update_progress(self):
        """Something was saved elsewhere (results, calibration, configuration): read the
        steps again (the sidebar of the window shows them on every page)."""
        if self.stack.currentIndex() == 0:
            self._lab_timer.start()            # the start page is shown: the series again
        if self._summary is not None:
            self._fill_progress()
        else:
            self._progress_stale = True

    def showEvent(self, ev):  # noqa: N802 (Qt API)
        super().showEvent(ev)
        if getattr(self, "_progress_stale", True) and self._summary is not None:
            self._fill_progress()      # Damping / Duffing / Calibration may have saved meanwhile

    def _fill_progress(self):
        self._progress_stale = False
        while self.progress_box.count():
            it = self.progress_box.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()
        s = self._summary
        if s is None or not (s.videos_freq or s.videos_decay):
            self.progress_steps, self.progress_config = [], None
            self._status = (None, None)
            self._check_names()
            self._fill_status()
            self._store_digest()
            self.progress_bar.hide()           # e.g. a results sub-folder: nothing to follow here
            self.progress_changed.emit([])
            self.overview = None
            self._show_tabs()
            return
        path = self._folder_config(s.folder)
        cfg, error = None, ""
        if path is not None:
            from ..config import load_config
            from .processing import output_override
            try:
                cfg = load_config(path)
                ov = output_override(path)
                if ov is not None:
                    cfg.set_output_folder(ov)
            except Exception as e:  # noqa: BLE001 — shown on the step
                cfg, error = None, f"{type(e).__name__}: {e}"
        self.progress_config = path
        self.progress_steps = experiment_progress(s, path, cfg, error)
        self.progress_changed.emit(list(self.progress_steps))
        self._status = (path, cfg)
        self._check_names()
        self._fill_status()
        self._fill_overview(s, path, cfg)
        self._fill_planner(s, cfg)
        self._store_digest()
        for k, step in enumerate(self.progress_steps):
            if k:
                arrow = QLabel("→")
                arrow.setObjectName("progressArrow")
                self.progress_box.addWidget(arrow)
            b = QPushButton(step.text)
            b.setObjectName("progressStep")
            b.setProperty("state", step.state)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(step.tip)
            b.clicked.connect(lambda _=False, n=step.name: self.step_requested.emit(n, self.progress_config))
            self.progress_box.addWidget(b)
        self.progress_box.addStretch(1)
        self.progress_bar.show()

    def _status_colors(self) -> dict[str, QColor]:
        dark = self.palette().color(QPalette.Window).lightness() < 128
        ok, warn = ("#6cc070", "#e0a030") if dark else ("#1e7d32", "#9a6400")
        muted = QColor(self.palette().color(QPalette.WindowText))
        muted.setAlphaF(0.55)
        return {DONE: QColor(ok), PARTIAL: QColor(warn), "": muted}

    def _fill_status(self):
        """The *Config* and *Result* columns of the videos (configuration of the folder)."""
        path, cfg = getattr(self, "_status", (None, None))
        colors = self._status_colors()
        sorting = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        for r in range(self.model.rowCount()):
            e = self.model.item(r, 0).data(ROLE_ENTRY)
            st = video_status(e, path, cfg) if e is not None else None
            c, res = self.model.item(r, COL_CONFIG), self.model.item(r, COL_RESULT)
            bad = self._misnamed_of(e)
            if bad is not None:
                c.setText(tr("name outside pattern"))
                c.setToolTip(f"{bad.reason}\n"
                             + (tr("Proposed: {suggestion}").format(suggestion=bad.suggestion) if bad.suggestion else bad.note)
                             + tr("\n(right click → Rename to the pattern…)"))
                c.setData(1.5, ROLE_SORT)
                c.setForeground(QBrush(colors[PARTIAL]))
                res.setText("—" if st is None else st.result)
                res.setToolTip("" if st is None else st.result_tip)
                res.setData(None if st is None else st.result_time, ROLE_SORT)
                res.setForeground(QBrush(colors[""]))
                continue
            if st is None:
                for it in (c, res):
                    it.setText("")
                    it.setToolTip("")
                    it.setData(None, ROLE_SORT)
                continue
            c.setText(st.config)
            c.setToolTip(st.config_tip)
            c.setData({DONE: 0, PARTIAL: 1}.get(st.config_state, 2), ROLE_SORT)
            c.setForeground(QBrush(colors.get(st.config_state, colors[""])))
            res.setText(st.result)
            res.setToolTip(st.result_tip)
            res.setData(st.result_time, ROLE_SORT)
            res.setForeground(QBrush(colors[DONE] if st.result_time is not None else colors[""]))
        self.table.setSortingEnabled(sorting)

    def changeEvent(self, ev):  # noqa: N802 (Qt API)
        super().changeEvent(ev)
        if ev.type() == QEvent.PaletteChange and hasattr(self, "table"):
            self._fill_status()                # colours of the new theme

    def video_status_text(self, name: str) -> tuple[str, str]:
        """(Config, Result) shown for the row ``name`` (tests, status messages)."""
        for r in range(self.model.rowCount()):
            if self.model.item(r, 0).data(ROLE_ENTRY).name == name:
                return self.model.item(r, COL_CONFIG).text(), self.model.item(r, COL_RESULT).text()
        raise KeyError(name)

    def progress_buttons(self) -> list[QPushButton]:
        return [self.progress_box.itemAt(i).widget() for i in range(self.progress_box.count())
                if isinstance(self.progress_box.itemAt(i).widget(), QPushButton)]

    # ------------------------------------------------------------------ recent
    def _store_digest(self):
        """Videos and processed runs of the folder shown, for the recent list (only
        for a folder of that list: not for the sub-folders browsed)."""
        if self.current is None or self._summary is None or str(self.current) not in recent_folders():
            return
        old = folder_digests().get(str(self.current))
        _save_digest(str(self.current), digest_of(self._summary, self.progress_steps, self.progress_config,
                                                  opened=old.opened if old else None))

    def _fill_recent(self):
        self.recent_list.clear()
        rec = recent_folders()
        digests = folder_digests()
        for p in rec:
            it = QListWidgetItem(self._icons.icon(QFileIconProvider.IconType.Folder), f"{Path(p).name}    —    {p}")
            it.setData(Qt.UserRole, p)
            it.setData(ROLE_DIGEST, digest_text(digests.get(p)))
            it.setToolTip(digest_tip(p, digests.get(p)))
            self.recent_list.addItem(it)
        self.recent_label.setVisible(bool(rec))
        self.recent_list.setVisible(bool(rec))
