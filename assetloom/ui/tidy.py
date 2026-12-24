"""Python looks for unused objects from time to time, on whichever thread happens to be making objects.
Closed windows are among them, and Qt lets only the main thread remove those: when a worker that reads
DAZ files did it, AssetLoom ended without a message. So Python's own rounds are switched off, and the
window makes them itself."""
from __future__ import annotations

import gc
import sys
import time

from PySide6.QtCore import QObject, QTimer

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


class Tidy(QObject):
    """Create it in the main thread and keep it for as long as the app runs. ``idle``: nobody uses the
    window. ``busy``: a scan runs; it makes millions of objects that are all in use, so a round waits."""

    def __init__(self, parent=None, idle=lambda: True, busy=lambda: False):
        super().__init__(parent)
        self.idle, self.busy = idle, busy
        self.last = time.monotonic()
        gc.disable()
        self.timer = QTimer(self)
        self.timer.setInterval(EVERY_MS)
        self.timer.timeout.connect(self.look)
        self.timer.start()

    def look(self) -> None:
        if gc.isenabled():               # a library switched it on again
            gc.disable()
        waited = time.monotonic() - self.last
        if waited < IDLE_SECONDS or self.busy() or (waited < USED_SECONDS and not self.idle()):
            return
        with applog.timed("tidy up"):
            gc.collect()
        self.last = time.monotonic()
