"""The details panel shows all styles of an item with one click."""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CODE = r'''
import os, sys, threading, time
from PySide6.QtWidgets import QApplication
from assetloom import config
from assetloom.scanner import scan_root
root = sys.argv[1]
config.ensure_dirs()
app = QApplication([])
from assetloom.ui import main_window as M, viewstate
M.MainWindow.first_run = lambda s: None     # the welcome window would wait for a click
w = M.MainWindow()
w.index.replace_library_assets(w.index.add_library(root), scan_root(root))
w.show()
w.refresh()

def stem(r):
    return os.path.splitext(os.path.basename(r.primary_path))[0]

def open_item(name):
    i = next(i for i, r in enumerate(w.model.rows) if stem(r) == name)
    w.show_details(w.model.index(i, 0))

def names():
    return sorted(stem(r) for r in w.model.rows)

everything = names()
open_item("Dress Red")
assert w.d_styles.isVisibleTo(w) and "Show its item" in w.d_styles.text()
open_item("Night Dress")
assert w.d_styles.isVisibleTo(w) and "Show all styles" in w.d_styles.text()
where = []
real = viewstate.show_picked
viewstate.show_picked = lambda *a: (where.append(threading.current_thread()), real(*a))
w.d_styles.linkActivated.emit("styles")
end = time.time() + 20
while not where and time.time() < end:
    app.processEvents(); time.sleep(.01)
assert where == [threading.main_thread()]
assert names() == ["Dress Blue", "Dress Red"], names()
assert "Styles for Night Dress" in w.crumbs.text()
w._crumb_clicked("back")
assert names() == everything
# from a style to its item
open_item("Dress Red"); where.clear()
w.show_styles()
end = time.time() + 20
while not where and time.time() < end:
    app.processEvents(); time.sleep(.01)
assert names() == ["Dress Blue", "Dress Red", "Night Dress"], names()
w._crumb_clicked("back")
menu = w._items_menu([next(r for r in w.model.rows if stem(r) == "Night Dress")])
find = next(a.menu() for a in menu.actions() if a.menu() and a.text() == "Find")
assert "All styles for this item" in [a.text() for a in find.actions()]
print("fine", flush=True)
os._exit(0)
'''


def test_all_styles_in_the_list(tmp_path):
    d = tmp_path / "lib" / "People" / "Genesis 9" / "Clothing" / "V" / "Night Dress"
    (d / "Materials").mkdir(parents=True)
    (tmp_path / "lib" / "data").mkdir()
    (d / "Night Dress.duf").write_text(json.dumps({"asset_info": {"type": "wearable"}, "scene": {"nodes": [
        {"id": "D", "url": "/data/V/Night/Dress/Dress.dsf#D", "geometries": [{"id": "g"}]}]}}))
    for c in ("Red", "Blue"):
        (d / "Materials" / ("Dress %s.duf" % c)).write_text(json.dumps({
            "asset_info": {"type": "preset_material"}, "scene": {"materials": [{"groups": ["Cloth"]}]}}))
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ASSETLOOM_HOME=str(tmp_path / "home"), PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", CODE, str(tmp_path / "lib")], env=env, capture_output=True, text=True,
                       timeout=120)
    assert "fine" in r.stdout, r.stdout + r.stderr
