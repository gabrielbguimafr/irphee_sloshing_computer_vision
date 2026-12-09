"""Telling the user about the processing when they are not looking at the window.

- :class:`TaskbarProgress`: the progress of the queue on the program's button
  in the Windows taskbar (green bar; yellow when paused, red after a failure).
  Windows only (``ITaskbarList3``, called through ctypes: no extra package);
  elsewhere, or if anything fails, it does nothing.
- :func:`notify_finished`: a system notification ("18 videos processed, 1
  failed") and the taskbar button flashes, when the window is not the active
  one. Clicking the notification brings the window back.

Nothing here may ever stop the processing: every call to the system is
wrapped and failures are silent.
"""

from __future__ import annotations

from ..i18n import tr, trn

import sys

from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QStyle, QSystemTrayIcon, QWidget

NOTIFY_MS = 10000         # the notification stays this long
TRAY_KEEP_MS = 30000      # the tray icon that carries it is removed after this

# ITaskbarList3::SetProgressState flags
_TBPF = {"none": 0, "indeterminate": 1, "normal": 2, "error": 4, "paused": 8}


def _real_platform() -> bool:
    """False for the offscreen/minimal platforms (tests, servers): no taskbar, no notification."""
    return QGuiApplication.platformName() not in ("offscreen", "minimal")


class TaskbarProgress:
    """Progress on the taskbar button of ``widget``'s window (Windows 7+)."""

    def __init__(self, widget: QWidget):
        self._widget = widget
        self._com = None          # (pointer, SetProgressValue, SetProgressState), or False when unavailable
        self.value: float | None = None   # last fraction shown (None: no progress), for the tests
        self.state = "none"

    def _init(self):
        if self._com is not None:
            return self._com
        self._com = False
        if sys.platform != "win32" or not _real_platform():
            return False
        try:
            import ctypes
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("d1", ctypes.c_ulong), ("d2", ctypes.c_ushort), ("d3", ctypes.c_ushort),
                            ("d4", ctypes.c_ubyte * 8)]

            ole32 = ctypes.OleDLL("ole32")

            def guid(s):
                g = GUID()
                ole32.CLSIDFromString(ctypes.c_wchar_p(s), ctypes.byref(g))
                return g

            clsid = guid("{56FDF344-FD6D-11d0-958A-006097C9A090}")     # CLSID_TaskbarList
            iid = guid("{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}")       # IID_ITaskbarList3
            ptr = ctypes.c_void_p()
            ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(ptr))
            vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]

            def method(index, *args):
                return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *args)(vtbl[index])

            method(3)(ptr)                                             # HrInit
            set_value = method(9, wintypes.HWND, ctypes.c_ulonglong, ctypes.c_ulonglong)
            set_state = method(10, wintypes.HWND, ctypes.c_int)
            self._com = (ptr, set_value, set_state)
        except Exception:  # noqa: BLE001 — no taskbar progress, that is all
            self._com = False
        return self._com

    def _hwnd(self) -> int:
        return int(self._widget.window().winId())

    def set(self, frac: float, state: str = "normal") -> None:
        """Shows ``frac`` (0–1) of the queue done; ``state``: normal, paused or error."""
        frac = min(1.0, max(0.0, float(frac))) if frac == frac else 0.0
        self.value, self.state = frac, state
        com = self._init()
        if not com:
            return
        try:
            ptr, set_value, set_state = com
            hwnd = self._hwnd()
            set_state(ptr, hwnd, _TBPF.get(state, 2))
            set_value(ptr, hwnd, int(1000 * frac), 1000)
        except Exception:  # noqa: BLE001
            pass

    def clear(self) -> None:
        self.value, self.state = None, "none"
        com = self._init()
        if not com:
            return
        try:
            ptr, _v, set_state = com
            set_state(ptr, self._hwnd(), 0)
        except Exception:  # noqa: BLE001
            pass


def finished_text(done: int, failed: int, stopped: bool = False, error: bool = False) -> tuple[str, str]:
    """(title, text) of the notification at the end of a queue."""
    if error:
        title = tr("slosh — processing ended with an error")
    elif stopped:
        title = tr("slosh — processing stopped")
    elif failed:
        title = tr("slosh — queue finished with failures")
    else:
        title = tr("slosh — queue finished")
    text = trn(done, "1 video processed", "{n} videos processed") + (tr(", {n} failed").format(n=failed) if failed else "")
    return title, text


def notify_finished(window: QWidget, title: str, text: str, failed: bool = False, force: bool = False) -> bool:
    """A system notification and a flashing taskbar button, unless the window is the active
    one (the user is looking at it) — ``force`` notifies anyway. Returns True when shown."""
    if not force and window.isActiveWindow():
        return False
    if not _real_platform():
        return False
    try:
        QApplication.alert(window, 0)          # flashes until the window is activated
    except Exception:  # noqa: BLE001
        pass
    try:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return True
        tray = getattr(window, "_slosh_tray", None)
        if tray is None:
            icon = window.windowIcon()
            if icon.isNull():
                icon = window.style().standardIcon(QStyle.SP_ComputerIcon)
            tray = QSystemTrayIcon(icon, window)
            tray.setToolTip(tr("slosh"))

            def bring_back():
                window.showNormal() if window.isMinimized() else window.show()
                window.raise_()
                window.activateWindow()
                tray.hide()
            tray.messageClicked.connect(bring_back)
            tray.activated.connect(lambda _r: bring_back())
            window._slosh_tray = tray
        tray.show()
        kind = QSystemTrayIcon.Warning if failed else QSystemTrayIcon.Information
        tray.showMessage(title, text, kind, NOTIFY_MS)
        QTimer.singleShot(TRAY_KEEP_MS, tray.hide)
    except Exception:  # noqa: BLE001
        pass
    return True
