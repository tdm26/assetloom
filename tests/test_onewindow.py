"""A second start brings the open window forward instead of opening another one on the same library."""
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WINDOW = """
import sys; sys.path.insert(0, %r)
from assetloom import onewindow
assert onewindow.first()
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMainWindow
app = QApplication([]); onewindow.answer(app)
w = QMainWindow(); w.showMinimized()
def look():
    if not w.isMinimized():
        print("forward", flush=True); t.stop()
t = QTimer(interval=50); t.timeout.connect(look); t.start()
onewindow.newer = lambda: print("restart", flush=True)
print("open", flush=True)
app.exec()
""" % ROOT
START = """
import sys; sys.path.insert(0, %r)
from assetloom import onewindow
onewindow.PATIENCE = 20
if len(sys.argv) > 1:
    onewindow.files = lambda: "changed"
print(onewindow.first(["x", "--minimized"]), flush=True)
""" % ROOT


def _env(home):
    return dict(os.environ, ASSETLOOM_HOME=str(home), QT_QPA_PLATFORM="offscreen")


def _start(home, *args):
    return subprocess.run([sys.executable, "-c", START, *args], env=_env(home), capture_output=True, text=True, timeout=90).stdout.strip()


def test_a_second_start_brings_the_window_forward(tmp_path):
    p = subprocess.Popen([sys.executable, "-c", WINDOW], env=_env(tmp_path / "a"), stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "open"
        assert _start(tmp_path / "a") == "False"
        assert p.stdout.readline().strip() == "forward"
        assert _start(tmp_path / "a") == "False"
        assert _start(tmp_path / "a", "changed") == "False"
        assert p.stdout.readline().strip() == "restart"     # only for the one with changed files
        assert _start(tmp_path / "b") == "True"             # another library is another AssetLoom
    finally:
        p.kill()                                            # as after a crash: no mark is left behind
        p.wait()
    assert _start(tmp_path / "a") == "True"


def test_waits_for_one_that_is_closing(tmp_path):
    code = ("import sys, time; sys.path.insert(0, %r)\nfrom assetloom import onewindow\nassert onewindow.take()\n"
            "print('open', flush=True); time.sleep(3); onewindow.let_go(); time.sleep(30)" % ROOT)
    p = subprocess.Popen([sys.executable, "-c", code], env=_env(tmp_path), stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "open"
        t = time.time()
        assert _start(tmp_path) == "True" and time.time() - t > 1
    finally:
        p.kill()
        p.wait()
