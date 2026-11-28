"""Opening the manual from the interface (Home, Help → Manual, F1)."""

from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox

from ..manual import expected_locations, find_manual, manual_source

TOOLTIP = "Open the slosh manual (PDF) — F1"


def open_manual(parent=None) -> bool:
    """Opens the PDF with the system viewer. When it is not compiled yet,
    says where it is expected and how to make it (nothing fails). Returns
    True when the PDF was handed to the viewer."""
    pdf = find_manual()
    if pdf is not None:
        if QDesktopServices.openUrl(QUrl.fromLocalFile(str(pdf))):
            return True
        QMessageBox.warning(parent, "Manual",
                            f"The manual could not be opened:\n{pdf}\n\nIs a PDF viewer installed?")
        return False

    where = "\n".join(f"  • {p}" for p in expected_locations())
    tex = manual_source()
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
    return False
