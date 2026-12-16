import sys

from PySide6.QtWidgets import QApplication

from assetloom import APP_NAME
from assetloom.ui.main_window import MainWindow


def main() -> int:
    from assetloom.ui.viewer import configure_default_format
    configure_default_format()   # OpenGL 3.3 core for the 3D viewer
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
