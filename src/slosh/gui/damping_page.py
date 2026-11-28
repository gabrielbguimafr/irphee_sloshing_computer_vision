"""Damping page: free decay of the decay videos (…d), paper figures 6 and 7.

The damping is measured only on the free-decay videos (``…d``: the motor
stops and the liquid oscillates freely); the forced runs have no decay and
are not used. Left: the result folder (that of the configuration open in
Processing, or any other), the decays found in it, processing of a decay
video (another video can be chosen, after a warning), the fit settings, the
tank breadth for Keulegan's estimate. Right, in tabs:

* **δ₁ vs Ω** (paper figure 7a): δ₁ of each decay video (marker at the Ω of
  the forcing before the stop) with their mean as a red line, Keulegan's
  laminar estimate; δ₁ [1/s] or γ₁ = δ₁/ω₁;
* **Decay** (figure 6b): CM/w (%) against t/T after the motor stop, with the
  fitted envelope ±C·exp(−δ₁t);
* **Log fit**: ln|A| of the peaks and troughs, the points used and the line;
* **Spectrum** (figure 7b): of the decay, with ω₁.

The computations are in :mod:`slosh.damping` (no Qt).
"""

from __future__ import annotations

import math
from pathlib import Path

import matplotlib as mpl
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import QEvent, QThread, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtCore import Qt

from .. import damping as D
from ..physics import natural_frequency
from .results import FONT, LIGHT, _Toolbar
from .validators import DecimalSpinBox

TABS = [("omega", "δ₁ vs Ω"), ("decay", "Decay"), ("log", "Log fit"), ("spectrum", "Spectrum")]
DECAY_C, EFF_C, MEAN_C, THEORY_C, COMP_C = "#1f6fd1", "#e07b1a", "#d62728", "#6a6a6a", "#7b4fc9"


class _Stopped(Exception):
    pass


class DecayRun(QThread):
    """Processes one decay video (whole length) in the background."""
    log = Signal(str)
    progress = Signal(int, int)
    finished_run = Signal(str, str)        # code, error ("" = ok, "stopped")

    def __init__(self, cfg, video: Path, code: str, parent=None):
        super().__init__(parent)
        self.cfg, self.video, self.code = cfg, Path(video), code
        self.stop = False

    def run(self):
        from ..calibration import load_for_config
        from ..paths import prepare_output

        def progress(k, fs, fe, *_a):
            if self.stop:
                raise _Stopped
            if (k - fs) % 30 == 0:
                self.progress.emit(k - fs + 1, fe - fs + 1)
        try:
            prepare_output(self.cfg.output_data)
            cal = load_for_config(self.cfg, log=self.log.emit)
            D.process_decay_video(self.cfg, cal, self.video, self.code, log=self.log.emit, progress=progress)
        except _Stopped:
            self.finished_run.emit(self.code, "stopped")
            return
        except Exception as e:  # noqa: BLE001 — shown to the user
            self.finished_run.emit(self.code, f"{type(e).__name__}: {e}")
            return
        self.finished_run.emit(self.code, "")


class DampingPage(QWidget):
    message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = None
        self.cfg_path: Path | None = None
        self.folder: Path | None = None
        self.compare: Path | None = None
        self.config_source = lambda: None        # set by the main window: the config open in Processing
        self.decays: list[D.DecayFit] = []
        self.compare_decays: list[D.DecayFit] = []
        self.run_thread: DecayRun | None = None
        self._dirty = True
        self._stale = False                      # new results were saved: reload when shown

        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(8, 8, 8, 8)
        for g in (self._build_source(), self._build_decays(), self._build_fit(), self._build_summary()):
            lv.addWidget(g)
        lv.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidget(left)
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(340)
        split.addWidget(scroll)

        self.tabs = QTabWidget()
        self.figures, self.canvases = {}, {}
        for key, title in TABS:
            w = QWidget()
            v = QVBoxLayout(w)
            v.setContentsMargins(0, 0, 0, 0)
            fig = Figure(figsize=(7, 4.5))
            canvas = FigureCanvasQTAgg(fig)
            v.addWidget(_Toolbar(canvas, w))
            v.addWidget(canvas, 1)
            self.figures[key], self.canvases[key] = fig, canvas
            self.tabs.addTab(w, title)
        self.tabs.currentChanged.connect(lambda *_: self.redraw())
        split.addWidget(self.tabs)
        split.setStretchFactor(1, 3)
        split.setSizes([380, 1000])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)

    # ================================================================ building
    def _build_source(self):
        g = QGroupBox("Results")
        v = QVBoxLayout(g)
        self.folder_label = QLabel("—")
        self.folder_label.setTextFormat(Qt.PlainText)
        self.folder_label.setWordWrap(True)
        self.folder_label.setObjectName("mutedText")
        h = QHBoxLayout()
        b = QPushButton("Other folder…")
        b.setToolTip("A result folder (data/) of slosh or a MATLAB dados_brutos folder")
        b.clicked.connect(self._choose_folder)
        self.compare_button = QPushButton("Compare with…")
        self.compare_button.setToolTip("Overlay a second result folder, e.g. the MATLAB dados_brutos of the same depth")
        self.compare_button.clicked.connect(self._choose_compare)
        self.compare_clear = QPushButton("×")
        self.compare_clear.setToolTip("Remove the comparison")
        self.compare_clear.setFixedWidth(28)
        self.compare_clear.clicked.connect(lambda: self.set_compare(None))
        for w in (b, self.compare_button, self.compare_clear):
            h.addWidget(w)
        h.addStretch(1)
        self.compare_label = QLabel("")
        self.compare_label.setTextFormat(Qt.PlainText)
        self.compare_label.setWordWrap(True)
        self.compare_label.setObjectName("mutedText")
        v.addWidget(self.folder_label)
        v.addLayout(h)
        v.addWidget(self.compare_label)
        return g

    def _build_decays(self):
        g = QGroupBox("Free decay (motor stopped)")
        v = QVBoxLayout(g)
        self.decay_list = QListWidget()
        self.decay_list.setMaximumHeight(110)
        self.decay_list.currentRowChanged.connect(lambda *_: self.redraw())
        v.addWidget(QLabel("Decays found in the results:"))
        v.addWidget(self.decay_list)
        h = QHBoxLayout()
        self.video_box = QComboBox()
        self.video_box.setToolTip("Free-decay videos (…d) next to the runs of the configuration")
        self.process_button = QPushButton("Process")
        self.process_button.setToolTip("CM and tank over the whole decay video (a few minutes); "
                                       "the series are saved in the data folder")
        self.process_button.clicked.connect(self.process_decay)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self._stop)
        self.other_video = QPushButton("Other video…")
        self.other_video.setToolTip("Process any video as a free decay (a forced run has no decay: you are warned)")
        self.other_video.clicked.connect(self._choose_video)
        h.addWidget(self.video_box, 1)
        h.addWidget(self.process_button)
        h.addWidget(self.stop_button)
        v.addLayout(h)
        v.addWidget(self.other_video)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        v.addWidget(self.progress)
        return g

    def _build_fit(self):
        g = QGroupBox("Fit and theory")
        f = QFormLayout(g)
        self.auto_off = QCheckBox("from the tank motion")
        self.auto_off.setChecked(True)
        self.t_off = self._spin(0, 100000, 1, " s")
        self.t_off.setEnabled(False)
        self.auto_off.toggled.connect(lambda on: (self.t_off.setEnabled(not on), self._refit()))
        h = QHBoxLayout()
        h.addWidget(self.auto_off)
        h.addWidget(self.t_off, 1)
        f.addRow("Motor stop", h)
        self.transient = self._spin(0, 60, 2.0, " s")
        self.transient.setToolTip("Left out after the stop: breaking waves before the planar decay")
        f.addRow("Transient", self.transient)
        self.min_amp = self._spin(0, 100, 0.3, " mm", 2)
        self.min_amp.setToolTip("Peaks smaller than this are noise and are not fitted")
        f.addRow("Smallest peak", self.min_amp)
        self.breadth = self._spin(0, 10000, 0, " mm", 1)
        self.breadth.setToolTip("Tank breadth perpendicular to the motion ([tank] breadth_mm), for Keulegan's "
                                "laminar estimate. 0 = not shown.")
        f.addRow("Tank breadth", self.breadth)
        self.quantity = QComboBox()
        self.quantity.addItem("δ₁ (1/s)", "delta")
        self.quantity.addItem("γ₁ = δ₁/ω₁", "gamma")
        f.addRow("Plot", self.quantity)
        for w in (self.transient, self.min_amp):
            w.valueChanged.connect(self._refit)
        self.t_off.valueChanged.connect(self._refit)
        for w in (self.breadth,):
            w.valueChanged.connect(lambda *_: self.redraw())
        self.quantity.currentIndexChanged.connect(lambda *_: self.redraw())
        h = QHBoxLayout()
        save = QPushButton("Save tables")
        save.setToolTip("damping_decay.dat (the decay videos) in the data folder")
        save.clicked.connect(self.save_tables)
        fig = QPushButton("Save figure…")
        fig.clicked.connect(self.save_figure)
        h.addWidget(save)
        h.addWidget(fig)
        f.addRow(h)
        return g

    def _build_summary(self):
        g = QGroupBox("Summary")
        v = QVBoxLayout(g)
        self.summary = QLabel("—")
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.summary)
        return g

    @staticmethod
    def _spin(lo, hi, val, suffix="", decimals=1):
        s = DecimalSpinBox()
        s.setDecimals(decimals)
        s.setRange(lo, hi)
        s.setValue(val)
        s.setSuffix(suffix)
        s.setKeyboardTracking(False)
        return s

    # ================================================================ data
    def set_config(self, path: Path | None):
        """Follows the configuration of Processing (its data folder, depth, decay videos)."""
        from ..config import load_config
        if path is None:
            return
        path = Path(path)
        try:
            cfg = load_config(path)
        except Exception as e:  # noqa: BLE001 — shown, the page stays usable with another folder
            self.message.emit(f"Damping: {path.name} could not be read: {e}")
            return
        from .processing import output_override
        ov = output_override(path)
        if ov is not None:
            cfg.set_output_folder(ov)
        self.cfg, self.cfg_path = cfg, path
        self.breadth.blockSignals(True)
        self.breadth.setValue(cfg.tank_breadth_mm or 0.0)
        self.breadth.blockSignals(False)
        self.video_box.clear()
        try:
            folder = cfg.runs[0].video.parent if cfg.runs else None
            stem = Path(cfg.video_pattern).name
            import re
            rx = re.compile(re.escape(stem).replace(re.escape("{freq}"), r"([0-9]{4}d)") + "$", re.IGNORECASE)
            for p in sorted(folder.iterdir()) if folder and folder.is_dir() else []:
                m = rx.match(p.name)
                if m:
                    self.video_box.addItem(f"{m.group(1)} — {p.name}", (m.group(1), str(p)))
        except OSError:
            pass
        self.process_button.setEnabled(self.video_box.count() > 0)
        self.set_folder(cfg.output_data)

    def select_video(self, video) -> bool:
        """Chooses ``video`` in the list of decay videos (Home → a …d video); True if listed."""
        target = Path(video).resolve()
        for i in range(self.video_box.count()):
            data = self.video_box.itemData(i)
            if data and Path(data[1]).resolve() == target:
                self.video_box.setCurrentIndex(i)
                self.process_button.setFocus()
                return True
        return False

    def set_folder(self, folder: Path | None):
        self.folder = Path(folder) if folder else None
        self.folder_label.setText(str(self.folder) if self.folder else "—")
        self._load()

    def set_compare(self, folder: Path | None):
        self.compare = Path(folder) if folder else None
        self.compare_label.setText(f"compared with: {self.compare}" if self.compare else "")
        self.compare_clear.setVisible(self.compare is not None)
        self._load()

    def _geometry(self) -> tuple[float, float]:
        if self.cfg is not None:
            return self.cfg.tank_width_mm, self.cfg.water_depth_mm
        return 500.0, 400.0

    def _fit_folder(self, folder: Path | None) -> list[D.DecayFit]:
        """Decay fits of the decay videos (…d) of ``folder``; the forced runs are not used."""
        if folder is None or not folder.is_dir():
            return []
        w, h = self._geometry()
        _f1, omega1 = natural_frequency(w, h)
        fits = []
        for code in D.decay_codes(folder):
            try:
                t, x, tank = D.load_series(folder, code)
            except (OSError, ValueError) as e:
                fits.append(D.DecayFit(code, note=str(e)))
                continue
            fits.append(D.fit_decay(code, t, x, tank, omega1=omega1,
                                    t_off=None if self.auto_off.isChecked() else self.t_off.value(),
                                    transient_s=self.transient.value(), min_amp_mm=self.min_amp.value(),
                                    omega_drive=D.omega_of_code(code)))
        return fits

    def _load(self):
        self.decays = self._fit_folder(self.folder)
        self.compare_decays = self._fit_folder(self.compare)
        cur = self.decay_list.currentRow()
        self.decay_list.blockSignals(True)
        self.decay_list.clear()
        for d in self.decays:
            txt = (f"{d.code}:  δ₁ = {d.delta:.4f} 1/s  (R² {d.r2:.3f})" if d.ok else f"{d.code}:  {d.note}")
            it = QListWidgetItem(txt)
            it.setToolTip(d.note or f"motor stop at {d.t_off:.1f} s")
            self.decay_list.addItem(it)
        self.decay_list.setCurrentRow(min(max(cur, 0), self.decay_list.count() - 1))
        self.decay_list.blockSignals(False)
        if self.decays and self.auto_off.isChecked() and self.current_decay() is not None:
            d = self.current_decay()
            if math.isfinite(d.t_off):
                self.t_off.blockSignals(True)
                self.t_off.setValue(d.t_off)
                self.t_off.blockSignals(False)
        self._update_summary()
        self.redraw()

    def _refit(self, *_):
        if self.folder is not None:
            self._load()

    def current_decay(self) -> D.DecayFit | None:
        i = self.decay_list.currentRow()
        return self.decays[i] if 0 <= i < len(self.decays) else None

    def _update_summary(self):
        w, h = self._geometry()
        f1, omega1 = natural_frequency(w, h)
        lines = [f"Tank {w:g} mm, depth {h:g} mm: f₁ = {f1:.4f} Hz, ω₁ = {omega1:.4f} rad/s, "
                 f"c₁ = {D.participating_mass(w, h):.4f}"]
        ok = [d for d in self.decays if d.ok]
        if ok:
            mean = float(np.mean([d.delta for d in ok]))
            lines.append(f"Free decay ({len(ok)}): mean δ₁ = {mean:.4f} 1/s, γ₁ = {mean / omega1:.5f}")
            d = self.current_decay()
            if d is not None and d.ok:
                lines.append(f"  {d.code}: δ₁ = {d.delta:.4f} ± {d.err_delta:.4f} 1/s (peaks {d.delta_pos:.4f}, "
                             f"troughs {d.delta_neg:.4f}), C = {d.C:.2f} mm, R² = {d.r2:.4f}, "
                             f"{int(d.used.sum())} peaks; spectrum peak {d.f_peak:.4f} Hz")
        else:
            lines.append("Free decay: none in this folder — process a decay video (…d) above.")
        bad = [d for d in self.decays if not d.ok]
        if bad:
            lines.append(f"Not fitted ({len(bad)}): " + ", ".join(d.code for d in bad) + " — see the list")
        if self.breadth.value() > 0:
            z, dl = D.keulegan(w, h, self.breadth.value())
            lines.append(f"Keulegan (laminar, breadth {self.breadth.value():g} mm): δ₁ = {dl:.4f} 1/s, γ₁ = {z:.5f}")
        self.summary.setText("\n".join(lines))

    # ================================================================ decay processing
    def process_decay(self):
        if self.cfg is None or self.video_box.currentData() is None or self._running():
            return
        code, video = self.video_box.currentData()
        self._start(code, video)

    def _choose_video(self):
        """Any video as a free decay. Saved under a decay code (…d), so a forced run's
        series are never overwritten; a video whose name does not end with d is
        probably a forced run (no decay): the user is warned first."""
        import re
        if self.cfg is None or self._running():
            if self.cfg is None:
                self.message.emit("Damping: open a configuration in Processing first.")
            return
        start = str(self.cfg.runs[0].video.parent) if self.cfg.runs else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Video to process as a free decay", start,
                                              "Videos (*.mp4 *.avi *.mov *.mkv *.MP4 *.AVI *.MOV);;All files (*)")
        if not path:
            return
        stem = Path(path).stem
        m = re.search(r"([0-9]{4})([dD])?$", stem) or re.search(r"([0-9]{4})", stem)
        if m is None:
            QMessageBox.warning(self, "Decay video", f"{Path(path).name}: no frequency code (4 digits, e.g. 1000d) "
                                                     "in the name — cannot tell which decay it is.")
            return
        code = m.group(1) + "d"
        if not stem.lower().endswith("d"):
            r = QMessageBox.question(
                self, "Not a decay video",
                f"{Path(path).name} does not end with d: it is probably a forced run, where the motor runs until "
                f"the end and there is no free decay to measure.\n\nProcess it anyway as the decay {code}?")
            if r != QMessageBox.Yes:
                return
        if self.cfg.output_data and any(self.cfg.output_data.glob(f"*{code}*")):
            r = QMessageBox.question(self, "Decay video", f"The decay {code} already has results in "
                                                          f"{self.cfg.output_data}. Replace them?")
            if r != QMessageBox.Yes:
                return
        self._start(code, path)

    def _start(self, code: str, video):
        self.run_thread = DecayRun(self.cfg, Path(video), code, self)
        self.run_thread.progress.connect(self._progress)
        self.run_thread.log.connect(lambda t: None)
        self.run_thread.finished_run.connect(self._decay_done)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.process_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.message.emit(f"Processing the decay video {Path(video).name}…")
        self.run_thread.start()

    def _running(self) -> bool:
        return self.run_thread is not None and self.run_thread.isRunning()

    def _progress(self, done, total):
        self.progress.setMaximum(max(1, total))
        self.progress.setValue(done)
        self.progress.setFormat(f"{done} / {total} frames")

    def _stop(self):
        if self._running():
            self.run_thread.stop = True

    def _decay_done(self, code, err):
        self.progress.setVisible(False)
        self.process_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        if err == "stopped":
            self.message.emit(f"Decay {code}: stopped (nothing saved).")
        elif err:
            QMessageBox.warning(self, "Decay video", f"{code} could not be processed:\n\n{err}")
        else:
            self.message.emit(f"Decay {code} processed.")
            self._load()

    def stop_and_wait(self):
        if self._running():
            self.run_thread.stop = True
            self.run_thread.wait(30000)

    def is_running(self) -> bool:
        return self._running()

    def request_stop(self):
        """Stops a decay video being processed, without waiting (the window waits)."""
        self._stop()

    # ================================================================ files
    def _choose_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Result folder (data/)", str(self.folder or Path.home()))
        if d:
            self.set_folder(Path(d))

    def _choose_compare(self):
        d = QFileDialog.getExistingDirectory(self, "Folder to compare (e.g. MATLAB dados_brutos)",
                                             str(self.compare or self.folder or Path.home()))
        if d:
            self.set_compare(Path(d))

    def save_tables(self):
        if self.folder is None:
            return
        try:
            paths = D.save_tables(self.folder, self.decays, [])
        except OSError as e:
            QMessageBox.warning(self, "Damping", f"Could not save: {e}")
            return
        self.message.emit("Saved: " + ", ".join(p.name for p in paths) if paths else "Nothing to save.")

    def save_figure(self):
        key = TABS[self.tabs.currentIndex()][0]
        start = str((self.folder or Path.home()) / f"damping_{key}.png")
        path, _ = QFileDialog.getSaveFileName(self, "Save figure", start, "PNG image (*.png);;PDF (*.pdf);;SVG (*.svg)")
        if not path:
            return
        fig = Figure(figsize=(7, 4.6), dpi=150)
        self._draw(key, fig, LIGHT)
        fig.savefig(path, facecolor="white")
        self.message.emit(f"Figure saved: {path}")

    # ================================================================ drawing
    def mark_stale(self, *_):
        """Results were saved (Processing): reload them the next time the page is shown."""
        self._stale = True

    def showEvent(self, ev):  # noqa: N802 (Qt API)
        src = self.config_source()
        if src is not None and (self.cfg_path is None or Path(src) != self.cfg_path):
            self._stale = False
            self.set_config(src)
        elif self._stale:
            self._stale = False
            self._load()
        elif self._dirty:
            self.redraw()
        super().showEvent(ev)

    def changeEvent(self, ev):  # noqa: N802 (Qt API)
        if ev.type() == QEvent.PaletteChange and hasattr(self, "tabs"):
            self.redraw()
        super().changeEvent(ev)

    def _colors(self) -> dict:
        pal = self.palette()
        text = pal.color(QPalette.WindowText)
        return {"fig": pal.color(QPalette.Window).name(), "ax": pal.color(QPalette.Base).name(),
                "text": text.name(), "grid": (text.redF(), text.greenF(), text.blueF(), 0.15)}

    def redraw(self):
        if not self.isVisible():
            self._dirty = True
            return
        if not hasattr(self, "figures"):
            return
        self._dirty = False
        key = TABS[self.tabs.currentIndex()][0]
        self._draw(key, self.figures[key], self._colors())
        self.canvases[key].draw_idle()

    def _draw(self, key: str, fig: Figure, colors: dict):
        with mpl.rc_context(FONT):
            fig.clear()
            fig.set_facecolor(colors["fig"])
            ax = fig.add_subplot(111)
            ax.set_facecolor(colors["ax"])
            for s in ax.spines.values():
                s.set_color(colors["text"])
            ax.tick_params(colors=colors["text"])
            ax.grid(True, color=colors["grid"])
            getattr(self, f"_plot_{key}")(ax, colors)
            ax.title.set_color(colors["text"])
            ax.xaxis.label.set_color(colors["text"])
            ax.yaxis.label.set_color(colors["text"])
            if ax.get_legend_handles_labels()[0]:
                leg = ax.legend(fontsize=8.5, facecolor=colors["ax"], edgecolor=colors["text"],
                                labelcolor=colors["text"], loc="best")
                leg.get_frame().set_linewidth(0.5)
            import warnings
            with warnings.catch_warnings():                  # a very small window: keep the default margins
                warnings.simplefilter("ignore", UserWarning)
                fig.tight_layout()

    def _empty(self, ax, colors, text):
        ax.text(0.5, 0.5, text, ha="center", va="center", transform=ax.transAxes, color=colors["text"], wrap=True)
        ax.set_xticks([])
        ax.set_yticks([])

    # ---- δ vs Ω (paper figure 7a): the decay videos only
    def _plot_omega(self, ax, colors):
        w, h = self._geometry()
        _f1, omega1 = natural_frequency(w, h)
        gam = self.quantity.currentData() == "gamma"
        k = 1 / omega1 if gam else 1.0
        drawn = False
        for decs, tag, mk in ((self.decays, "", "o"), (self.compare_decays, " (compared)", "s")):
            ok = [d for d in decs if d.ok]
            if ok:
                om = [d.omega_drive if math.isfinite(d.omega_drive) else 1.0 for d in ok]
                ax.errorbar(om, [d.delta * k for d in ok], yerr=[d.err_delta * k for d in ok], fmt=mk,
                            mfc=DECAY_C if not tag else "none", color=DECAY_C if not tag else COMP_C, ms=7, capsize=3,
                            label=f"free decay{tag}")
                if not tag:
                    mean = float(np.mean([d.delta for d in ok])) * k
                    ax.axhline(mean, color=MEAN_C, lw=1.4, label=f"mean {mean:.4g}")
                drawn = True
        if self.breadth.value() > 0:
            z, dl = D.keulegan(w, h, self.breadth.value())
            ax.axhline(z if gam else dl, color=THEORY_C, ls="--", lw=1.1, label="Keulegan (laminar)")
        if not drawn:
            self._empty(ax, colors, "No free decay in this folder.\nProcess a decay video (…d) on the left.")
            return
        ax.axvline(1.0, color=colors["text"], ls=":", lw=0.8, alpha=0.6)
        ax.set_xlabel("Ω = f / f₁")
        ax.set_ylabel("γ₁ = δ₁ / ω₁" if gam else "δ₁ (1/s)")
        ax.set_title("Free-decay damping (decay videos …d)")
        top = ax.get_ylim()[1]
        ax.set_ylim(0, top * 1.25 if top > 0 else 1)                # room above the points and the legend
        lo, hi = ax.get_xlim()
        if hi - lo < 0.1:                                            # one decay: a readable Ω range around it
            mid = (lo + hi) / 2
            ax.set_xlim(mid - 0.1, mid + 0.1)

    # ---- decay with envelope (paper figure 6b)
    def _plot_decay(self, ax, colors):
        d = self.current_decay()
        if d is None or not d.t.size:
            self._empty(ax, colors, (d.note if d is not None else "No decay in this folder."))
            return
        w, h = self._geometry()
        f1, _ = natural_frequency(w, h)
        T = 1 / f1
        ax.plot(d.t / T, d.x / w * 100, color=DECAY_C, lw=0.8, label="CM")
        if d.ok:
            tt = np.linspace(0, d.t[-1], 400)
            env = d.C * np.exp(-d.delta * tt) / w * 100
            ax.plot(tt / T, env, color=MEAN_C, lw=1.6, label=f"±C·exp(−δ₁t), δ₁ = {d.delta:.4f} 1/s")
            ax.plot(tt / T, -env, color=MEAN_C, lw=1.6)
        ax.axvspan(0, self.transient.value() / T, color=colors["text"], alpha=0.07, lw=0)
        ax.axhline(0, color=colors["text"], lw=0.5, alpha=0.5)
        ax.set_xlabel("Time after the motor stop  t / T")
        ax.set_ylabel("X / w (%)")
        ax.set_title(f"Free decay {d.code}" + (f" — {d.note}" if d.note else ""))

    # ---- log-linear fit
    def _plot_log(self, ax, colors):
        d = self.current_decay()
        if d is None or not d.t_env.size:
            self._empty(ax, colors, d.note if d is not None else "No decay in this folder.")
            return
        a = np.abs(d.a_env)
        pos = d.a_env > 0
        for sel, lab, mk in ((pos, "peaks", "o"), (~pos, "troughs", "s")):
            ax.semilogy(d.t_env[sel & d.used], a[sel & d.used], mk, color=DECAY_C, ms=4, label=f"{lab} (fitted)")
            ax.semilogy(d.t_env[sel & ~d.used], a[sel & ~d.used], mk, color=colors["text"], alpha=0.35, ms=4,
                        mfc="none")
        if d.ok:
            tt = np.linspace(0, d.t_env.max(), 200)
            ax.semilogy(tt, d.C * np.exp(-d.delta * tt), color=MEAN_C, lw=1.5,
                        label=f"{d.C:.2f}·exp(−{d.delta:.4f} t), R² = {d.r2:.4f}")
        ax.axvline(self.transient.value(), color=colors["text"], ls=":", lw=0.8)
        ax.axhline(self.min_amp.value(), color=colors["text"], ls=":", lw=0.8)
        ax.set_xlabel("Time after the motor stop (s)")
        ax.set_ylabel("|peak| (mm)")
        ax.set_title(f"Log-linear fit {d.code} (grey: left out — transient or below the smallest peak)")

    # ---- spectrum (paper figure 7b)
    def _plot_spectrum(self, ax, colors):
        d = self.current_decay()
        if d is None or not d.spectrum:
            self._empty(ax, colors, "No decay spectrum.")
            return
        w, h = self._geometry()
        f1, omega1 = natural_frequency(w, h)
        f, P = d.spectrum
        m = (f > 0) & (f <= 3 * f1)
        ax.semilogy(f[m] * 2 * np.pi / omega1, np.maximum(P[m], 1e-8), color=DECAY_C, lw=1)
        ax.set_ylim(1e-6, 2)
        ax.axvline(1.0, color=MEAN_C, ls="--", lw=1, label="ω₁ (theory)")
        ax.axvline(d.f_peak / f1, color=EFF_C, ls=":", lw=1.2, label=f"peak {d.f_peak:.4f} Hz")
        ax.set_xlabel("ω / ω₁")
        ax.set_ylabel("Power (normalised)")
        ax.set_title(f"Spectrum of the decay {d.code}")
