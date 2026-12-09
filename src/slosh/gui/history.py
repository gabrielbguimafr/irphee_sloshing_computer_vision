"""Undo / redo for the forms (Configuration and Calibration pages).

The page gives its whole state as a plain dict (what the form shows) after
each change; :class:`History` keeps the states in order. *Undo* gives back
the previous state, *Redo* the next one. A change made after an undo drops
the states that could have been redone, as in any editor. Equal states are
not stored twice, so a field that goes back and forth costs nothing.

No Qt: tested on its own. :func:`changed_keys` names what differs between
two states ("detection.filter_mode", "points.left_wall"…), for the tooltips
of the buttons.
"""

from __future__ import annotations

from ..i18n import tr

import copy

LIMIT = 200


class History:
    def __init__(self, limit: int = LIMIT):
        self.limit = limit
        self._states: list = []
        self._i = -1

    def reset(self, state) -> None:
        """A new file / page: the history starts over from ``state``."""
        self._states = [copy.deepcopy(state)]
        self._i = 0

    @property
    def current(self):
        return copy.deepcopy(self._states[self._i]) if self._i >= 0 else None

    def push(self, state) -> bool:
        """Stores ``state`` after the current one. False when it is the same."""
        if self._i >= 0 and self._states[self._i] == state:
            return False
        del self._states[self._i + 1:]
        self._states.append(copy.deepcopy(state))
        if len(self._states) > self.limit:
            del self._states[0]
        self._i = len(self._states) - 1
        return True

    def can_undo(self) -> bool:
        return self._i > 0

    def can_redo(self) -> bool:
        return 0 <= self._i < len(self._states) - 1

    def undo(self):
        if not self.can_undo():
            return None
        self._i -= 1
        return self.current

    def redo(self):
        if not self.can_redo():
            return None
        self._i += 1
        return self.current

    def undo_keys(self) -> list[str]:
        return changed_keys(self._states[self._i - 1], self._states[self._i]) if self.can_undo() else []

    def redo_keys(self) -> list[str]:
        return changed_keys(self._states[self._i], self._states[self._i + 1]) if self.can_redo() else []


def changed_keys(a, b, prefix: str = "", depth: int = 2) -> list[str]:
    """Dotted names of what differs between two nested dicts (down to ``depth`` levels)."""
    if not (isinstance(a, dict) and isinstance(b, dict)) or depth == 0:
        return [prefix] if a != b and prefix else []
    out = []
    for k in list(dict.fromkeys([*a, *b])):
        name = f"{prefix}.{k}" if prefix and k else (k or prefix or "general")
        if a.get(k) != b.get(k):
            out += changed_keys(a.get(k), b.get(k), name, depth - 1) or [name]
    return out


def describe(keys: list[str], n: int = 4) -> str:
    keys = list(dict.fromkeys(keys))
    return ", ".join(keys[:n]) + (tr(" and {v} more").format(v=len(keys) - n) if len(keys) > n else "")


# ---------------------------------------------------------------- Qt: buttons and keys of a page
def undo_buttons(parent, undo, redo):
    """The ↶ / ↷ buttons of a page's top bar."""
    from PySide6.QtWidgets import QToolButton
    out = []
    for text, slot, tip in ((tr("↶ Undo"), undo, tr("Undo (Ctrl+Z)")), (tr("↷ Redo"), redo, tr("Redo (Ctrl+Y)"))):
        b = QToolButton(parent)
        b.setText(text)
        b.setToolTip(tip)
        b.setEnabled(False)
        b.clicked.connect(slot)
        out.append(b)
    return out


def install_undo_keys(page, area, undo, redo):
    """Ctrl+Z / Ctrl+Y (and Ctrl+Shift+Z) on ``page``. In a text or number field the field's own undo
    comes first (the characters typed); once it has none, the keys undo the form."""
    from PySide6.QtCore import QEvent, QObject, Qt
    from PySide6.QtGui import QAction, QKeySequence
    from PySide6.QtWidgets import QAbstractSpinBox, QLineEdit

    redo_shift = QKeySequence("Ctrl+Shift+Z")[0].toCombined()
    for seq, slot in ((QKeySequence.Undo, undo), (QKeySequence.Redo, redo), ("Ctrl+Shift+Z", redo)):
        a = QAction(page)
        a.setShortcut(QKeySequence(seq))
        a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        a.triggered.connect(slot)
        page.addAction(a)

    class _Keys(QObject):
        def eventFilter(self, obj, ev):  # noqa: N802 (Qt API)
            if ev.type() != QEvent.ShortcutOverride:
                return False
            edit = obj.lineEdit() if isinstance(obj, QAbstractSpinBox) else obj   # a spin box has the focus
            if not isinstance(edit, QLineEdit):
                return False
            undo_key = ev.matches(QKeySequence.Undo)
            redo_key = ev.matches(QKeySequence.Redo) or ev.keyCombination().toCombined() == redo_shift
            if undo_key and not edit.isUndoAvailable() or redo_key and not edit.isRedoAvailable():
                ev.ignore()                   # not taken by the field: the page's shortcut runs
                return True
            return False

    keys = _Keys(page)
    page._undo_key_filter = keys
    for w in area.findChildren(QLineEdit) + area.findChildren(QAbstractSpinBox):
        w.installEventFilter(keys)
