"""The drive with AssetLoom's own data (the library list, settings, pictures of the cards) runs full: say so before it
is, and say it when something could not be saved. DAZ Studio and Windows need room on that drive as well."""
import os
import shutil
import sqlite3
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QLabel, QMessageBox

from .. import APP_NAME, applog, config

LOW = 10 << 30              # below this the status bar shows how much is left
BARELY = 2 << 30
EVERY = 5 * 60 * 1000


def is_full(exc: BaseException) -> bool:
    """Did this fail because a drive is full?"""
    from ..zipinstall import _full
    return _full(exc) or isinstance(exc, sqlite3.OperationalError) and "disk is full" in str(exc)


def drive() -> str:
    home = os.path.abspath(config.HOME)
    return os.path.splitdrive(home)[0] or home


def free() -> int | None:
    try:
        return shutil.disk_usage(config.HOME).free
    except OSError:
        return None


def size(n: int) -> str:
    return "%.1f GB" % (n / (1 << 30)) if n >= 1 << 30 else "%d MB" % (n >> 20)


class Watch(QObject):
    met = Signal()          # something could not be saved; also sent from other threads

    def __init__(self, win):
        super().__init__(win)
        self.win, self._told, self.box, self._logged = win, 0.0, None, False
        self.label = QLabel(textFormat=Qt.RichText, visible=False)
        self.label.setStyleSheet("padding:0 8px")
        self.label.linkActivated.connect(lambda _l: self.explain())
        win.statusBar().addPermanentWidget(self.label)
        self.met.connect(self._not_saved)
        applog.on_error = self._error
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.look)
        self.timer.start(EVERY)
        self.look()

    def _error(self, exc):
        if is_full(exc):
            try:
                self.met.emit()
            except RuntimeError:            # the window is gone
                pass

    def look(self):
        left = free()
        low = left is not None and left < LOW
        self.label.setVisible(low)
        if low:
            self.label.setText('<a style="color:%s" href="room">%s has only %s free</a>' % (
                "#f08060" if left < BARELY else "#e0a040", drive(), size(left)))
            self.label.setToolTip("Click to see what that means and what to do.")
            if not self._logged:
                applog.log("little room on %s: %s free" % (drive(), size(left)))
        self._logged = low

    def _show(self, title, text):
        if self.box is not None and self.box.isVisible():
            return
        self.box = box = QMessageBox(QMessageBox.Warning, APP_NAME, title, QMessageBox.Close, self.win)
        box.setInformativeText(text)
        if os.name == "nt":
            box.addButton("Open Windows storage settings", QMessageBox.ActionRole).clicked.connect(
                lambda: os.startfile("ms-settings:storagesense"))
        box.open()                          # the window goes on meanwhile

    def _not_saved(self):
        self.look()
        if time.time() - self._told < 60:   # one box, not one for each star
            return
        self._told = time.time()
        self._show("Something could not be saved: %s is full." % drive(),
                   "What was saved before is still there. Make some room on that drive, then do your last step again.")

    def explain(self):
        left = free()
        self._show("%s has only %s free." % (drive(), size(left or 0)),
                   "AssetLoom keeps its list, settings and small pictures there. When the drive is full, new items, "
                   "stars and tags can't be saved, and Windows and DAZ Studio can become slow or stop.\n\n"
                   "Windows shows what takes the room under Settings > System > Storage.")
