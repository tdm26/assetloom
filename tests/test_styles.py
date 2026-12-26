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
from assetloom.ui import itempage, main_window as M, viewstate
M.MainWindow.first_run = lambda s: None     # the welcome window would wait for a click
w = M.MainWindow()
w.index.replace_library_assets(w.index.add_library(root), scan_root(root))
w.show()
w.group_combo.setCurrentIndex(w.group_combo.findData("all"))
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
def wait(ready):
    end = time.time() + 20
    while not ready() and time.time() < end:
        app.processEvents(); time.sleep(.01)
    assert ready()

def page_ready():
    return itempage.shown(w) is not None and not w._page_busy

w.d_styles.linkActivated.emit("styles")
assert names() == ["Night Dress"] and w.item_bar.isVisibleTo(w)      # at once, the rest follows
wait(page_ready)
family = ["Dress Blue", "Dress Red", "Night Dress", "Sit"]
assert names() == family, names()
assert stem(w.model.rows[0]) == "Night Dress" and "Night Dress" in w.crumbs.text()
w._crumb_clicked("back")
assert names() == everything and not w.item_bar.isVisibleTo(w)
# from a style to its item
open_item("Dress Red")
w.show_styles()
wait(page_ready)
assert names() == family and stem(w.current) == "Dress Red", (names(), w.current)
w._crumb_clicked("back")
# main items only: what belongs to the dress is on its page, a pack without an item stays
w.group_combo.setCurrentIndex(w.group_combo.findData("main"))
wait(lambda: names() == ["Night Dress", "Shoes", "Silk"])
assert "+ 4 styles" in w.left_out.text(), w.left_out.text()
sent = []
w.send_rows = lambda rows, host: sent.append(stem(rows[0]))
def double(name):
    w._default_action(w.model.index(next(i for i, r in enumerate(w.model.rows) if stem(r) == name)))
w.search.setText("night"); w.refresh()
double("Night Dress"); wait(page_ready)
assert names() == family and not sent
# a color dragged from the page is for the item of the page
real, pages = M.bases.for_blender, []
M.bases.for_blender = lambda index, rows, page=None: pages.append(page and stem(page)) or real(index, rows, page)
w.model.mimeData([w.model.index(names().index("Dress Red"), 0)])
assert pages == ["Night Dress"], pages
M.bases.for_blender = real
chips = [b.text() for b in w.item_chips]
assert chips == ["All (4)", "Materials (2)", "Poses (1)", "Rest of its product (1)"], chips
w.item_chips[3].click(); assert names() == ["Shoe Gold"], names()
w.item_chips[1].click(); assert names() == ["Dress Blue", "Dress Red"]
w.folder_search.setText("red"); w.refresh(); assert names() == ["Dress Red"]
double("Dress Red"); assert sent == ["Dress Red"]                      # on the page it sends
w.reset_filters(); assert names() == family
assert [w.item_folders.itemText(i) for i in range(w.item_folders.count())] == ["Folder: Any", "Materials", "Poses"]
w.item_folders.setCurrentIndex(2); assert names() == ["Sit"]
state = viewstate.capture(w); assert state["search"] == "night"        # a restart opens the list again
# another search from the page, and Back from there
w.search.setText("dress"); w.refresh(); assert names() == ["Night Dress", "Shoes"]
double("Night Dress"); wait(page_ready); w.item_back.click()
assert w.search.text() == "dress" and names() == ["Night Dress", "Shoes"], names()
w.search.setText("red"); w.refresh(); assert names() == ["Dress Red"], names()     # only a color matches: it is shown
w.search.clear(); w.refresh(); double("Silk"); assert sent[-1] == "Silk"
w.search.setText("category:material"); w.refresh()
assert names() == ["Dress Blue", "Dress Red", "Shoe Gold"], names()    # materials were asked for
w.search.clear(); w.refresh()
w._crumb_clicked("everything"); assert names() == everything
M.bases.for_blender = lambda index, rows, page=None: pages.append(page) or {}
w.model.mimeData([w.model.index(0, 0)]); assert pages[-1] is None
M.bases.for_blender = real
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
            "asset_info": {"type": "preset_material"}, "scene": {"nodes": [{"id": "D", "url": "/data/V/Night/Dress/Dress.dsf#D"}],
            "materials": [{"groups": ["Cloth"]}]}}))
    (d / "Shoes.duf").write_text(json.dumps({"asset_info": {"type": "wearable"}, "scene": {"nodes": [
        {"id": "S", "url": "/data/V/Night/Shoes/Shoes.dsf#S", "geometries": [{"id": "g"}]}]}}))
    (d / "Materials" / "Shoe Gold.duf").write_text(json.dumps({
        "asset_info": {"type": "preset_material"}, "scene": {"nodes": [{"id": "S", "url": "/data/V/Night/Shoes/Shoes.dsf#S"}],
        "materials": [{"groups": ["Sole"]}]}}))
    (d / "Poses").mkdir()
    (d / "Poses" / "Sit.duf").write_text(json.dumps({"asset_info": {"type": "preset_pose"}, "scene": {}}))
    pack = tmp_path / "lib" / "Shader Presets" / "V" / "Fabrics"
    pack.mkdir(parents=True)
    (pack / "Silk.duf").write_text(json.dumps({"asset_info": {"type": "preset_shader"}, "scene": {}}))
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ASSETLOOM_HOME=str(tmp_path / "home"), PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", CODE, str(tmp_path / "lib")], env=env, capture_output=True, text=True,
                       timeout=120)
    assert "fine" in r.stdout, r.stdout + r.stderr
