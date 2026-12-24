"""Python looks for unused objects from time to time, on whichever thread happens to be making objects.
Closed windows are among them, and Qt lets only the main thread remove those: when a worker that reads
DAZ files did it, AssetLoom ended without a message. So Python's own rounds are switched off, and the
window makes them itself."""
from __future__ import annotations

import gc
import time

from PySide6.QtCore import QObject, QTimer

from .. import applog

EVERY_MS = 2000
YOUNG = 5000             # this many new objects are worth a small round
FULL_SECONDS = 300       # a round through everything, only while nobody uses the window


class Tidy(QObject):
    """Create it in the main thread and keep it for as long as the app runs."""

    def __init__(self, parent=None, idle=lambda: True):
        super().__init__(parent)
        self.idle = idle
        self._full = time.monotonic()
        gc.disable()
        self.timer = QTimer(self)
        self.timer.setInterval(EVERY_MS)
        self.timer.timeout.connect(self.round)
        self.timer.start()

    def round(self) -> None:
        if gc.isenabled():               # a library switched it on again
            gc.disable()
        if time.monotonic() - self._full > FULL_SECONDS and self.idle():
            with applog.timed("tidy up"):
                gc.collect()
            self._full = time.monotonic()
        elif gc.get_count()[0] > YOUNG:
            with applog.timed("tidy up (new objects)"):
                gc.collect(0)
