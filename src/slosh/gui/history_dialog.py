"""The processing history of a results folder (slosh.runlog), as a table.

When, who, on which computer, the video, done / failed, X̂ and Δφ, the time,
the configuration and the slosh version — newest first, with a filter.
*Open the configuration used* opens the copy of the .toml kept when that
video was processed (not the file as it is now); *Copy table* gives it to a
spreadsheet.
"""

from __future__ import annotations

from ..i18n import tr, trn

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from .. import runlog
from .commands import norm

COLUMNS = [tr("When"), tr("Who"), tr("Computer"), tr("Video"), tr("State"), "X̂ (%)", "Δφ (°)", tr("Time (s)"), tr("Configuration"), "slosh",
           "How"]


def _num(v, nd, err=None) -> str:
    if v is None:
        return "—"
    return f"{v:.{nd}f}" + (f" ± {err:.{nd}f}" if err is not None else "")


def row_texts(e: dict) -> list[str]:
    r = e.get("results") or {}
    state = e.get("state", "")
    if state == "done" and e.get("warnings"):
        state = tr("done ⚠")
    return [e.get("when", "").replace("T", " "), e.get("user", ""), e.get("computer", ""), e.get("freq", ""), state,
            _num(r.get("x_hat_pct"), 2, r.get("err_x_hat_pct")), _num(r.get("phase_deg"), 1, r.get("err_phase_deg")),
            _num(e.get("time_s"), 0), e.get("config_name", ""), e.get("slosh", ""), e.get("how", "")]


class HistoryDialog(QDialog):
    def __init__(self, folder: Path, title: str = "", parent=None):
        super().__init__(parent)
        self.folder = Path(folder)
        self.setWindowTitle(tr("Processing history") + (f" — {title}" if title else ""))
        self.resize(1150, 520)
        self.entries = list(reversed(runlog.read(self.folder)))        # newest first
        head = QLabel((trn(len(self.entries), "1 entry in <code>{file}</code>", "{n} entries in <code>{file}</code>")
                       .replace("{file}", str(self.folder / runlog.FILE))) if self.entries else
                      tr("No processing recorded yet in <code>{folder}</code>.").format(folder=self.folder))
        head.setTextFormat(Qt.RichText)
        head.setWordWrap(True)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(tr("Filter: a frequency, a name, failed, a date…"))
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._fill)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(len(COLUMNS))
        self.tree.setHeaderLabels(COLUMNS)
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.header().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.tree.currentItemChanged.connect(lambda *_: self._sync())
        self.open_button = QPushButton(tr("Open the configuration used"))
        self.open_button.setToolTip(tr("The copy of the .toml kept when this video was processed"))
        self.open_button.clicked.connect(self.open_config)
        copy = QPushButton(tr("Copy table"))
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.table_text()))
        folder = QPushButton(tr("Show the folder"))
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder))))
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.accept)
        bar = QHBoxLayout()
        bar.addWidget(self.open_button)
        bar.addStretch(1)
        bar.addWidget(folder)
        bar.addWidget(copy)
        bar.addWidget(close)
        lay = QVBoxLayout(self)
        lay.addWidget(head)
        lay.addWidget(self.filter)
        lay.addWidget(self.tree, 1)
        lay.addLayout(bar)
        self._fill("")

    def _fill(self, text: str):
        words = norm(text).split()
        self.tree.clear()
        for k, e in enumerate(self.entries):
            cells = row_texts(e)
            hay = norm(" ".join(cells) + " " + e.get("error", ""))
            if words and not all(w in hay for w in words):
                continue
            it = QTreeWidgetItem(cells)
            it.setData(0, Qt.UserRole, k)
            tip = [tr("Video: {get}").format(get=e.get('video', {}).get('path', '')), tr("Configuration file: {get}").format(get=e.get('config_file', ''))]
            if e.get("error"):
                tip.append(tr("Error: {e}").format(e=e['error']))
            if e.get("warnings"):
                tip += [f"⚠ {w}" for w in e["warnings"]]
            it.setToolTip(4, "\n".join(tip))
            for c in range(len(COLUMNS)):
                if c not in (4,):
                    it.setToolTip(c, "\n".join(tip[:2]))
            self.tree.addTopLevelItem(it)
        if self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self._sync()

    def current(self) -> dict | None:
        it = self.tree.currentItem()
        return self.entries[it.data(0, Qt.UserRole)] if it is not None else None

    def _sync(self):
        e = self.current()
        self.open_button.setEnabled(e is not None and runlog.copy_path(self.folder, e.get("config_copy")) is not None)

    def open_config(self):
        e = self.current()
        p = runlog.copy_path(self.folder, e.get("config_copy")) if e else None
        if p is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def rows(self) -> int:
        return self.tree.topLevelItemCount()

    def table_text(self) -> str:
        lines = ["\t".join(COLUMNS)]
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            lines.append("\t".join(it.text(c) for c in range(len(COLUMNS))))
        return "\n".join(lines)
