"""The outfit bar: things from several searches that are sent together."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CODE = r'''
import json, os, sys, time
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
from assetloom import config, gpumem, texmem
from assetloom.scanner import scan_root
config.ensure_dirs()
app = QApplication([])
from assetloom.ui import main_window as M
M.MainWindow.first_run = lambda s: None
texmem.card()                                       # known: no question to the driver in between
root = sys.argv[1]
def item(rel, kind):
    p = os.path.join(root, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump({"file_version": "0.6.0.0", "asset_info": {"id": "/" + rel, "type": kind}, "scene": {"nodes": []}}, open(p, "w"))
item("People/Genesis 9/Clothing/V/Coat/Coat.duf", "wearable")
item("People/Genesis 9/Hair/V/Bob/Bob.duf", "wearable")
item("People/Genesis 9/Characters/Ann.duf", "character")
w = M.MainWindow()
w.index.replace_library_assets(w.index.add_library(root, kind="daz"), scan_root(root))
w.show(); w.reload_sidebar(); w.refresh()
rows = {r.name: r for r in w.index.search()}
coat, bob, ann = rows["Coat"], rows["Bob"], rows["Ann"]
bar = w.outfit
assert bar.isHidden()
gpumem.keep(w.index, coat, 300 << 20); gpumem.keep(w.index, bob, 200 << 20)
w.view.setCurrentIndex(w.model.index(w.model.pos[coat.id])); app.processEvents()
assert not w.b_outfit.isHidden()
w.b_outfit.click()
assert bar.isVisible() and bar.ids == [coat.id]
w.search.setText("bob"); w.refresh()
w.view.selectAll(); w.add_to_outfit(); w.add_to_outfit()                # twice: only once in it
assert bar.ids == [coat.id, bob.id] and "2 items" in bar.info.text() and "500 MB" in bar.info.text(), bar.info.text()
bar.add([ann])
sent = []
w.send_rows = lambda r, host: sent.append(([x.name for x in r], host))
bar.b_daz.click(); bar.b_blender.click()
assert sent == [(["Coat", "Bob", "Ann"], "daz"), (["Coat", "Bob", "Ann"], "blender")], sent
# saved, changed, saved again, undone
QInputDialog.getText = staticmethod(lambda *a, **k: ("Winter", True))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
bar.save()
cid, = (c["id"] for c in w.index.collections() if c["name"] == "Winter")
assert set(w.index.collection_assets(cid)) == set(bar.ids)
bar.take_out([bob.id])
assert bar.list.count() == 2
bar.save()
assert set(w.index.collection_assets(cid)) == {coat.id, ann.id}
w.undo()
assert set(w.index.collection_assets(cid)) == {coat.id, bob.id, ann.id} and len(w.index.collections()) == 1
bar.b_clear.click()
assert bar.isHidden() and config.load()["outfit"] == []
bar.open_saved(cid)
assert set(bar.ids) == {coat.id, bob.id, ann.id} and bar.isVisible()
# it is there again after a restart, without what is gone
w.close()
config.save({**config.load(), "outfit": [coat.id, "gone", ann.id]})
again = M.MainWindow(); again.show()
assert again.outfit.ids == [coat.id, ann.id] and again.outfit.isVisible()
# what to know before it is sent
from types import SimpleNamespace as NS
from assetloom.ui.outfit import for_another_model
def thing(name, subtype, figure): return NS(name=name, subtype=subtype, meta={"figure": figure})
def odd(*rows):
    want, other = for_another_model(rows)
    return want, [r.name for r in other]
g9, g8, g81 = thing("Ann", "Character", "Genesis 9"), thing("Eve", "Character", "Genesis 8 Female"), "Genesis 8.1 Female"
assert odd(g9, thing("a", "Wardrobe", "Genesis 9"), thing("b", "Hair", "Genesis 8 Female"), thing("c", "Prop", "")) == ("Genesis 9", ["b"])
assert odd(g8, thing("a", "Wardrobe", g81), thing("b", "Wardrobe", "Genesis 8 Male"), thing("c", "Hair", "Genesis 8")) == ("Genesis 8 Female", ["b"])
assert odd(g8, g9, thing("a", "Wardrobe", "Genesis 9"), thing("b", "Hair", g81))[1] == []
assert odd(thing("a", "Wardrobe", "Genesis 9"), thing("b", "Hair", "Genesis 9"), thing("c", "Hair", "Genesis 3 Female"))[1] == ["c"]
assert odd(thing("a", "Prop", "")) == ("", []) and odd() == ("", [])
bar = again.outfit
assert bar.note.isHidden()
again.model.missing_ids = {coat.id}
bar.look()
assert not bar.note.isHidden() and "Files are missing" in bar.note.text() and "Coat" in bar.note.text()
print("fine", flush=True)
os._exit(0)
'''


def test_the_outfit_bar(tmp_path):
    r = subprocess.run([sys.executable, "-c", CODE, str(tmp_path / "lib")], cwd=ROOT, capture_output=True, text=True, timeout=90,
                       env={**os.environ, "ASSETLOOM_HOME": str(tmp_path / "home"), "QT_QPA_PLATFORM": "offscreen"})
    assert "fine" in r.stdout, r.stdout + r.stderr
