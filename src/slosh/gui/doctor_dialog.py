"""Help → Check installation…: the checks of :mod:`slosh.doctor` in a window.

The checks run in a thread (decoding the first frame of a 4K video takes a
moment), the result is a tree: one branch per part (installation, folders,
each configuration), one line per check with ✓ / ⚠ / ✗, what was found and,
for a problem, what to do (also in the tooltip).
"""

from __future__ import annotations

from ..i18n import tr

from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from .. import doctor as D


class _Run(QThread):
    progress = Signal(str)
    done = Signal(object)

    def __init__(self, configs, read_video, parent=None):
        super().__init__(parent)
        self.configs, self.read_video = configs, read_video

    def run(self):
        self.done.emit(D.run(self.configs, read_video=self.read_video, gui=True, progress=self.progress.emit))


def configs_to_check(extra: Path | None = None) -> list[Path]:
    """The .toml of the configuration library, plus ``extra`` (e.g. the one open in Processing)."""
    from .processing import library_folder
    lib = library_folder()
    out = sorted(p for p in lib.glob("*.toml") if not p.name.startswith(".")) if lib.is_dir() else []
    if extra is not None and Path(extra).is_file() and not any(Path(extra).resolve() == p.resolve() for p in out):
        out.append(Path(extra))
    return out


class DoctorDialog(QDialog):
    def __init__(self, extra_config: Path | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Check installation"))
        self.resize(980, 640)
        self.extra = extra_config
        self.report: D.Report | None = None
        self._thread: _Run | None = None

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["", tr("Check"), tr("Found")])
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        h = self.tree.header()
        h.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        h.setStretchLastSection(True)

        self.video_check = QCheckBox(tr("Decode the first frame of each configuration's videos"))
        self.video_check.setChecked(True)
        self.video_check.setToolTip(tr("Checks that the videos can really be read and that the ROIs fit in them "
                                    "(about a second per configuration)"))
        self.run_button = QPushButton(tr("Check again"))
        self.run_button.clicked.connect(self.start)
        self.copy_button = QPushButton(tr("Copy report"))
        self.copy_button.setToolTip(tr("The report as text (to send to someone who helps)"))
        self.copy_button.clicked.connect(self.copy)
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.accept)
        bar = QHBoxLayout()
        bar.addWidget(self.video_check)
        bar.addStretch(1)
        for b in (self.run_button, self.copy_button, close):
            bar.addWidget(b)

        lay = QVBoxLayout(self)
        lay.addWidget(self.summary)
        lay.addWidget(self.tree, 1)
        lay.addLayout(bar)
        self.start()

    # ------------------------------------------------------------------
    def start(self):
        if self._thread is not None and self._thread.isRunning():
            return
        self.tree.clear()
        self.run_button.setEnabled(False)
        self.copy_button.setEnabled(False)
        self.summary.setText(tr("Checking…"))
        self._thread = _Run(configs_to_check(self.extra), self.video_check.isChecked(), self)
        self._thread.progress.connect(lambda t: self.summary.setText(tr("Checking: {t}").format(t=t)))
        self._thread.done.connect(self._show)
        self._thread.start()

    def _colors(self) -> dict[str, QColor]:
        dark = self.palette().color(QPalette.Window).lightness() < 128
        ok, warn, err = ("#6cc070", "#e0a030", "#ff7b72") if dark else ("#1e7d32", "#9a6400", "#c62828")
        return {D.OK: QColor(ok), D.WARN: QColor(warn), D.FAIL: QColor(err)}

    def _show(self, report: D.Report):
        self.report = report
        colors = self._colors()
        worst_first = {D.FAIL: 0, D.WARN: 1, D.OK: 2}
        for sec in report.sections():
            checks = [c for c in report.checks if c.section == sec]
            worst = min((c.status for c in checks), key=worst_first.get)
            top = QTreeWidgetItem([D.SYMBOL[worst], sec, ""])
            top.setForeground(0, colors[worst])
            f = top.font(1)
            f.setBold(True)
            top.setFont(1, f)
            self.tree.addTopLevelItem(top)
            for c in checks:
                it = QTreeWidgetItem([D.SYMBOL[c.status], c.name, c.detail])
                it.setForeground(0, colors[c.status])
                tip = c.detail + (f"\n\n→ {c.fix}" if c.fix and c.status != D.OK else "")
                for col in range(3):
                    it.setToolTip(col, tip)
                top.addChild(it)
                if c.fix and c.status != D.OK:
                    fx = QTreeWidgetItem(["", "", f"→ {c.fix}"])
                    fx.setForeground(2, colors[c.status])
                    it.addChild(fx)
                    it.setExpanded(True)
            top.setExpanded(worst != D.OK)          # problems open, sections without any closed
        n_ok, n_warn, n_fail = report.count(D.OK), report.count(D.WARN), report.count(D.FAIL)
        verdict = (tr("Everything needed is there.") if not n_fail and not n_warn else
                   tr("Ready, with warnings (see ⚠).") if not n_fail else tr("Some things must be fixed before processing (see ✗)."))
        self.summary.setText(tr("<b>{verdict}</b>  {n_ok} ok · {n_warn} warning(s) · {n_fail} problem(s)").format(verdict=verdict, n_ok=n_ok, n_warn=n_warn, n_fail=n_fail))
        self.run_button.setEnabled(True)
        self.copy_button.setEnabled(True)

    def copy(self):
        if self.report is not None:
            QGuiApplication.clipboard().setText(self.report.text())
            self.summary.setText(self.summary.text() + tr("  — report copied"))

    def closeEvent(self, ev):  # noqa: N802 (Qt API)
        if self._thread is not None and self._thread.isRunning():
            self._thread.wait(30000)                  # a frame being decoded: let it finish
        super().closeEvent(ev)

    def done(self, r):  # noqa: D102 — accept()/reject() also wait for the thread
        if self._thread is not None and self._thread.isRunning():
            self._thread.wait(30000)
        super().done(r)
