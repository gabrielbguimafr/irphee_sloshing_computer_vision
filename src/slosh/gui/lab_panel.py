"""The start page of Home: every test series of the laboratory at a glance.

Drawn from :class:`slosh.gui.lab_data.LabOverview`:

- **Series**: one card per series (name, depth, processed n/N, when, its X̂
  curve in small, what is pending, the next step). A click on the card opens
  its folder; the button does its next step; **⋯** (or a right click) gives
  the shortcuts of the series (lab_data.shortcuts): Show in Results, process
  what is left or out of date, the summary of the last run, the history,
  export the figures, a new series from this one, the results folder.
- **To do in every series**: the pending items of all the series, each with
  its series and the button that solves it.
- **Recent activity**: the last processing of all the series.
- **Compare the depths**: the X̂ curves of the series together; a click opens
  them on the Results page.

The buttons only ask (signals); Home and the main window do it.
"""

from __future__ import annotations

from ..i18n import tr

import matplotlib as mpl
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import QPoint, QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .lab_data import LabOverview, SeriesCard, shortcuts, when_text
from .series_data import history_line
from .validators import esc

PALETTE = ["#3d8fd9", "#e5534b", "#57ab5a", "#c69026", "#b083f0", "#39c5cf", "#e0823d", "#d85fa8"]
COLUMNS = 3


class Sparkline(QWidget):
    """X̂ × Ω in small: the shape of the response curve, no axes."""

    def __init__(self, x=None, y=None, color="#3d8fd9", parent=None):
        super().__init__(parent)
        self.x, self.y, self.color = x, y, QColor(color)
        self.setMinimumHeight(46)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, _ev):  # noqa: N802 (Qt API)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(4, 6, -4, -6)
        muted = QColor(self.palette().color(QPalette.WindowText))
        muted.setAlphaF(0.35)
        if self.x is None or len(self.x) < 2:
            p.setPen(muted)
            p.drawText(r, Qt.AlignCenter, tr("no response curve yet"))
            return
        x, y = np.asarray(self.x, float), np.asarray(self.y, float)
        ok = np.isfinite(x) & np.isfinite(y)
        x, y = x[ok], y[ok]
        if x.size < 2:
            return
        x0, x1 = x.min(), x.max()
        y0, y1 = 0.0, max(y.max(), 1e-9)
        X = lambda v: r.left() + (v - x0) / max(x1 - x0, 1e-9) * r.width()  # noqa: E731
        Y = lambda v: r.bottom() - (v - y0) / (y1 - y0) * r.height()          # noqa: E731
        if x0 <= 1.0 <= x1:                                                    # resonance Ω = 1
            p.setPen(QPen(muted, 1, Qt.DotLine))
            p.drawLine(QPointF(X(1.0), r.top()), QPointF(X(1.0), r.bottom()))
        path = QPainterPath(QPointF(X(x[0]), Y(y[0])))
        for a, b in zip(x[1:], y[1:]):
            path.lineTo(QPointF(X(a), Y(b)))
        p.setPen(QPen(self.color, 1.8))
        p.drawPath(path)
        p.setBrush(self.color)
        for a, b in zip(x, y):
            p.drawEllipse(QPointF(X(a), Y(b)), 1.8, 1.8)


class _Card(QFrame):
    clicked = Signal()

    def mouseReleaseEvent(self, ev):  # noqa: N802 (Qt API)
        if ev.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(ev)


class LabPanel(QWidget):
    open_requested = Signal(object)            # SeriesCard
    next_requested = Signal(object)            # SeriesCard
    action = Signal(object, str, list)         # SeriesCard, issue action, codes
    compare_requested = Signal(list)           # [(results folder, label)]
    shortcut = Signal(object, str)             # SeriesCard, key of lab_data.shortcuts

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lab: LabOverview | None = None
        self.status = QLabel(tr("Reading the series…"))
        self.status.setObjectName("mutedText")
        self.cards = QGridLayout()
        self.cards.setHorizontalSpacing(10)
        self.cards.setVerticalSpacing(10)
        series_title = QLabel(tr("Series"))
        series_title.setObjectName("section")
        self.todo_box = QVBoxLayout()
        self.todo_box.setSpacing(6)
        self.activity_box = QVBoxLayout()
        self.activity_box.setSpacing(2)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self._section(tr("To do in every series"), self.todo_box), 3)
        row.addWidget(self._section(tr("Recent activity"), self.activity_box), 2)

        self.figure = Figure(figsize=(8, 2.6), dpi=100)
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.setMinimumHeight(220)
        self.canvas.setMaximumHeight(280)
        self.canvas.setCursor(Qt.PointingHandCursor)
        self.canvas.setToolTip(tr("Click to open these curves on the Results page"))
        self.canvas.mpl_connect("button_press_event", lambda _e: self._compare())
        self.compare_title = QLabel(tr("Compare the depths — X̂ × Ω"))
        self.compare_title.setObjectName("section")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        lay.addWidget(series_title)
        lay.addWidget(self.status)
        lay.addLayout(self.cards)
        lay.addLayout(row)
        lay.addWidget(self.compare_title)
        lay.addWidget(self.canvas)
        self.compare_title.hide()
        self.canvas.hide()

    @staticmethod
    def _section(title: str, box: QVBoxLayout) -> QFrame:
        f = QFrame()
        f.setObjectName("infoBox")
        v = QVBoxLayout(f)
        v.setContentsMargins(12, 10, 12, 10)
        t = QLabel(title)
        t.setObjectName("section")
        v.addWidget(t)
        v.addLayout(box)
        v.addStretch(1)
        return f

    @staticmethod
    def _clear(box):
        while box.count():
            it = box.takeAt(0)
            if it.widget() is not None:
                it.widget().hide()
                it.widget().deleteLater()
            elif it.layout() is not None:
                LabPanel._clear(it.layout())

    # ------------------------------------------------------------------ fill
    def show_lab(self, lab: LabOverview):
        self.lab = lab
        n = len(lab.series)
        self.status.setText("" if n else tr("No series yet: click Open the videos folder… above to set one up."))
        self.status.setVisible(not n)
        self._clear(self.cards)
        for k, card in enumerate(lab.series):
            self.cards.addWidget(self._card(card, PALETTE[k % len(PALETTE)]), k // COLUMNS, k % COLUMNS)
        for c in range(COLUMNS):
            self.cards.setColumnStretch(c, 1)
        self._fill_todo()
        self._fill_activity()
        self._draw_compare()

    def _card(self, c: SeriesCard, color: str) -> QFrame:
        f = _Card()
        f.setObjectName("infoBox")
        f.setCursor(Qt.PointingHandCursor)
        f.setToolTip(tr("{config}\nvideos: {v}\nresults: {output}\n\nClick: open its folder").format(config=c.config, v=c.folder or 'not found on this computer', output=c.output))
        f.clicked.connect(lambda c=c: self.open_requested.emit(c))
        f.setContextMenuPolicy(Qt.CustomContextMenu)
        f.customContextMenuRequested.connect(lambda pos, c=c, f=f: self._exec_menu(self.card_menu(c), f.mapToGlobal(pos)))
        v = QVBoxLayout(f)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(4)
        head = QHBoxLayout()
        t = QLabel(c.name)
        t.setObjectName("infoStrong")
        head.addWidget(t)
        head.addStretch(1)
        if c.depth_mm:
            d = QLabel(tr("{depth_mm:g} mm").format(depth_mm=c.depth_mm))
            d.setObjectName("mutedText")
            head.addWidget(d)
        more = QToolButton()
        more.setText("⋯")
        more.setAutoRaise(True)
        more.setCursor(Qt.PointingHandCursor)
        more.setToolTip(tr("Shortcuts of this series: Results, process, last run, export the figures, new series…"))
        more.clicked.connect(lambda _c=False, c=c, b=more: self._exec_menu(
            self.card_menu(c), b.mapToGlobal(QPoint(0, b.height()))))
        head.addWidget(more)
        f.more_button = more
        v.addLayout(head)
        line = QLabel(tr("processed {done}/{total}").format(done=c.done, total=c.total) + (" ✓" if c.total and c.done == c.total else "")
                      + f"  ·  {when_text(c.last)}")
        line.setObjectName("mutedText")
        v.addWidget(line)
        curve = c.overview.curves.get("cm_x") if c.overview else None
        v.addWidget(Sparkline(curve.omega if curve else None, curve.y if curve else None, color))
        ov = c.overview
        if c.folder is None:
            state = QLabel(tr("videos not found on this computer"))
            state.setObjectName("mutedText")
        elif c.pending:
            state = QLabel(tr("⚠ {pending} to do").format(pending=c.pending))
            state.setObjectName("guideProblem" if c.warnings else "")
            state.setToolTip("\n".join(f"• {i.text}" for i in ov.issues))
        else:
            state = QLabel(tr("✓ nothing pending"))
            state.setObjectName("guideDone")
        v.addWidget(state)
        if ov is not None and ov.next_step is not None and c.folder is not None:
            b = QPushButton(f"{ov.next_text} →")
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(ov.next_step.tip)
            b.clicked.connect(lambda _c=False, c=c: self.next_requested.emit(c))
            v.addWidget(b)
        f.series = c
        return f

    def card_menu(self, c: SeriesCard) -> QMenu:
        """The shortcuts of a series (lab_data.shortcuts), in groups."""
        m = QMenu(self)
        groups = ({"open", "results"}, {"process_left", "process_outdated"}, {"last_run", "history", "export"},
                  {"new_series", "folder"})
        last = None
        for key, text, tip in shortcuts(c):
            g = next((k for k, s in enumerate(groups) if key in s), None)
            if last is not None and g != last:
                m.addSeparator()
            last = g
            a = m.addAction(text)
            a.setToolTip(tip)
            a.setData(key)
            a.triggered.connect(lambda _c=False, c=c, key=key: self.shortcut.emit(c, key))
        m.setToolTipsVisible(True)
        return m

    @staticmethod
    def _exec_menu(menu: QMenu, where):
        menu.exec(where)                      # replaced in the tests

    def _fill_todo(self):
        self._clear(self.todo_box)
        if not self.lab.todo:
            ok = QLabel(tr("Nothing pending in any series.") if self.lab.series else "")
            ok.setObjectName("guideDone")
            self.todo_box.addWidget(ok)
            return
        for c, i in self.lab.todo:
            row = QHBoxLayout()
            t = QLabel(f"{'⚠' if i.level == 'warn' else '•'} <b>{esc(c.name)}</b> — {esc(i.text)}")
            t.setTextFormat(Qt.RichText)
            t.setWordWrap(True)
            t.setToolTip(i.tip)
            row.addWidget(t, 1)
            b = QPushButton(i.button)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(i.tip)
            b.clicked.connect(lambda _c=False, c=c, i=i: self.action.emit(c, i.action, list(i.codes)))
            row.addWidget(b, 0, Qt.AlignTop)
            self.todo_box.addLayout(row)
        if self.lab.more_todo:
            m = QLabel(tr("… and {more_todo} more (open the series)").format(more_todo=self.lab.more_todo))
            m.setObjectName("mutedText")
            self.todo_box.addWidget(m)

    def _fill_activity(self):
        self._clear(self.activity_box)
        if not self.lab.activity:
            t = QLabel(tr("Nothing processed yet with this version of slosh."))
            t.setObjectName("mutedText")
            t.setWordWrap(True)
            self.activity_box.addWidget(t)
            return
        for c, e in self.lab.activity:
            t = QLabel(f"{c.name}  ·  {history_line(e)}")
            t.setTextFormat(Qt.PlainText)
            t.setObjectName("" if e.get("state") == "done" else "guideProblem")
            t.setToolTip(str(e.get("video", {}).get("path", "")) + (f"\n{e['error']}" if e.get("error") else ""))
            self.activity_box.addWidget(t)

    def compared(self) -> list[SeriesCard]:
        return [c for c in (self.lab.series if self.lab else []) if c.overview and "cm_x" in c.overview.curves]

    def _draw_compare(self):
        shown = self.compared()
        has = len(shown) >= 2
        self.canvas.setVisible(has)
        self.compare_title.setVisible(has)
        self.figure.clear()
        if not has:
            return
        pal = self.palette()
        text = pal.color(QPalette.WindowText).name()
        self.figure.set_facecolor(pal.color(QPalette.Window).name())
        with mpl.rc_context({"font.size": 8.5, "axes.unicode_minus": False}):
            ax = self.figure.add_subplot(111)
            ax.set_facecolor(pal.color(QPalette.Base).name())
            for k, c in enumerate(self.lab.series):
                cur = c.overview.curves.get("cm_x") if c.overview else None
                if cur is None:
                    continue
                label = f"{c.name}" + (tr(" ({depth_mm:g} mm)").format(depth_mm=c.depth_mm) if c.depth_mm else "")
                ax.plot(cur.omega, cur.y, marker="o", ms=3, lw=1.2, color=PALETTE[k % len(PALETTE)], label=label)
            ax.axvline(1.0, color=text, ls=":", lw=0.7, alpha=0.5)
            ax.set_xlabel("Ω = f / f₁", color=text)
            ax.set_ylabel(tr("X̂ (% of width)"), color=text)
            ax.tick_params(colors=text, direction="in", labelsize=7.5)
            for sp in ax.spines.values():
                sp.set_color(text)
                sp.set_linewidth(0.5)
            ax.grid(True, color=text, alpha=0.12, lw=0.5)
            leg = ax.legend(fontsize=7.5, frameon=False, labelcolor=text, loc="best")
            leg.set_draggable(False)
            self.figure.tight_layout(pad=0.6)
        self.canvas.draw_idle()

    def _compare(self):
        shown = self.compared()
        if shown:
            self.compare_requested.emit([(c.output, f"{c.name}" + (tr(" ({depth_mm:g} mm)").format(depth_mm=c.depth_mm) if c.depth_mm else ""))
                                         for c in shown])

    def changeEvent(self, ev):  # noqa: N802 (Qt API)
        from PySide6.QtCore import QEvent
        if ev.type() == QEvent.PaletteChange and self.lab is not None:
            self._draw_compare()
        super().changeEvent(ev)

    # for the tests
    def card_widgets(self) -> list[QFrame]:
        return [self.cards.itemAt(k).widget() for k in range(self.cards.count()) if self.cards.itemAt(k).widget()]
