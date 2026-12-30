"""The outfit bar: things from several searches that are sent together."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CODE = r'''
import json, os, sys, time
from types import SimpleNamespace as NS2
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
item("People/Genesis 9/Clothing/V/Coat/Materials/Coat Red.duf", "preset_material")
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
w.send_rows = lambda r, host: sent.append(([x.name for x in r], host)) or True
bar.b_daz.click(); bar.b_blender.click()
assert sent == [(["Coat", "Bob", "Ann"], "daz"), (["Coat", "Bob", "Ann"], "blender")], sent
# a double-click on clothing opens the page with its colors, and one of them goes in the outfit from there
def wait(what):
    end = time.time() + 20
    while not what():
        app.processEvents(); time.sleep(.01)
        assert time.time() < end
from assetloom.ui import itempage
bar.list.itemDoubleClicked.emit(bar.list.item(0))
wait(lambda: not w._page_busy)
assert itempage.shown(w).id == coat.id and [r.name for r in map(w.index.get, w._page_ids)] == ["Coat", "Coat Red"], w._page_ids
w.view.setCurrentIndex(w.model.index(w.model.pos[w._page_ids[1]])); w.add_to_outfit()
assert bar.list.item(3).text() == "Coat Red" and bar.isVisible()
assert "colors" in bar.list.item(0).toolTip() and "colors" not in bar.list.item(3).toolTip()
bar.list.itemDoubleClicked.emit(bar.list.item(3))           # a color has no page: it is shown
assert w.current.name == "Coat Red"
bar.take_out([bar.ids[3]])
# Surprise me: what was put in stays, what it added is replaced by the next press, Ctrl+Z goes back
mine, sent_before = list(bar.ids), w.settings['outfit_sent']
told = []                       # everything it said: a finished scan can put its own message there right after
w.statusBar().messageChanged.connect(told.append)
bar.b_idea.click(); wait(lambda: bar.b_idea.isEnabled())
assert bar.ids == mine and any("nothing" in t for t in told), told     # only shoes are wanted, and there are none
bar.put(mine)
person = [r.id for r in bar.rows() if r.subtype == "Figure" or r.subtype == "Character"]
bar.put(person); bar.suggested = []
bar.b_idea.click(); wait(lambda: bar.b_idea.isEnabled() and bar.suggested)
one = list(bar.ids)
assert one[:len(person)] == person and coat.id in one and len(one) == len(person) + 2, one
bar.b_idea.click()
assert len(bar.ids) == len(one) and set(bar.ids) == set(one)
w.undo(); w.undo()
assert bar.ids == person and not bar.suggested
# a pose comes along for one person, never for two, and one that was put in stays
class Pool:
    def pick(self, need):
        asked.append("pose" in need); return []
asked, kept = [], bar.pool
bar.pool = kept[0], Pool(); bar.put(person); bar._idea()
M_two = NS2(id="p2", subtype="Character", primary_path="x/y/z.duf", meta={"figure": "Genesis 9"}, name="Eve")
real = bar.rows
bar.rows = lambda: real() + [M_two]; bar._idea()
bar.rows = lambda: real() + [NS2(id="p3", subtype="Pose", primary_path="x/y/z.duf", meta={}, name="Sit")]; bar._idea()
assert asked[0] and not any(asked[12:]) and len(asked) == 36, asked
bar.rows = real; bar.pool = kept; bar.suggested = []
bar.put(mine); w.settings['outfit_sent'] = sent_before
# sent again as it is: all of it. With one more piece: it asks, and offers that piece alone
bar.take_out([bob.id])
bar.b_daz.click()
bar.add([bob])
def answer(text):
    def ex(box):
        assert "Bob" in box.text() and "2 of these 3" in box.text(), box.text()
        b, = [b for b in box.buttons() if b.text().replace("&", "") == text]
        b.click()
    QMessageBox.exec = ex
answer("Cancel"); bar.b_daz.click()
answer("Send everything"); bar.b_blender.click()
assert sent[2:] == [(["Coat", "Ann"], "daz"), (["Coat", "Ann", "Bob"], "blender")], sent[2:]
bar.take_out([bob.id]); bar.add([bob])
answer("Send only the new"); bar.b_daz.click()
assert sent[4:] == [(["Bob"], "daz")] and set(config.load()["outfit_sent"]["daz"]) == {coat.id, bob.id, ann.id}, sent[4:]
QMessageBox.exec = None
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
# more for the person in it: from the button, in the whole library again
assert not bar.b_more.isHidden()
w.fit_combo.setCurrentIndex(w.fit_combo.count() - 1)
assert w.fit_combo.currentText() == "Genesis 9  (4)" and w.fit_combo.currentData() == "Genesis 9", w.fit_combo.currentText()
bar._fill_more()
menu = bar.b_more.menu()
assert [x.text() for x in menu.actions()][:3] == ["That fits Genesis 9", "Hair", "Clothing"], [x.text() for x in menu.actions()]
menu.actions()[1].trigger()
assert [w.model.rows[i].name for i in range(w.model.rowCount())] == ["Bob"] and w.fit_combo.currentIndex() == 0, w.search.text()
menu.actions()[2].trigger()
assert [w.model.rows[i].name for i in range(w.model.rowCount())] == ["Coat"], w.search.text()
# shoes bring their foot pose along, for one person, last of all; and it can be left out
def pose(rel, *urls):
    item(rel, "preset_pose"); p = os.path.join(root, rel); d = json.load(open(p))
    d["scene"]["animations"] = [{"url": u, "keys": [[0, 20]]} for u in urls]; json.dump(d, open(p, "w"))
item("People/Genesis 9/Clothing/V/Pumps/Outfit/Red Heels.duf", "wearable")
pose("People/Genesis 9/Clothing/V/Pumps/Poses/Red Heels Foot Pose.duf", "name://@selection/l_foot:?rotation/x/value")
w.index.replace_library_assets(w.index.libraries()[0]["id"], scan_root(root))
rows = {r.name: r for r in w.index.search()}
heels = rows["Pumps Red Heels"]
n = len(sent); bar.put([ann.id, heels.id]); w.settings["outfit_sent"] = {}
assert "foot pose is sent along" in bar.note.text(), bar.note.text()
bar.b_daz.click()
bar.note.linkActivated.emit("feet:"); w.settings["outfit_sent"] = {}
assert "not sent along" in bar.note.text()
bar.b_daz.click()
bar.note.linkActivated.emit("feet:"); w.settings["outfit_sent"] = {}
assert sent[n:] == [(["Ann", "Pumps Red Heels", "Pumps Red Heels Foot Pose"], "daz"), (["Ann", "Pumps Red Heels"], "daz")], sent[n:]
from assetloom.ui import outfit as O
assert O.feet_for(w.index, [heels]) is None and O.feet_for(w.index, [ann, M_two, heels]) is None
pose("People/Genesis 9/Clothing/V/Pumps/Poses/Red Heels Foot Pose.duf", "name://@selection/l_foot:?rotation/x/value",
     "name://@selection/l_shin:?rotation/x/value")
O._only_feet.cache_clear()
assert O.feet_for(w.index, [ann, heels]) is None                   # it would undo a pose of the whole body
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
# too much for the card: lighter copies are offered, and put in when they are there
import shutil
from assetloom.ui import outfit as O
again.model.missing_ids = set()
class Card:
    def __call__(self): return "Card", 16 << 30
    def cache_info(self): return NS(currsize=1)
texmem.card = Card()
gpumem.keep(again.index, coat, 13 << 30)
bar.put([coat.id, ann.id])
assert "13.0 GB of your 16.0 GB" in bar.info.text(), bar.info.text()
assert "too much" in bar.note.text() and "make" in bar.note.text(), bar.note.text()
made = []
again.make_lighter = lambda path="", paths=(): made.append(list(paths))
bar.note.linkActivated.emit("make")
assert made == [[coat.primary_path]]
shutil.copy(coat.primary_path, coat.primary_path[:-4] + " lighter 2K.duf")
again.index.replace_library_assets(again.index.libraries()[0]["id"], scan_root(root))
small, = (r for r in again.index.search() if "ighter" in r.name)
bar.say()
assert "swap" in bar.note.text()                          # also when it is not measured yet
gpumem.keep(again.index, small, 1 << 30)
shutil.copy(coat.primary_path, coat.primary_path[:-4] + " lighter 4K.duf")
again.index.replace_library_assets(again.index.libraries()[0]["id"], scan_root(root))
large, = (r for r in again.index.search() if "ighter 4" in r.name)
gpumem.keep(again.index, large, 5 << 30)
assert list(bar._lighter().values()) == [large.id]        # the best that fits
gpumem.keep(again.index, large, 125 << 27)
assert list(bar._lighter().values()) == [small.id]
bar.note.linkActivated.emit("swap")
assert bar.ids == [small.id, ann.id] and bar.note.isHidden(), (bar.ids, bar.note.text())
print("fine", flush=True)
os._exit(0)
'''


def test_the_outfit_bar(tmp_path):
    r = subprocess.run([sys.executable, "-c", CODE, str(tmp_path / "lib")], cwd=ROOT, capture_output=True, text=True, timeout=90,
                       env={**os.environ, "ASSETLOOM_HOME": str(tmp_path / "home"), "QT_QPA_PLATFORM": "offscreen"})
    assert "fine" in r.stdout, r.stdout + r.stderr
