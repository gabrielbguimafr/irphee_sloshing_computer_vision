"""The keyboard shortcuts of the program, in one list (Help → Keyboard shortcuts, Ctrl+/).

:data:`SHORTCUTS` is the reference (where, keys, what); the test of this
module checks it against the shortcuts the windows really define, so the
list cannot drift from the code.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLineEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout

SHORTCUTS: list[tuple[str, str, str]] = [
    ("Anywhere", "Ctrl+K", "Command palette: go to a page, a frequency, an action…"),
    ("Anywhere", "Ctrl+/", "This list of shortcuts"),
    ("Anywhere", "Ctrl+O", "Open the folder of the videos"),
    ("Anywhere", "F5", "Refresh the folder"),
    ("Anywhere", "Ctrl+L", "Configuration library"),
    ("Anywhere", "Ctrl+E", "Export the replay"),
    ("Anywhere", "F1", "Manual (PDF)"),
    ("Anywhere", "Shift+F1", "This page in the manual"),
    ("Anywhere", "Ctrl+Q", "Quit"),
    ("Anywhere", "Ctrl+1 … Ctrl+7", "Home, Configuration, Calibration, Processing, Results, Damping, Duffing"),
    ("Home", "Backspace", "The parent folder"),
    ("Home", "Ctrl+Shift+C", "Copy the paths of the selected files"),
    ("Home", "Drop a folder", "Open it (a file: its folder, with the file selected)"),
    ("Configuration", "Ctrl+S", "Save"),
    ("Configuration", "Ctrl+Z", "Undo (in a field: its typing first)"),
    ("Configuration", "Ctrl+Y / Ctrl+Shift+Z", "Redo"),
    ("Calibration", "Ctrl+Z", "Undo a click or a choice"),
    ("Calibration", "Ctrl+Y / Ctrl+Shift+Z", "Redo"),
    ("Calibration", "F", "Fit the surface ROI"),
    ("Calibration", "Esc", "Stop marking points"),
    ("Calibration", "Wheel / drag", "Zoom where the mouse is / move the image"),
    ("Processing", "F11", "Animation only (hide the panels); again to bring them back"),
    ("Processing", "Double-click the animation", "Animation only"),
    ("Processing", "← / →", "Replay: one frame back / forward (after clicking the animation)"),
    ("Processing", "Shift+← / Shift+→", "Replay: 10 frames"),
    ("Processing", "Double-click a running video", "Follow it (several videos at once)"),
    ("Results", "Click a point of a response curve", "Its frequency: series, η, replay, video"),
    ("Results", "Drop files or folders", "Add them to the plots"),
]


class ShortcutsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Keyboard shortcuts")
        self.resize(620, 560)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter…")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._fill)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["Keys", "What"])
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
