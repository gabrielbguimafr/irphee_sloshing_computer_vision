"""Home → *Rename to the pattern…*: the videos outside ``<prefix>_<freq>.mp4``.

One row per video: its name, the new name (proposed when it is unambiguous,
editable) and why. Nothing is renamed before *Rename N videos* is clicked,
and a name that is taken, invalid or still outside the pattern cannot be
ticked. The files are renamed in place, never replaced.
"""

from __future__ import annotations

from ..i18n import tr

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from .naming import Misnamed, Pattern, check_new_name

COL_OLD, COL_NEW, COL_WHY = 0, 1, 2


class RenameDialog(QDialog):
    def __init__(self, folder: Path, misnamed: list[Misnamed], names: list[str], pattern: Pattern | None,
                 parent=None):
        """``names``: every name of the folder (to refuse a name already taken)."""
        super().__init__(parent)
        self.setWindowTitle(tr("Rename videos to the pattern"))
        self.setMinimumSize(820, 320)
        self.folder = Path(folder)
        self.misnamed = list(misnamed)
        self.pattern = pattern
        self._names = {n.lower() for n in names}

        series = (tr("The videos of this series are named <b>{text}</b> ({source}).").format(text=pattern.text, source=pattern.source)
                  if pattern else tr("The videos of a series are named <b>&lt;prefix&gt;_&lt;freq&gt;.mp4</b>."))
        top = QLabel(tr("{series} These videos are outside it, so no configuration finds them (freq = Ω×1000 in 4 digits, <i>d</i> at the end for the free decay).<br><br>Renaming <b>changes the files on disk</b>: notes, spreadsheets or scripts that use the old names will not find them any more. Only the ticked rows are renamed; edit a new name with a double click.").format(series=series))
        top.setWordWrap(True)
        top.setTextFormat(Qt.RichText)

        self.table = QTableWidget(len(self.misnamed), 3)
        self.table.setHorizontalHeaderLabels([tr("Video"), tr("New name"), tr("Why")])
        self.table.verticalHeader().hide()
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                                   | QAbstractItemView.AnyKeyPressed)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(COL_OLD, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(COL_NEW, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(COL_WHY, QHeaderView.Stretch)
        self.table.blockSignals(True)
        for r, m in enumerate(self.misnamed):
            old = QTableWidgetItem(m.name)
            old.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            old.setCheckState(Qt.Checked if m.suggestion and m.sure else Qt.Unchecked)
            old.setToolTip(str(m.path))
            new = QTableWidgetItem(m.suggestion or "")
            new.setFlags(Qt.ItemIsEnabled | Qt.ItemIsEditable)
            why = QTableWidgetItem("")
            why.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(r, COL_OLD, old)
            self.table.setItem(r, COL_NEW, new)
            self.table.setItem(r, COL_WHY, why)
        self.table.blockSignals(False)
        self.table.itemChanged.connect(self._changed)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.ok_button = QPushButton(tr("Rename"))
        self.buttons.addButton(self.ok_button, QDialogButtonBox.AcceptRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.Cancel).setDefault(True)     # Enter does not rename

        lay = QVBoxLayout(self)
        lay.addWidget(top)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.buttons)
        self._validate()

    # ------------------------------------------------------------------ rows
    def _changed(self, item: QTableWidgetItem):
        if item.column() == COL_NEW:
            # a name typed is ticked if it can be used; if not, this row (not another one) is unticked
            ok = bool(item.text().strip()) and self.problem(item.row()) == ""
            self.table.blockSignals(True)
            self.table.item(item.row(), COL_OLD).setCheckState(Qt.Checked if ok else Qt.Unchecked)
            self.table.blockSignals(False)
        self._validate()

    def new_name(self, row: int) -> str:
        return self.table.item(row, COL_NEW).text().strip()

    def is_ticked(self, row: int) -> bool:
        return self.table.item(row, COL_OLD).checkState() == Qt.Checked

    def set_new_name(self, row: int, name: str):
        self.table.item(row, COL_NEW).setText(name)

    def set_ticked(self, row: int, on: bool):
        self.table.item(row, COL_OLD).setCheckState(Qt.Checked if on else Qt.Unchecked)

    def problem(self, row: int) -> str:
        """Why the new name of ``row`` cannot be used ("" if it can)."""
        m, new = self.misnamed[row], self.new_name(row)
        if not new:
            return tr("type the new name")
        if new == m.name:
            return tr("same name")
        # the folder after the renaming: the other new names count, the old names of ticked rows are freed
        others = set(self._names) - {m.name.lower()}
        for r, o in enumerate(self.misnamed):
            if r != row and self.is_ticked(r) and self.new_name(r):
                others.discard(o.name.lower())
                others.add(self.new_name(r).lower())
        if new.lower() == m.name.lower():
            others.discard(new.lower())                    # a change of case only
        return check_new_name(m.path, new, others, self.pattern)

    def _validate(self):
        bad = QColor("#e06c6c") if self.palette().color(QPalette.Window).lightness() < 128 else QColor("#b3261e")
        normal = self.palette().color(QPalette.WindowText)
        self.table.blockSignals(True)
        n = 0
        for r, m in enumerate(self.misnamed):
            p = self.problem(r)
            if p and self.is_ticked(r):
                self.set_ticked(r, False)                   # never rename to a name that cannot be used
            why = self.table.item(r, COL_WHY)
            if p and self.new_name(r):
                why.setText(p)
                why.setForeground(QBrush(bad))
            else:
                why.setText(m.reason + (f" — {m.note}" if m.note else ""))
                why.setForeground(QBrush(normal))
            why.setToolTip(why.text())
            n += self.is_ticked(r)
        self.table.blockSignals(False)
        self.ok_button.setText((tr('Rename {n} videos') if n != 1 else tr('Rename {n} video')).format(n=n) if n else tr("Rename"))
        self.ok_button.setEnabled(n > 0)

    def pairs(self) -> list[tuple[str, str]]:
        """(old name, new name) of the ticked rows."""
        return [(m.name, self.new_name(r)) for r, m in enumerate(self.misnamed)
                if self.is_ticked(r) and not self.problem(r)]
