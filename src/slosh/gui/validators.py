"""Input checks of the interface: what can be typed, and how it is read back.

Numbers
    The spin boxes of Qt only accept numbers. The cells of the runs table
    (frequency code, times, optional pixels) are text cells, so a
    :class:`NumericDelegate` gives their editor a validator: a key that would
    make the text invalid (a letter, a second decimal point, a minus sign) is
    simply not taken — no message box, nothing blocks. Pasted text goes
    through the same validator. :func:`parse_number` reads the cells back
    strictly (ASCII digits only, no ``nan``/``inf``/``1e5``/``1_000``, which
    Python's ``float()`` would accept) and checks the range.

Text
    Names and figure prefixes end up in file and folder names: only letters,
    digits and ``_ - . ( ) +`` and spaces are accepted (:data:`NAME_RX`), so
    no path separator, ``..`` jump or control character. Free text
    (descriptions) is kept, but :func:`esc` must be used whenever a string
    that comes from a file or the user is put in a rich-text (HTML) label:
    Qt renders ``<b>``, ``<img>``… in such labels (no script runs in Qt
    labels, but the text could hide or fake parts of the interface).
"""

from __future__ import annotations

from ..i18n import tr

import html
import math
import re

from PySide6.QtCore import QLocale, QRegularExpression
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import QDoubleSpinBox, QLineEdit, QStyledItemDelegate

# what may be typed (an empty or partial entry is "intermediate": allowed while typing)
FREQ_RX = r"[0-9]{0,4}"                        # frequency code: 4 digits (0900 = 0.900)
INT_RX = r"[0-9]{0,6}"                         # pixels, frames: non-negative integers
DECIMAL_RX = r"[0-9]{0,6}([.,][0-9]{0,6})?"    # seconds: non-negative, "." or "," as decimal mark
NAME_RX = r"[A-Za-z0-9_\-.()+ À-ÿ]{0,80}"      # names / prefixes that go into file names
MAX_TEXT = 300                                 # descriptions and other free text


def esc(text) -> str:
    """``text`` safe inside a rich-text (HTML) label."""
    return html.escape(str(text), quote=True)


def regex_validator(pattern: str, parent=None) -> QRegularExpressionValidator:
    return QRegularExpressionValidator(QRegularExpression(f"^(?:{pattern})$"), parent)


def restrict(edit: QLineEdit, pattern: str, max_length: int = 80) -> QLineEdit:
    """Only text matching ``pattern`` can be typed or pasted into ``edit``."""
    edit.setValidator(regex_validator(pattern, edit))
    edit.setMaxLength(max_length)
    return edit


def safe_name(text: str) -> str:
    """A name usable in file names: the characters of :data:`NAME_RX`, no
    leading/trailing dots or spaces (``..`` cannot climb out of a folder)."""
    s = re.sub(r"[^A-Za-z0-9_\-.()+ À-ÿ]+", "_", str(text)).strip(" .")
    return re.sub(r"\.{2,}", ".", s)[:80]


def _point_locale() -> QLocale:
    loc = QLocale.c()
    loc.setNumberOptions(QLocale.OmitGroupSeparator | QLocale.RejectGroupSeparator)
    return loc


class DecimalSpinBox(QDoubleSpinBox):
    """``QDoubleSpinBox`` that takes both ``.`` and ``,`` as decimal mark and
    always shows ``.`` (as the .toml files and the manual).

    A plain QDoubleSpinBox follows the language of the system: in Portuguese
    the ``.`` is the thousands separator, so typing ``0.431`` drops the point
    and gives 431 — silently clamped to the maximum. Here a typed ``,``
    becomes ``.`` and there is no thousands separator. Letters are refused
    like in any spin box.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLocale(_point_locale())

    def validate(self, text, pos):  # noqa: D102 (Qt API)
        return super().validate(text.replace(",", "."), pos)

    def valueFromText(self, text):  # noqa: N802 (Qt API)
        return super().valueFromText(text.replace(",", "."))

    def fixup(self, text):
        return super().fixup(text.replace(",", "."))


class NumericDelegate(QStyledItemDelegate):
    """Editor of a table cell that only takes text matching ``pattern``."""

    def __init__(self, pattern: str, parent=None, max_length: int = 16):
        super().__init__(parent)
        self.pattern = pattern
        self.max_length = max_length

    def createEditor(self, parent, option, index):  # noqa: N802 (Qt API)
        e = QLineEdit(parent)
        restrict(e, self.pattern, self.max_length)
        return e


def parse_number(text: str, kind: str = "float", name: str = "value", lo: float | None = None,
                 hi: float | None = None, required: bool = True):
    """Strict reading of a number typed in a text cell.

    ``kind``: ``"float"`` (``.`` or ``,`` as decimal mark) or ``"int"``.
    Returns None for an empty, optional entry. Raises ValueError with a
    readable message otherwise.
    """
    s = str(text).strip()
    if not s:
        if required:
            raise ValueError(tr("{name} is empty").format(name=name))
        return None
    rx = r"[0-9]+" if kind == "int" else r"[0-9]+([.,][0-9]*)?|[.,][0-9]+"
    if not re.fullmatch(rx, s):
        what = tr("a whole number") if kind == "int" else tr("a number")
        raise ValueError(tr("{name} must be {what} (digits only{v}), not {s!r}").format(name=name, what=what, v='' if kind == 'int' else ', . or , as decimal mark', s=s[:20]))
    v = int(s) if kind == "int" else float(s.replace(",", "."))
    if not math.isfinite(v):
        raise ValueError(tr("{name} is too large").format(name=name))
    if lo is not None and v < lo:
        raise ValueError(tr("{name} must be at least {lo:g}").format(name=name, lo=lo))
    if hi is not None and v > hi:
        raise ValueError(tr("{name} must be at most {hi:g}").format(name=name, hi=hi))
    return v
