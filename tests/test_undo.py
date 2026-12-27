"""Ctrl+Z takes back marks, ratings, tags and collections."""
import os
import subprocess
import sys

from assetloom.db import Index
from assetloom.scanner import scan_root

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def make(tmp_path):
    lib = tmp_path / "x" / "A"
    lib.mkdir(parents=True)
    for n in ("One", "Two", "Three"):
        (lib / (n + ".obj")).write_text("v 0 0 0\n")
    ix = Index(str(tmp_path / "db.sqlite"))
    ix.replace_library_assets(ix.add_library(str(tmp_path / "x")), scan_root(str(tmp_path / "x")))
    return ix, {r.name: r.id for r in ix.search()}, str(lib)


def test_everything_goes_back(tmp_path):
    ix, ids, folder = make(tmp_path)
    one, two = ids["One"], ids["Two"]
    ix.set_tags(one, "hero")
    ix.set_rating(one, 4)
    c, gone = ix.add_collection("Mine"), ix.add_collection("Gone")
    ix.add_to_collection(c, [one])
    ix.add_to_collection(gone, [two])
    state = ix.user_state(ids.values())
    ix.bulk_tags(ids.values(), add=["night"], remove=["hero"])
    ix.set_rating(list(ids.values()), 1)
    ix.set_favorite(two, True)
    ix.set_adult(two, True)
    ix.remove_from_collection(c, [one])
    ix.remove_collection(gone)
    ix.set_note(one, "keep me")
    ix.hide_dir(folder)
    assert ix.search() == [] and ix.hidden_dirs()
    ix.put_back(state)
    assert {r.name: (r.tags, r.rating, r.favorite) for r in ix.search()} == {
        "One": ("hero", 4, False), "Two": ("", 0, False), "Three": ("", 0, False)}
    assert [r.name for r in ix.search("hero")] == ["One"] and ix.search("night") == [] and ix.hidden_dirs() == []
    assert ix.collection_assets(c) == [one] and ix.adult_ids() == set() and ix.note(one) == "keep me"
    assert [r.name for r in ix.search("keep")] == ["One"]


def test_counts_leave_out_hidden_items_after_each_change(tmp_path):
    ix, ids, _folder = make(tmp_path)
    other = Index(str(tmp_path / "db.sqlite"))
    assert ix.counts() == {"model": 3}
    ix.set_mark(ids.values(), "hidden", True)
    assert ix.counts() == other.counts() == {}
    ix.set_mark([ids["One"]], "hidden", False)
    assert ix.counts() == other.counts() == {"model": 1}        # the other connection sees it as well
    state = ix.user_state(ids.values())
    other.set_mark(ids["One"], "hidden", True)
    assert ix.counts() == {}
    ix.put_back(state)
    assert ix.counts() == other.counts() == {"model": 1} and [r.name for r in ix.search()] == ["One"]


CODE = r'''
import os, sys
from PySide6.QtWidgets import QApplication, QMessageBox
from assetloom import config
from assetloom.scanner import scan_root
config.ensure_dirs()
app = QApplication([])
from assetloom.ui import main_window as M
M.MainWindow.first_run = lambda s: None
w = M.MainWindow()
root = sys.argv[1]
w.index.replace_library_assets(w.index.add_library(root), scan_root(root))
w.show(); w.reload_sidebar(); w.refresh()
names = lambda: sorted(r.name for r in w.model.rows)
assert not w.undo_action.isEnabled() and names() == ["One", "Two"]
w.view.setCurrentIndex(w.model.index(0))
first = w.current.name
w.rate_rows([w.current], 3)
w.d_tags.setText("hero"); w._save_tags(); w._save_tags()       # the second one changes nothing
w.hide_rows([w.model.rows[1]], True)
QMessageBox.question = lambda *a: QMessageBox.Yes
w.hide_folder(os.path.join(root, "A"))
assert names() == [] and "folder" in w.undo_action.text() and len(w._undo) == 4, [u[0] for u in w._undo]
w.undo()
assert names() == [first] and w.index.hidden_dirs() == []
w.undo()
assert names() == ["One", "Two"] and w.undo_action.text() == "Undo: tags (1 item)", w.undo_action.text()
w.undo(); w.undo(); w.undo()
r = w.index.search(first)[0]
assert (r.tags, r.rating) == ("", 0) and not w.undo_action.isEnabled()
if w.current is not None and w.current.name == first:
    assert w.d_tags.text() == "" and w.d_rating.currentData() == 0
print("fine", flush=True)
os._exit(0)
'''


def test_undo_in_the_window(tmp_path):
    make(tmp_path)
    os.remove(tmp_path / "x" / "A" / "Three.obj")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ASSETLOOM_HOME=str(tmp_path / "home"), PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", CODE, str(tmp_path / "x")], env=env, capture_output=True, text=True,
                       timeout=120)
    assert "fine" in r.stdout, r.stdout + r.stderr
