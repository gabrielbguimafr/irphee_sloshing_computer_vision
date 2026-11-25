"""Mouse wheel over a long form: scrolls the form, does not change the field.

Qt's combo boxes and spin boxes change their value on the wheel as soon as
the mouse is over them, so scrolling a form can silently change a setting.
With :func:`guard_wheel` they react to the wheel only after a click (focus);
otherwise the wheel goes on to the scroll area.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QAbstractSpinBox, QComboBox, QWidget


class _WheelGuard(QObject):
    def eventFilter(self, obj, ev):  # noqa: N802 (Qt API)
        if ev.type() == QEvent.Wheel and isinstance(obj, QWidget) and not obj.hasFocus():
            ev.ignore()            # handled here, not accepted: Qt passes it on to the parent
            return True
        return False


def guard_wheel(root: QWidget) -> None:
    """Applies the guard to every combo box and spin box under ``root``."""
    guard = root.findChild(_WheelGuard)
    if guard is None:
        guard = _WheelGuard(root)
    for w in root.findChildren(QComboBox) + root.findChildren(QAbstractSpinBox):
        w.setFocusPolicy(Qt.StrongFocus)          # no focus from the wheel itself
        w.installEventFilter(guard)
