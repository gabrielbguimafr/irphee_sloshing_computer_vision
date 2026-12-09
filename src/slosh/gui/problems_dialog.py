"""The problems that keep a configuration from being saved, in a window of their own.

A floating window, not modal: it can be moved, resized and closed, and the
form stays usable while it is open, so each problem can be fixed with the
list in view. A long list scrolls inside the window (it never grows past the
screen). Saving again with problems left shows the new list in the same
window.
"""

from __future__ import annotations

from ..i18n import tr

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout


class ProblemsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Configuration not saved"))
        self.setModal(False)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setWindowFlag(Qt.WindowMinMaxButtonsHint, True)
        self.head = QLabel()
        self.head.setWordWrap(True)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        copy = QPushButton(tr("Copy"))
        copy.setToolTip(tr("Copy the list"))
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.text.toPlainText()))
        close = QPushButton(tr("Close"))
        close.setDefault(True)
        close.clicked.connect(self.close)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(copy)
        bar.addWidget(close)
        lay = QVBoxLayout(self)
        lay.addWidget(self.head)
        lay.addWidget(self.text, 1)
        lay.addLayout(bar)
        self.resize(620, 360)

    def show_problems(self, problems: list[str]):
        n = len(problems)
        self.head.setText(tr("<b>The configuration was NOT saved.</b> Fix this problem and save again (this window can "
                             "stay open while you do it):") if n == 1 else
                          tr("<b>The configuration was NOT saved.</b> Fix these {n} problems and save again (this window "
                             "can stay open while you do it):").format(n=n))
        self.text.setPlainText("\n".join(f"• {p}" for p in problems))
        screen = (self.parentWidget().screen() if self.parentWidget() else None) or QGuiApplication.primaryScreen()
        if screen is not None:                       # never taller than the screen: the list scrolls
            avail = screen.availableGeometry()
            self.resize(min(self.width(), int(avail.width() * 0.8)), min(self.height(), int(avail.height() * 0.6)))
        self.show()
        self.raise_()
        self.activateWindow()
