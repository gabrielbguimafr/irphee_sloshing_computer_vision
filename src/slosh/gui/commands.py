"""Command palette (Ctrl+K): type a few letters, go straight there.

"0960" → the series, the queue line, the η map or the replay of that video;
"damping", "amortecimento" → the Damping page; "calib" → the Calibration
page; "outdated", "start", "theme", a recent folder, a configuration… The
main window gives the list of commands (:meth:`MainWindow.commands`), built
when the palette opens, so it always reflects what is loaded.

:func:`search` (no Qt) ranks the commands: every word typed must appear in
the label or in the keywords (accents and case ignored; Portuguese and
French words are among the keywords); a label that starts with what was
typed comes first, then a word of the label that does, then the rest.
:class:`CommandPalette` is the window: Enter runs the first one (or the
one chosen with ↑ ↓), Esc closes.
"""

from __future__ import annotations

from ..i18n import tr

import unicodedata
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

MAX_SHOWN = 60


@dataclass
class Command:
    label: str                          # what is shown ("Go to Damping")
    run: Callable[[], object]
    group: str = ""                     # "Page", "Video", "Action"… (shown on the right)
    keywords: str = ""                  # other words that find it (pt / fr, synonyms)
    shortcut: str = ""                  # shown on the right, e.g. "Ctrl+O"
    enabled: bool = True
    tip: str = ""


def norm(text: str) -> str:
    """Lower case, without accents: 'Calibração' -> 'calibracao'."""
    t = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in t if not unicodedata.combining(c))


def search(commands: list[Command], query: str, limit: int = MAX_SHOWN) -> list[Command]:
    words = norm(query).split()
    if not words:
        return [c for c in commands if c.enabled][:limit]
    scored = []
    for i, c in enumerate(commands):
        if not c.enabled:
            continue
        label = norm(c.label)
        hay = label + " " + norm(c.keywords) + " " + norm(c.group)
        if not all(w in hay for w in words):
            continue
        first = words[0]
        rank = (0 if label.startswith(first) else
                1 if any(p.startswith(first) for p in label.replace("·", " ").replace("—", " ").split()) else
                2 if first in label else 3)
        scored.append((rank, i, c))
    scored.sort(key=lambda t: (t[0], t[1]))
    return [c for _r, _i, c in scored[:limit]]


class CommandPalette(QDialog):
    """A search box over the commands of the window."""

    def __init__(self, commands: list[Command], parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Go to…"))
        self.setModal(True)
        self.resize(640, 420)
        self.commands = commands
        self.chosen: Command | None = None
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(tr("Type a page, a frequency (0960), an action… — Enter runs, Esc closes"))
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(self._fill)
        self.edit.returnPressed.connect(self.run_current)
        self.edit.installEventFilter(self)
        self.list = QListWidget()
        self.list.setUniformItemSizes(True)
        self.list.itemActivated.connect(lambda _it: self.run_current())
        self.hint = QLabel()
        self.hint.setObjectName("mutedText")
        lay = QVBoxLayout(self)
        lay.addWidget(self.edit)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.hint)
        self._fill("")

    def _fill(self, text: str):
        self.list.clear()
        found = search(self.commands, text)
        for c in found:
            right = "   ".join(x for x in (c.shortcut, c.group) if x)
            it = QListWidgetItem(f"{c.label}" + (f"      {right}" if right else ""))
            it.setData(Qt.UserRole, self.commands.index(c))
            if c.tip:
                it.setToolTip(c.tip)
            self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(0)
        n = self.list.count()
        self.hint.setText(tr("Nothing found") if not n else (tr('{n} commands · ↑ ↓ to choose') if n != 1 else tr('{n} command · ↑ ↓ to choose')).format(n=n))

    def eventFilter(self, obj, ev):  # noqa: N802 (Qt API)
        from PySide6.QtCore import QEvent
        if obj is self.edit and ev.type() == QEvent.KeyPress and ev.key() in (Qt.Key_Down, Qt.Key_Up):
            r = self.list.currentRow() + (1 if ev.key() == Qt.Key_Down else -1)
            if 0 <= r < self.list.count():
                self.list.setCurrentRow(r)
            return True
        return super().eventFilter(obj, ev)

    def run_current(self):
        it = self.list.currentItem()
        if it is None:
            return
        self.chosen = self.commands[it.data(Qt.UserRole)]
        self.accept()
