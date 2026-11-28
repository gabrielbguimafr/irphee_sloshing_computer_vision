"""Opening the manual from the interface: Home, Help → Manual (F1), and the
"?" of each page (Help → This page in the manual, Shift+F1)."""

from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox

from .. import manual as M

TOOLTIP = "Open the slosh manual (PDF) — F1"


def open_manual(parent=None, page: str | None = None, notify=None) -> bool:
    """Opens the PDF with the system viewer — at the section of ``page``
    (a key of :data:`slosh.manual.SECTIONS`) when the viewer can jump there.
    ``notify(text)`` (e.g. the status bar) is told which section to look for
    when it cannot. When the PDF is not compiled yet, says where it is
    expected and how to make it (nothing fails). True when the PDF was
    handed to a viewer."""
    pdf = M.find_manual()
    if pdf is None:
        _not_found(parent)
        return False
    section = M.SECTIONS.get(page) if page else None
    if section is not None:
        cmd = M.viewer_command(pdf, section[0])
        if cmd is not None and M.launch(cmd):
            return True
    if QDesktopServices.openUrl(QUrl.fromLocalFile(str(pdf))):
        if section is not None and notify is not None:
            notify(f"Manual opened — this PDF viewer cannot jump to a section: see "
                   f"“The graphical interface → {section[1]}” in its bookmarks.")
        return True
    QMessageBox.warning(parent, "Manual", f"The manual could not be opened:\n{pdf}\n\nIs a PDF viewer installed?")
    return False


def _not_found(parent):
    where = "\n".join(f"  • {p}" for p in M.expected_locations())
    tex = M.manual_source()
    how = (f"Compile it from {tex.name} (latexmk -pdf {tex.name}, in {tex.parent}); the PDF it writes there "
           "is found automatically." if tex is not None else
           "Ask for the compiled slosh_manual.pdf and put it in one of these places.")
    box = QMessageBox(QMessageBox.Information, "Manual not found",
                      "The manual (PDF) is not on this computer yet.\n\n"
                      f"It is looked for here:\n{where}\n\n{how}", QMessageBox.Ok, parent)
    folder = tex.parent if tex is not None else None
    show = box.addButton("Show the manual folder", QMessageBox.ActionRole) if folder is not None else None
    box.exec()
    if show is not None and box.clickedButton() is show:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
