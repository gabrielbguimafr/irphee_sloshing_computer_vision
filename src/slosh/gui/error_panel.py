"""The failures of the processing, explained, with the buttons that fix them (Processing page).

One row per failed video (and one for a set-up that failed, e.g. the
calibration): what happened in plain words (:func:`slosh.errors.advise`) and
the actions — *Show in file explorer*, *Try another decoder*, *Edit the time
window*, *One video at a time*… The traceback stays in the Log (*Show in the
log*). A row goes away when the video is processed, or with ×.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QToolButton, QVBoxLayout

from ..errors import Advice
from .validators import esc

LABELS = {
    "reveal": "Show in file explorer",
    "decoder": "Try another decoder",
    "retry": "Try again",
    "skip": "Skip",
    "runs": "Edit the time window",
    "rois": "Edit the ROIs",
    "calibration": "Open Calibration",
    "one_at_a_time": "One video at a time",
    "results_folder": "Another results folder…",
    "log": "Show in the log",
    "copy": "Copy the error",
}


class ErrorPanel(QFrame):
    action = Signal(str, object, object)          # action, key of the row (freq or "setup"), extra (decoder)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("errorPanel")
        self.rows: dict[str, tuple[QFrame, Advice]] = {}
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(4)
        self.hide()

    def add(self, key: str, who: str, advice: Advice, error: str, decoders: list[str] = ()) -> QFrame:
        """A row for ``key`` (replaces the one there): '⚠ who — title', the explanation and the buttons."""
        self.remove(key)
        row = QFrame()
        row.setObjectName("errorRow")
        row.setProperty("key", key)
        h = QHBoxLayout(row)
        h.setContentsMargins(10, 6, 6, 6)
        text = QLabel(f"<b>⚠ {esc(who)} — {esc(advice.title)}</b><br>{esc(advice.text)}"
                      f"<br><span style='color:#8b949e'>{esc(error[:300])}</span>")
        text.setTextFormat(Qt.RichText)
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        text.setMinimumWidth(200)
        h.addWidget(text, 1)
        row.buttons = {}
        for a in advice.actions:
            b = QPushButton(LABELS.get(a, a))
            b.setCursor(Qt.PointingHandCursor)
            if a == "decoder" and decoders:
                m = QMenu(b)
                for d in decoders:
                    act = m.addAction(d)
                    act.triggered.connect(lambda _c=False, d=d, k=key: self.action.emit("decoder", k, d))
                b.setMenu(m)
            else:
                b.clicked.connect(lambda _c=False, a=a, k=key: self.action.emit(a, k, None))
            h.addWidget(b, 0, Qt.AlignTop)
            row.buttons[a] = b
        close = QToolButton()
        close.setText("×")
        close.setAutoRaise(True)
        close.setToolTip("Close this message (the video stays as it is in the queue)")
        close.clicked.connect(lambda _c=False, k=key: self.remove(k))
        h.addWidget(close, 0, Qt.AlignTop)
        self._lay.addWidget(row)
        self.rows[key] = (row, advice)
        self.show()
        return row

    def remove(self, key: str):
        got = self.rows.pop(key, None)
        if got is not None:
            got[0].hide()
            got[0].deleteLater()
        self.setVisible(bool(self.rows))

    def clear(self):
        for k in list(self.rows):
            self.remove(k)
