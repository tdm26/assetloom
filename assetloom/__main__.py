import sys

from PySide6.QtWidgets import QApplication

from assetloom import APP_NAME
from assetloom.ui.main_window import MainWindow


def main() -> int:
    from assetloom.ui.viewer import configure_default_format
    configure_default_format()   # OpenGL 3.3 core for the 3D viewer
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    from PySide6.QtGui import QColor, QPalette
    pal = QPalette()
    for role, col in ((QPalette.Window, "#2b2b2b"), (QPalette.WindowText, "#e6e6e6"),
                      (QPalette.Base, "#1f1f1f"), (QPalette.AlternateBase, "#2b2b2b"),
                      (QPalette.Text, "#e6e6e6"), (QPalette.Button, "#3a3a3a"),
                      (QPalette.ButtonText, "#e6e6e6"), (QPalette.Highlight, "#d9822b"),
                      (QPalette.HighlightedText, "#ffffff"), (QPalette.ToolTipBase, "#333333"),
                      (QPalette.ToolTipText, "#e6e6e6"), (QPalette.PlaceholderText, "#8a8a8a")):
        pal.setColor(role, QColor(col))
    app.setPalette(pal)
    w = MainWindow()
    if "--minimized" in sys.argv:
        w.showMinimized()
    else:
        w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
