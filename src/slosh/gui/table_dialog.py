"""Results → a table from elsewhere: which columns make the curves, and on which plot.

Top: the sheet (workbooks) and the first rows of the table. Middle: the
curves, one row each — X, Y, error (optional) and the legend. Bottom: the
plot they go on (the plot of the tables, or a slosh response curve / time
series to compare with), markers or lines, and factors for the units.
*Apply* draws it on the page behind without closing; *Cancel* puts back
what there was.
"""

from __future__ import annotations

from ..i18n import tr

import copy

from PySide6.QtCore import Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from .results_data import GROUP_NAMES, VIEWS, ResultSet
from .tables import CurveSpec, TablePlot, guess_curves
from .validators import DecimalSpinBox

PREVIEW_ROWS = 200
STYLES = [("markers", tr("Markers (measured points)")), ("line", tr("Line")), ("both", tr("Markers and line"))]
COL_X, COL_Y, COL_ERR, COL_LABEL = range(4)


class _ScaleBox(DecimalSpinBox):
    """A factor: "." or "," typed, shown without trailing zeros (0.2, not 0,200000)."""

    def textFromValue(self, v):  # noqa: N802 (Qt API)
        return f"{v:.10g}"


def _scale_box(tip: str) -> QDoubleSpinBox:
    b = _ScaleBox()
    b.setDecimals(8)
    b.setRange(-1e9, 1e9)
    b.setValue(1.0)
    b.setSingleStep(0.1)
    b.setToolTip(tip)
    return b


class TableDialog(QDialog):
    def __init__(self, rs: ResultSet, current_view: str | None = None, parent=None, apply=None,
                 new: bool = False):
        """``rs``: a table set; ``current_view``: the plot shown on the page, proposed
        when the table is ``new``; ``apply(plots)``: draws ``plots`` on the page."""
        super().__init__(parent)
        self.rs = rs
        self.apply_cb = apply
        self.original = copy.deepcopy(rs.plots)
        self.plots: list[TablePlot] = copy.deepcopy(rs.plots)
        self.applied = False
        self._loading = False
        self.setWindowTitle(tr("Plot the table {name}").format(name=rs.source.name))
        self.setMinimumSize(860, 620)

        self.sheet_box = QComboBox()
        for t in rs.tables:
            self.sheet_box.addItem(t.sheet or t.name)
        self.sheet_box.currentIndexChanged.connect(self._show_table)
        top = QHBoxLayout()
        self.sheet_label = QLabel(tr("Sheet:"))
        top.addWidget(self.sheet_label)
        top.addWidget(self.sheet_box)
        top.addStretch(1)
        self.sheet_label.setVisible(len(rs.tables) > 1)
        self.sheet_box.setVisible(len(rs.tables) > 1)
        self.info = QLabel()
        self.info.setObjectName("mutedText")
        top.addWidget(self.info)

        self.preview = QTableWidget()
        self.preview.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.preview.setSelectionMode(QAbstractItemView.NoSelection)
        self.preview.setFocusPolicy(Qt.NoFocus)
        self.preview.verticalHeader().setDefaultSectionSize(20)

        # ---- curves
        cbox = QGroupBox(tr("Curves"))
        self.curves = QTableWidget(0, 4)
        self.curves.setHorizontalHeaderLabels(["X", "Y", tr("Error bar"), tr("Legend")])
        self.curves.verticalHeader().hide()
        self.curves.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.curves.setSelectionMode(QAbstractItemView.SingleSelection)
        h = self.curves.horizontalHeader()
        for c in (COL_X, COL_Y, COL_ERR):
            h.setSectionResizeMode(c, QHeaderView.Interactive)      # widths set by _fit_columns
        h.setSectionResizeMode(COL_LABEL, QHeaderView.Stretch)
        self.add_button = QPushButton(tr("Add curve"))
        self.add_button.clicked.connect(self._add_curve)
        self.remove_button = QPushButton(tr("Remove curve"))
        self.remove_button.clicked.connect(self._remove_curve)
        self.guess_button = QPushButton(tr("Guess again"))
        self.guess_button.setToolTip(tr("Columns named Ω / omega / f/f1 / freq / time are x; each takes the columns "
                                     "on its right (one curve each; a column named err / std / σ is its error bar)"))
        self.guess_button.clicked.connect(self._guess)
        cb = QHBoxLayout()
        cb.addWidget(self.add_button)
        cb.addWidget(self.remove_button)
        cb.addStretch(1)
        cb.addWidget(self.guess_button)
        cl = QVBoxLayout(cbox)
        cl.addWidget(self.curves)
        cl.addLayout(cb)

        # ---- where and how
        wbox = QGroupBox(tr("Plot"))
        self.target_box = QComboBox()
        self.target_box.setModel(self._targets_model())
        self.target_box.setMaxVisibleItems(24)
        self.target_box.setToolTip(tr("The plot of the tables, or a slosh plot to compare with (e.g. a paper's "
                                   "response curve over Horizontal CM amplitude X̂)"))
        self.style_box = QComboBox()
        for key, text in STYLES:
            self.style_box.addItem(text, key)
        self.x_scale = _scale_box(tr("Multiplies x (units): e.g. a frequency in Hz → Ω: × 1 / f₁"))
        self.y_scale = _scale_box(tr("Multiplies y and its error (units): e.g. mm → % of a 500 mm wide tank: × 0.2"))
        f = QFormLayout(wbox)
        f.addRow(tr("Plot on"), self.target_box)
        f.addRow(tr("Style"), self.style_box)
        sc = QHBoxLayout()
        sc.addWidget(QLabel("x ×"))
        sc.addWidget(self.x_scale)
        sc.addSpacing(16)
        sc.addWidget(QLabel("y ×"))
        sc.addWidget(self.y_scale)
        sc.addStretch(1)
        f.addRow(tr("Units"), sc)
        for w in (self.target_box, self.style_box):
            w.currentIndexChanged.connect(self._plot_changed)
        for w in (self.x_scale, self.y_scale):
            w.valueChanged.connect(self._plot_changed)

        hint = QLabel(tr("Rows where x or y is empty or text are left out. The legend is the name of the entry "
                      "on the left of the Results page (double-click there to rename it) unless one is typed here."))
        hint.setObjectName("mutedText")
        hint.setWordWrap(True)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.Apply)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.Apply).clicked.connect(self.apply)
        self.buttons.button(QDialogButtonBox.Apply).setToolTip(tr("Draw it on the page without closing"))

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.preview, 3)
        lay.addWidget(cbox, 2)
        lay.addWidget(wbox)
        lay.addWidget(hint)
        lay.addWidget(self.buttons)

        # a new table goes on the plot shown on the page (to compare with it)
        if new and current_view and current_view != "other":
            for pl in self.plots:
                pl.target = current_view
                pl.style = "markers" if current_view.startswith("r_") else "line"
        self._show_table(0)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _targets_model() -> QStandardItemModel:
        m = QStandardItemModel()
        group = None
        for v in VIEWS:
            if v.group != group:
                group = v.group
                head = QStandardItem(GROUP_NAMES[group])
                head.setFlags(Qt.NoItemFlags)
                f = head.font()
                f.setBold(True)
                head.setFont(f)
                m.appendRow(head)
            it = QStandardItem("    " + (tr("Its own plot: ") + v.title if v.key == "other" else v.title))
            it.setData(v.key, Qt.UserRole)
            m.appendRow(it)
        return m

    @property
    def table(self):
        return self.rs.tables[self.sheet_box.currentIndex() if self.sheet_box.currentIndex() >= 0 else 0]

    @property
    def plot(self) -> TablePlot:
        return self.plots[self.sheet_box.currentIndex() if self.sheet_box.currentIndex() >= 0 else 0]

    def _column_box(self, value: int | None, optional: bool, row_number: bool = False) -> QComboBox:
        b = QComboBox()
        b.setSizeAdjustPolicy(QComboBox.AdjustToContents)     # the whole column name
        if optional:
            b.addItem("—", None)
        if row_number:
            b.addItem(tr("row number"), -1)
        for j in self.table.numeric:
            b.addItem(self.table.columns[j], j)
        i = b.findData(value)
        b.setCurrentIndex(i if i >= 0 else 0)
        longest = max((b.itemText(k) for k in range(b.count())), key=len, default="")
        b.setMinimumWidth(min(320, b.fontMetrics().horizontalAdvance(longest) + 48))   # + arrow and padding
        b.currentIndexChanged.connect(self._curves_changed)
        return b

    # ------------------------------------------------------------------ filling
    def _show_table(self, _i=None):
        self._loading = True
        t = self.table
        n = min(len(t.data), PREVIEW_ROWS)
        self.preview.clear()
        self.preview.setRowCount(n)
        self.preview.setColumnCount(len(t.columns))
        self.preview.setHorizontalHeaderLabels(t.columns)
        for i in range(n):
            for j in range(len(t.columns)):
                v = t.data[i, j]
                it = QTableWidgetItem("" if v != v else f"{v:.6g}")
                it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.preview.setItem(i, j, it)
        self.preview.resizeColumnsToContents()
        more = tr(" (first {PREVIEW_ROWS} shown)").format(PREVIEW_ROWS=PREVIEW_ROWS) if len(t.data) > PREVIEW_ROWS else ""
        skipped = tr(" · {skipped} rows without numbers left out").format(skipped=t.skipped) if t.skipped else ""
        self.info.setText(tr("{len} rows × {len2} columns{more}{skipped}").format(len=len(t.data), len2=len(t.columns), more=more, skipped=skipped))
        self._fill_curves()
        pl = self.plot
        i = self.target_box.findData(pl.target)
        self.target_box.setCurrentIndex(i if i >= 0 else 0)
        self.style_box.setCurrentIndex(max(0, self.style_box.findData(pl.style)))
        self.x_scale.setValue(pl.x_scale)
        self.y_scale.setValue(pl.y_scale)
        self._loading = False

    def _fill_curves(self):
        was = self._loading
        self._loading = True
        self.curves.setRowCount(0)
        for spec in self.plot.curves:
            self._append_row(spec)
        self._loading = was
        self._update_buttons()

    def _append_row(self, spec: CurveSpec):
        r = self.curves.rowCount()
        self.curves.insertRow(r)
        self.curves.setCellWidget(r, COL_X, self._column_box(spec.x, False, row_number=True))
        self.curves.setCellWidget(r, COL_Y, self._column_box(spec.y, False))
        self.curves.setCellWidget(r, COL_ERR, self._column_box(spec.err, True))
        e = QLineEdit(spec.label)
        e.setPlaceholderText(tr("automatic"))
        e.textChanged.connect(self._curves_changed)
        self.curves.setCellWidget(r, COL_LABEL, e)
        self._fit_columns()

    def _fit_columns(self):
        """The combo boxes are cell widgets: Qt does not size the columns for them."""
        for c in (COL_X, COL_Y, COL_ERR):
            widths = [max(w.sizeHint().width(), w.minimumWidth())
                      for w in (self.curves.cellWidget(r, c) for r in range(self.curves.rowCount()))]
            head = self.curves.horizontalHeader().sectionSizeFromContents(c).width()
            self.curves.setColumnWidth(c, max(widths + [head]) + 8)

    # ------------------------------------------------------------------ editing
    def _read_curves(self) -> list[CurveSpec]:
        out = []
        for r in range(self.curves.rowCount()):
            x = self.curves.cellWidget(r, COL_X).currentData()
            y = self.curves.cellWidget(r, COL_Y).currentData()
            err = self.curves.cellWidget(r, COL_ERR).currentData()
            if y is None:
                continue
            out.append(CurveSpec(-1 if x is None else x, y, err, self.curves.cellWidget(r, COL_LABEL).text().strip()))
        return out

    def _curves_changed(self, *_):
        if self._loading:
            return
        self.plot.curves = self._read_curves()
        self._update_buttons()

    def _plot_changed(self, *_):
        if self._loading:
            return
        pl = self.plot
        pl.target = self.target_box.currentData() or "other"
        pl.style = self.style_box.currentData()
        pl.x_scale, pl.y_scale = self.x_scale.value(), self.y_scale.value()

    def _add_curve(self):
        num = self.table.numeric
        if not num:
            return
        used = {c.y for c in self.plot.curves}
        y = next((j for j in num if j not in used and j != (num[0] if len(num) > 1 else None)), num[-1])
        x = self.plot.curves[-1].x if self.plot.curves else (num[0] if len(num) > 1 else -1)
        self._append_row(CurveSpec(x, y))
        self._curves_changed()

    def _remove_curve(self):
        r = self.curves.currentRow()
        if r < 0:
            r = self.curves.rowCount() - 1
        if r >= 0:
            self.curves.removeRow(r)
            self._curves_changed()

    def _guess(self):
        self.plot.curves = guess_curves(self.table)
        self._fill_curves()

    def _update_buttons(self):
        self.remove_button.setEnabled(self.curves.rowCount() > 0)
        self.add_button.setEnabled(bool(self.table.numeric))

    # ------------------------------------------------------------------ result
    def apply(self):
        self.applied = True
        if self.apply_cb is not None:
            self.apply_cb(copy.deepcopy(self.plots))

    def accept(self):
        self.rs.plots = copy.deepcopy(self.plots)
        super().accept()

    def reject(self):
        if self.applied and self.apply_cb is not None:
            self.apply_cb(copy.deepcopy(self.original))         # back to what there was
        super().reject()
