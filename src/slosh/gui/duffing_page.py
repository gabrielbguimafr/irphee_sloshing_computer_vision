"""Duffing page: the Duffing oscillator fitted to the response curve of the CM.

Left: the result folder (that of the configuration open in Processing, or
any other), the points (Ω, X̂) — untick one to leave it out —, the forcing
amplitude A (``[tank] forcing_pct`` of the configuration, else the median
measured on the tank), whether γ₁ is fitted or fixed (default: the free-decay
γ₁ when the folder has one), and the result: **ε** with its 95 % interval,
or a message saying why no valid fit exists. Right: the response curve
(points, lower / upper branches, unstable branch, the linear ε = 0 curve and
the backbone) and the phase (measured against the model).

The computations are in :mod:`slosh.duffing` (no Qt).
"""

from __future__ import annotations

from ..i18n import tr

import math
import warnings
from pathlib import Path

import matplotlib as mpl
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStyle,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import damping as D
from .. import duffing as F
from ..filenames import find_response
from ..physics import natural_frequency
from .results import FONT, LIGHT, _Toolbar
from .validators import DecimalSpinBox

TABS = [("response", tr("Response curve")), ("phase", tr("Phase"))]
POINT_C, FIT_C, LIN_C, BONE_C, BAD_C = "#262626", "#2f9a4a", "#e9383f", "#7b4fc9", "#9a9a9a"


class DuffingPage(QWidget):
    message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = None
        self.cfg_path: Path | None = None
        self.folder: Path | None = None
        self.config_source = lambda: None
        self.omega = np.empty(0)
        self.x_pct = np.empty(0)
        self.x_err = np.empty(0)
        self.phase = None                       # (Ω, Δφ, err) or None
        self.measured_A: list[float] = []       # % of w
        self.decay_gamma = math.nan
        self.result: F.DuffingFit | None = None
        self._dirty = True
        self._stale = False

        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(8, 8, 8, 8)
        for g in (self._build_source(), self._build_points(), self._build_settings(), self._build_result()):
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
        # the panel opens as wide as its content needs (longer in some languages), never cut
        bar = scroll.style().pixelMetric(QStyle.PM_ScrollBarExtent)
        split.setSizes([max(380, left.minimumSizeHint().width() + bar + 4), 1000])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)

    # ================================================================ building
    def _build_source(self):
        g = QGroupBox(tr("Results"))
        v = QVBoxLayout(g)
        self.folder_label = QLabel("—")
        self.folder_label.setTextFormat(Qt.PlainText)
        self.folder_label.setWordWrap(True)
        self.folder_label.setObjectName("mutedText")
        b = QPushButton(tr("Other folder…"))
        b.setToolTip(tr("A result folder (data/) of slosh, or a MATLAB dados_brutos folder"))
        b.clicked.connect(self._choose_folder)
        h = QHBoxLayout()
        h.addWidget(b)
        h.addStretch(1)
        v.addWidget(self.folder_label)
        v.addLayout(h)
        return g

    def _build_points(self):
        g = QGroupBox(tr("Points (Ω, X̂) — untick to leave out"))
        v = QVBoxLayout(g)
        self.point_list = QListWidget()
        self.point_list.setMaximumHeight(170)
        self.point_list.itemChanged.connect(lambda *_: self.fit())
        h = QHBoxLayout()
        for text, on in (("All", True), ("None", False)):
            b = QPushButton(text)
            b.clicked.connect(lambda _c=False, on=on: self._check_all(on))
            h.addWidget(b)
        h.addStretch(1)
        v.addWidget(self.point_list)
        v.addLayout(h)
        return g

    def _build_settings(self):
        g = QGroupBox(tr("Model"))
        f = QFormLayout(g)
        self.A = self._spin(0.001, 100, 0.64, " %", 3)
        self.A.setToolTip(tr("Forcing amplitude: tank amplitude / tank width ([tank] forcing_pct, else the median "
                          "measured on the tank)"))
        self.A_info = QLabel("")
        self.A_info.setObjectName("mutedText")
        self.A_info.setWordWrap(True)
        f.addRow(tr("Forcing A"), self.A)
        f.addRow("", self.A_info)
        self.fit_gamma = QCheckBox(tr("fit γ₁ together with ε (recommended)"))
        self.fit_gamma.setChecked(True)
        self.fit_gamma.setToolTip(tr("The height of the peak is set by the damping: with a fixed γ₁ that is wrong, "
                                  "the error goes into ε"))
        f.addRow("", self.fit_gamma)
        self.gamma0 = self._spin(1e-4, 0.5, 0.0084, "", 5)
        self.gamma0.setEnabled(False)
        self.gamma0.setToolTip(tr("γ₁ used when it is not fitted (default: the free-decay γ₁ of this folder)"))
        f.addRow(tr("Fixed γ₁"), self.gamma0)
        self.fit_gamma.toggled.connect(lambda on: (self.gamma0.setEnabled(not on), self.fit()))
        self.gamma0.valueChanged.connect(lambda *_: self.fit() if not self.fit_gamma.isChecked() else None)
        self.A.valueChanged.connect(lambda *_: self.fit())
        h = QHBoxLayout()
        save = QPushButton(tr("Save result"))
        save.setToolTip(tr("duffing_fit.dat (ε, its 95 % interval, γ₁, …) in the data folder"))
        save.clicked.connect(self.save_result)
        fig = QPushButton(tr("Save figure…"))
        fig.clicked.connect(self.save_figure)
        h.addWidget(save)
        h.addWidget(fig)
        f.addRow(h)
        return g

    def _build_result(self):
        g = QGroupBox(tr("Result"))
        v = QVBoxLayout(g)
        self.eps_label = QLabel("—")
        self.eps_label.setTextFormat(Qt.PlainText)
        self.eps_label.setWordWrap(True)
        f = self.eps_label.font()
        f.setPointSizeF(f.pointSizeF() * 1.6)
        f.setBold(True)
        self.eps_label.setFont(f)
        self.details = QLabel("")
        self.details.setTextFormat(Qt.PlainText)
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.eps_label)
        v.addWidget(self.details)
        return g

    @staticmethod
    def _spin(lo, hi, val, suffix="", decimals=2):
        s = DecimalSpinBox()
        s.setDecimals(decimals)
        s.setRange(lo, hi)
        s.setValue(val)
        s.setSuffix(suffix)
        s.setKeyboardTracking(False)
        return s

    # ================================================================ data
    def set_config(self, path: Path | None):
        from ..config import load_config
        if path is None:
            return
        path = Path(path)
        try:
            cfg = load_config(path)
        except Exception as e:  # noqa: BLE001
            self.message.emit(tr("Duffing: {name} could not be read: {e}").format(name=path.name, e=e))
            return
        from .processing import output_override
        ov = output_override(path)
        if ov is not None:
            cfg.set_output_folder(ov)
        self.cfg, self.cfg_path = cfg, path
        self.set_folder(cfg.output_data)

    def _geometry(self) -> tuple[float, float]:
        if self.cfg is not None:
            return self.cfg.tank_width_mm, self.cfg.water_depth_mm
        return 500.0, 400.0

    def set_folder(self, folder: Path | None):
        self.folder = Path(folder) if folder else None
        self.folder_label.setText(str(self.folder) if self.folder else "—")
        self.omega, self.x_pct, self.x_err, self.phase = np.empty(0), np.empty(0), np.empty(0), None
        self.measured_A, self.decay_gamma = [], math.nan
        w, h = self._geometry()
        _f1, omega1 = natural_frequency(w, h)
        if self.folder is not None and self.folder.is_dir():
            p = find_response(self.folder, "cm_x")
            if p is not None:
                try:
                    d = np.loadtxt(p, ndmin=2)
                    order = np.argsort(d[:, 0])
                    d = d[order]
                    self.omega, self.x_pct = d[:, 0], d[:, 1]
                    self.x_err = d[:, 2] if d.shape[1] > 2 else np.full(d.shape[0], np.nan)
                except (OSError, ValueError) as e:
                    self.message.emit(tr("Duffing: {name} could not be read ({e})").format(name=p.name, e=e))
            pp = find_response(self.folder, "phase")
            if pp is not None:
                try:
                    ph = np.loadtxt(pp, ndmin=2)
                    self.phase = (ph[:, 0], ph[:, 1], ph[:, 2] if ph.shape[1] > 2 else np.full(ph.shape[0], np.nan))
                except (OSError, ValueError):
                    self.phase = None
            try:
                self.measured_A = [p.a_pct for p in D.effective_damping(self.folder, w, h) if math.isfinite(p.a_pct)]
            except (OSError, ValueError):
                self.measured_A = []
            fits = []
            for code in D.decay_codes(self.folder):
                try:
                    t, x, tank = D.load_series(self.folder, code)
                    fits.append(D.fit_decay(code, t, x, tank, omega1=omega1))
                except (OSError, ValueError):
                    pass
            ok = [f.gamma for f in fits if f.ok]
            self.decay_gamma = float(np.mean(ok)) if ok else math.nan

        # forcing amplitude: the configuration, else the measured median
        cfg_A = getattr(self.cfg, "forcing_pct", None) if self.cfg is not None else None
        med = float(np.median(self.measured_A)) if self.measured_A else math.nan
        self.A.blockSignals(True)
        self.A.setValue(cfg_A if cfg_A else (med if math.isfinite(med) else 0.64))
        self.A.blockSignals(False)
        src = (tr("[tank] forcing_pct of the configuration") if cfg_A else
               tr("median measured on the tank") if math.isfinite(med) else tr("default (no tank series)"))
        info = tr("from: {src}").format(src=src)
        if self.measured_A:
            info += (tr(". Measured: median {med:.3f} %, {min:.3f}–{max:.3f} % ({len} runs)").format(med=med, min=min(self.measured_A), max=max(self.measured_A), len=len(self.measured_A)))
        self.A_info.setText(info)
        if math.isfinite(self.decay_gamma):
            self.gamma0.blockSignals(True)
            self.gamma0.setValue(self.decay_gamma)
            self.gamma0.blockSignals(False)

        self.point_list.blockSignals(True)
        self.point_list.clear()
        for om, x in zip(self.omega, self.x_pct):
            it = QListWidgetItem(f"Ω = {om:.3f}   X̂ = {x:.3f} %")
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            self.point_list.addItem(it)
        self.point_list.blockSignals(False)
        self.fit()

    def _check_all(self, on: bool):
        self.point_list.blockSignals(True)
        for i in range(self.point_list.count()):
            self.point_list.item(i).setCheckState(Qt.Checked if on else Qt.Unchecked)
        self.point_list.blockSignals(False)
        self.fit()

    def used(self) -> np.ndarray:
        return np.array([self.point_list.item(i).checkState() == Qt.Checked
                         for i in range(self.point_list.count())], bool)

    # ================================================================ fit
    def fit(self):
        w, h = self._geometry()
        _f1, omega1 = natural_frequency(w, h)
        c1 = D.participating_mass(w, h)
        if not self.omega.size:
            self.result = None
            self.eps_label.setText(tr("No response curve"))
            self.eps_label.setStyleSheet("")
            self.details.setText(tr("This folder has no response_cm_x.dat (or MATLAB dados_cm_total_percent.dat). "
                                 "Process the videos first, or choose another folder."))
            self.redraw()
            return
        use = self.used()
        self.result = F.fit(self.omega[use], self.x_pct[use] / 100, c1, self.A.value() / 100, omega1, w / 1000,
                            fit_gamma=self.fit_gamma.isChecked(),
                            gamma0=None if self.fit_gamma.isChecked() else self.gamma0.value())
        r = self.result
        if r.valid:
            self.eps_label.setText(f"ε = {r.eps:.3g} ± {r.eps_ci95:.2g}")
            self.eps_label.setStyleSheet("")
        else:
            self.eps_label.setText(tr("No valid Duffing fit"))
            self.eps_label.setStyleSheet("color: #d0802a;")
        lines = []
        if not r.valid:
            lines += ["Why: " + "; ".join(r.reasons) + "."]
        if math.isfinite(r.eps):
            lines.append(f"{'Best' if r.valid else 'Best (not valid)'}: ε = {r.eps:.4g}"
                         + (f" ± {r.eps_ci95:.3g} (95 %)" if math.isfinite(r.eps_ci95) else "")
                         + (f" — {r.kind}" if r.valid else ""))
            lines.append(f"γ₁ = {r.gamma:.5f}" + (f" ± {r.gamma_ci95:.5f}" if math.isfinite(r.gamma_ci95) else "")
                         + (" (fitted)" if self.fit_gamma.isChecked() else " (fixed)")
                         + f", δ₁ = {r.delta:.4f} 1/s")
            if math.isfinite(self.decay_gamma):
                lines.append(tr("free decay γ₁ = {decay_gamma:.5f} → ratio {v:.2f}").format(decay_gamma=self.decay_gamma, v=r.gamma / self.decay_gamma))
            lines.append(f"ℓ = ε ω₁²/w² = {r.ell:.4g} 1/(m² s²)")
            lines.append(tr("mean error of X̂: {err_rel:.1f} %   ({n} points, c₁ = {c1:.4f}, A = {value:.3f} %)").format(err_rel=r.err_rel, n=r.n, c1=c1, value=self.A.value()))
        self.details.setText("\n".join(lines))
        self.redraw()

    # ================================================================ files
    def _choose_folder(self):
        d = QFileDialog.getExistingDirectory(self, tr("Result folder (data/)"), str(self.folder or Path.home()))
        if d:
            self.set_folder(Path(d))

    def save_result(self):
        r = self.result
        if self.folder is None or r is None or not math.isfinite(r.eps):
            self.message.emit(tr("Nothing to save."))
            return
        p = self.folder / "duffing_fit.dat"
        try:
            np.savetxt(p, [[r.eps, r.eps_ci95, r.gamma, r.gamma_ci95, r.delta, r.ell, r.err_rel, r.n,
                            r.A * 100, r.c1, 1.0 if r.valid else 0.0]], fmt="%.7e",
                       header="eps eps_ci95 gamma gamma_ci95 delta_1/s ell_1/(m2s2) err_rel_pct n_points A_pct c1 valid"
                       + ("" if r.valid else "  NOT VALID: " + "; ".join(r.reasons)))
        except OSError as e:
            QMessageBox.warning(self, tr("Duffing"), tr("Could not save: {e}").format(e=e))
            return
        self.message.emit(tr("Saved: {p}").format(p=p))

    def save_figure(self):
        key = TABS[self.tabs.currentIndex()][0]
        start = str((self.folder or Path.home()) / f"duffing_{key}.png")
        path, _ = QFileDialog.getSaveFileName(self, tr("Save figure"), start, tr("PNG image (*.png);;PDF (*.pdf);;SVG (*.svg)"))
        if not path:
            return
        fig = Figure(figsize=(7, 4.6), dpi=150)
        self._draw(key, fig, LIGHT)
        fig.savefig(path, facecolor="white")
        self.message.emit(tr("Figure saved: {path}").format(path=path))

    # ================================================================ drawing
    def mark_stale(self, *_):
        self._stale = True

    def showEvent(self, ev):  # noqa: N802 (Qt API)
        src = self.config_source()
        if src is not None and (self.cfg_path is None or Path(src) != self.cfg_path):
            self._stale = False
            self.set_config(src)
        elif self._stale:
            self._stale = False
            self.set_folder(self.folder)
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
        if not self.isVisible() or not hasattr(self, "figures"):
            self._dirty = True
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
            for t in (ax.title, ax.xaxis.label, ax.yaxis.label):
                t.set_color(colors["text"])
            if ax.get_legend_handles_labels()[0]:
                leg = ax.legend(fontsize=8.5, facecolor=colors["ax"], edgecolor=colors["text"],
                                labelcolor=colors["text"], loc="best")
                leg.get_frame().set_linewidth(0.5)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                fig.tight_layout()

    def _model_curves(self, om):
        r = self.result
        w, h = self._geometry()
        c1 = D.participating_mass(w, h)
        lo, up, mid = F.branches(om, r.eps, r.gamma, c1, r.A)
        lin, _, _ = F.branches(om, 0.0, r.gamma, c1, r.A)
        return lo, up, mid, lin

    def _plot_response(self, ax, colors):
        if not self.omega.size:
            ax.text(0.5, 0.5, tr("No response curve in this folder."), ha="center", va="center",
                    transform=ax.transAxes, color=colors["text"])
            return
        use = self.used()
        pc = colors["text"]
        ax.errorbar(self.omega[use], self.x_pct[use], yerr=self.x_err[use], fmt="^", color=pc, mfc=pc, ms=5,
                    capsize=2, lw=0.8, label=tr("experiment"))
        if (~use).any():
            ax.plot(self.omega[~use], self.x_pct[~use], "^", color=pc, mfc="none", alpha=0.4, ms=5, label=tr("left out"))
        r = self.result
        if r is not None and math.isfinite(r.eps):
            lo_, hi_ = float(self.omega.min()), float(self.omega.max())
            pad = max(0.04, 0.15 * (hi_ - lo_))
            om = np.linspace(max(0.05, lo_ - pad), hi_ + pad, 2500)
            lo, up, mid, lin = self._model_curves(om)
            c = FIT_C if r.valid else BAD_C
            lab = tr("Duffing ε = {eps:.3g}, γ₁ = {gamma:.4f}").format(eps=r.eps, gamma=r.gamma) + ("" if r.valid else tr(" (not valid)"))
            ax.plot(om, lo * 100, color=c, lw=2.2, label=lab)
            ax.plot(om, up * 100, color=c, lw=2.2)
            if np.isfinite(mid).any():
                ax.plot(om, mid * 100, color=c, lw=1.4, ls="--", label=tr("unstable branch"))
            ax.plot(om, lin * 100, color=LIN_C, lw=1.2, alpha=0.8, label=tr("linear (ε = 0)"))
            xs = np.linspace(0, np.nanmax(np.concatenate([up, lo, self.x_pct / 100])) * 1.05, 300)
            ax.plot(F.backbone(xs, r.eps), xs * 100, color=BONE_C, lw=1, ls=":", label=tr("backbone"))
            top = np.nanmax(np.concatenate([self.x_pct, up[np.isfinite(up)] * 100])) if np.isfinite(up).any() \
                else np.nanmax(self.x_pct)
            ax.set_xlim(om[0], om[-1])
            ax.set_ylim(0, top * 1.25)
        ax.axvline(1.0, color=colors["text"], ls=":", lw=0.8, alpha=0.6)
        ax.set_xlabel("Ω = f / f₁")
        ax.set_ylabel("X̂ / w (%)")
        title = tr("Duffing oscillator fitted to the response curve")
        if r is not None:
            title += f" — ε = {r.eps:.3g} ± {r.eps_ci95:.2g}" if r.valid else tr(" — no valid fit")
        ax.set_title(title)

    def _plot_phase(self, ax, colors):
        if self.phase is None:
            ax.text(0.5, 0.5, tr("No phase curve (response_phase.dat) in this folder."), ha="center", va="center",
                    transform=ax.transAxes, color=colors["text"])
            return
        om, dphi, err = self.phase
        ax.errorbar(om, dphi, yerr=err, fmt="o", color=colors["text"], ms=4, capsize=2, lw=0.8, label=tr("experiment"))
        r = self.result
        if r is not None and math.isfinite(r.eps):
            o = np.linspace(max(0.05, om.min() - 0.05), om.max() + 0.05, 2500)
            lo, up, _mid, lin = self._model_curves(o)
            c = FIT_C if r.valid else BAD_C
            for x, lab in ((lo, tr("Duffing (lower branch)")), (up, tr("Duffing (upper branch)"))):
                ax.plot(o, -F.phase_deg(o, x, r.eps, r.gamma), color=c, lw=1.8,
                        ls="-" if "lower" in lab else "-.", label=lab)
            ax.plot(o, -F.phase_deg(o, lin, 0.0, r.gamma), color=LIN_C, lw=1, alpha=0.8, label=tr("linear (ε = 0)"))
        for y in (0, -90, -180):
            ax.axhline(y, color=colors["text"], ls="--", lw=0.6, alpha=0.5)
        ax.axvline(1.0, color=colors["text"], ls=":", lw=0.8, alpha=0.6)
        ax.set_xlabel("Ω = f / f₁")
        ax.set_ylabel("Δφ (°)")
        ax.set_title(tr("Phase lag: measured and Duffing model (cross-check, not fitted)"))
