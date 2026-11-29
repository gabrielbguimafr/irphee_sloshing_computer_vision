"""Show a file in the file manager of the system, selected (Home's right-click menu)."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices


def reveal_command(path: Path, platform: str = sys.platform) -> tuple[str, list[str], str] | None:
    """(program, arguments, Windows native arguments) that open the file manager with
    ``path`` selected; None where there is no such command (the folder is opened)."""
    path = Path(path)
    if platform == "win32":
        # explorer wants  /select,"C:\a b\file.mp4"  as written: native arguments, not quoted by Qt
        return "explorer.exe", [], f'/select,"{path}"'
    if platform == "darwin":
        return "open", ["-R", str(path)], ""
    return None


def reveal(path: Path) -> bool:
    """Opens the file manager at ``path`` (selected when the system allows it)."""
    path = Path(path)
    cmd = reveal_command(path)
    if cmd is not None and path.exists():
        program, args, native = cmd
        p = QProcess()
        p.setProgram(program)
        p.setArguments(args)
        if native and hasattr(p, "setNativeArguments"):
            p.setNativeArguments(native)
        ok = p.startDetached()
        if isinstance(ok, tuple):           # some bindings return (ok, pid)
            ok = ok[0]
        if ok:
            return True
    folder = path if path.is_dir() else path.parent
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
