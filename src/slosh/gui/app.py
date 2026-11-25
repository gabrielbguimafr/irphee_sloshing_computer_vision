"""Interface entry point: ``slosh-gui [folder]`` or ``slosh gui [folder]``."""

from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from .theme import apply_theme, saved_theme, stylesheet  # noqa: F401 (stylesheet: public API)


def _install_error_dialog():
    """Shows unexpected errors in a dialog. When started by the launcher
    (pythonw) there is no console, so without this an error would make the
    interface vanish without any explanation."""
    previous = sys.excepthook

    def hook(etype, value, tb):
        text = "".join(traceback.format_exception(etype, value, tb))
        try:
            box = QMessageBox(QMessageBox.Critical, "slosh — unexpected error", f"{etype.__name__}: {value}")
            box.setInformativeText("The operation was interrupted; the program is still open.")
            box.setDetailedText(text)
            box.exec()
        except Exception:  # noqa: BLE001
            pass
        previous(etype, value, tb)

    sys.excepthook = hook


def main(argv=None) -> int:
    import multiprocessing
    multiprocessing.freeze_support()          # child processes of a packaged app (parallel videos)
    argv = list(sys.argv if argv is None else argv)
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("slosh")
    app.setOrganizationName("slosh")
    app.setStyle("Fusion")
    apply_theme(app, saved_theme())   # default: dark
    _install_error_dialog()

    from .main_window import MainWindow  # after QApplication exists

    window = MainWindow()
    # folder given on the command line or dropped on the launcher;
    # if it is a file (e.g. a video), open the folder that contains it
    target = next((a for a in argv[1:] if not a.startswith("-")), None)
    if target:
        p = Path(target)
        window.home.open_folder(p.parent if p.is_file() else p)
    window.show()

    # only for automated launcher tests: quit by itself after N ms
    quit_ms = os.environ.get("SLOSH_GUI_TEST_QUIT_MS")
    if quit_ms:
        QTimer.singleShot(int(quit_ms), app.quit)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
