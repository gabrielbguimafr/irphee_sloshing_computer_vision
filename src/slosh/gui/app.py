"""Interface entry point: ``slosh-gui [folder]`` or ``slosh gui [folder]``."""

from __future__ import annotations

from ..i18n import tr

import os
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QSettings, QTimer, QTranslator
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
            box = QMessageBox(QMessageBox.Critical, tr("slosh — unexpected error"), f"{etype.__name__}: {value}")
            box.setInformativeText(tr("The operation was interrupted; the program is still open."))
            box.setDetailedText(text)
            box.exec()
        except Exception:  # noqa: BLE001
            pass
        previous(etype, value, tb)

    sys.excepthook = hook


def _install_language(app) -> str:
    """The language of the interface, before any page is built: View → Language, else the
    system's (any Portuguese → pt_BR, any French → fr, else English). The standard buttons and
    dialogs of Qt (Yes / No / Cancel, file dialogs) follow it with Qt's own translations."""
    from .. import i18n
    lang = i18n.init(QSettings("slosh", "slosh-gui").value("language", "auto"))
    if lang != i18n.DEFAULT:
        tr_qt = QTranslator(app)
        if tr_qt.load(f"qtbase_{lang}", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
            app.installTranslator(tr_qt)
    return lang


def main(argv=None) -> int:
    import multiprocessing
    multiprocessing.freeze_support()          # child processes of a packaged app (parallel videos)
    argv = list(sys.argv if argv is None else argv)
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("slosh")
    app.setOrganizationName("slosh")
    app.setStyle("Fusion")
    _install_language(app)                    # before the pages: their texts are read when they are built
    apply_theme(app, saved_theme())   # default: dark
    _install_error_dialog()

    from ..paths import ENV_HOME, ensure_workspace
    from .main_window import MainWindow  # after QApplication exists

    ws = ensure_workspace()                   # first run: configs/ and results/ of the workspace
    window = MainWindow()
    # folder given on the command line or dropped on the launcher;
    # if it is a file (e.g. a video), open the folder that contains it
    target = next((a for a in argv[1:] if not a.startswith("-")), None)
    window.remember_session = True            # the page, the folder and the plots are reopened next time
    os.environ["SLOSH_INTERFACE"] = "1"       # processing history: "interface" (also in parallel processes)
    if target:
        p = Path(target)
        window.home.open_folder(p.parent if p.is_file() else p)
    window.show()
    if not target:
        window.restore_session()              # where the last session left off
    if ws.problems:
        QMessageBox.warning(
            window, tr("slosh — folders"),
            tr("The slosh folders could not be created:\n\n") + "\n".join(ws.problems)
            + tr("\n\nThe program works, but choose another folder for the results (Processing → Results folder…) or set the environment variable {ENV_HOME} to a folder you can write.").format(ENV_HOME=ENV_HOME))
    elif ws.created:
        window.statusBar().showMessage(tr("First run: slosh folders created in {root}").format(root=ws.root), 15000)

    # only for automated launcher tests: quit by itself after N ms
    quit_ms = os.environ.get("SLOSH_GUI_TEST_QUIT_MS")
    if quit_ms:
        QTimer.singleShot(int(quit_ms), app.quit)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
