"""ⓘ buttons: a short explanation on hover, the full one in a panel on click."""

from __future__ import annotations

from ..i18n import tr

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QToolButton, QVBoxLayout, QWidget

from . import help_texts


class InfoPopup(QFrame):
    """Panel with the explanation; closes when clicking anywhere else (or Esc)."""

    def __init__(self, title: str, html: str, parent=None):
        super().__init__(parent, Qt.Popup)
        self.setObjectName("infoPopup")
        self.setAttribute(Qt.WA_DeleteOnClose)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 12)
        head = QLabel(title)
        head.setObjectName("infoPopupTitle")
        text = QLabel(html)
        text.setObjectName("infoPopupText")
        text.setTextFormat(Qt.RichText)
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        text.setFixedWidth(560)
        scroll = QScrollArea()
        scroll.setWidget(text)
        scroll.setWidgetResizable(False)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        text.adjustSize()
        scroll.setFixedWidth(text.width() + 18)
        scroll.setMaximumHeight(520)
        scroll.setMinimumHeight(min(520, text.sizeHint().height() + 4))
        lay.addWidget(head)
        lay.addWidget(scroll)
        self.text = text

    def show_at(self, anchor: QWidget):
        self.adjustSize()
        screen = anchor.screen().availableGeometry()
        p = anchor.mapToGlobal(QPoint(anchor.width() + 6, 0))
        x = min(p.x(), screen.right() - self.width() - 8)
        if x < p.x():                                   # no room on the right: open to the left
            x = max(screen.left() + 8, anchor.mapToGlobal(QPoint(0, 0)).x() - self.width() - 6)
        y = max(screen.top() + 8, min(p.y() - 10, screen.bottom() - self.height() - 8))
        self.move(x, y)
        self.show()


class InfoButton(QToolButton):
    """Small round ⓘ. ``current`` (optional) returns the selected option, which the panel highlights."""

    def __init__(self, key: str, title: str, current=None, parent=None):
        super().__init__(parent)
        self.key, self.title, self.current = key, title, current
        self.setObjectName("infoButton")
        self.setFixedSize(20, 20)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setToolTip(help_texts.summary(key) + tr("\n(click for details)"))
        self.setAccessibleName(tr("About: {title}").format(title=title))
        self.clicked.connect(self.open_panel)
        self.popup: InfoPopup | None = None

    def html(self) -> str:
        return help_texts.body(self.key, self.current() if self.current else None)

    def open_panel(self):
        self.popup = InfoPopup(self.title, self.html(), self.window())
        self.popup.show_at(self)

    def paintEvent(self, _ev):  # noqa: N802 (Qt API)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = self.palette()
        c = QColor(pal.color(QPalette.Highlight) if self.underMouse() or self.hasFocus()
                   else pal.color(QPalette.WindowText))
        if not (self.underMouse() or self.hasFocus()):
            c.setAlphaF(0.6)
        r = QRectF(2, 2, self.width() - 4, self.height() - 4)
        p.setPen(QPen(c, 1.4))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(r)
        f = QFont(self.font())
        f.setBold(True)
        f.setPixelSize(int(r.height() * 0.68))
        f.setFamily("Georgia")
        p.setFont(f)
        p.drawText(r, Qt.AlignCenter, "i")

    def enterEvent(self, ev):  # noqa: N802 (Qt API)
        self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev):  # noqa: N802 (Qt API)
        self.update()
        super().leaveEvent(ev)


def with_info(widget: QWidget, key: str, title: str, current=None, stretch: bool = True) -> QWidget:
    """``widget`` followed by its ⓘ button (for a form row)."""
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(6)
    h.addWidget(widget, 1 if stretch else 0)
    btn = InfoButton(key, title, current)
    h.addWidget(btn, 0, Qt.AlignVCenter)
    if not stretch:
        h.addStretch(1)
    w.info_button = btn
    return w
