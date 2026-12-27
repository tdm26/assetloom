"""A saved search brings its filters back, and changes to searches and collections can be taken back."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CODE = r'''
import os, sys
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
from assetloom import backup, config, sync
from assetloom.db import Index
from assetloom.scanner import scan_root
config.ensure_dirs()
app = QApplication([])
from assetloom.ui import main_window as M, searches, viewstate
for n in ("sync_now", "resume_analyze", "refresh_daz_scripts", "_auto_fix", "_auto_backup", "check_updates",
          "start_watching", "rescan_after_update", "start_analyze", "first_run", "rescan"):
    if hasattr(M.MainWindow, n):
        setattr(M.MainWindow, n, lambda s, *a, **k: None)
from PIL import Image
lib = sys.argv[1]
for p in ("A/red one.obj", "A/blue one.obj", "B/red two.obj"):
    os.makedirs(os.path.dirname(os.path.join(lib, p)), exist_ok=True)
    open(os.path.join(lib, p), "w").write("v 0 0 0\n")
Image.new("RGB", (8, 8)).save(os.path.join(lib, "A", "red three.png"))
ix = Index(config.DB_PATH)
ix.replace_library_assets(ix.add_library(lib), scan_root(lib))
ix.save_search("Old", "blue")                       # as versions before 0.12.8 saved them
w = M.MainWindow()
w.group_combo.setCurrentIndex(w.group_combo.findData("all"))
names = lambda: sorted(r.name.lower() for r in w.model.rows)
typed, said, yes = [], [], [QMessageBox.Yes]
QInputDialog.getText = staticmethod(lambda *a, **k: (typed.pop(0) or k.get("text", ""), True))
QMessageBox.information = staticmethod(lambda *a, **k: said.append(a[2]))
QMessageBox.question = staticmethod(lambda *a, **k: (said.append(a[2]), yes[0])[1])
def pick(data):
    w.tree.clearSelection(); it = w._find_node(data); assert it is not None, data
    w.tree.setCurrentItem(it); it.setSelected(True); return it
def of(name):
    r = next(r for r in w.index.saved_searches() if r["name"] == name); return ("search", (r["id"], r["query"]))
saved = lambda: [r["name"] for r in w.index.saved_searches()]
assert len(names()) == 4, names()

w.save_search(); assert "choose a filter" in said.pop() and saved() == ["Old"]
# words with a filter
w.search.setText("red"); w.type_combo.setCurrentIndex(w.type_combo.findData("model")); w.refresh()
assert names() == ["red one", "red two"], (names(), w.type_combo.currentData(), w.search.text())
typed.append("Red models"); w.save_search(); assert saved() == ["Old", "Red models"] and w._find_node(of("Red models")).isSelected()
# a folder with a filter and no words; its name is suggested
w.search.clear(); w.type_combo.setCurrentIndex(0)
pick(("dir", os.path.join(lib, "A"))); w.ext_combo.setCurrentIndex(w.ext_combo.findData(".obj")); w.refresh()
assert names() == ["blue one", "red one"]
typed.append(""); w.save_search(); folder = saved()[0]; assert folder.startswith("A, "), saved()
# back, whatever is set now
w.ext_combo.setCurrentIndex(0); it = pick(of("Red models")); assert names() == ["red one", "red two"] and w.search.text() == "red"
pick(of(folder)); assert names() == ["blue one", "red one"] and w.search.text() == "" and w.type_combo.currentData() is None
state = viewstate.capture(w); viewstate.restore(w, state); w.refresh(); assert names() == ["blue one", "red one"]       # a restart
# clicked again after a change
it = w._find_node(of(folder)); w._sidebar_clicked(it); w.ext_combo.setCurrentIndex(0); w.refresh(); assert len(names()) == 3
w._sidebar_clicked(it); assert names() == ["blue one", "red one"]
# one with only words
w.ext_combo.setCurrentIndex(0); pick(of("Old")); assert names() == ["blue one"]
# the same name asks; Undo brings the old one back
yes[0] = QMessageBox.No; w.search.setText("two"); w.refresh(); typed.append("red MODELS"); w.save_search()
assert "Replace" in said.pop(); pick(of("Red models")); assert names() == ["red one", "red two"]
yes[0] = QMessageBox.Yes; w.type_combo.setCurrentIndex(0); w.refresh(); assert len(names()) == 3
searches.update(w, of("Red models")[1][0]); pick(of("Old")); pick(of("Red models")); assert len(names()) == 3
w.undo(); pick(of("Old")); pick(of("Red models")); assert names() == ["red one", "red two"]
typed.append("old"); searches.rename(w, of("Red models")[1][0]); assert "already" in said.pop() and "Red models" in saved()
typed.append("Reds"); searches.rename(w, of("Red models")[1][0]); assert "Reds" in saved() and "Red models" not in saved()
searches.delete(w, of("Reds")[1][0]); assert "Reds" not in saved(); w.undo(); assert "Reds" in saved()
# collections: Undo, and names that are taken
w.search.clear(); w.type_combo.setCurrentIndex(0); pick(("all", None))
ids = {r.name.lower(): r.id for r in w.model.rows}
typed.append("Mine"); w.new_collection([w.index.get(ids["red one"])]); mine = w.index.collections()[0]["id"]
w.add_to_collection(mine, [ids["red one"], ids["red two"]]); assert "1 item added" in w.statusBar().currentMessage()
typed.append("mine"); w.new_collection([w.index.get(ids["blue one"])]); assert len(w.index.collections()) == 1
assert len(w.index.collection_assets(mine)) == 3; w.undo(); assert len(w.index.collection_assets(mine)) == 2
pick(("coll", mine)); assert names() == ["red one", "red two"]
typed.append("In mine"); w.save_search()
other = w.index.add_collection("Other"); typed.append("MINE"); w.rename_collection(other); assert "already" in said.pop()
w.delete_collection(mine); assert len(names()) == 4 and len(w.index.collections()) == 1
pick(of("In mine")); assert "no longer" in w.statusBar().currentMessage(), (w.statusBar().currentMessage(), w.filter)
w.undo(); pick(of("Old")); pick(of("In mine")); assert names() == ["red one", "red two"]
# a backup and another computer keep the filters
for make in (backup.snapshot, lambda i: sync.export_state(i, "x")):
    s = make(w.index); assert set(s["search_views"]) == set(saved()) - {"Old"} and s["searches"]["Reds"] == "red"
backup.restore(w.index, backup.snapshot(w.index), replace=True); w.reload_sidebar(); pick(of("Old")); pick(of("In mine"))
assert names() == ["red one", "red two"], names()
# picked items are no search
viewstate.show_picked(w, [ids["red one"]], "Picked"); w.save_search(); assert "picked items" in said.pop()
print("FINE"); sys.stdout.flush(); os._exit(0)
'''


def test_saved_searches_and_collections(tmp_path):
    (tmp_path / "lib").mkdir()
    env = dict(os.environ, ASSETLOOM_HOME=str(tmp_path / "home"), QT_QPA_PLATFORM="offscreen", PYTHONPATH=ROOT)
    p = subprocess.run([sys.executable, "-c", CODE, str(tmp_path / "lib")], env=env, capture_output=True, text=True, timeout=120)
    assert "FINE" in p.stdout, (p.stdout + p.stderr)[-3000:]
