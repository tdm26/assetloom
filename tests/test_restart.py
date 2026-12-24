"""A newer version put in the app's folder while it runs."""
import os
import subprocess
import sys
import time

from assetloom import __version__, updates

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def put(root, version, age=0):
    ui = root / "assetloom" / "ui"
    ui.mkdir(parents=True, exist_ok=True)
    for p, text in ((root / "assetloom" / "__init__.py", '__version__ = "%s"\n' % version), (ui / "x.py", "")):
        p.write_text(text)
        os.utime(p, (time.time() - age,) * 2)


def test_newer_version_is_seen_once_the_copy_is_done(tmp_path):
    assert updates.version_on_disk(str(tmp_path)) == ""              # nothing there
    put(tmp_path, "99.1.0", age=5)
    assert updates.version_on_disk(str(tmp_path)) == ""              # still being copied
    put(tmp_path, "99.1.0", age=120)
    assert updates.version_on_disk(str(tmp_path)) == "99.1.0"
    os.utime(tmp_path / "assetloom" / "ui" / "x.py")                 # another file arrives
    assert updates.version_on_disk(str(tmp_path)) == ""


def test_same_or_older_version_is_no_news(tmp_path):
    for v in (__version__, "0.1.0"):
        put(tmp_path, v, age=120)
        assert updates.version_on_disk(str(tmp_path)) == ""
    assert updates.version_on_disk() == ""                           # the app's own folder


CODE = r'''
import sys
from PySide6.QtWidgets import QApplication, QDialog
app = QApplication([])
from assetloom import applog, updates
from assetloom.ui import tidy
from assetloom.ui.main_window import MainWindow
MainWindow.first_run = lambda s: None       # the welcome window would wait for a click
w = MainWindow()
said, restarted, used = [], [], [True]
applog.log = said.append
updates.version_on_disk = lambda *a: "99.1.0"
tidy.in_use = lambda *a, **k: used[0]
w.restart_for_update = lambda: restarted.append(1)
w.settings["restart_when_idle"] = True


def minutes(n):
    for _ in range(n):
        w._look_for_new_version()


minutes(3)
assert said[1:] == ["restart waits: it is being used"] and not restarted, said
used[0] = False
d = QDialog(w)
d.setWindowTitle("Ratings")
d.show()
minutes(w.LEFT_OPEN - 1)
assert said[-1] == "restart waits: an open window (Ratings)" and len(said) == 3 and not restarted, said
d.running = d.busy = lambda: True                       # it works on something
minutes(3)
assert not restarted
d.busy = lambda: False
minutes(1)
assert restarted and not d.isVisible()                  # left open and forgotten
restarted.clear()
q = QDialog(w)                                          # one that asks something keeps it waiting
q.setModal(True)
q.show()
minutes(20)
assert not restarted and q.isVisible()
print("OK")
import os
sys.stdout.flush()
os._exit(0)
'''


def test_an_open_window_does_not_keep_the_new_version_waiting_for_ever(tmp_path):
    env = dict(os.environ, ASSETLOOM_HOME=str(tmp_path), QT_QPA_PLATFORM="offscreen", PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", CODE], env=env, capture_output=True, text=True, timeout=120)
    assert r.stdout.strip().endswith("OK"), r.stdout + r.stderr
