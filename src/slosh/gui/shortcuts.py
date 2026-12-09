"""The keyboard shortcuts of the program, in one list (Help → Keyboard shortcuts, Ctrl+/).

:data:`SHORTCUTS` is the reference (where, keys, what); the test of this
module checks it against the shortcuts the windows really define, so the
list cannot drift from the code.
"""

from __future__ import annotations

from ..i18n import tr

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLineEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout

SHORTCUTS: list[tuple[str, str, str]] = [
    (tr("Anywhere"), "Ctrl+K", tr("Command palette: go to a page, a frequency, an action…")),
    (tr("Anywhere"), "Ctrl+/", tr("This list of shortcuts")),
    (tr("Anywhere"), "Ctrl+O", tr("Open the folder of the videos")),
    (tr("Anywhere"), "F5", tr("Refresh the folder")),
    (tr("Anywhere"), "Ctrl+L", tr("Configuration library")),
    (tr("Anywhere"), "Ctrl+E", tr("Export the replay")),
    (tr("Anywhere"), "F1", tr("Manual (PDF)")),
    (tr("Anywhere"), "Shift+F1", tr("This page in the manual")),
    (tr("Anywhere"), "Ctrl+Q", tr("Quit")),
    (tr("Anywhere"), "Ctrl+1 … Ctrl+7", tr("Home, Configuration, Calibration, Processing, Results, Damping, Duffing")),
    (tr("Home"), "Backspace", tr("The parent folder")),
    (tr("Home"), "Ctrl+Shift+C", tr("Copy the paths of the selected files")),
    (tr("Home"), tr("Drop a folder"), tr("Open it (a file: its folder, with the file selected)")),
    (tr("Configuration"), "Ctrl+S", tr("Save")),
    (tr("Configuration"), "Ctrl+Z", tr("Undo (in a field: its typing first)")),
    (tr("Configuration"), "Ctrl+Y / Ctrl+Shift+Z", tr("Redo")),
    (tr("Calibration"), "Ctrl+Z", tr("Undo a click or a choice")),
    (tr("Calibration"), "Ctrl+Y / Ctrl+Shift+Z", tr("Redo")),
    (tr("Calibration"), "F", tr("Fit the surface ROI")),
    (tr("Calibration"), "Esc", tr("Stop marking points")),
    (tr("Calibration"), tr("Wheel / drag"), tr("Zoom where the mouse is / move the image")),
    (tr("Processing"), "F11", tr("Animation only (hide the panels); again to bring them back")),
    (tr("Processing"), tr("Double-click the animation"), tr("Animation only")),
    (tr("Processing"), "← / →", tr("Replay: one frame back / forward (after clicking the animation)")),
    (tr("Processing"), "Shift+← / Shift+→", tr("Replay: 10 frames")),
    (tr("Processing"), tr("Double-click a running video"), tr("Follow it (several videos at once)")),
    (tr("Results"), tr("Click a point of a response curve"), tr("Its frequency: series, η, replay, video")),
    (tr("Results"), tr("Drop files or folders"), tr("Add them to the plots")),
]


class ShortcutsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Keyboard shortcuts"))
        self.resize(620, 560)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(tr("Filter…"))
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._fill)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels([tr("Keys"), tr("What")])
        self.tree.setRootIsDecorated(True)
        self.tree.setColumnWidth(0, 220)
        lay = QVBoxLayout(self)
        lay.addWidget(self.filter)
        lay.addWidget(self.tree, 1)
        self._fill("")

    def _fill(self, text: str):
        from .commands import norm
        words = norm(text).split()
        self.tree.clear()
        groups: dict[str, QTreeWidgetItem] = {}
        for where, keys, what in SHORTCUTS:
            if words and not all(w in norm(f"{where} {keys} {what}") for w in words):
                continue
            g = groups.get(where)
            if g is None:
                g = groups[where] = QTreeWidgetItem([where, ""])
                f = g.font(0)
                f.setBold(True)
                g.setFont(0, f)
                g.setFlags(Qt.ItemIsEnabled)
                self.tree.addTopLevelItem(g)
            g.addChild(QTreeWidgetItem([keys, what]))
        self.tree.expandAll()

    def rows(self) -> int:
        return sum(self.tree.topLevelItem(i).childCount() for i in range(self.tree.topLevelItemCount()))
