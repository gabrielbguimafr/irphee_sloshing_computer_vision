"""Main window: sidebar with the workflow steps + pages."""

from __future__ import annotations

from ..i18n import N_, tr

from pathlib import Path

import json

from PySide6.QtCore import QEvent, QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QKeySequence, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QToolButton,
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
from .setup_guide import SetupGuide
from .results import ResultsPage
from .scan import drop_target
from .theme import THEMES, apply_theme, save_theme, saved_theme

# the words that also find a page in the command palette (Portuguese, French, synonyms)
PAGE_WORDS = {
    "Home": "inicio pasta dossier accueil folder videos",
    "Configuration": "configuracao config toml parametros parametres settings",
    "Calibration": "calibrar calibracao etalonnage walls paredes dots",
    "Processing": "processar processamento traitement queue fila run",
    "Results": "resultados resultats plots graficos courbes",
    "Damping": "amortecimento amortissement decay decaimento",
    "Duffing": "nonlinearity nao linearidade epsilon ajuste fit",
}
# the steps of the sidebar the progress of the folder (progress.Step.name) speaks for
STEP_MARK = {"done": "✓", "partial": "⚠", "todo": "○", "off": "–"}


def _settings() -> QSettings:
    return QSettings("slosh", "slosh-gui")


# Workflow steps: (name, tooltip, page key or None). Steps without a page are
# shown disabled to make the direction of the integration visible.
STEPS = [
    (N_("Home"), N_("Open the folder of the videos of a series and browse its files"), "home"),
    (N_("Configuration"), N_("Videos, results folder, ROIs, detection and the runs of a test series"), "configuration"),
    (N_("Calibration"), N_("Walls, dots, scale and still-water surface of the setup"), "calibration"),
    (N_("Processing"), N_("Queue one or more videos and run the analysis with live feedback"), "processing"),
    (N_("Results"), N_("Interactive plots of the .dat files, with overlay of several sets"), "results"),
    (N_("Damping"), N_("Damping of the first mode: free decay (motor stopped) and effective damping per frequency"),
     "damping"),
    (N_("Duffing"), N_("Duffing oscillator fitted to the response curve: the nonlinearity ε"), "duffing"),
]


class _Sidebar(QListWidget):
    """The steps on the left: as wide as the longest step with its marks ("Processing 18/18  ✓") in
    the language of the interface. Measured again when the theme changes its font (10.5 pt, theme.py)."""

    def fit(self):
        fm = self.fontMetrics()
        widest = max(fm.horizontalAdvance(tr(name) + (" 88/88" if key == "processing" else "") + "  ⚠")
                     for name, _tip, key in STEPS)
        self.setFixedWidth(max(200, widest + 2 * (14 + 10) + 8))    # padding 14, margin 10 px a side, text margin

    def changeEvent(self, ev):
        super().changeEvent(ev)
        if ev.type() in (QEvent.FontChange, QEvent.StyleChange):
            self.fit()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.resize(1360, 820)
        self.setMinimumSize(980, 600)
        self._closing = False            # quitting: waiting for the running work to stop
        self._close_timer = QTimer(self)
        self._close_timer.setInterval(200)
        self._close_timer.timeout.connect(self._close_when_idle)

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
        self.calibration.calibration_cleared.connect(self._calibration_cleared)

        self.results = ResultsPage()
        self.results.message.connect(lambda m: self.statusBar().showMessage(m, 8000))
        # every finished video shows up in Results right away
        self.processing.results_saved.connect(
            lambda folder, name, freq: self.results.reload_folder(folder, f"{name} ({Path(folder).name})", freq))
        self.processing.show_results_requested.connect(lambda: self.show_step("Results"))
        # a point of a response curve -> the replay / the video of that frequency
        self.results.replay_lookup = self.processing.replay_index
        self.results.video_lookup = self.processing.video_of
        self.results.replay_requested.connect(self._show_replay)
        self.home.show_in_results.connect(self._show_in_results)
        self.home.process_requested.connect(self.process_folder)
        self.home.decay_requested.connect(self.process_decay)
        self.home.step_requested.connect(self._progress_step)
        self.home.progress_changed.connect(self._update_sidebar)
        self.home.tick_requested.connect(self._tick_from_home)
        self.home.results_view_requested.connect(self._results_view_from_home)
        self.home.compare_requested.connect(self._compare_from_home)
        self.home.new_series_requested.connect(lambda base, folder: self.start_new_config(folder, base=base))
        self.home.config_source = lambda: self.processing.cfg_path
        for sig in (self.processing.results_saved, self.calibration.calibration_saved,
                    self.calibration.calibration_cleared, self.configuration.config_saved):
            sig.connect(lambda *_: self.home.update_progress())
        self.processing.create_requested.connect(lambda folder: self.start_new_config(folder))
        self.processing.fix_requested.connect(self.fix_config)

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
        self._page_keys = {w: k for k, w in pages.items()}       # page -> its section of the manual

        self.sidebar = _Sidebar()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for row, (name, tip, key) in enumerate(STEPS):
            it = QListWidgetItem(tr(name))
            it.setToolTip(tr(tip))
            if key is None:
                it.setFlags(it.flags() & ~Qt.ItemIsEnabled & ~Qt.ItemIsSelectable)
            else:
                self.pages.addWidget(pages[key])
                self._page_of_row[row] = pages[key]
            self.sidebar.addItem(it)
        self.sidebar.fit()
        self.sidebar.setCurrentRow(0)
        self.sidebar.currentRowChanged.connect(self._show_step)

        brand = QLabel(tr("slosh"))
        brand.setObjectName("brand")
        notice = QLabel(tr("Greyed-out steps arrive in upcoming versions."))
        notice.setToolTip(tr("Calibration: for now run `slosh calibrate <config.toml>` in a terminal."))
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

        # set-up guide: above the pages while a configuration is being made or completed
        self._guide_codes: list[str] = []
        self.guide = SetupGuide(self._guide_checks)
        self.guide.step_requested.connect(self._guide_step)
        self.guide.save_requested.connect(self._guide_save)
        self.guide.process_requested.connect(self._guide_process)
        self.guide.closed.connect(lambda: self.configuration.focus_section(""))
        self.configuration.edited.connect(self.guide.schedule)
        self.configuration.config_saved.connect(lambda *_: self.guide.schedule())
        self.calibration.calibration_saved.connect(lambda *_: self.guide.schedule())
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)
        rv.addWidget(self.guide)
        rv.addWidget(self.pages, 1)

        center = QWidget()
        h = QHBoxLayout(center)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(panel)
        h.addWidget(right, 1)
        self.setCentralWidget(center)

        self._menus()
        self.remember_session = False    # app.main(): the page, the folder and Results are reopened next time
        self._progress: list = []
        self._folder_changed(None)
        self.setAcceptDrops(True)        # a folder (or a file of it) dropped on the window opens it
        self.statusBar().showMessage(tr("Ready. Start by opening the folder of the videos (Ctrl+O)."))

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
            QMessageBox.information(self, tr("Configuration library"), tr("Processing is running: stop it first."))
            return
        self.processing.load_config(path)
        self.show_step("Processing")

    def _show_history(self):
        if self.processing.cfg is None:
            self.statusBar().showMessage(tr("Load a configuration on the Processing page first: the history is in its "
                                         "results folder."), 8000)
            return
        self.processing.show_history()

    def _export_replay(self):
        self.show_step("Processing")
        self.processing.export_replay()

    def _menus(self):
        m = self.menuBar().addMenu(tr("&File"))
        m.addAction(QAction(tr("&Open the videos folder…"), self, shortcut=QKeySequence.Open, triggered=self.home.choose_folder))
        m.addAction(QAction(tr("&Refresh"), self, shortcut=QKeySequence.Refresh, triggered=self.home.refresh))
        m.addSeparator()
        m.addAction(QAction(tr("Configuration &library…"), self, shortcut="Ctrl+L", triggered=self.show_library))
        m.addAction(QAction(tr("&Export replay…"), self, shortcut="Ctrl+E", triggered=self._export_replay))
        m.addAction(QAction(tr("Processing &history…"), self, triggered=self._show_history))
        m.addSeparator()
        m.addAction(QAction(tr("&Quit"), self, shortcut=QKeySequence("Ctrl+Q"), triggered=self.close))   # (none on Windows)

        g = self.menuBar().addMenu(tr("&Go"))
        self.palette_action = QAction(tr("&Go to… (command palette)"), self, shortcut=QKeySequence("Ctrl+K"),
                                      triggered=self.show_palette)
        self.palette_action.setShortcutContext(Qt.ApplicationShortcut)
        g.addAction(self.palette_action)
        g.addSeparator()
        for i, (name, _tip, key) in enumerate(STEPS):
            if key is not None:
                a = QAction(tr(name), self, shortcut=QKeySequence(f"Ctrl+{i + 1}"))
                a.setShortcutContext(Qt.ApplicationShortcut)
                a.triggered.connect(lambda _c=False, n=name: self.show_step(n))
                g.addAction(a)

        v = self.menuBar().addMenu(tr("&View"))
        mt = v.addMenu(tr("&Theme"))
        self._theme_group = QActionGroup(self)
        self._theme_group.setExclusive(True)
        current = saved_theme()
        for key, name in THEMES.items():
            a = QAction(tr(name), self, checkable=True, checked=(key == current))
            a.setData(key)
            self._theme_group.addAction(a)
            mt.addAction(a)
        self._theme_group.triggered.connect(lambda a: self.set_theme(a.data()))
        self._build_language_menu(v)
        # "Follow the system" tracks a Windows theme change while the window is open
        hints = QApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(self._system_theme_changed)

        hm = self.menuBar().addMenu(tr("&Help"))
        self.manual_action = QAction(tr("&Manual"), self, shortcut=QKeySequence("F1"), triggered=self.show_manual)
        self.manual_action.setShortcutContext(Qt.ApplicationShortcut)    # F1 from any page
        self.manual_action.setToolTip(tr("Open the slosh manual (PDF)"))
        hm.addAction(self.manual_action)
        self.page_help_action = QAction(tr("This &page in the manual"), self, shortcut=QKeySequence("Shift+F1"),
                                        triggered=self.show_page_help)
        self.page_help_action.setShortcutContext(Qt.ApplicationShortcut)
        hm.addAction(self.page_help_action)
        self.shortcuts_action = QAction(tr("&Keyboard shortcuts"), self, shortcut=QKeySequence("Ctrl+/"),
                                        triggered=self.show_shortcuts)
        self.shortcuts_action.setShortcutContext(Qt.ApplicationShortcut)
        hm.addAction(self.shortcuts_action)
        hm.addSeparator()
        hm.addAction(QAction(tr("&Check installation…"), self, triggered=self.check_installation))
        hm.addSeparator()
        hm.addAction(QAction(tr("&About slosh"), self, triggered=self._about))

        # "Manual" at the right end of the menu bar: the manual at the section of the page shown
        self.help_button = QToolButton()
        self.help_button.setObjectName("pageHelp")
        self.help_button.setText(tr("Manual"))
        self.help_button.setAutoRaise(True)
        self.help_button.setCursor(Qt.PointingHandCursor)
        self.help_button.clicked.connect(self.show_page_help)
        self.menuBar().setCornerWidget(self.help_button, Qt.TopRightCorner)
        self.pages.currentChanged.connect(lambda *_: self._update_page_help())
        self._update_page_help()

    def current_page_key(self) -> str | None:
        return self._page_keys.get(self.pages.currentWidget())

    def _update_page_help(self):
        from ..manual import SECTIONS
        sec = SECTIONS.get(self.current_page_key())
        what = tr("the {page} page").format(page=tr(sec[1])) if sec else tr("this page")
        tip = tr("Help on {what}: opens the manual at its section (Shift+F1)").format(what=what)
        self.help_button.setToolTip(tip)
        self.page_help_action.setStatusTip(tip)

    def show_page_help(self):
        """The "?" / Shift+F1: the manual at the section of the page shown."""
        from .manual import open_manual
        open_manual(self, self.current_page_key(), notify=lambda m: self.statusBar().showMessage(m, 12000))

    def show_manual(self):
        """Help → Manual (F1): the compiled PDF, or where it is expected."""
        from .manual import open_manual
        open_manual(self)

    def check_installation(self):
        """Installation, folders and every configuration of the library (slosh.doctor)."""
        from .doctor_dialog import DoctorDialog
        DoctorDialog(self.processing.cfg_path, parent=self).exec()

    # ---------------------------------------------------------------- language of the interface
    def _build_language_menu(self, view_menu):
        """View → Language: automatic (the system's) or one of the languages; at the next start."""
        from .. import i18n
        ml = view_menu.addMenu(tr("&Language"))
        self._language_group = QActionGroup(self)
        self._language_group.setExclusive(True)
        saved = str(_settings().value("language", "auto") or "auto")
        system = i18n.LANGUAGES[i18n.system_language()]
        choices = [("auto", tr("Automatic (the system's: {language})").format(language=system))]
        choices += [(code, name) for code, name in i18n.LANGUAGES.items()]   # each in its own language
        for code, text in choices:
            a = QAction(text, self, checkable=True, checked=(code == saved))
            a.setData(code)
            self._language_group.addAction(a)
            ml.addAction(a)
        self._language_group.triggered.connect(lambda a: self.set_language(a.data()))

    def set_language(self, code: str):
        """Saves the language; the pages are built with it at the next start (offered now)."""
        from .. import i18n
        _settings().setValue("language", code)
        new = i18n.resolve(code)
        if new == i18n.language():
            self.statusBar().showMessage(tr("Language: {language}").format(language=i18n.LANGUAGES[new]), 5000)
            return
        box = QMessageBox(QMessageBox.Question, tr("Language"),
                          tr("The interface will be in {language} at the next start of slosh.").format(
                              language=i18n.LANGUAGES[new]), parent=self)
        restart = box.addButton(tr("Restart now"), QMessageBox.AcceptRole)
        box.addButton(tr("Later"), QMessageBox.RejectRole)
        if self._exec_box(box) is not None and box.clickedButton() is restart:
            self.restart()

    @staticmethod
    def _exec_box(box):
        return box.exec()                       # replaced in the tests

    def restart(self) -> bool:
        """Closes the window (with its usual questions) and starts slosh again (the session is reopened)."""
        import sys
        from PySide6.QtCore import QProcess
        if not self.close():                    # unsaved changes kept, or a processing not stopped
            return False
        args = [a for a in sys.argv[1:] if a.startswith("-")]
        if sys.argv and sys.argv[0].endswith(("slosh-gui", "slosh-gui.exe")):
            QProcess.startDetached(sys.argv[0], args)
        else:
            QProcess.startDetached(sys.executable, ["-m", "slosh.gui.app", *args])
        QApplication.instance().quit()
        return True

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
        shown = tr(THEMES[theme]) + (f" ({tr(THEMES.get(effective, effective))})" if theme == "system" else "")
        self.statusBar().showMessage(tr("Theme: {theme}").format(theme=shown), 4000)
        self._update_sidebar(self._progress)

    def _system_theme_changed(self, *_):
        if getattr(self, "_applying_theme", False) or saved_theme() != "system":
            return
        self._applying_theme = True
        try:
            apply_theme(QApplication.instance(), "system")
        finally:
            self._applying_theme = False

    # ------------------------------------------------------------------ sidebar = the steps of the folder
    def _update_sidebar(self, steps: list):
        """✓ / ⚠ / ○ / – after each step of the sidebar, as on the progress strip of Home, with the
        reason on hover; a step not possible yet is greyed (its page says what it needs)."""
        self._progress = list(steps or [])
        by_name = {s.name: s for s in self._progress}
        dark = self.palette().color(QPalette.Window).lightness() < 128
        colors = {"done": QColor("#6cc070" if dark else "#1e7d32"), "partial": QColor("#e0a030" if dark else "#9a6400")}
        text = self.palette().color(QPalette.WindowText)
        muted = QColor(text)
        muted.setAlphaF(0.45)
        for row, (name, tip, key) in enumerate(STEPS):
            it = self.sidebar.item(row)
            s = by_name.get(name)
            if s is None:
                it.setText(tr(name))
                it.setToolTip(tr(tip))
                it.setData(Qt.ForegroundRole, None)
                it.setData(Qt.UserRole, None)
                continue
            extra = ""
            if name == "Processing" and "/" in s.text:
                extra = " " + s.text.split()[-2 if s.text.endswith("✓") else -1]
            it.setText(f"{tr(name)}{extra}  {STEP_MARK.get(s.state, '')}")
            it.setToolTip(f"{s.text}\n\n{s.tip}" if s.tip else s.text)
            it.setData(Qt.UserRole, s.state)
            it.setForeground(colors.get(s.state, muted if s.state == "off" else text))

    def sidebar_state(self, name: str) -> str | None:
        row = next(i for i, (n, *_r) in enumerate(STEPS) if n == name)
        return self.sidebar.item(row).data(Qt.UserRole)

    # ------------------------------------------------------------------ command palette and shortcuts
    def show_shortcuts(self):
        from .shortcuts import ShortcutsDialog
        ShortcutsDialog(self).exec()

    def show_palette(self):
        from .commands import CommandPalette
        dlg = CommandPalette(self.commands(), self)
        if self._exec_palette(dlg) and dlg.chosen is not None:
            dlg.chosen.run()

    @staticmethod
    def _exec_palette(dlg) -> int:
        return dlg.exec()                         # replaced in the tests

    def commands(self) -> list:
        """Everything the palette offers, from what is loaded now."""
        from .commands import Command
        out: list[Command] = []
        for i, (name, tip, key) in enumerate(STEPS):
            if key is not None:
                out.append(Command(tr("Go to {name}").format(name=tr(name)), lambda n=name: self.show_step(n),
                                   tr("Page"), PAGE_WORDS.get(name, "") + " " + name, f"Ctrl+{i + 1}",
                                   tip=tr(tip)))
        # the menus (File, View → Theme, Help)
        def walk(menu, path):
            for a in menu.actions():
                if a.menu() is not None:
                    walk(a.menu(), f"{path} › {a.menu().title().replace('&', '')}")
                elif not a.isSeparator() and a.text() and a is not self.palette_action and path != "Go":
                    label = a.text().replace("&", "")
                    out.append(Command(label, a.trigger, path, path, a.shortcut().toString(),
                                       enabled=a.isEnabled()))
        for top in self.menuBar().actions():
            if top.menu() is not None:
                walk(top.menu(), top.menu().title().replace("&", ""))
        p, r = self.processing, self.results
        on = lambda f: (lambda: (self.show_step("Processing"), f()))  # noqa: E731
        out += [
            Command(tr("Start processing (the ticked videos)"), on(p.start), tr("Processing"), "processar iniciar start run",
                    enabled=p.start_button.isEnabled()),
            Command(tr("Stop processing"), on(p.stop), tr("Processing"), "parar stop", enabled=p.stop_button.isEnabled()),
            Command(tr("Tick every video"), on(p.all_button.click), tr("Processing"), "selecionar todos all"),
            Command(tr("Tick the videos not processed"), on(p.new_button.click), tr("Processing"),
                    "nao processados new"),
            Command(tr("Tick the outdated videos"), on(p.tick_outdated), tr("Processing"),
                    "desatualizados outdated stale",
                    enabled=bool(p._outdated)),
            Command(tr("Summary of the last run"), on(p.show_summary), tr("Processing"), "resumo summary",
                    enabled=p.summary_button.isEnabled()),
            Command(tr("Save the configuration"),
                    lambda: (self.show_step("Configuration"), self.configuration.save()),
                    tr("Configuration"), "salvar save", "Ctrl+S", enabled=self.configuration.doc is not None),
            Command(tr("New configuration…"), lambda: (self.show_step("Configuration"), self.configuration.new()),
                    tr("Configuration"), "nova novo new"),
        ]
        from .results_data import VIEWS
        for v in VIEWS:
            out.append(Command(tr("Plot: {title}").format(title=tr(v.title)),
                               lambda k=v.key: (self.show_step("Results"), r.select_view(k)),
                               tr("Results"), f"grafico plot {v.key} {v.y_short} {v.title}"))
        # the videos of the configuration of Processing
        cfg = p.cfg
        if cfg is not None:
            from ..filenames import find_processed
            from ..pipeline import omega_nondim
            from .results_eta import has_eta
            for run in cfg.runs:
                f = run.freq
                om = omega_nondim(f)
                head = f"{f} · Ω {om:.3f}" if om == om else f
                words = f"{f} {om:.3f} omega frequencia frequence video"
                has = find_processed(cfg.output_data, f) is not None
                out.append(Command(tr("{head} — in the queue").format(head=head), lambda f=f: self._queue_row(f),
                                   tr("Video"), words))
                out.append(Command(tr("{head} — CM X series").format(head=head),
                                   lambda f=f: self._results_frequency(f, "s_cm_x"), tr("Video"), words + " serie temporal cm", enabled=has))
                out.append(Command(tr("{head} — free surface η(x, t)").format(head=head),
                                   lambda f=f: self._results_frequency(f, "s_eta"), tr("Video"), words + " eta superficie surface espaco tempo",
                                   enabled=has and has_eta(cfg.output_data, f)))
                if p.replay_index(cfg.output_data, f) is not None:
                    out.append(Command(tr("{head} — replay").format(head=head),
                                       lambda f=f: self._show_replay(cfg.output_data, f), tr("Video"), words + " replay animacao"))
                video = p.video_of(cfg.output_data, f)
                if video is not None:
                    from PySide6.QtCore import QUrl
                    from PySide6.QtGui import QDesktopServices
                    out.append(Command(tr("{head} — open the video").format(head=head), lambda v=video: QDesktopServices.openUrl(
                        QUrl.fromLocalFile(str(v))), tr("Video"), words + " abrir player"))
        # recent folders and configurations
        from .home import recent_folders
        for folder in recent_folders()[:10]:
            out.append(Command(tr("Open folder {name}  —  {folder}").format(name=Path(folder).name, folder=folder),
                               lambda d=folder: (self.show_step("Home"), self.home.open_folder(Path(d))),
                               tr("Folder"), "abrir pasta recent recente", enabled=Path(folder).is_dir()))
        for c in p._config_paths()[:20]:
            out.append(Command(tr("Use configuration {name}").format(name=Path(c).stem), lambda c=c: self._library_use(c),
                               tr("Configuration"), f"usar usar config {Path(c).parent.name}"))
        return out

    def _tick_from_home(self, cfg_path, codes: list):
        """Overview of Home: these videos ticked on Processing, with the configuration of the folder."""
        p = self.processing
        if p.is_running():
            self.show_step("Processing")
            self.statusBar().showMessage(tr("A video is being processed: wait for it, or stop it, before ticking "
                                         "others."), 8000)
            return
        from .processing import _same_dir
        if p.cfg_path is None or not _same_dir(Path(p.cfg_path), Path(cfg_path)):
            p.load_config(cfg_path)
        n = p.tick(list(codes))
        self.show_step("Processing")
        self.statusBar().showMessage((tr('{n} videos ticked: press Start.') if n != 1 else tr('{n} video ticked: press Start.')).format(n=n), 8000)

    def _results_view_from_home(self, folder, view: str):
        folder = Path(folder)
        if self.results.find_set(folder) is None:
            name = self.home.overview.title if self.home.overview is not None else folder.parent.name
            self.results.add_folder(folder, f"{name} ({folder.name})", quiet=True)
        self.show_step("Results")
        self.results.select_view(view)

    def _compare_from_home(self, series: list):
        """Start page → the X̂ curves of these series together on the Results page."""
        for folder, label in series:
            if folder is not None and self.results.find_set(Path(folder)) is None:
                self.results.add_folder(Path(folder), label, quiet=True)
        self.show_step("Results")
        self.results.select_view("r_cm_x")

    def _queue_row(self, freq: str):
        self.show_step("Processing")
        t = self.processing.tree
        for i in range(t.topLevelItemCount()):
            if self.processing.queue.jobs[t.topLevelItem(i).data(0, Qt.UserRole)].freq == freq:
                t.setCurrentItem(t.topLevelItem(i))
                t.scrollToItem(t.topLevelItem(i))
                t.setFocus()
                return

    def _results_frequency(self, freq: str, view_key: str):
        cfg = self.processing.cfg
        if cfg is None:
            return
        folder = Path(cfg.output_data)
        if self.results.find_set(folder) is None:
            self.results.add_folder(folder, f"{cfg.name} ({folder.name})", quiet=True)
        self.show_step("Results")
        self.results.open_frequency(freq, view_key)

    # ------------------------------------------------------------------ where the user left off
    def save_session(self):
        s = _settings()
        s.setValue("session/page", self.current_page_key() or "home")
        s.setValue("session/folder", str(self.home.current) if self.home.current else "")
        try:
            s.setValue("session/results", json.dumps(self.results.session_state()))
        except (TypeError, ValueError):
            pass

    def restore_session(self) -> list[str]:
        """The folder, the plots of Results and the page of the last session; returns what was not found."""
        s = _settings()
        missing = []
        folder = str(s.value("session/folder", "") or "")
        if folder and Path(folder).is_dir():
            self.home.open_folder(Path(folder))
        elif folder:
            missing.append(folder)
        try:
            st = json.loads(str(s.value("session/results", "") or "{}"))
        except ValueError:
            st = {}
        if st:
            missing += self.results.restore_state(st)
        page = str(s.value("session/page", "home") or "home")
        name = next((n for n, _t, k in STEPS if k == page), None)
        if name is not None:
            self.show_step(name)
        if missing:
            self.statusBar().showMessage(tr("Not found since the last session: ") + "; ".join(missing[:3])
                                         + (" …" if len(missing) > 3 else ""), 12000)
        return missing

    def _folder_changed(self, folder: Path | None):
        self.setWindowTitle(tr("slosh — {folder}").format(folder=folder) if folder else tr("slosh"))
        if folder is None:
            self._update_sidebar([])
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
                    self, tr("Calibration saved"),
                    tr("[calibration] of the configuration was updated on disk, but the Configuration page has "
                    "unsaved changes to the same file. Saving them there writes its own [calibration] values."))
            else:
                c.open(cfg_path, force=True)

    def _calibration_cleared(self, cfg_path):
        p = self.processing
        if not p.is_running() and p.cfg_path and Path(p.cfg_path).resolve() == Path(cfg_path).resolve():
            p.load_config(cfg_path)                    # "No calibration" there too
        self.guide.schedule()

    def _edit_config(self, path):
        self.show_step("Configuration")
        self.configuration.open(path)

    # ------------------------------------------------------------------ steps
    def _show_replay(self, folder, freq: str):
        if self.processing.show_replay(folder, freq):
            self.show_step("Processing")
        else:
            self.statusBar().showMessage(tr("No recording of {freq} in this session.").format(freq=freq), 8000)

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
            if hasattr(self, "guide"):
                self.guide.schedule()

    def _progress_step(self, name: str, cfg_path):
        """A step of the progress strip of Home: its page, with the configuration of the folder."""
        from .processing import _same_dir, output_override
        if name == "Configuration" and cfg_path is None:
            self.start_new_config(self.home.current)        # no configuration yet: the set-up guide
            return
        if cfg_path is None:
            self.show_step(name)
            return
        cfg_path = Path(cfg_path)
        p = self.processing
        if not p.is_running() and (p.cfg_path is None or not _same_dir(Path(p.cfg_path), cfg_path)):
            p.load_config(cfg_path)                         # Damping and Duffing follow Processing
        if name == "Configuration":
            doc = self.configuration.doc
            self.show_step("Configuration")
            if doc is None or doc.path is None or not _same_dir(Path(doc.path), cfg_path):
                self.configuration.open(cfg_path)           # asks first if another file has unsaved changes
            return
        if name == "Calibration":
            cal = self.calibration
            same = cal.cfg_path is not None and _same_dir(Path(cal.cfg_path), cfg_path)
            self.show_step("Calibration")
            if not same and not cal._running() and (cal.result is None or cal.result_saved):
                cal.set_configs(p._config_paths(), cfg_path)
                cal.load_config(cfg_path, output_override(cfg_path))
            return
        self.show_step(name)

    def process_folder(self, folder, codes=None):
        """Home → *Process these videos*. ``codes``: the videos selected on Home
        (None = the whole folder).

        A video is processed only with a configuration that lists it with its time
        window. The configuration whose videos are in ``folder`` is offered (with
        where its results go); selected videos it does not list are added to it and
        the set-up guide asks for their time windows. With no configuration, the
        guide makes one. Processing opens with the selected videos ticked."""
        from .processing import config_candidates, config_matches_folder
        from .scan import list_folder, summarize
        folder = Path(folder)
        codes = [str(c) for c in (codes or [])]
        p = self.processing
        if p.is_running():
            self.show_step("Processing")
            self.statusBar().showMessage(tr("A video is being processed: stop it or wait before changing the "
                                         "configuration."), 8000)
            return
        matches = [c for c in config_candidates(folder) if config_matches_folder(c, folder)]
        if not matches:
            what = (f"{codes[0]}" if len(codes) == 1 else tr("{len} selected videos").format(len=len(codes)) if codes
                    else tr("the videos of {name}").format(name=folder.name))
            ans = QMessageBox.question(
                self, tr("No configuration for these videos"),
                tr("No configuration uses the videos of {name}, so {what} cannot be processed yet.\n\nA configuration says, for each video, the steady-state window to analyse, and gives the tank, the water depth, the regions and the calibration. The set-up guide takes you through it step by step, then opens Processing.\n\nCreate one now?").format(name=folder.name, what=what),
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Yes)
            if ans == QMessageBox.Yes:
                self.start_new_config(folder, codes)
            return
        from .process_dialog import ProcessDialog
        folder_codes = [v.freq for v in summarize(folder, list_folder(folder)).videos_freq if v.freq]
        dlg = ProcessDialog(folder, matches, p.cfg_path, self, requested=codes, folder_codes=folder_codes,
                            decays=self.home.selected_decays())
        if not self._exec_process_dialog(dlg) or dlg.selected() is None:   # exec(): 1 = accepted
            return
        chosen = dlg.selected()
        wanted = codes or folder_codes                 # the selection, or every video of the folder
        if dlg.action == "add":
            self.complete_config(chosen, dlg.missing, wanted, folder)
            return
        p.load_config(chosen)                          # with the results folder chosen in the dialog
        n = p.tick(wanted)                             # also the videos already processed
        self.show_step("Processing")
        self.statusBar().showMessage(tr("Processing: {name} (videos of {name2}), {n} ticked — press Start. Results in {v}").format(name=chosen.name, name2=folder.name, n=n, v=p.cfg.output_data if p.cfg else '?'), 10000)

    def process_decay(self, folder, videos):
        """Home → free-decay videos (…d): they give the damping, not a point of the response
        curve, so they go to the Damping page (with the configuration of the series: its
        calibration and ROIs), the video chosen there; *Process* starts it."""
        from .processing import config_candidates, config_matches_folder
        folder = Path(folder)
        videos = [Path(v) for v in (videos or [])]
        p = self.processing
        if not videos:
            return
        matches = [c for c in config_candidates(folder) if config_matches_folder(c, folder)]
        if not matches:
            ans = QMessageBox.question(
                self, tr("Free-decay video"),
                tr("{name} is a free-decay video: it is processed on the Damping page, with the configuration of the series (its calibration and regions).\n\nNo configuration uses the videos of {name2} yet. Create one now (set-up guide)?").format(name=videos[0].name, name2=folder.name),
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Yes)
            if ans == QMessageBox.Yes:
                self.start_new_config(folder)
            return
        if p.cfg_path is None or not any(Path(p.cfg_path).resolve() == m.resolve() for m in matches):
            if p.is_running():
                self.statusBar().showMessage(tr("A video is being processed: wait or stop it first."), 8000)
                return
            p.load_config(matches[0])                  # the Damping page follows the configuration of Processing
        self.show_step("Damping")
        d = self.damping
        found = d.select_video(videos[0])
        rest = tr(" ({v} more: choose them there one after the other)").format(v=len(videos) - 1) if len(videos) > 1 else ""
        self.statusBar().showMessage(
            (tr("Damping: {name} chosen — press Process (the whole video, a few minutes){rest}").format(name=videos[0].name, rest=rest) if found else
             tr("Damping: {name} is not next to the runs of {name2}: use Other video…").format(name=videos[0].name, name2=Path(p.cfg_path).name)),
            12000)

    # ------------------------------------------------------------------ set-up guide
    def start_new_config(self, folder: Path | None, codes=None, base: Path | None = None):
        """A new configuration with the set-up guide (videos of ``folder``, only ``codes`` if given).
        With ``base`` (Home: *New series from this one…*) the bar *Start from an existing series* has it
        chosen, its depth to change, instead of the guide."""
        from .scan import list_folder, summarize, video_pattern
        pattern = None
        if folder is not None:
            pattern = video_pattern(summarize(Path(folder), list_folder(Path(folder))).videos_freq)
        self.show_step("Configuration")
        made = (self.configuration.new(pattern, name=Path(folder).name, codes=list(codes or []) or None)
                if pattern is not None else self.configuration.new())
        if not made:
            return
        if base is not None:
            bar = self.configuration.series_bar
            bar.select(Path(base))
            bar.depth.setFocus()
            bar.depth.selectAll()
            self.statusBar().showMessage(tr("Set the water depth of the new series, then Copy its settings (from {stem})").format(stem=Path(base).stem), 10000)
            return
        self._guide_codes = list(codes or [])
        self.guide.start(tr("New configuration for {name}").format(name=Path(folder).name) if folder
                         else tr("New configuration"),
                         "tank" if pattern is not None else "videos")

    def complete_config(self, path: Path, missing, tick, folder=None):
        """Adds the runs ``missing`` to the configuration ``path`` and guides to their time windows."""
        self.show_step("Configuration")
        if not self.configuration.open(path):
            return
        self.configuration.add_runs(list(missing))
        self._guide_codes = list(tick)
        self.guide.start(tr("Completing {name}").format(name=Path(path).name), "runs")

    def fix_config(self, path, step: str):
        """Processing → *Fix*: the guide at the step that fixes what the configuration misses."""
        if path is None:
            return
        if self.configuration.doc is None or self.configuration.doc.path is None or \
                Path(self.configuration.doc.path).resolve() != Path(path).resolve():
            self.show_step("Configuration")
            if not self.configuration.open(path):
                return
        self._guide_codes = [j.freq for j in self.processing.queue.jobs if j.checked]
        self.guide.start(tr("Completing {name}").format(name=Path(path).name), step)

    def _guide_checks(self) -> dict:
        c = self.configuration.guide_checks()
        doc = self.configuration.doc
        path = doc.path if doc is not None else None
        if path is not None and c.get("save") is None:
            from .. import readiness
            from ..config import load_config
            from .processing import output_override
            try:
                cfg = load_config(path)
                ov = output_override(Path(path))
                if ov is not None:
                    cfg.set_output_folder(ov)
                probs = readiness.check(cfg)
                c["calibration"] = next((q.text for q in probs if q.step == "calibration"), None)
            except Exception as e:  # noqa: BLE001
                c["calibration"] = tr("The saved file could not be read: {e}").format(e=e)
        else:
            c["calibration"] = tr("Save the configuration first (step 6)")
        c["process"] = None
        return c

    def _guide_step(self, step: str):
        if step in ("videos", "tank", "rois", "runs", "results"):
            self.show_step("Configuration")
            self.configuration.focus_section(step)
        elif step == "save":
            self.show_step("Configuration")
            self.configuration.focus_section("")
            self.configuration.save_button.setFocus()
        elif step == "calibration":
            doc = self.configuration.doc
            if doc is None or doc.path is None:
                return
            from .processing import output_override
            self.configuration.focus_section("")
            cal = self.calibration
            same = cal.cfg_path is not None and Path(cal.cfg_path).resolve() == Path(doc.path).resolve()
            self.show_step("Calibration")
            if not same and not cal._running():
                cal.set_configs(self.processing._config_paths(), doc.path)
                cal.load_config(doc.path, output_override(Path(doc.path)))

    def _guide_save(self):
        self.show_step("Configuration")
        self.configuration.save()
        self.guide.refresh()

    def _guide_process(self):
        doc = self.configuration.doc
        if doc is None or doc.path is None:
            return
        p = self.processing
        if p.is_running():
            self.statusBar().showMessage(tr("A video is being processed: wait or stop it first."), 8000)
            return
        p.load_config(doc.path)
        codes = self._guide_codes or [j.freq for j in p.queue.jobs]
        n = p.tick(codes)
        self.guide.close_guide()
        self.show_step("Processing")
        self.statusBar().showMessage((tr('{name}: {n} videos ticked — press Start to process them.') if n != 1 else tr('{name}: {n} video ticked — press Start to process them.')).format(name=Path(doc.path).name, n=n), 10000)

    @staticmethod
    def _exec_process_dialog(dlg) -> int:
        return dlg.exec()                             # replaced in the tests

    # ------------------------------------------------------------------ drag and drop
    @staticmethod
    def _dropped(ev) -> list[Path]:
        md = ev.mimeData()
        return [Path(u.toLocalFile()) for u in md.urls() if u.isLocalFile()] if md.hasUrls() else []

    def dragEnterEvent(self, ev):  # noqa: N802 (Qt API)
        target = drop_target(self._dropped(ev))
        if target is not None:
            ev.acceptProposedAction()
            self.statusBar().showMessage(tr("Drop to open {target}").format(target=target[0]))

    def dragLeaveEvent(self, ev):  # noqa: N802
        self.statusBar().clearMessage()

    def dropEvent(self, ev):  # noqa: N802
        if self.open_dropped(self._dropped(ev)):
            ev.acceptProposedAction()

    def open_dropped(self, paths) -> bool:
        """Opens on Home the folder dropped (a file: its folder, with the file selected).
        The Results page keeps its own drops (they add data to the plots)."""
        target = drop_target(paths)
        if target is None:
            self.statusBar().showMessage(tr("Nothing to open: the dropped items are not on this computer"), 6000)
            return False
        folder, name = target
        self.home.open_folder(folder, select=name)
        self.show_step("Home")
        self.raise_()
        self.activateWindow()
        return True

    def _show_in_results(self, path):
        self.show_step("Results")
        self.results.add_path(path, ask=True)          # a table from elsewhere: the dialog of its columns

    def _running_changed(self, running: bool):
        row = next(r for r, s in enumerate(STEPS) if s[0] == "Processing")
        self.sidebar.item(row).setText(tr("Processing   ●") if running else tr("Processing"))

    def _busy(self) -> bool:
        """Work running in a thread (processing, decay video, calibration)."""
        return self.processing.is_running() or self.damping.is_running() or self.calibration.is_running()

    def closeEvent(self, ev):  # noqa: N802 (Qt API)
        """Every question first (stop the processing? unsaved configuration or
        calibration?), so a "No" or "Cancel" leaves the processing untouched.
        Then the running work is stopped and the window waits for it to really
        end, without freezing (a 4K video can take a while to stop), and
        closes itself afterwards."""
        if not self._closing:
            if self.processing.is_running():
                ans = QMessageBox.question(
                    self, tr("Processing is running"),
                    tr("A video is being processed. Stop the processing and quit?\n\n"
                    "Videos already finished keep their results; the ones being processed are not saved. "
                    "The window closes as soon as the processing has stopped."),
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if ans != QMessageBox.Yes:
                    ev.ignore()
                    return
            if not self.configuration._confirm_discard() or not self.calibration.confirm_close():
                ev.ignore()
                return
            self._closing = True
        if self._busy():
            self.processing.request_stop()
            self.damping.request_stop()
            self.calibration.request_stop()
            self.pages.setEnabled(False)              # nothing new can start meanwhile
            self.sidebar.setEnabled(False)
            self.statusBar().showMessage(tr("Stopping… the window closes as soon as the processing has stopped."))
            self._close_timer.start()
            ev.ignore()
            return
        self._close_timer.stop()
        self.processing.save_layout()
        if self.remember_session:
            self.save_session()
        self.processing.shutdown()                    # deletes the temporary replay cache
        super().closeEvent(ev)

    def _close_when_idle(self):
        if not self._busy():
            self._close_timer.stop()
            self.close()

    def _about(self):
        QMessageBox.about(
            self, tr("About slosh"),
            tr("<b>slosh</b> v{version__}<br><br>Liquid sloshing analysis with computer vision: tank tracking, free-surface detection, centre of mass, phase lag and response curves.<br><br>Method: Bäuerlein &amp; Avila (2021), <i>J. Fluid Mech.</i> 925, A22.").format(version__=__version__),
        )
