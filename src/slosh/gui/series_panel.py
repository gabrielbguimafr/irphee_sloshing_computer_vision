"""The *Overview* tab of Home: where the series stands and what to do now.

Drawn from :class:`slosh.gui.series_data.SeriesOverview`:

    ┌ 064_4000                                         [ Process the 3 videos left → ] ┐
    │ description · depth 400 mm · tank 500 mm · f₁ = 1.241 Hz · 18 runs · Ω …         │
    │ Show in Results · Summary of the last run… · Export the figures… · New series…    │
    ├ X̂ × Ω ─────────┬ Δφ × Ω ─────────┬ Ŷ × Ω ─────────  (a click: on Results)       ┤
    ├ To do ─────────────────────────────┬ Recent activity ──────────────────────────────┤
    │ ⚠ 3 videos processed with other…  [Process them again…] │ 06/12 14:05 · gabri · 0960 ✓ │
    └────────────────────────────────────┴───────────────────────────────────────────────┘

The buttons only ask (signal ``action``): Home and the main window do it.
"""

from __future__ import annotations

from ..i18n import tr

import matplotlib as mpl
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .series_data import SeriesOverview, history_line
from .validators import esc

CURVES = (("cm_x", tr("X̂ (% of width)"), "r_cm_x"), ("phase", "Δφ (°)", "r_phase"), ("cm_y", tr("Ŷ (% of depth)"), "r_cm_y"))


class SeriesPanel(QWidget):
    action = Signal(str, list)            # issue action ("tick", "calibration"…), codes
    next_requested = Signal()             # the big button
    results_requested = Signal(str)       # a curve clicked: the key of its Results view
    history_requested = Signal()
    shortcut = Signal(str)                # key of lab_data.shortcuts

    def __init__(self, parent=None):
        super().__init__(parent)
        self.overview: SeriesOverview | None = None
        self.title = QLabel()
        self.title.setObjectName("bigTitle")
        self.description = QLabel()
        self.description.setObjectName("mutedText")
        self.description.setWordWrap(True)
        self.facts = QHBoxLayout()
        self.facts.setSpacing(6)
        self.next_button = QPushButton()
        self.next_button.setObjectName("primary")
        self.next_button.setCursor(Qt.PointingHandCursor)
        self.next_button.clicked.connect(self.next_requested.emit)
        self.done_label = QLabel()
        self.done_label.setObjectName("guideDone")

        head = QGridLayout()
        head.setHorizontalSpacing(16)
        head.addWidget(self.title, 0, 0)
        head.addWidget(self.next_button, 0, 1, Qt.AlignRight | Qt.AlignVCenter)
        head.addWidget(self.done_label, 0, 1, Qt.AlignRight | Qt.AlignVCenter)
        head.addWidget(self.description, 1, 0, 1, 2)
        facts = QWidget()
        facts.setLayout(self.facts)
        head.addWidget(facts, 2, 0, 1, 2)
        self.shortcuts_box = QHBoxLayout()
        self.shortcuts_box.setSpacing(6)
        shortcuts = QWidget()
        shortcuts.setLayout(self.shortcuts_box)
        head.addWidget(shortcuts, 3, 0, 1, 2)
        head.setColumnStretch(0, 1)

        self.figure = Figure(figsize=(9, 2.3), dpi=100)
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.setMinimumHeight(190)
        self.canvas.setMaximumHeight(260)
        self.canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.canvas.setCursor(Qt.PointingHandCursor)
        self.canvas.setToolTip(tr("Click a curve to open it on the Results page"))
        self.canvas.mpl_connect("button_press_event", self._clicked)
        self.no_curves = QLabel(tr("No response curve yet: the curves appear here as the videos are processed."))
        self.no_curves.setObjectName("mutedText")
        self.no_curves.setAlignment(Qt.AlignCenter)
        self.no_curves.setMinimumHeight(60)

        self.issues_box = QVBoxLayout()
        self.issues_box.setSpacing(6)
        issues = self._section(tr("To do"), self.issues_box)
        self.history_box = QVBoxLayout()
        self.history_box.setSpacing(2)
        self.history_button = QPushButton(tr("Full history…"))
        self.history_button.clicked.connect(self.history_requested.emit)
        hist = self._section(tr("Recent activity"), self.history_box, self.history_button)
        bottom = QHBoxLayout()
        bottom.setSpacing(12)
        bottom.addWidget(issues, 3)
        bottom.addWidget(hist, 2)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 8, 4, 8)
        lay.setSpacing(12)
        lay.addLayout(head)
        lay.addWidget(self.canvas)
        lay.addWidget(self.no_curves)
        lay.addLayout(bottom)
        lay.addStretch(1)

    @staticmethod
    def _section(title: str, box: QVBoxLayout, extra: QWidget | None = None) -> QFrame:
        f = QFrame()
        f.setObjectName("infoBox")
        v = QVBoxLayout(f)
        v.setContentsMargins(12, 10, 12, 10)
        h = QHBoxLayout()
        t = QLabel(title)
        t.setObjectName("section")
        h.addWidget(t)
        h.addStretch(1)
        if extra is not None:
            h.addWidget(extra)
        v.addLayout(h)
        v.addLayout(box)
        v.addStretch(1)
        return f

    @staticmethod
    def _clear(box):
        while box.count():
            it = box.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
            elif it.layout() is not None:
                SeriesPanel._clear(it.layout())

    # ------------------------------------------------------------------ fill
    def show_overview(self, ov: SeriesOverview):
        self.overview = ov
        self.title.setText(ov.title)
        self.description.setText(ov.description)
        self.description.setVisible(bool(ov.description))
        self._clear(self.facts)
        for text, tip in ov.facts + ([(f"ε = {ov.epsilon[0]:.4g} ± {ov.epsilon[1]:.2g}",
                                       tr("Nonlinearity of the Duffing fit (duffing_fit.dat)"))] if ov.epsilon else []):
            c = QLabel(text)
            c.setObjectName("chip")
            c.setTextFormat(Qt.PlainText)
            c.setToolTip(tip)
            self.facts.addWidget(c)
        self.facts.addStretch(1)
        if ov.next_step is not None:
            self.next_button.setText(f"{ov.next_text}  →")
            self.next_button.setToolTip(ov.next_step.tip)
            self.next_button.show()
            self.done_label.hide()
        else:
            self.next_button.hide()
            self.done_label.setText(tr("✓ Every step done") if ov.config is not None else "")
            self.done_label.setVisible(ov.config is not None)
        self._draw_curves()
        self._fill_issues()
        self._fill_history()

    def set_shortcuts(self, items: list[tuple[str, str, str]]):
        """The buttons under the facts: (key, text, tooltip) of lab_data.shortcuts."""
        self._clear(self.shortcuts_box)
        for key, text, tip in items:
            b = QPushButton(text)
            b.setObjectName("linkButton")
            b.setFlat(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(tip)
            b.setProperty("seriesShortcut", key)
            b.clicked.connect(lambda _c=False, key=key: self.shortcut.emit(key))
            self.shortcuts_box.addWidget(b)
        self.shortcuts_box.addStretch(1)

    def shortcut_buttons(self) -> dict[str, QPushButton]:
        out = {}
        for k in range(self.shortcuts_box.count()):
            w = self.shortcuts_box.itemAt(k).widget()
            if w is not None and w.property("seriesShortcut"):
                out[w.property("seriesShortcut")] = w
        return out

    def _draw_curves(self):
        ov = self.overview
        has = bool(ov and ov.curves)
        self.canvas.setVisible(has)
        self.no_curves.setVisible(not has and ov is not None and ov.config is not None)
        self.figure.clear()
        if not has:
            self.canvas.draw_idle()
            return
        pal = self.palette()
        text = pal.color(QPalette.WindowText).name()
        bg, ax_bg = pal.color(QPalette.Window).name(), pal.color(QPalette.Base).name()
        self.figure.set_facecolor(bg)
        colors = ("#3d8fd9", "#e5534b", "#57ab5a")
        self._axes = {}
        with mpl.rc_context({"font.size": 8.5, "axes.unicode_minus": False}):
            shown = [c for c in CURVES if c[0] in ov.curves]
            for k, (kind, label, view) in enumerate(shown):
                ax = self.figure.add_subplot(1, len(shown), k + 1)
                c = ov.curves[kind]
                ax.set_facecolor(ax_bg)
                if c.err is not None and np.any(np.isfinite(c.err)):
                    ax.errorbar(c.omega, c.y, yerr=np.where(np.isfinite(c.err), c.err, 0), color=colors[k], lw=1.2,
                                marker="o", ms=3.5, capsize=2, elinewidth=0.8)
                else:
                    ax.plot(c.omega, c.y, color=colors[k], lw=1.2, marker="o", ms=3.5)
                ax.axvline(1.0, color=text, ls=":", lw=0.7, alpha=0.5)
                ax.set_title(label, color=text, fontsize=9)
                ax.set_xlabel("Ω", color=text, labelpad=1)
                ax.tick_params(colors=text, labelsize=7.5, direction="in")
                for sp in ax.spines.values():
                    sp.set_color(text)
                    sp.set_linewidth(0.5)
                ax.grid(True, color=text, alpha=0.12, lw=0.5)
                self._axes[ax] = view
            self.figure.tight_layout(pad=0.6)
        self.canvas.draw_idle()

    def _clicked(self, ev):
        view = getattr(self, "_axes", {}).get(ev.inaxes)
        if view is not None:
            self.results_requested.emit(view)

    def _fill_issues(self):
        self._clear(self.issues_box)
        ov = self.overview
        if not ov.issues:
            ok = QLabel(tr("Nothing pending.") if ov.config is not None else "")
            ok.setObjectName("guideDone")
            self.issues_box.addWidget(ok)
            return
        for i in ov.issues:
            row = QHBoxLayout()
            t = QLabel(("⚠ " if i.level == "warn" else "• ") + esc(i.text))
            t.setTextFormat(Qt.RichText)
            t.setWordWrap(True)
            t.setToolTip(i.tip)
            t.setObjectName("guideProblem" if i.level == "warn" else "")
            row.addWidget(t, 1)
            b = QPushButton(i.button)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(i.tip)
            b.clicked.connect(lambda _c=False, a=i.action, codes=list(i.codes): self.action.emit(a, codes))
            row.addWidget(b, 0, Qt.AlignTop)
            self.issues_box.addLayout(row)

    def _fill_history(self):
        self._clear(self.history_box)
        ov = self.overview
        self.history_button.setEnabled(ov.output is not None)
        if not ov.history:
            t = QLabel(tr("Nothing processed yet with this version of slosh.") if ov.config is not None else "")
            t.setObjectName("mutedText")
            t.setWordWrap(True)
            self.history_box.addWidget(t)
            return
        for e in ov.history:
            t = QLabel(history_line(e))
            t.setTextFormat(Qt.PlainText)
            t.setObjectName("" if e.get("state") == "done" else "guideProblem")
            t.setToolTip(str(e.get("video", {}).get("path", "")) + (f"\n{e['error']}" if e.get("error") else ""))
            self.history_box.addWidget(t)

    def changeEvent(self, ev):  # noqa: N802 (Qt API)
        from PySide6.QtCore import QEvent
        if ev.type() == QEvent.PaletteChange and self.overview is not None:
            self._draw_curves()
        super().changeEvent(ev)

    # for the tests
    def issue_texts(self) -> list[str]:
        out = []
        for k in range(self.issues_box.count()):
            lay = self.issues_box.itemAt(k).layout()
            if lay is not None:
                out.append(lay.itemAt(0).widget().text())
        return out

    def issue_button(self, k: int) -> QPushButton:
        return self.issues_box.itemAt(k).layout().itemAt(1).widget()
