"""Python looks for unused objects from time to time, on whichever thread happens to be making objects.
Closed windows are among them, and Qt lets only the main thread remove those: when a worker that reads
DAZ files did it, AssetLoom ended without a message. So Python's own rounds are switched off, and the
window makes them itself."""
from __future__ import annotations

import gc
import sys
import time

from PySide6.QtCore import QObject, Qt, QThread, QTimer
from PySide6.QtWidgets import QApplication, QDialog

from .. import applog

EVERY_MS = 30000
IDLE_SECONDS = 300       # nobody uses the window: a round now and then
USED_SECONDS = 1800      # it is in use: rarely, since a round can take a second in a large library


def since_input() -> float | None:
    """Seconds since someone used the mouse or keyboard of this PC, None when that is not known."""
    if not sys.platform.startswith("win"):
        return None
    import ctypes

    class Info(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    info = Info(ctypes.sizeof(Info), 0)
    try:
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
    except (AttributeError, OSError):
        return None
    return ((now - info.dwTime) & 0xFFFFFFFF) / 1000         # the clock starts again every 49 days


def in_use(active: bool, away: float = 60) -> bool:
    """Is someone working in AssetLoom? A window left in front of an empty chair does not count."""
    quiet = since_input() if active else None
    return active and (quiet is None or quiet < away)


def _working(dlg) -> bool:
    busy = getattr(dlg, "busy", None)
    return bool(callable(busy) and busy()) or any(
        v.isRunning() if isinstance(v, QThread) else getattr(v, "running", False) is True for v in vars(dlg).values())


def closed_windows(win) -> list:
    """The windows opened from ``win`` that were closed and will not be shown again. Qt keeps them, with all they
    list, for as long as ``win`` lives. One that ``win`` holds on to (an attribute) is opened again later."""
    held = [v for v in vars(win).values() if isinstance(v, QDialog)]
    return [d for d in win.findChildren(QDialog, options=Qt.FindDirectChildrenOnly)
            if not d.isVisible() and not any(d is h for h in held) and not _working(d)]


class Tidy(QObject):
    """Create it in the main thread and keep it for as long as the app runs. ``idle``: nobody uses the
    window. ``busy``: a scan runs; it makes millions of objects that are all in use, so a round waits."""

    def __init__(self, parent=None, idle=lambda: True, busy=lambda: False, window=None):
        super().__init__(parent)
        self.window, self._closed = window, []
        self.idle, self.busy = idle, busy
        self.last = time.monotonic()
        gc.disable()
        self.timer = QTimer(self)
        self.timer.setInterval(EVERY_MS)
        self.timer.timeout.connect(self.look)
        self.timer.start()

    def drop_closed(self) -> int:
        """Remove the windows that were closed at the last look too. Not while a window waits for an answer: the
        code that opened it may still need another one."""
        if self.window is None or QApplication.activeModalWidget() or QApplication.activePopupWidget():
            return 0
        now = closed_windows(self.window)
        gone = [d for d in now if any(d is c for c in self._closed)]
        self._closed = [d for d in now if not any(d is g for g in gone)]
        for d in gone:
            d.deleteLater()
        return len(gone)

    def look(self) -> None:
        self.drop_closed()
        if gc.isenabled():               # a library switched it on again
            gc.disable()
        waited = time.monotonic() - self.last
        if waited < IDLE_SECONDS or QApplication.activePopupWidget() or self.busy() \
                or (waited < USED_SECONDS and not self.idle()):
            return
        with applog.timed("tidy up"):
            gc.collect()
        self.last = time.monotonic()
