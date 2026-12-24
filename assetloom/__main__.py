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


def main() -> int:
    from assetloom import config
    threading.Thread(target=read_ahead, args=(config.DB_PATH,), daemon=True).start()
    from PySide6.QtWidgets import QApplication
    from assetloom.ui.main_window import MainWindow
    from assetloom.ui.viewer import configure_default_format
    configure_default_format()   # OpenGL 3.3 core for the 3D viewer
    from assetloom import applog, __version__
    applog.install_excepthook()
    applog.watch_crashes()
    unclean = applog.running_mark(True)
    # The window shares the interpreter with the scan thread: hand it over five times
    # as often as the default, so clicks and scrolling stay smooth during a scan.
    sys.setswitchinterval(0.001)
    applog.log("start %s  python %s  %s" % (__version__, sys.version.split()[0], sys.platform))
    if unclean:
        applog.log("the last run did not close normally (see crash.log for a trace, if there is one)")
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    from assetloom.ui.main_window import apply_theme
    apply_theme(app)
    w = MainWindow()
    if "--minimized" in sys.argv:
        w.showMinimized()
    else:
        w.show()
    code = app.exec()
    applog.running_mark(False)
    if w.restart_wanted:
        from assetloom import updates
        applog.log("restarting for a new version")
        updates.start_again(minimized=w.restart_wanted == "minimized")
    return code


if __name__ == "__main__":
    sys.exit(main())
