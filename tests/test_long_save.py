"""While a scan saves many items, a star or a tag set in the window is neither blocked nor lost."""
import dataclasses

import pytest

from assetloom import db
from assetloom.db import Index
from assetloom.scanner import scan_root


def make(tmp_path, monkeypatch, n=1200):
    lib = tmp_path / "x"
    lib.mkdir()
    for k in range(n):
        (lib / ("item%04d.obj" % k)).write_text("v 0 0 0\n")
    ix = Index(str(tmp_path / "db.sqlite"))
    lib_id = ix.add_library(str(lib))
    found = list(scan_root(str(lib)))
    ix.replace_library_assets(lib_id, found)
    assert len(ix.search("item")) == n
    window = Index(str(tmp_path / "db.sqlite"))
    window.conn.execute("PRAGMA busy_timeout=0")          # no waiting at all: it only works in a pause
    # every step is saved at once, and what the "window" does happens in the pause
    real = Index._short_writes
    monkeypatch.setattr(Index, "_short_writes", lambda self, steps: real(self, steps, hold=-1, pause=0))
    return ix, window, lib_id, [dataclasses.replace(a, name=a.name + " neu") for a in found], found


def test_marks_set_during_a_save(tmp_path, monkeypatch):
    ix, window, lib_id, new, found = make(tmp_path, monkeypatch)
    early, late = found[0].id, found[-1].id       # written in the first and in the last step
    done = []

    def breath(_s):
        if not done:
            done.append(1)
            window.set_rating([late], 5)
            window.set_tags(early, "stern")
            window.set_many_tags([("mond", late)])
    monkeypatch.setattr(db.time, "sleep", breath)
    ix.replace_library_assets(lib_id, new)
    assert done and ix.last_diff == 1200
    assert ix.get(late).rating == 5
    assert [r.id for r in ix.search("stern")] == [early] and [r.id for r in ix.search("mond")] == [late]
    assert len(ix.search("neu")) == 1200
    assert ix.conn.execute("SELECT count(*), count(DISTINCT id) FROM assets_fts").fetchone()[:] == (1200, 1200)


def test_closed_halfway_the_next_scan_writes_the_rest(tmp_path, monkeypatch):
    ix, window, lib_id, new, found = make(tmp_path, monkeypatch)

    def closed(_s):
        raise KeyboardInterrupt
    monkeypatch.setattr(db.time, "sleep", closed)
    with pytest.raises(KeyboardInterrupt):
        ix.replace_library_assets(lib_id, new)
    ix.conn.close()
    assert len(window.search("item")) == 1200 and len(window.search("neu")) == 500    # whole items, old or new
    monkeypatch.setattr(db.time, "sleep", lambda _s: None)
    window.replace_library_assets(lib_id, new[:-700])         # and 700 files are gone
    assert len(window.search("neu")) == 500 == len(window.search())
    assert window.conn.execute("SELECT count(*) FROM assets_fts").fetchone()[0] == 500


def test_a_big_folder_goes_in_steps(tmp_path, monkeypatch):
    ix, window, lib_id, _new, found = make(tmp_path, monkeypatch)
    ix.set_rating([found[0].id], 5)
    done = []

    def breath(_s):
        if not done:
            done.append(window.libraries())
            window.set_rating([found[-1].id], 4)
    monkeypatch.setattr(db.time, "sleep", breath)
    stop = iter([False, True])
    assert not ix.remove_library(lib_id, cancelled=lambda: next(stop))        # the app is closed halfway
    assert done == [[]] and window.removing() == [lib_id] and len(window.search()) == 700
    assert window.remove_library(lib_id)                                      # and goes on at the next start
    assert window.search() == [] and window.removing() == []
    assert window.conn.execute("SELECT count(*) FROM assets_fts").fetchone()[0] == 0
    # stars are kept, for when the folder is added again
    again = window.add_library(str(tmp_path / "x"))
    window.replace_library_assets(again, found)
    assert window.get(found[0].id).rating == 5 and window.get(found[-1].id).rating == 4


def test_added_again_while_it_goes(tmp_path, monkeypatch):
    ix, window, lib_id, _new, found = make(tmp_path, monkeypatch)
    monkeypatch.setattr(db.time, "sleep", lambda _s: window.add_library(str(tmp_path / "x")))
    assert not ix.remove_library(lib_id)
    assert [r["id"] for r in ix.libraries()] == [lib_id] and ix.removing() == []
    ix.replace_library_assets(lib_id, found)
    assert len(ix.search("item")) == 1200


def test_the_window_removes_in_the_background(tmp_path):
    """The folder leaves the sidebar at once; closed halfway, the next start finishes it."""
    import os
    import subprocess
    import sys
    code = """
import os, sys, time
from PySide6.QtWidgets import QApplication, QMessageBox
from assetloom import config
from assetloom.db import Index
from assetloom.scanner import scan_root
config.ensure_dirs()
ix = Index(config.DB_PATH)
ids = []
for n in "abc":
    d = os.path.join(sys.argv[1], n); os.makedirs(d)
    open(os.path.join(d, "thing_%s.obj" % n), "w").write("v 0 0 0")
    ids.append(ix.add_library(d))
    ix.replace_library_assets(ids[-1], scan_root(d))
ix.start_removing(ids[2])                      # the app was closed while this one went
app = QApplication([])
from assetloom.ui.main_window import MainWindow
w = MainWindow()
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
w.filter = dict(w._blank_filter(), library_id=ids[1])
w.remove_library(ids[1])
assert w.filter["library_id"] is None
assert [r["id"] for r in w.index.libraries() if r["id"] in ids] == ids[:1]
end = time.time() + 20
while time.time() < end and (w.index.removing() or w.remove_worker.isRunning()):
    app.processEvents(); time.sleep(.01)
app.processEvents()
assert w.index.removing() == [], w.index.removing()
assert [r.name for r in w.index.search("thing")] == ["Thing A"], [r.name for r in w.index.search("thing")]
assert os.path.exists(os.path.join(sys.argv[1], "b", "thing_b.obj"))
w.close()
print("fine"); sys.stdout.flush(); os._exit(0)
"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, PYTHONPATH=root, ASSETLOOM_HOME=str(tmp_path / "home"), QT_QPA_PLATFORM="offscreen")
    r = subprocess.run([sys.executable, "-c", code, str(tmp_path / "lib")], env=env, capture_output=True, text=True,
                       timeout=100)
    assert "fine" in r.stdout, r.stderr[-1500:]
