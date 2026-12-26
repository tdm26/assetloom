"""AssetLoom's icon on every window, and the menus' style."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CODE = r'''
import os, sys
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QWindow
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
app = QApplication([])
from assetloom.ui import look
from assetloom.ui.main_window import apply_theme
apply_theme(app)
for w in (QDialog(), QMessageBox()):
    assert not w.windowIcon().isNull()
sizes = app.windowIcon().availableSizes()
assert QSize(16, 16) in sizes and QSize(256, 256) in sizes
for size in (16, 24, 32, 256):
    img = look.draw_icon(size).toImage()
    assert img.pixelColor(0, 0).alpha() < 128                          # round corners
    seen = {img.pixelColor(x, y).name() for x in range(size) for y in range(size)}
    assert "#ffffff" in seen                                          # the A
    c = img.pixelColor(size // 2, 1)
    assert c.red() > 200 and c.blue() < 100                           # on orange
for name in look._DRAW:
    icon = look.line_icon(name)
    off, on = (icon.pixmap(QSize(24, 24), look.QIcon.Normal, s).toImage() for s in (look.QIcon.Off, look.QIcon.On))
    assert off != on and any(off.pixelColor(x, y).alpha() > 200 for x in range(24) for y in range(24)), name

# the title bar: only on Windows, and only real windows
calls = []
class Fake:
    def DwmSetWindowAttribute(self, hwnd, what, value, size):
        calls.append((what.value, value._obj.value))
import ctypes, types
ctypes.windll = types.SimpleNamespace(dwmapi=Fake())
win = QWindow(); win.create()
sys.platform = "linux"
look.dark_title_bar(win)
assert calls == []
sys.platform = "win32"
look.dark_title_bar(None)
look.dark_title_bar(win)
assert calls == [(20, 1), (35, 0x232323), (36, 0xdcdcdc)], calls
tip = QWindow(); tip.setFlags(Qt.ToolTip); tip.create()
look.dark_title_bar(tip)
assert len(calls) == 3
assert look._colorref("#010203") == 0x030201
ctypes.windll = types.SimpleNamespace()                                # an old Windows without it
look.dark_title_bar(win)
print("all good", flush=True)
os._exit(0)
'''


def test_look(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ASSETLOOM_HOME=str(tmp_path), PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", CODE], env=env, capture_output=True, text=True, timeout=120)
    assert "all good" in r.stdout, r.stdout + r.stderr
