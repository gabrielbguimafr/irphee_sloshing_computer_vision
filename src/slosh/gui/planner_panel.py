"""Plan a series: f₁ of the tank and the frequency to set on the hexapod for each Ω (Home).

Two places: the start page of Home (before the runs, no folder needed; the inputs are remembered)
and the "Plan" tab of a folder (tank and names of the series, the Ω of the folder, and which run is
recorded or processed). The computation is :mod:`slosh.planner`.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import planner as P
from ..i18n import N_, tr
from .validators import DecimalSpinBox

COLUMNS = (N_("Ω"), N_("f hexapod (Hz)"), N_("T (s)"), N_("Ω set"), N_("Video"))
STATE_COLUMN = N_("State")
EXAMPLE = "0.90:0.01:0.94  0.945:0.0025:0.96  0.97 0.98 0.99 1.00"


def _settings() -> QSettings:
    return QSettings("slosh", "slosh-gui")


class PlannerPanel(QWidget):
    """``remember``: keep the inputs between sessions (start page). ``with_state``: column State and
    the button "Ω of this folder" (tab of a folder)."""

    message = Signal(str)

    def __init__(self, remember: bool = False, with_state: bool = False, parent=None):
        super().__init__(parent)
        self.remember = remember
        self.with_state = with_state
        self.plan: P.Plan | None = None
        self.ext = ".mp4"
        self.recorded: set[str] = set()       # codes with a video in the folder
        self.processed: set[str] = set()      # codes with a result
        self.folder_omegas: list[float] = []
        self._timer = QTimer(self, singleShot=True, interval=250, timeout=self.update_plan)

        self.width_box = self._mm_box(500.0)
        self.depth_box = self._mm_box(400.0)
        self.prefix_edit = QLineEdit()
        self.prefix_edit.setPlaceholderText(tr("e.g. 064_4000"))
        self.prefix_edit.setToolTip(tr("Start of the names of the videos: <prefix>_<Ω × 1000>.mp4, e.g. "
                                       "064_4000_0950.mp4 (the names slosh recognises)"))
        for w in (self.width_box, self.depth_box):
            w.setMaximumWidth(200)
        self.prefix_edit.setMaximumWidth(260)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        form.addRow(tr("Tank width L"), self.width_box)
        form.addRow(tr("Water depth h"), self.depth_box)
        form.addRow(tr("Video names"), self.prefix_edit)

        self.mode_label = QLabel()
        self.mode_label.setObjectName("infoStrong")
        self.mode_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.mode_label.setWordWrap(True)
        mode_box = QFrame()
        mode_box.setObjectName("infoBox")
        mb = QVBoxLayout(mode_box)
        mb.setContentsMargins(12, 8, 12, 8)
        formula = QLabel(tr("First mode (Bäuerlein & Avila 2021): ω₁² = (g π / L) tanh(π h / L), "
                            "f₁ = ω₁ / 2π, g = 9.81 m/s²; then f = Ω f₁"))
        formula.setObjectName("mutedText")
        formula.setWordWrap(True)
        mb.addWidget(self.mode_label)
        mb.addWidget(formula)

        omegas_title = QLabel(tr("Ω of the runs"))
        omegas_title.setObjectName("section")
        self.omegas_edit = QPlainTextEdit()
        self.omegas_edit.setPlaceholderText(EXAMPLE)
        self.omegas_edit.setFixedHeight(self.omegas_edit.fontMetrics().lineSpacing() * 4 + 14)
        self.omegas_edit.setToolTip(tr("Single values and ranges start:step:end (end included), mixed, "
                                       "separated by spaces, new lines or ;\nExample: {example}").format(
                                           example=EXAMPLE))
        hint = QLabel(tr("Values and ranges start:step:end, e.g. {example}").format(example=EXAMPLE))
        hint.setObjectName("mutedText")
        hint.setWordWrap(True)
        self.error_label = QLabel()
        self.error_label.setObjectName("errorText")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        self.warning_label = QLabel()
        self.warning_label.setObjectName("mutedText")
        self.warning_label.setWordWrap(True)
        self.warning_label.hide()

        self.folder_button = QPushButton(tr("Ω of this folder"))
        self.folder_button.setToolTip(tr("Puts in the list the Ω of the videos of the folder (to add runs "
                                         "to the series, e.g. around the resonance)"))
        self.folder_button.clicked.connect(self.use_folder_omegas)
        self.folder_button.setVisible(with_state)
        self.clear_button = QPushButton(tr("Clear"))
        self.clear_button.clicked.connect(self.omegas_edit.clear)
        tools = QHBoxLayout()
        tools.addWidget(self.folder_button)
        tools.addWidget(self.clear_button)
        tools.addStretch(1)

        self.table = QTableWidget(0, len(COLUMNS) + (1 if with_state else 0))
        self.table.setHorizontalHeaderLabels([tr(c) for c in COLUMNS] + ([tr(STATE_COLUMN)] if with_state else []))
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        hh = self.table.horizontalHeader()
        for c in range(self.table.columnCount()):
            hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.setToolTip(tr("f hexapod: Ω f₁ rounded to {n} decimals, the value to set.\n"
                                 "Ω set: f hexapod / f₁, the Ω actually run (write it in the notes if it "
                                 "matters).").format(n=P.FREQ_DECIMALS))

        self.count_label = QLabel()
        self.count_label.setObjectName("mutedText")
        self.count_label.setWordWrap(True)
        self.copy_f_button = QPushButton(tr("Copy the frequencies"))
        self.copy_f_button.setToolTip(tr("The frequencies to set, one per line (to paste in the software of "
                                         "the hexapod)"))
        self.copy_f_button.clicked.connect(self.copy_frequencies)
        self.copy_button = QPushButton(tr("Copy the table"))
        self.copy_button.setToolTip(tr("The whole table, separated by tabs (to paste in a spreadsheet)"))
        self.copy_button.clicked.connect(self.copy_table)
        self.save_button = QPushButton(tr("Save CSV…"))
        self.save_button.clicked.connect(self.save_csv)
        bottom = QHBoxLayout()
        bottom.addWidget(self.copy_f_button)
        bottom.addWidget(self.copy_button)
        bottom.addWidget(self.save_button)
        bottom.addStretch(1)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addLayout(form)
        lay.addWidget(mode_box)
        lay.addWidget(omegas_title)
        lay.addWidget(self.omegas_edit)
        lay.addWidget(hint)
        lay.addLayout(tools)
        lay.addWidget(self.error_label)
        lay.addWidget(self.warning_label)
        lay.addWidget(self.count_label)
        lay.addLayout(bottom)                 # above the table: in sight without scrolling
        lay.addWidget(self.table, 1)

        if remember:
            self._restore()
        for box in (self.width_box, self.depth_box):
            box.valueChanged.connect(self._changed)
        self.prefix_edit.textChanged.connect(self._changed)
        self.omegas_edit.textChanged.connect(self._changed)
        self.update_plan()

    @staticmethod
    def _mm_box(value: float) -> DecimalSpinBox:
        b = DecimalSpinBox()
        b.setRange(1.0, 100000.0)
        b.setDecimals(1)
        b.setSuffix(" mm")
        b.setValue(value)
        b.setKeyboardTracking(False)
        return b

    # ------------------------------------------------------------------ state
    def _restore(self):
        s = _settings()
        try:
            self.width_box.setValue(float(s.value("planner/width_mm", 500.0)))
            self.depth_box.setValue(float(s.value("planner/depth_mm", 400.0)))
        except (TypeError, ValueError):
            pass
        self.prefix_edit.setText(str(s.value("planner/prefix", "") or ""))
        self.omegas_edit.setPlainText(str(s.value("planner/omegas", "") or ""))

    def _save(self):
        s = _settings()
        s.setValue("planner/width_mm", self.width_box.value())
        s.setValue("planner/depth_mm", self.depth_box.value())
        s.setValue("planner/prefix", self.prefix_edit.text())
        s.setValue("planner/omegas", self.omegas_edit.toPlainText())

    def _changed(self, *_a):
        self._timer.start()

    def set_series(self, width_mm: float, depth_mm: float, prefix: str, ext: str,
                   omegas: list[float], recorded: set[str], processed: set[str]):
        """Tab of a folder: the tank and the names of its series, its Ω, what is recorded/processed."""
        for box, v in ((self.width_box, width_mm), (self.depth_box, depth_mm)):
            box.blockSignals(True)
            box.setValue(float(v))
            box.blockSignals(False)
        self.prefix_edit.blockSignals(True)
        self.prefix_edit.setText(prefix.rstrip("_"))
        self.prefix_edit.blockSignals(False)
        self.ext = ext or ".mp4"
        self.folder_omegas = sorted(omegas)
        self.recorded, self.processed = set(recorded), set(processed)
        self.folder_button.setEnabled(bool(omegas))
        if not self.omegas_edit.toPlainText().strip():
            self.omegas_edit.blockSignals(True)
            self.omegas_edit.setPlainText(P.format_omegas(self.folder_omegas))
            self.omegas_edit.blockSignals(False)
        self.update_plan()

    def use_folder_omegas(self):
        self.omegas_edit.setPlainText(P.format_omegas(self.folder_omegas))

    # ------------------------------------------------------------------ computation
    def update_plan(self):
        self._timer.stop()
        if self.remember:
            self._save()
        try:
            omegas = P.parse_omegas(self.omegas_edit.toPlainText())
            self.error_label.hide()
        except ValueError as e:
            omegas = []
            self.error_label.setText(str(e))
            self.error_label.show()
        try:
            self.plan = P.plan(self.width_box.value(), self.depth_box.value(), omegas,
                               self.prefix_edit.text(), self.ext)
        except ValueError as e:                         # (the boxes do not take 0 or less)
            self.plan = None
            self.mode_label.setText(str(e))
            self._fill([])
            return
        p = self.plan
        self.mode_label.setText(tr("ω₁ = {w:.4f} rad/s   ·   f₁ = {f:.4f} Hz   ·   T₁ = {t:.3f} s").format(
            w=p.omega1, f=p.f1, t=p.period1))
        self.warning_label.setText("\n".join("⚠ " + w for w in p.warnings))
        self.warning_label.setVisible(bool(p.warnings))
        self._fill(p.runs)

    def state_of(self, code: str) -> str:
        if code in self.processed:
            return tr("processed")
        if code in self.recorded:
            return tr("recorded")
        return tr("to record")

    def _fill(self, runs):
        t = self.table
        t.setRowCount(len(runs))
        for i, r in enumerate(runs):
            cells = [P._fmt_omega(r.omega), f"{r.f_set:.{P.FREQ_DECIMALS}f}", f"{r.period:.4f}",
                     f"{r.omega_set:.4f}", r.video]
            if self.with_state:
                cells.append(self.state_of(r.code))
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                if c < 4:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if c == 1:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                t.setItem(i, c, it)
        if runs:
            todo = sum(1 for r in runs if r.code not in self.recorded) if self.with_state else len(runs)
            text = tr("{n} runs · f from {a:.4f} to {b:.4f} Hz").format(
                n=len(runs), a=min(r.f_set for r in runs), b=max(r.f_set for r in runs))
            if self.with_state:
                text += "  ·  " + tr("{n} to record").format(n=todo)
            self.count_label.setText(text)
        else:
            self.count_label.setText(tr("Type the Ω of the runs above to get the frequencies."))
        for b in (self.copy_f_button, self.copy_button, self.save_button):
            b.setEnabled(bool(runs))

    # ------------------------------------------------------------------ output
    def _status(self) -> dict[str, str] | None:
        if not self.with_state or self.plan is None:
            return None
        return {r.code: self.state_of(r.code) for r in self.plan.runs}

    def copy_frequencies(self):
        if self.plan and self.plan.runs:
            QGuiApplication.clipboard().setText(P.frequencies_text(self.plan))
            self.message.emit(tr("{n} frequencies copied").format(n=len(self.plan.runs)))

    def copy_table(self):
        if self.plan and self.plan.runs:
            QGuiApplication.clipboard().setText(P.table_text(self.plan, "\t", self._status()))
            self.message.emit(tr("Table copied ({n} runs)").format(n=len(self.plan.runs)))

    def save_csv(self, path: str | None = None):
        if not (self.plan and self.plan.runs):
            return None
        if path is None:
            name = (P.video_prefix(self.prefix_edit.text()) or "plan_") + "frequencies.csv"
            path, _ = QFileDialog.getSaveFileName(self, tr("Save the plan"), str(Path.home() / name),
                                                  tr("CSV (*.csv)"))
            if not path:
                return None
        Path(path).write_text(P.table_text(self.plan, ";", self._status()), encoding="utf-8")
        self.message.emit(tr("Saved {path}").format(path=path))
        return Path(path)
