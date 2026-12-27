"""Looking what the background checks still have to do takes seconds on a big library: the window never waits for it."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CODE = r'''
import json, os, sys, threading, time
from pathlib import Path
from PySide6.QtWidgets import QApplication
app = QApplication([])
from assetloom import config
from assetloom.db import Index
from assetloom.scanner import scan_root
from assetloom.ui import main_window as M
root = Path(sys.argv[1])
(root / "Props").mkdir(parents=True)
(root / "data").mkdir()
(root / "Props/Box.duf").write_text(json.dumps({"asset_info": {"type": "prop"}, "scene": {"nodes": [
    {"id": "b", "url": "/data/V/Gone/Box.dsf#b"}]}}), encoding="utf-8")
config.ensure_dirs()
ix = Index(config.DB_PATH)
ix.replace_library_assets(ix.add_library(str(root), kind="daz"), scan_root(str(root))); ix.conn.close()
M.MainWindow.first_run = lambda s: None
w = M.MainWindow()

def wait(until, s=20):
    end = time.time() + s
    while time.time() < end and not until():
        app.processEvents(); time.sleep(.01)
    assert until(), {k: v for k, v in w.__dict__.items() if k.startswith(('_loads', '_miss_auto', '_todo', 'missing_worker', 'loads_worker'))}

who = []
for mod, name in ((M.missing, "unchecked"), (M.bases, "unread")):
    def spy(*a, _f=getattr(mod, name), _n=name, **k):
        who.append((_n, threading.current_thread() is threading.main_thread()))
        return _f(*a, **k)
    setattr(mod, name, spy)
wait(lambda: not (w.scan_worker and w.scan_worker.isRunning()))
# a scan ended while it was looking: what that look found does not count
w._auto_missing_tick()
assert w._todo_task
w._todo_task = None
end = time.time() + 1
while time.time() < end:
    app.processEvents(); time.sleep(.01)
assert not w._loads_done and not w._miss_auto_idle and not w.model.missing_ids
del who[:]
w._auto_missing_tick()
def on():           # the timer asks again every 90 seconds
    if not w._checking_or_scanning():
        w._auto_missing_tick()
    return w._miss_auto_idle
wait(on)
assert len(w.model.missing_ids) == 1, w.model.missing_ids
assert ("unchecked", False) in who and ("unchecked", True) not in who, who
# with its drive off, the panel says so and does not say "Checking..." for ever
box = w.index.get(next(iter(w.model.missing_ids)))
os.rename(root, str(root) + " away")
w.current = box
w._check_missing_current(force=True)
wait(lambda: "Can't check" in w.d_miss.text())
assert str(root) in w.d_miss.text() and w.model.missing_ids == {box.id}
print("ok"); sys.stdout.flush(); os._exit(0)
'''


def test_the_window_does_not_wait_for_it(tmp_path):
    env = dict(os.environ, ASSETLOOM_HOME=str(tmp_path / "home"), QT_QPA_PLATFORM="offscreen")
    r = subprocess.run([sys.executable, "-c", CODE, str(tmp_path / "lib")], cwd=ROOT, env=env, capture_output=True, text=True,
                       timeout=120)
    assert r.returncode == 0 and "ok" in r.stdout, r.stdout + r.stderr
