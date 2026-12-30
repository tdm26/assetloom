"""One AssetLoom at a time. A second start (run.bat clicked twice, or while the window is minimized) brings the open
window forward and ends. Two windows on one library got in each other's way: the settings of one were lost, only one
heard Brave, and both worked on the missing files. When AssetLoom's own files changed since the window opened, it
restarts with them instead."""
import hashlib
import os
import time

from . import config

PATIENCE = 30               # seconds: a window that is still opening or closing gets this long to answer
_held = _server = None
_opened_with = ""
newer = None                # what the window does when a second start finds other program files


def _name() -> str:
    home = os.path.normcase(os.path.abspath(config.HOME))
    return "assetloom-" + hashlib.sha1(home.encode("utf-8", "replace")).hexdigest()[:16]


def files() -> str:
    """Tells AssetLoom's program files from changed ones."""
    here, seen = os.path.dirname(os.path.abspath(__file__)), []
    for d in (here, os.path.join(here, "ui")):
        try:
            seen += sorted((f.name, f.stat().st_size, f.stat().st_mtime_ns) for f in os.scandir(d) if f.name.endswith(".py"))
        except OSError:
            pass
    return hashlib.sha1(repr(seen).encode("utf-8", "replace")).hexdigest()


def take() -> bool:
    """False when another AssetLoom uses this library. The system lets go of the mark by itself when a program ends,
    also after a crash."""
    global _held, _opened_with
    if _held:
        return True
    try:
        os.makedirs(config.HOME, exist_ok=True)
        f = open(os.path.join(config.HOME, "window.lock"), "a+b")
    except OSError:
        return True                     # nothing to go by: open, as before
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(1 << 20)             # beyond the end, so the file can still be read and copied
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return False
    _held, _opened_with = f, files()
    return True


def let_go() -> None:
    """The window has closed: the next one may open, also while this program still ends."""
    global _held, _server
    if _server is not None:
        _server.close()
        _server = None
    if _held:
        if os.name == "nt":             # closing alone may free it later
            import msvcrt
            try:
                _held.seek(1 << 20)
                msvcrt.locking(_held.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        _held.close()
        _held = None


def answer(app) -> None:
    """Come forward when a second start asks for it."""
    global _server
    from PySide6.QtCore import QTimer
    from PySide6.QtNetwork import QLocalServer
    from . import applog
    QLocalServer.removeServer(_name())          # left by a crash: this one holds the mark, so nobody listens there
    _server = QLocalServer(app)
    _server.setSocketOptions(QLocalServer.UserAccessOption)

    def came():
        while _server is not None and _server.hasPendingConnections():
            s = _server.nextPendingConnection()
            s.disconnected.connect(s.deleteLater)
            theirs = s.readAll().data() if s.bytesAvailable() or s.waitForReadyRead(1000) else b""
            s.write(b"ok")
            s.flush()
            s.disconnectFromServer()
            forward(app)
            if newer is not None and theirs and theirs != _opened_with.encode():
                applog.log("started again with changed program files")
                QTimer.singleShot(0, newer)
    _server.newConnection.connect(came)
    if not _server.listen(_name()):
        applog.log("a second start can't be noticed: " + _server.errorString())


def forward(app) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMainWindow
    shown = [w for w in app.topLevelWidgets() if w.isVisible()]
    main = next((w for w in shown if isinstance(w, QMainWindow)), shown[0] if shown else None)
    for w in (main, app.activeModalWidget()):       # a question that is open stays on top
        if w is not None:
            w.setWindowState(w.windowState() & ~Qt.WindowMinimized)
            w.raise_()
            w.activateWindow()


def ask() -> bool:
    """Ask the open AssetLoom to come forward. False when it doesn't answer."""
    from PySide6.QtNetwork import QLocalSocket
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)       # Windows lets only the program just started do that
    s = QLocalSocket()
    s.connectToServer(_name())
    if not s.waitForConnected(500):
        return False
    s.write(files().encode())
    s.flush()
    return s.bytesAvailable() > 0 or s.bytesAvailable() > 0 or s.waitForReadyRead(3000)


def first(args=()) -> bool:
    """True when this AssetLoom may open its window. Otherwise the other one has come forward."""
    if take():
        return True
    while True:
        end = time.time() + PATIENCE
        while time.time() < end:
            if ask():
                return False
            if take():                  # the other one was closing
                return True
            time.sleep(0.3)
        if "--minimized" in args:       # nobody asked for this start
            return False
        from PySide6.QtWidgets import QApplication, QMessageBox
        app = QApplication.instance() or QApplication(list(args))
        box = QMessageBox(QMessageBox.Question, "AssetLoom", "AssetLoom is already open, but it doesn't answer.\n\n"
                          "It may be busy with something big. If it stays stuck, end it in Task Manager and start it again.")
        wait = box.addButton("Wait", QMessageBox.AcceptRole)
        box.addButton("Close", QMessageBox.RejectRole)
        box.exec()
        app.processEvents()
        if box.clickedButton() is not wait:
            return False
