"""Closed windows are only ever freed by the main thread, however busy a worker is."""
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CODE = r'''
import gc, json, sys, threading, weakref, os
from PySide6.QtCore import QThread, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QTreeWidget, QVBoxLayout
app = QApplication([])
gc.collect()
freed = []

class Window(QDialog):
    def __init__(self):
        super().__init__()
        self.me = self                       # only Python's search for unused objects finds it
        QVBoxLayout(self).addWidget(QTreeWidget())
        QTimer(self).start(1)

class Reader(QThread):
    def run(self):
        for _ in range(150):
            json.loads(json.dumps([{"a": [i, {}]} for i in range(3000)]))

gc.disable()
for _ in range(10):
    w = Window()
    weakref.finalize(w, lambda: freed.append(threading.current_thread() is threading.main_thread()))
    del w
if sys.argv[1] == "tidy":
    from assetloom.ui.tidy import Tidy
    gc.enable()
    keep = Tidy(app)
    assert not gc.isenabled()
else:
    gc.enable()
r = Reader()
r.start()
while r.isRunning():
    app.processEvents()
if sys.argv[1] == "tidy":
    before = list(freed)
    keep.last -= 400                         # long enough, but a scan runs or the window is in use
    keep.busy = lambda: True
    keep.look()
    keep.busy, keep.idle = lambda: False, lambda: False
    keep.look()
    assert freed == before
    keep.idle = lambda: True
    keep.look()
print(freed.count(True), freed.count(False), flush=True)
os._exit(0)
'''


@pytest.mark.parametrize("how, want", [("tidy", "10 0"), ("python", "0 10")])
def test_windows_are_freed_by_the_main_thread(how, want):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", CODE, how], env=env, capture_output=True, text=True, timeout=120)
    if how == "python" and r.stdout.strip() != want:
        pytest.skip("this Python or Qt does it another way: %r" % r.stdout)
    assert r.stdout.strip() == want, r.stdout + r.stderr


def test_a_scan_does_not_switch_it_on_again():
    import gc
    from assetloom.ui.main_window import ScanWorker
    was = gc.isenabled()
    try:
        for on in (False, True):
            (gc.enable if on else gc.disable)()
            w = ScanWorker([], False)
            w._scan = lambda: None
            w.run()
            assert gc.isenabled() is on
    finally:
        (gc.enable if was else gc.disable)()


def test_a_window_left_in_front_is_not_in_use(monkeypatch):
    from assetloom.ui import tidy
    for quiet, active, used in ((5, True, True), (400, True, False), (None, True, True), (5, False, False)):
        monkeypatch.setattr(tidy, "since_input", lambda q=quiet: q)
        assert tidy.in_use(active) is used


def test_the_last_input_is_known_on_windows():
    from assetloom.ui import tidy
    got = tidy.since_input()
    assert got is None or 0 <= got < 50 * 86400
    if sys.platform.startswith("win"):
        assert got is not None


CLOSED = r'''
import os
from PySide6.QtCore import QEvent, QThread
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QWidget
from shiboken6 import isValid
from assetloom.ui.tidy import Tidy
app = QApplication([])
win = QWidget()


class Window(QDialog):
    working = False

    def __init__(self):
        super().__init__(win)
        QPushButton(self).clicked.connect(lambda: self.close())     # keeps it alive in Python too

    def busy(self):
        return self.working


def look():
    n = tidy.drop_closed()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    return n


tidy = Tidy(app, window=win)
closed, shown, working = Window(), Window(), Window()
win.kept = Window()
working.working = True
shown.show()
assert look() == 0                                   # closed only since now, as far as is known
assert look() == 1 and not isValid(closed)
assert isValid(shown) and isValid(working) and isValid(win.kept)
working.working = False
asking = QDialog(win)
asking.setModal(True)
asking.show()
assert look() == look() == 0 and isValid(working)    # something waits for an answer
asking.close()
shown.close()
look()
assert look() == 3 and not isValid(working) and not isValid(shown) and isValid(win.kept)
print("fine", flush=True)
os._exit(0)
'''


def test_closed_windows_do_not_pile_up():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", CLOSED], env=env, capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == "fine", r.stdout + r.stderr
