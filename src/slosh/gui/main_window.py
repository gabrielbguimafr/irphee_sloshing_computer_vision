"""Main window: sidebar with the workflow steps + pages."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from .calibration_page import CalibrationPage
from .configuration import ConfigurationPage
from .damping_page import DampingPage
from .duffing_page import DuffingPage
from .home import HomePage
from .processing import ProcessingPage
from .results import ResultsPage
from .theme import THEMES, apply_theme, save_theme, saved_theme

# Workflow steps: (name, tooltip, page key or None). Steps without a page are
# shown disabled to make the direction of the integration visible.
STEPS = [
    ("Home", "Open the experiment folder and browse its files", "home"),
    ("Configuration", "Videos, results folder, ROIs, detection and the runs of a test series", "configuration"),
    ("Calibration", "Walls, dots, scale and still-water surface of the setup", "calibration"),
    ("Processing", "Queue one or more videos and run the analysis with live feedback", "processing"),
    ("Results", "Interactive plots of the .dat files, with overlay of several sets", "results"),
    ("Damping", "Damping of the first mode: free decay (motor stopped) and effective damping per frequency",
     "damping"),
    ("Duffing", "Duffing oscillator fitted to the response curve: the nonlinearity ε", "duffing"),
]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.resize(1360, 820)
        self.setMinimumSize(980, 600)

        self.home = HomePage()
        self.home.folder_changed.connect(self._folder_changed)
        self.home.message.connect(lambda m: self.statusBar().showMessage(m, 6000))

        self.processing = ProcessingPage()
        self.processing.message.connect(lambda m: self.statusBar().showMessage(m, 8000))
        self.processing.running_changed.connect(self._running_changed)

        self.configuration = ConfigurationPage()
        self.configuration.message.connect(lambda m: self.statusBar().showMessage(m, 8000))
        # a saved configuration is used by Processing right away (unless it is running)
        self.configuration.config_saved.connect(self._config_saved)
        self.configuration.config_opened.connect(self._config_opened)
        self.configuration.library_requested.connect(self.show_library)
        self.processing.edit_requested.connect(self._edit_config)

        self.calibration = CalibrationPage()
        self.calibration.message.connect(lambda m: self.statusBar().showMessage(m, 8000))
        self.calibration.calibration_saved.connect(self._calibration_saved)

        self.results = ResultsPage()
        self.results.message.connect(lambda m: self.statusBar().showMessage(m, 8000))
        # every finished video shows up in Results right away
        self.processing.results_saved.connect(
            lambda folder, name, freq: self.results.reload_folder(folder, f"{name} ({Path(folder).name})", freq))
        self.processing.show_results_requested.connect(lambda: self.show_step("Results"))
        self.home.show_in_results.connect(self._show_in_results)
        self.home.process_requested.connect(self.process_folder)

        self.damping = DampingPage()
        self.damping.message.connect(lambda m: self.statusBar().showMessage(m, 8000))
        self.damping.config_source = lambda: self.processing.cfg_path     # follows the config of Processing
        self.processing.results_saved.connect(self.damping.mark_stale)

        self.duffing = DuffingPage()
        self.duffing.message.connect(lambda m: self.statusBar().showMessage(m, 8000))
        self.duffing.config_source = lambda: self.processing.cfg_path
        self.processing.results_saved.connect(self.duffing.mark_stale)

        self.pages = QStackedWidget()
        self._page_of_row: dict[int, QWidget] = {}
        pages = {"home": self.home, "configuration": self.configuration, "calibration": self.calibration,
                 "processing": self.processing, "results": self.results, "damping": self.damping,
                 "duffing": self.duffing}

        self.sidebar = QListWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(200)
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for row, (name, tip, key) in enumerate(STEPS):
            it = QListWidgetItem(name)
            it.setToolTip(tip)
            if key is None:
                it.setFlags(it.flags() & ~Qt.ItemIsEnabled & ~Qt.ItemIsSelectable)
            else:
                self.pages.addWidget(pages[key])
                self._page_of_row[row] = pages[key]
            self.sidebar.addItem(it)
        self.sidebar.setCurrentRow(0)
        self.sidebar.currentRowChanged.connect(self._show_step)

        brand = QLabel("slosh")
        brand.setObjectName("brand")
        notice = QLabel("Greyed-out steps arrive in upcoming versions.")
        notice.setToolTip("Calibration: for now run `slosh calibrate <config.toml>` in a terminal.")
        notice.setObjectName("mutedText")
        notice.setWordWrap(True)
        notice.setVisible(any(key is None for *_x, key in STEPS))
        version = QLabel(f"v{__version__}")
        version.setObjectName("mutedText")
        col = QVBoxLayout()
        col.setContentsMargins(0, 14, 0, 10)
        col.addWidget(brand)
        col.addWidget(self.sidebar, 1)
        col.addWidget(notice)
        col.addSpacing(6)
        col.addWidget(version)
        panel = QWidget()
        panel.setObjectName("sidebarPanel")
        panel.setLayout(col)

        center = QWidget()
        h = QHBoxLayout(center)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(panel)
        h.addWidget(self.pages, 1)
        self.setCentralWidget(center)

        self._menus()
        self._folder_changed(None)
        self.statusBar().showMessage("Ready. Open an experiment folder (Ctrl+O).")

    def show_library(self):
        """The saved configurations: open one, use it, duplicate, import, remove."""
        from .library_dialog import LibraryDialog
        current = (self.configuration.doc.path if self.configuration.doc is not None and self.configuration.doc.path
                   else self.processing.cfg_path)
        dlg = LibraryDialog(self.processing.folder, current=current, parent=self)
        dlg.open_requested.connect(self._library_open)
        dlg.use_requested.connect(self._library_use)
        dlg.exec()
        self.processing._fill_config_box(self.processing.cfg_path)   # new / removed files in the lists
        self.configuration._fill_file_box()

    def _library_open(self, path):
        self.show_step("Configuration")
        self.configuration.open(path)

    def _library_use(self, path):
        if self.processing.is_running():
            QMessageBox.information(self, "Configuration library", "Processing is running: stop it first.")
            return
        self.processing.load_config(path)
        self.show_step("Processing")

    def _export_replay(self):
        self.show_step("Processing")
        self.processing.export_replay()

    def _menus(self):
        m = self.menuBar().addMenu("&File")
        m.addAction(QAction("&Open folder…", self, shortcut=QKeySequence.Open, triggered=self.home.choose_folder))
        m.addAction(QAction("&Refresh", self, shortcut=QKeySequence.Refresh, triggered=self.home.refresh))
        m.addSeparator()
        m.addAction(QAction("Configuration &library…", self, shortcut="Ctrl+L", triggered=self.show_library))
        m.addAction(QAction("&Export replay…", self, shortcut="Ctrl+E", triggered=self._export_replay))
        m.addSeparator()
        m.addAction(QAction("&Quit", self, shortcut=QKeySequence.Quit, triggered=self.close))

        v = self.menuBar().addMenu("&View")
        mt = v.addMenu("&Theme")
        self._theme_group = QActionGroup(self)
        self._theme_group.setExclusive(True)
        current = saved_theme()
        for key, name in THEMES.items():
            a = QAction(name, self, checkable=True, checked=(key == current))
            a.setData(key)
            self._theme_group.addAction(a)
            mt.addAction(a)
        self._theme_group.triggered.connect(lambda a: self.set_theme(a.data()))
        # "Follow the system" tracks a Windows theme change while the window is open
        hints = QApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(self._system_theme_changed)

        hm = self.menuBar().addMenu("&Help")
        hm.addAction(QAction("&Check installation…", self, triggered=self.check_installation))
        hm.addSeparator()
        hm.addAction(QAction("&About slosh", self, triggered=self._about))

    def check_installation(self):
        """Installation, folders and every configuration of the library (slosh.doctor)."""
        from .doctor_dialog import DoctorDialog
        DoctorDialog(self.processing.cfg_path, parent=self).exec()

    def set_theme(self, theme: str):
        # save BEFORE applying: applying emits colorSchemeChanged, and the
        # handler below must already see the new choice (otherwise it would
        # switch back to the system theme)
        save_theme(theme)
        self._applying_theme = True
        try:
            effective = apply_theme(QApplication.instance(), theme)
        finally:
            self._applying_theme = False
        self.statusBar().showMessage(f"Theme: {THEMES[theme]}" + (f" ({effective})" if theme == "system" else ""), 4000)

    def _system_theme_changed(self, *_):
        if getattr(self, "_applying_theme", False) or saved_theme() != "system":
            return
        self._applying_theme = True
        try:
            apply_theme(QApplication.instance(), "system")
        finally:
            self._applying_theme = False

    def _folder_changed(self, folder: Path | None):
        self.setWindowTitle(f"slosh — {folder}" if folder else "slosh")
        if folder:
            self.statusBar().showMessage(str(folder))
        self.processing.set_folder(folder)
        self.configuration.set_folder(folder)

    def _config_saved(self, path):
        if not self.processing.is_running():
            self.processing.load_config(path)
        cal = self.calibration
        if cal.cfg_path and Path(cal.cfg_path).resolve() == Path(path).resolve() and not cal._running() \
                and (cal.result is None or cal.result_saved):
            from .processing import output_override
            cal.load_config(path, output_override(Path(path)))   # new ROIs / settings

    def _config_opened(self, path):
        p = self.processing
        if not p.is_running() and (p.cfg_path is None or Path(p.cfg_path).resolve() != Path(path).resolve()):
            p.load_config(path)

    def _sync_calibration_page(self):
        """The Calibration page offers the same configurations as Processing and
        starts on the one Processing uses (with its output folder)."""
        from .processing import output_override
        p = self.processing
        self.calibration.set_configs(p._config_paths(), self.calibration.cfg_path or p.cfg_path)
        if self.calibration.cfg is None and p.cfg_path:
            self.calibration.load_config(p.cfg_path, output_override(Path(p.cfg_path)))

    def _calibration_saved(self, cfg_path, _cal_path):
        p = self.processing
        if not p.is_running() and p.cfg_path and Path(p.cfg_path).resolve() == Path(cfg_path).resolve():
            p.load_config(cfg_path)                    # "Calibration OK" and the new values
        c = self.configuration
        if c.doc is not None and c.doc.path and Path(c.doc.path).resolve() == Path(cfg_path).resolve():
            if c.dirty:
                QMessageBox.information(
                    self, "Calibration saved",
                    "[calibration] of the configuration was updated on disk, but the Configuration page has "
                    "unsaved changes to the same file. Saving them there writes its own [calibration] values.")
            else:
                c.open(cfg_path, force=True)

    def _edit_config(self, path):
        self.show_step("Configuration")
        self.configuration.open(path)

    # ------------------------------------------------------------------ steps
    def show_step(self, name: str):
        """Selects a workflow step by name ("Home", "Processing"…)."""
        for row, (n, _tip, _key) in enumerate(STEPS):
            if n == name:
                self.sidebar.setCurrentRow(row)

    def _show_step(self, row: int):
        page = self._page_of_row.get(row)
        if page is not None:
            if page is self.configuration and self.configuration.doc is None and self.processing.cfg_path:
                self.configuration.open(self.processing.cfg_path)   # start on the file Processing uses
            if page is self.calibration:
                self._sync_calibration_page()
            if self.pages.currentWidget() is self.processing:
                self.processing.save_layout()          # panel sizes, while the page is still visible
            self.pages.setCurrentWidget(page)

    def process_folder(self, folder):
        """Home → *Process these videos*: the configuration whose videos are in
        ``folder`` opens in Processing (one to choose if several); with none, a new
        configuration for these videos is started on the Configuration page."""
        from .processing import config_candidates, config_matches_folder
        from .scan import list_folder, summarize, video_pattern
        folder = Path(folder)
        p = self.processing
        if p.is_running():
            self.show_step("Processing")
            self.statusBar().showMessage("A video is being processed: stop it or wait before changing the "
                                         "configuration.", 8000)
            return
        matches = [c for c in config_candidates(folder) if config_matches_folder(c, folder)]
        if matches:
            from .process_dialog import ProcessDialog
            dlg = ProcessDialog(folder, matches, p.cfg_path, self)   # also shows where the results go
            if not self._exec_process_dialog(dlg) or dlg.selected() is None:   # exec(): 1 = accepted
                return
            chosen = dlg.selected()
            p.load_config(chosen)                      # with the results folder chosen in the dialog
            self.show_step("Processing")
            self.statusBar().showMessage(f"Processing: {chosen.name} (videos of {folder.name}) — results in "
                                         f"{p.cfg.output_data if p.cfg else '?'}", 10000)
            return
        pattern = video_pattern(summarize(folder, list_folder(folder)).videos_freq)
        if pattern is None:
            self.statusBar().showMessage(f"No frequency videos (<prefix>_<freq>.mp4) in {folder}", 8000)
            return
        ans = QMessageBox.question(
            self, "No configuration for these videos",
            f"No configuration uses the videos of {folder.name}.\n\nA configuration says which runs to analyse "
            "(the steady-state window of each video), the water depth, the regions and where the results go.\n\n"
            "Create one for these videos now?",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Yes)
        if ans != QMessageBox.Yes:
            return
        self.show_step("Configuration")
        self.configuration.new(pattern, name=folder.name)

    @staticmethod
    def _exec_process_dialog(dlg) -> int:
        return dlg.exec()                             # replaced in the tests

    def _show_in_results(self, path):
        self.results.add_path(path)
        self.show_step("Results")

    def _running_changed(self, running: bool):
        row = next(r for r, s in enumerate(STEPS) if s[0] == "Processing")
        self.sidebar.item(row).setText("Processing   ●" if running else "Processing")

    def closeEvent(self, ev):  # noqa: N802 (Qt API)
        if self.processing.is_running():
            ans = QMessageBox.question(
                self, "Processing is running",
                "A video is being processed. Stop the processing and quit?\n\n"
                "Videos already finished keep their results; the current one is not saved.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                ev.ignore()
                return
            self.processing.stop_and_wait()
        if not self.configuration._confirm_discard() or not self.calibration.confirm_close():
            ev.ignore()
            return
        self.damping.stop_and_wait()                  # a decay video being processed
        self.processing.save_layout()
        self.processing.shutdown()                    # deletes the temporary replay cache
        super().closeEvent(ev)

    def _about(self):
        QMessageBox.about(
            self, "About slosh",
            f"<b>slosh</b> v{__version__}<br><br>"
            "Liquid sloshing analysis with computer vision: tank tracking, free-surface "
            "detection, centre of mass, phase lag and response curves.<br><br>"
            "Method: Bäuerlein &amp; Avila (2021), <i>J. Fluid Mech.</i> 925, A22.",
        )
