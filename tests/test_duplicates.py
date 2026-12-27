"""The duplicate finder leaves alone what DAZ items need: only copies that Windows made are offered there."""
import os
import re
import time

from assetloom import duplicates
from assetloom.db import Index
from assetloom.scanner import scan_root


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return str(path)


def library(tmp_path):
    daz, models = tmp_path / "My DAZ Library", tmp_path / "Models"
    for d in ("data", "Runtime"):
        (daz / d).mkdir(parents=True)
    red = b'{"asset_info":{"type":"preset_material"}}' + b" " * 20000
    a = put(daz / "People/Genesis 9/Clothing/Coat/Materials/Red.duf", red)
    put(daz / "People/Genesis 9/Clothing/Dress/Materials/Red.duf", red)
    copy = put(daz / "People/Genesis 9/Clothing/Coat/Materials/Red (2).duf", red)
    put(daz / "People/Genesis 9/Clothing/Coat/Materials/Red (3).duf", red + b" ")       # another file
    wood = os.urandom(30000)
    one = put(models / "Chair/wood.png", wood)
    two = put(models / "Table/wood.png", wood)
    three = put(models / "Table/wood (2).png", wood)
    ix = Index(str(tmp_path / "db.sqlite"))
    for r in (daz, models):
        ix.replace_library_assets(ix.add_library(str(r)), scan_root(str(r)))
    return ix, (a, copy), (one, two, three)


def test_only_copies_beside_the_original_in_a_daz_library(tmp_path):
    ix, coat, wood = library(tmp_path)
    paths, beside = duplicates.file_list_from_index(ix)
    assert set(beside) >= set(coat) and set(paths) >= set(wood) and not set(paths) & set(beside)
    groups = duplicates.find_duplicates(paths, beside=beside)
    assert sorted(sorted(g.paths) for g in groups) == sorted([sorted(coat), sorted(wood)])
    for g in groups:
        assert duplicates.sure_copies(g) == {p for p in g.paths if "(2)" in p}
        assert "(2)" not in duplicates.suggest_keep(g)


def test_a_backup_library_is_left_out(tmp_path):
    ix, _coat, _wood = library(tmp_path)
    ids = [r["id"] for r in ix.libraries()]
    with ix.conn:
        ix.conn.execute("UPDATE libraries SET mirror_of=? WHERE id=?", (ids[0], ids[1]))
        ix.conn.execute("UPDATE libraries SET mirror_of=NULL WHERE id=?", (ids[0],))
    paths, beside = duplicates.file_list_from_index(ix)
    assert not (paths and beside)


def test_names():
    f = duplicates.original_of
    assert f("/a/Shirt (2).duf") == "/a/Shirt.duf" and f("/a/Shirt - Copy.duf.png") == "/a/Shirt.duf.png"
    assert f("/a/Shirt (2)/x.duf") is None and f("/a/ (2).duf") is None and f("/a/Shirt2.duf") is None


def test_window_ticks_only_those(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from assetloom.ui.tools import DuplicatesDialog
    ix, coat, wood = library(tmp_path)
    w = DuplicatesDialog(ix)
    w.scan()
    end = time.time() + 20
    while not w.scan_btn.isEnabled() and time.time() < end:
        app.processEvents()
    tops = [w.tree.topLevelItem(i) for i in range(w.tree.topLevelItemCount())]
    rows = [t.child(i) for t in tops for i in range(t.childCount())]
    assert {r.text(0) for r in rows if r.checkState(0) == Qt.Checked} == {coat[1], wood[2]}
    assert re.search(r"2 groups .* 2 copies that Windows made", w.info.text())


def test_moving_them_does_not_hold_the_window(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import threading
    from assetloom import fileops
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication.instance() or QApplication([])
    from assetloom.ui.tools import DuplicatesDialog
    ix, coat, wood = library(tmp_path)
    gone = []
    monkeypatch.setattr(fileops, "send2trash", lambda p: gone.append((p, threading.current_thread())))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    w = DuplicatesDialog(ix)

    def wait():
        end = time.time() + 20
        while not w.scan_btn.isEnabled() and time.time() < end:
            app.processEvents()
    w.scan()
    wait()
    w.delete()
    wait()
    assert {p for p, _t in gone} == {coat[1], wood[2]} == set(w.removed)
    assert all(t is not threading.main_thread() for _p, t in gone) and "Moved 2 files" in w.info.text()
