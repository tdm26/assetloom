"""Poses, tattoos and shaders that came as a pack are one card in the list of main items, with a page of their own."""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CODE = r'''
import os, sys, time
from PySide6.QtWidgets import QApplication
from assetloom import config
from assetloom.scanner import scan_root
root = sys.argv[1]
config.ensure_dirs()
app = QApplication([])
from assetloom.ui import itempage, main_window as M, viewstate
M.MainWindow.first_run = lambda s: None
w = M.MainWindow()
w.index.replace_library_assets(w.index.add_library(root), scan_root(root))
w.show()
def sort(by):
    w.sort_combo.setCurrentIndex(w.sort_combo.findData(by))
def names():
    return [r.name for r in w.model.rows]
def wait(ready):
    end = time.time() + 20
    while not ready() and time.time() < end:
        app.processEvents(); time.sleep(.01)
    assert ready(), names()
def at(name):
    return w.model.index(names().index(name))

sort("name"); w.refresh()
wait(lambda: names() == ["Chair", "Nice Walks", "Solo", "Zebra"])
card = next(r for r in w.model.rows if r.name == "Nice Walks")
assert card.type == "product" and card.meta["count"] == 5
for by in ("newest", "added", "size", "type", "random"):
    sort(by); assert sorted(names()) == ["Chair", "Nice Walks", "Solo", "Zebra"], (by, names())
sort("name")
# a search and a category show every single pose
w.search.setText("walk"); w.refresh(); assert len(names()) == 5 and "Nice Walks" not in names(), names()
w.search.clear(); w.refresh()
wait(lambda: w.cat_combo.findData("Pose") > 0)      # the categories are worked out in the background
w.cat_combo.setCurrentIndex(w.cat_combo.findData("Pose")); assert len(names()) == 5, names()
w.cat_combo.setCurrentIndex(0); assert len(names()) == 4
# complete files: still main items only
with w.index.conn:
    w.index.conn.executemany("INSERT OR REPLACE INTO missing_files (asset_id, n, refs, needs, mtime, checked) VALUES (?, 0, 0, '[]', ?, 0)",
                             w.index.conn.execute("SELECT id, mtime FROM assets").fetchall())
w.missing_combo.setCurrentIndex(w.missing_combo.findData("complete")); assert names() == ["Chair", "Nice Walks", "Solo", "Zebra"], names()
w.missing_combo.setCurrentIndex(0); assert len(names()) == 4
# its page
w._default_action(at("Nice Walks"))
page = itempage.shown(w)
assert page is not None and itempage.base(w) is None and len(names()) == 5
assert [b.text() for b in w.item_chips] == ["All (5)", "Shaders (1)", "Poses (4)"], [b.text() for b in w.item_chips]
assert not any(b.isVisibleTo(w.item_bar) for b in w.item_tools)
assert [w.item_folders.itemText(i) for i in range(w.item_folders.count())] == ["Folder: Any", "Faces", "Men", "Women"]
w.item_chips[1].click(); assert names() == ["Walk Smile"], names()
w.reset_filters(); w.item_folders.setCurrentIndex(2); assert names() == ["Men Walk M1", "Men Walk M2"], names()
w.reset_filters()
sent = []
w.send_rows = lambda rows, host: sent.append(rows[0].name)
w._default_action(at("Men Walk M1")); assert sent == ["Men Walk M1"]
w.item_back.click(); assert len(names()) == 4 and w.item_bar.isHidden()
# a folder with nothing but this pack shows the poses, and one that has more shows its card
base = os.path.dirname(w.index.search("M1")[0].dir)
w.filter = dict(w._blank_filter(), dir_prefix=os.path.join(base, "Men")); w.refresh()
assert names() == ["Men Walk M1", "Men Walk M2"], names()
w.filter = dict(w._blank_filter(), dir_prefix=os.path.dirname(base)); w.refresh()
assert names() == ["Nice Walks", "Solo"], names()
w.filter = w._blank_filter(); w.refresh()
# marks of single poses show on the card, removed ones are not counted
one = w.index.search("M1")[0]
w.index.set_favorite(one.id, True)
w._mark_ids([w.index.search("M2")[0].id], "hidden", True); w.refresh()
card = next(r for r in w.model.rows if r.name == "Nice Walks")
assert card.favorite and card.meta["count"] == 4, (card.favorite, card.meta["count"])
w._default_action(at("Nice Walks")); assert len(names()) == 4, names()
w.item_back.click()
# a right-click with very many selected loads nothing before something is chosen, and offers and does the same
from PySide6.QtWidgets import QMenu
def texts(menu):
    out = {}
    for a in menu.actions():
        out.update({a.menu().title() + ">" + k: v for k, v in texts(a.menu()).items()} if a.menu() else {a.text(): a})
    return out
w.view.selectAll()
rows, cards = w._chosen(), w._chosen(cards=True)
assert isinstance(rows, list) and len(rows) == 7 and len(cards) == 4
few, w.MANY = texts(w._items_menu(rows)), 1
lazy, more = w._chosen(), w._chosen(cards=True)
assert isinstance(lazy, M.LazyRows) and sorted(lazy.ids) == sorted(r.id for r in rows) and not lazy._pages
assert [r.name for r in more] == names() and w._ids_of(more) == lazy.ids and w._ids_of(cards) == w._ids_of(more)
menu = w._items_menu(lazy)
many = texts(menu)
assert {k for k in few if "tab's list" not in k and "Upgrade" not in k and "lighter copies" not in k and "outfit" not in k} == set(many), set(few) ^ set(many)
many["Rating>" + "\u2605" * 2 + "\u2606" * 3].trigger()
assert sorted(r.name for r in w.index.search("rating>=2")) == sorted(r.name for r in rows)
assert all(r.rating == 2 for r in w.model.rows), [(r.name, r.rating) for r in w.model.rows]    # the card of the pack too
# all of it goes back with Ctrl+Z, however many items it was
w.MOST_UNDO = 3
w.view.selectAll(); w._toggle_fav_selected()
assert all(r.favorite for r in w.model.rows) and len(w._undo) == 1 and w._undo[0][0] == "favorite (7 items)", w._undo
w._toggle_fav_selected(); assert not any(r.favorite for r in w.model.rows)
w.undo(); assert len(w.index.search("is:fav")) == 7 and not w._undo
w.view.selectAll()
flagged = []
w.flag_pictures = lambda rows, *a: flagged.append(([r.name for r in rows], a))
menu = QMenu(); w._add_fix_menu(menu, more)
next(v for k, v in texts(menu).items() if "sharper" in k).trigger()
assert flagged == [(names(), ())], flagged
w.MANY = 2000; w.view.clearSelection()
w.group_combo.setCurrentIndex(w.group_combo.findData("all")); assert len(names()) == 7, names()
print("fine", flush=True)
os._exit(0)
'''


LIGHTS = r'''
import sys
from assetloom import config, parts
from assetloom.db import Index
from assetloom.scanner import scan_root
from assetloom.ui import itempage
config.ensure_dirs()
ix = Index(config.DB_PATH)
ix.replace_library_assets(ix.add_library(sys.argv[1]), scan_root(sys.argv[1]))
got = {c.name: (c.meta["count"], [g[1] for g in parts.groups(ix, c.meta["item_ids"])]) for c in itempage.packs(ix)}
assert got == {"Moods": (2, ["Lights"]), "Night Slayers / Shirt": (2, ["Poser materials"]), "Walks": (2, ["Poser poses and settings"])}, got
print("fine")
'''


def test_lights_and_poser_presets_are_packs_too(tmp_path):
    lib = tmp_path / "lib"
    (lib / "data").mkdir(parents=True)
    for path in ("Light Presets/V/Moods/Dawn.duf", "Light Presets/V/Moods/Dusk.duf"):
        (lib / path).parent.mkdir(parents=True, exist_ok=True)
        (lib / path).write_text(json.dumps({"asset_info": {"type": "preset_light"}, "scene": {}}))
    for path in ("Materials/EI/Night Slayers/Shirt/Red.mc6", "Materials/EI/Night Slayers/Shirt/Blue.mc6", "Pose/Walks/W1.pz2",
                 "Pose/Walks/W2.pz2", "Props/Chair/Chair.pp2"):
        f = lib / "Runtime" / "Libraries" / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("{\n version { number 6 }\n}\n// " + path)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ASSETLOOM_HOME=str(tmp_path / "home"), PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", LIGHTS, str(lib)], env=env, capture_output=True, text=True, timeout=120)
    assert "fine" in r.stdout, r.stdout + r.stderr


def test_a_pack_is_one_card(tmp_path):
    lib = tmp_path / "lib"
    (lib / "data").mkdir(parents=True)

    def put(path, kind, **scene):
        f = lib / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"asset_info": {"type": kind}, "scene": scene}))
    poses = "People/Genesis 9/Poses/V/Nice Walks/"
    for name in ("Women/Walk W1", "Women/Walk W2", "Men/Walk M1", "Men/Walk M2"):
        put(poses + name + ".duf", "preset_pose")
    put(poses + "Faces/Walk Smile.duf", "preset_shader")
    put("People/Genesis 9/Poses/V/Solo/Solo.duf", "preset_pose")
    for name in ("Chair", "Zebra"):
        put("Props/V/%s/%s.duf" % (name, name), "scene_subset")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ASSETLOOM_HOME=str(tmp_path / "home"), PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", CODE, str(lib)], env=env, capture_output=True, text=True, timeout=120)
    assert "fine" in r.stdout, r.stdout + r.stderr
