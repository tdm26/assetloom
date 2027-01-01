import sys
import threading

from assetloom import APP_NAME


def read_ahead(db_path: str) -> None:
    """Read what the sidebar asks the database first, while the window's code still loads.
    On a drive that was not read since the PC started, that alone takes seconds. Only fills
    the system's file cache: the window asks again itself."""
    import os
    import pathlib
    import sqlite3
    if not os.path.isfile(db_path):
        return
    try:
        con = sqlite3.connect(pathlib.Path(db_path).absolute().as_uri() + "?mode=ro", uri=True)
        try:
            con.execute("SELECT COUNT(*) FROM assets").fetchone()
            for _row in con.execute("SELECT value FROM count_cache WHERE LENGTH(value) < 4000000"):
                pass
        finally:
            con.close()
    except sqlite3.Error:
        pass


def load_all() -> None:
    """Load every part of the app now. A new version copied into the folder while this one runs would otherwise
    be mixed with it: a window opened for the first time came from the new version, the rest from the old."""
    for _name in load_steps():
        pass


def load_steps():
    """load_all() one module at a time, so the window stays quick meanwhile."""
    import importlib
    import pkgutil
    import assetloom
    import assetloom.ui
    for pkg in (assetloom, assetloom.ui):
        for m in pkgutil.iter_modules(pkg.__path__):
            name = pkg.__name__ + "." + m.name
            if not m.name.startswith("__") and name not in sys.modules:
                try:
                    importlib.import_module(name)
                except Exception as exc:     # an optional part whose library is not installed
                    from assetloom import applog
                    applog.log("not loaded: %s: %r" % (name, exc))
                yield name


def make_app(args, percent):
    """The Qt application, with everything in it ``percent`` large."""
    import os
    from PySide6.QtWidgets import QApplication
    try:
        percent = min(200, max(75, int(percent)))
    except (TypeError, ValueError):
        percent = 100
    before = os.environ.get("QT_SCALE_FACTOR")
    if percent != 100:
        os.environ["QT_SCALE_FACTOR"] = "%.2f" % (percent / 100)
    try:
        return QApplication(args)
    finally:       # read once, by the line above: DAZ Studio is a Qt program too and must not get it from here
        if before is None:
            os.environ.pop("QT_SCALE_FACTOR", None)
        else:
            os.environ["QT_SCALE_FACTOR"] = before


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--animation-design":
        from assetloom.animation_design import run
        run(sys.argv[2])
        return 0
    import gc
    gc.disable()                # from the first thread on; ui/tidy.py does this work in the main thread
    from assetloom import config, onewindow
    if not onewindow.first(sys.argv):
        return 0
    threading.Thread(target=read_ahead, args=(config.DB_PATH,), daemon=True).start()
    from assetloom.ui.main_window import MainWindow
    from assetloom.ui.viewer import configure_default_format
    configure_default_format()   # OpenGL 3.3 core for the 3D viewer
    from assetloom import applog, __version__
    applog.install_excepthook()
    ended = applog.how_it_ended()
    applog.watch_crashes()
    applog.running_mark(True)
    applog.alive()
    # The window shares the interpreter with the scan thread: hand it over five times
    # as often as the default, so clicks and scrolling stay smooth during a scan.
    sys.setswitchinterval(0.001)
    applog.log("start %s  python %s  %s" % (__version__, sys.version.split()[0], sys.platform))
    if ended:
        applog.log(ended)
    from PySide6.QtCore import Qt
    app = make_app(sys.argv, config.load().get("ui_scale"))
    app.setApplicationName(APP_NAME)
    onewindow.answer(app)

    def signed_out(_manager):
        applog.log("Windows is closing: signing out, restarting or shutting down")
        applog.running_mark(False)          # the next minute sets it again when that was called off
    app.commitDataRequest.connect(signed_out, Qt.DirectConnection)
    from assetloom.ui.main_window import apply_theme
    apply_theme(app)
    from assetloom.ui.tidy import Tidy, in_use
    from assetloom import listfix
    if not listfix.at_start(app, config.DB_PATH):
        applog.running_mark(False)
        return 1
    w = MainWindow()
    onewindow.newer = w.restart_for_update
    tidy = Tidy(app, idle=lambda: not in_use(app.applicationState() == Qt.ApplicationActive),      # noqa: F841
                busy=lambda: w.scan_worker is not None and w.scan_worker.isRunning(), window=w)
    if "--minimized" in sys.argv:
        w.showMinimized()
    else:
        w.show()
    from PySide6.QtCore import QTimer
    steps, loader = load_steps(), QTimer(interval=40)
    loader.timeout.connect(lambda: next(steps, None) or loader.stop())
    QTimer.singleShot(1500, loader.start)
    code = app.exec()
    applog.running_mark(False)
    onewindow.let_go()
    if w.restart_wanted:
        from assetloom import updates
        applog.log("restarting for a new version")
        updates.start_again(minimized=w.restart_wanted == "minimized")
    return code


if __name__ == "__main__":
    sys.exit(main())
