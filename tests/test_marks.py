"""A rating or a favorite star shows at once, without searching the list again."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CODE = r'''
import os, sys
from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import QApplication
from assetloom import config
from assetloom.db import Index
from assetloom.scanner import scan_root
root = sys.argv[1]
config.ensure_dirs()
app = QApplication([])
from assetloom.ui.main_window import MainWindow
MainWindow.first_run = lambda s: None       # the welcome window would wait for a click
w = MainWindow()
lib = w.index.add_library(root)
w.index.replace_library_assets(lib, scan_root(root))
w.refresh()
searched = []
real = w.index.search
w.index.search = lambda *a, **k: (searched.append(1), real(*a, **k))[1]

def pick(*rows):
    w.view.clearSelection()
    for i in rows:
        w.view.setCurrentIndex(w.model.index(i, 0))
    for i in rows:
        w.view.selectionModel().select(w.model.index(i, 0), QItemSelectionModel.Select)

pick(1, 2, 3)
assert len(w.selected_rows()) == 3
w.rate_rows(w.selected_rows(), 4)
w._toggle_fav_selected()
assert not searched
assert [r.rating for r in w.model.rows] == [0, 4, 4, 4, 0]
assert [r.favorite for r in w.model.rows] == [False, True, True, True, False]
assert len(w.selected_rows()) == 3                       # still all three
assert w.d_rating.currentData() == 4 and w.d_fav.isChecked()
assert w.current is not None and w.current.rating == 4
assert w.model.index(1, 0).data().startswith("\u2605")
assert [r.rating for r in real(lazy=True)] == [0, 4, 4, 4, 0]    # and saved

# 18+ marks: only the pictures change while the list shows them blurred
w.adult_combo.setCurrentIndex(w.adult_combo.findData("blur")); w.refresh(); pick(1, 2); searched.clear()
w.mark_adult_rows(w.selected_rows(), True)
assert not searched and len(w.selected_rows()) == 2
assert [w.model.is_blurred(r) for r in w.model.rows] == [False, True, True, False, False]
w.adult_combo.setCurrentIndex(w.adult_combo.findData("hide")); w.refresh(); searched.clear()
w.mark_adult_rows([w.model.rows[0]], True)
assert searched and len(w.model.rows) == 2
w.mark_adult_rows(real(lazy=True), None)
w.adult_combo.setCurrentIndex(0); w.refresh(); searched.clear()

# any refresh of the same list keeps them too, another search does not
names = lambda: [r.name for r in w.selected_rows()]
pick(0, 1, 3)
got = names()
w.user_data_changed()
assert names() == got and len(got) == 3
w.sort_combo.setCurrentIndex(w.sort_combo.findData("newest")); w.refresh()
assert sorted(names()) == sorted(got)
w.search.setText("chair"); w.refresh()
assert len(w.view.selectionModel().selectedIndexes()) <= 1
w.search.setText(""); w.sort_combo.setCurrentIndex(w.sort_combo.findData("name")); w.refresh(); searched.clear()

# lists that depend on the mark are searched again
w.search.setText("is:fav"); w.refresh(); searched.clear()
assert len(w.model.rows) == 3
w._set_fav_rows([w.model.rows[0]], False)
assert searched and len(w.model.rows) == 2
w.search.setText(""); w.sort_combo.setCurrentIndex(w.sort_combo.findData("rating")); w.refresh(); searched.clear()
w.rate_rows([w.model.rows[4]], 5)
assert searched and w.model.rows[0].rating == 5
print("fine", flush=True)
os._exit(0)
'''


def test_marks_keep_the_list_and_the_selection(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    for i in range(5):
        (lib / ("Chair %d.obj" % i)).write_text("v 0 0 0\n")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ASSETLOOM_HOME=str(tmp_path / "home"), PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-c", CODE, str(lib)], env=env, capture_output=True, text=True, timeout=120)
    assert "fine" in r.stdout, r.stdout + r.stderr
