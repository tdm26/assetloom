import sys

from PySide6.QtWidgets import QApplication

from assetloom import APP_NAME
from assetloom.ui.main_window import MainWindow


def main() -> int:
    from assetloom.ui.viewer import configure_default_format
    configure_default_format()   # OpenGL 3.3 core for the 3D viewer
    from assetloom import applog, __version__
    applog.install_excepthook()
    # The window shares the interpreter with the scan thread: hand it over five times
    # as often as the default, so clicks and scrolling stay smooth during a scan.
    sys.setswitchinterval(0.001)
    applog.log("start %s  python %s  %s" % (__version__, sys.version.split()[0], sys.platform))
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    from assetloom.ui.main_window import apply_theme
    apply_theme(app)
    w = MainWindow()
    if "--minimized" in sys.argv:
        w.showMinimized()
    else:
        w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
