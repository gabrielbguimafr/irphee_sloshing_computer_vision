"""Summary at the end of a queue: one row per video processed since Start.

Video, Ω, status, X̂ / Δφ / Ŷ (and θ̂ with the rotation analysis), time and
the quality warnings (:mod:`slosh.quality`) or the error. The rows with a
warning or a failure come out coloured, so a bad video is seen without
opening each one. *Show in Results* opens the Results page; *Copy table*
puts the table on the clipboard (tab separated, for a spreadsheet).

The same table can be made from the processing history (:func:`history_rows`):
Home shows the summary of the last run of a series that way, after the
program was closed.

The dialog is not modal: the program goes on while it is open.
"""

from __future__ import annotations

from ..i18n import tr

import math
import time

from PySide6.QtCore import Qt, Signal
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

from ..pipeline import omega_nondim
from .jobs import JobQueue

STATUS = {"done": "Done", "failed": "Failed", "stopped": "Stopped"}


def _num(v, nd: int, err=None) -> str:
    if v is None or not math.isfinite(v):
        return "—"
    s = f"{v:.{nd}f}"
    return s + (f" ± {err:.{nd}f}" if err is not None and math.isfinite(err) else "")


def summary_rows(queue: JobQueue) -> list[dict]:
    """The videos of the last session, in the order they finished."""
    rows = []
    for i in queue.session:
        j = queue.jobs[i]
        r = j.result or {}
        om = omega_nondim(j.freq)
        if j.state == "failed":
            notes = [tr("error: {message}").format(message=j.message)] if j.message else ["error"]
        elif j.state == "stopped":
            notes = [tr("stopped by the user (nothing saved)")]
        else:
            notes = list(j.warnings)
        rows.append({
            "index": i, "video": j.name, "freq": j.freq, "omega": om, "state": j.state,
            "x_hat": _num(r.get("x_hat_pct"), 2, r.get("err_x_hat_pct")),
            "phase": _num(r.get("phase_deg"), 1, r.get("err_phase_deg")),
            "y_hat": _num(r.get("y_hat_pct"), 2, r.get("err_y_hat_pct")),
            "theta": _num(r.get("theta_hat_deg"), 3, r.get("err_theta_hat_deg")),
            "rotation": "rotation" in r.get("analyses", ()),
            "time": _num(r.get("time_s"), 0),
            "notes": notes,
        })
    return rows


def history_rows(entries: list[dict]) -> list[dict]:
    """The rows of :func:`summary_rows` from lines of the processing history (slosh.runlog)."""
    from pathlib import Path
    rows = []
    for k, e in enumerate(entries):
        r = e.get("results") or {}
        freq = str(e.get("freq", ""))
        path = (e.get("video") or {}).get("path") or ""
        state = e.get("state", "")
        notes = ([tr("error: {get}").format(get=e.get('error'))] if e.get("error") else ["error"]) if state == "failed" \
            else list(e.get("warnings") or [])
        try:
            om = omega_nondim(freq)
        except (TypeError, ValueError):
            om = float("nan")
        rows.append({
            "index": k, "video": Path(path).name if path else freq, "freq": freq, "omega": om, "state": state,
            "x_hat": _num(r.get("x_hat_pct"), 2, r.get("err_x_hat_pct")),
            "phase": _num(r.get("phase_deg"), 1, r.get("err_phase_deg")),
            "y_hat": _num(r.get("y_hat_pct"), 2, r.get("err_y_hat_pct")),
            "theta": _num(r.get("theta_hat_deg"), 3, r.get("err_theta_hat_deg")),
            "rotation": "rotation" in (e.get("analyses") or ()),
            "time": _num(e.get("time_s"), 0),
            "notes": notes,
        })
    return rows


def headline(rows: list[dict]) -> str:
    n = {s: sum(r["state"] == s for r in rows) for s in STATUS}
    warn = sum(r["state"] == "done" and bool(r["notes"]) for r in rows)
    parts = [tr("{n} done").format(n=n['done'])]
    if n["failed"]:
        parts.append(tr("{n} failed").format(n=n['failed']))
    if n["stopped"]:
        parts.append(tr("{n} stopped").format(n=n['stopped']))
    parts.append(tr("{warn} with warnings").format(warn=warn) if warn else tr("no quality warning"))
    return " · ".join(parts)


class QueueSummaryDialog(QDialog):
    show_results = Signal()

    COLUMNS = [tr("Video"), "Ω", tr("Status"), "X̂ (%)", "Δφ (°)", "Ŷ (%)", "θ̂ (°)", tr("Time (s)"), tr("Warnings")]

    def __init__(self, queue: JobQueue | None, title: str, parent=None, show_again: bool = True,
                 rows: list[dict] | None = None, when: str | None = None):
        """The videos of the last session of ``queue``, or ``rows`` (:func:`history_rows`) finished at
        ``when``."""
        super().__init__(parent)
        self.setWindowTitle(tr("Queue summary") if rows is None else tr("Summary of the last run"))
        self.setModal(False)
        self.resize(980, 420)
        self.rows = summary_rows(queue) if rows is None else rows

        head = QLabel(tr("<b>{title}</b><br>{headline}  ·  {v}").format(title=title, headline=headline(self.rows), v=when or time.strftime('%H:%M')))
        head.setTextFormat(Qt.RichText)
        head.setWordWrap(True)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(len(self.COLUMNS))
        self.tree.setHeaderLabels(self.COLUMNS)
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setUniformRowHeights(True)
        dark = self.palette().color(QPalette.Window).lightness() < 128
        warn, err = (QColor("#e0a030"), QColor("#ff7b72")) if dark else (QColor("#9a6400"), QColor("#c62828"))
        for r in self.rows:
            notes = "; ".join(r["notes"]) if r["notes"] else "—"
            om = f"{r['omega']:.3f}" if r["omega"] == r["omega"] else r["freq"]
            it = QTreeWidgetItem([r["video"], om, STATUS.get(r["state"], r["state"]), r["x_hat"], r["phase"],
                                  r["y_hat"], r["theta"] if r["rotation"] else "—", r["time"], notes])
            it.setToolTip(8, "\n".join(r["notes"]) if r["notes"] else tr("No quality warning"))
            color = err if r["state"] == "failed" else warn if (r["notes"] or r["state"] == "stopped") else None
            if color is not None:
                for c in (2, 8):
                    it.setForeground(c, color)
            for c in (1, 3, 4, 5, 6, 7):
                it.setTextAlignment(c, Qt.AlignRight | Qt.AlignVCenter)
            self.tree.addTopLevelItem(it)
        if not any(r["rotation"] for r in self.rows):
            self.tree.setColumnHidden(6, True)
        hdr = self.tree.header()
        hdr.setStretchLastSection(True)
        for c in range(len(self.COLUMNS) - 1):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeToContents)

        self.again = QCheckBox(tr("Show this summary at the end of every queue"))
        self.again.setChecked(show_again)
        self.again.setVisible(rows is None)
        self.results_button = results = QPushButton(tr("Show in Results"))
        results.clicked.connect(self.show_results.emit)
        results.clicked.connect(self.close)
        copy = QPushButton(tr("Copy table"))
        copy.setToolTip(tr("Copy the table (tab separated) to paste it in a spreadsheet"))
        copy.clicked.connect(self.copy_table)
        close = QPushButton(tr("Close"))
        close.setDefault(True)
        close.clicked.connect(self.close)

        bar = QHBoxLayout()
        bar.addWidget(self.again)
        bar.addStretch(1)
        bar.addWidget(copy)
        bar.addWidget(results)
        bar.addWidget(close)
        lay = QVBoxLayout(self)
        lay.addWidget(head)
        lay.addWidget(self.tree, 1)
        lay.addLayout(bar)

    def table_text(self) -> str:
        cols = [c for c in range(len(self.COLUMNS)) if not self.tree.isColumnHidden(c)]
        lines = ["\t".join(self.COLUMNS[c] for c in cols)]
        for r in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(r)
            lines.append("\t".join(it.text(c) for c in cols))
        return "\n".join(lines)

    def copy_table(self):
        QGuiApplication.clipboard().setText(self.table_text())
