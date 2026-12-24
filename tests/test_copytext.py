"""Text in the details panel can be selected and copied, and comes out clean."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CODE = r'''
import os, types
from PySide6.QtCore import Qt, QEvent
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication
app = QApplication([])
from assetloom.ui.main_window import CopyLabel, MainWindow, _breakable, clean_copy

path = "E:\\My Library\\People\\Hx Shorts 3 G8"
lab = CopyLabel(wordWrap=True)
lab.setTextFormat(Qt.RichText)
lab.setText('<a href="%s">%s</a>' % (path, _breakable(path)))
key = lambda kind: QKeyEvent(kind, Qt.Key_C, Qt.ControlModifier)

# nothing selected: the window's own Ctrl+C (copy the item) is left alone
e = key(QEvent.ShortcutOverride); e.ignore(); QApplication.sendEvent(lab, e)
assert not e.isAccepted()
assert not lab.menu().actions()[0].isEnabled()

lab.setSelection(0, len(path) + path.count("\\"))
assert lab.hasSelectedText()
e = key(QEvent.ShortcutOverride); e.ignore(); QApplication.sendEvent(lab, e)
assert e.isAccepted()
QApplication.sendEvent(lab, key(QEvent.KeyPress))
assert QApplication.clipboard().text() == path, repr(QApplication.clipboard().text())
QApplication.clipboard().clear()
lab.menu().actions()[0].trigger()
assert QApplication.clipboard().text() == path
assert lab.whole_text() == path

seen = []
lab.linkActivated.connect(seen.append)
assert lab.textInteractionFlags() & Qt.LinksAccessibleByMouse
assert clean_copy("one\u2029\u00a0\u00a0two\u2028three") == "one\ntwo\nthree"

MainWindow.first_run = lambda s: None       # the welcome window would wait for a click
w = MainWindow()
for n in ("name", "sub", "miss", "loc", "maps", "size", "formats", "tile", "src", "product", "figure", "scenes"):
    lab = getattr(w, "d_" + n)
    assert lab.textInteractionFlags() & Qt.TextSelectableByMouse, n
    assert lab.textInteractionFlags() & Qt.LinksAccessibleByMouse, n
w.d_name.setText("Bra <b> & Top")
assert w.d_name.whole_text() == "Bra <b> & Top"

# a file from another product's folder is not "the whole texture folder"
w.current = None
g = {"product": "Xelphy_2.0", "kind": "textures", "no_folder": True,
     "files": ["Runtime/Textures/AmourEtLuxure/Xelphy_2.0/Eyeliner 05.jpg"]}
one = w._texture_note([g], 68)
assert "whole texture folder" not in one and "other 67 files" in one and "Xelphy_2.0" in one, one
assert "whole texture folder" in w._texture_note([g], 1)
assert "whole texture folder" in w._texture_note([dict(g, files=["a/b/%d.jpg" % i for i in range(6)])], 8)
print("all good", flush=True)
os._exit(0)
'''


def test_text_can_be_copied(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ASSETLOOM_HOME=str(tmp_path / "home"),
               HOME=str(tmp_path), PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", CODE], env=env, capture_output=True, text=True, timeout=120)
    assert "all good" in r.stdout, r.stdout + r.stderr
