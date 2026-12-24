"""0.10: scenes that use an item, products never used, notes, shuffle, new downloads, catalog."""
import json
import os
import time

import pytest
from PIL import Image

from assetloom import backup, bases, catalog, config, diskuse, sceneindex, zipinstall
from assetloom.db import Index
from assetloom.scanner import scan_root


def _duf(kind, **scene):
    return json.dumps({"asset_info": {"type": kind}, "scene": scene})


def _node(name, product="", vendor="V"):
    return {"id": name, "url": "/data/%s/%s/%s/%s.dsf#%s" % (vendor, product or name, name, name, name)}


FIG = {"id": "G9", "url": "/data/DAZ%203D/Genesis%209/Base/Genesis9.dsf#Genesis9"}


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", str(tmp_path / "home"))
    root = tmp_path / "DAZ"

    def put(rel, text):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        Image.new("RGB", (40, 40), (200, 30, 30)).save(str(p) + ".png")
    for n in ("Coat", "Hat", "Boots"):
        put("People/Genesis 9/Clothing/V/%s Pack/%s.duf" % (n, n), _duf("wearable", nodes=[_node(n)]))
    put("People/Genesis 9/Characters/V/Anna/Anna.duf", _duf("character", nodes=[FIG]))
    put("People/Genesis 9/Characters/V/Berta/Berta.duf", _duf("character", nodes=[FIG]))
    put("Scenes/Winter.duf", _duf("scene", nodes=[FIG, _node("Coat")],
                                   m="/Runtime/Textures/V/HatPack/h.jpg"))
    idx = Index(str(tmp_path / "db.sqlite"))
    lid = idx.add_library(str(root), kind="daz")
    idx.replace_library_assets(lid, scan_root(str(root)))
    bases.store_loads(idx, [(i, bases.read_loader(p), os.path.getmtime(p)) for i, p in bases.unread(idx)])
    return idx, root


def _row(idx, name):
    return next(r for r in idx.search() if (r.meta.get("own_name") or r.name) == name)


def test_scenes_that_use_an_item(lib, tmp_path):
    idx, root = lib
    assert sceneindex.scenes_with_item(idx, _row(idx, "Coat")) == []      # nothing read yet
    out = sceneindex.update(idx)
    assert (out["scenes"], out["read"], out["failed"]) == (1, 1, 0)
    assert [n for n, _p in sceneindex.scenes_with_item(idx, _row(idx, "Coat"))] == ["Winter"]
    assert sceneindex.scenes_with_item(idx, _row(idx, "Boots")) == []
    assert sceneindex.scenes_with_item(idx, _row(idx, "Anna")) == []      # only the plain figure is in the scene
    assert sceneindex.update(idx)["read"] == 0                            # not read twice
    # a folder outside the library: scenes only, other files are not scenes
    mine = tmp_path / "mine"
    mine.mkdir()
    (mine / "Beach.duf").write_text(_duf("scene", nodes=[_node("Boots")]))
    (mine / "Pose.duf").write_text(_duf("preset_pose", nodes=[_node("Boots")]))
    (mine / "Broken.duf").write_bytes(b"\x1f\x8bnope")
    out = sceneindex.update(idx, [str(mine)])
    assert out["scenes"] == 2 and [n for n, _ in sceneindex.scenes_with_item(idx, _row(idx, "Boots"))] == ["Beach"]
    os.remove(mine / "Beach.duf")
    assert sceneindex.update(idx, [str(mine)])["forgotten"] == 1 and sceneindex.count(idx) == 1


def test_scenes_on_a_missing_drive_are_kept(lib, tmp_path):
    idx, _root = lib
    away = tmp_path / "usb"
    away.mkdir()
    (away / "S.duf").write_text(_duf("scene", nodes=[_node("Boots")]))
    sceneindex.update(idx, [str(away)])
    os.rename(away, tmp_path / "unplugged")
    assert sceneindex.update(idx, [str(away)])["forgotten"] == 0 and sceneindex.count(idx) == 2


def test_products_never_used(lib):
    idx, _ = lib
    sceneindex.update(idx)
    # Coat: in the scene. Hat: its textures are. Berta: sent once.
    idx.touch(_row(idx, "Berta").id)
    assert [d["product"] for d in sceneindex.never_used(idx)] == ["Anna", "Boots Pack"]
    idx.set_rating(_row(idx, "Boots").id, 3)
    idx.add_to_collection(idx.add_collection("x"), [_row(idx, "Anna").id])
    assert sceneindex.never_used(idx) == []


@pytest.mark.parametrize("want, names", [(None, {"Anna", "Boots Pack"}), ("blur", {"Anna", "Boots Pack"}),
                                         ("hide", {"Boots Pack"}), ("only", {"Anna"})])
def test_never_used_follows_the_adult_filter(lib, want, names):
    pytest.importorskip("PySide6")
    from types import SimpleNamespace
    from assetloom.ui.workflow import NeverUsedDialog
    idx, _ = lib
    sceneindex.update(idx)
    idx.touch(_row(idx, "Berta").id)
    idx.conn.execute("INSERT INTO user_data (asset_id, adult) VALUES (?, 1) "
                     "ON CONFLICT(asset_id) DO UPDATE SET adult = 1", (_row(idx, "Anna").id,))
    text = []
    dlg = SimpleNamespace(win=SimpleNamespace(settings={"adult_filter": want}), rows=[],
                          info=SimpleNamespace(setText=text.append),
                          tree=SimpleNamespace(clear=lambda: None, addTopLevelItems=lambda rows: None))
    NeverUsedDialog._loaded(dlg, (5, sceneindex.never_used(idx)))
    assert {d["product"] for d in dlg.rows} == names
    assert ("1 product left out" in text[-1]) == (want in ("hide", "only"))


def _fill(root, rel, n):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * n)


def test_disk_space_of_products_never_used(lib, monkeypatch):
    idx, root = lib
    sceneindex.update(idx)
    idx.touch(_row(idx, "Berta").id)
    _fill(root, "data/V/Boots/Boots/Boots.dsf", 1000)
    _fill(root, "data/V/Boots/Boots/Morphs/V/Base/tall.dsf", 200)
    _fill(root, "data/V/Coat/Coat/Coat.dsf", 5000)                             # another product
    _fill(root, "Runtime/Textures/V/Boots_Pack/b.jpg", 30)
    _fill(root, "data/DAZ 3D/Genesis 9/Base/Genesis9.dsf", 90000)              # the figure belongs to everybody
    _fill(root, "data/DAZ 3D/Genesis 9/Base/Morphs/V/Anna/body.dsf", 4)
    rows = sceneindex.never_used(idx)
    own = {p: idx.conn.execute("SELECT SUM(size) FROM assets WHERE json_extract(meta, '$.product')=?", (p,)).fetchone()[0]
           for p in ("Anna", "Boots Pack")}
    seen = []
    out = diskuse.measure(idx, rows, on_size=lambda *a: seen.append(a))
    assert out == {"Anna": own["Anna"] + 4, "Boots Pack": own["Boots Pack"] + 1230}
    assert [s[:2] for s in seen] == [(1, 2), (2, 2)]
    monkeypatch.setattr(diskuse, "folder_size", lambda *a: pytest.fail("measured twice"))
    assert diskuse.measure(idx, rows) == out
    assert diskuse.measure(idx, rows, cancelled=lambda: True) == {}


def test_disk_space_leaves_out_shared_folders():
    owners = sorted({"/data/v/a": {"A"}, "/data/v/a/x": {"A"}, "/data/v/b": {"A"}, "/data/v/b/y": {"B"},
                     "/data/v/b c": {"A"}, "/data/v/c": {"A", "B"}}.items())
    dirs = {d for d, who in owners if "A" in who}
    assert diskuse._own("A", dirs, owners) == ["/data/v/a", "/data/v/b c"]


def test_disk_space_counts_a_daz_library_added_as_a_general_folder(lib, tmp_path, monkeypatch):
    from assetloom import dazmeta
    idx, root = lib
    idx.conn.execute("UPDATE libraries SET kind = 'general'")
    _fill(root, "Runtime/Textures/V/Boots_Pack/b.jpg", 30)
    _fill(root, "data/V/Boots/Boots/Boots.dsf", 1000)
    _fill(tmp_path / "copy", "data/V/Boots/Boots/Boots.dsf", 1000)             # only DAZ Studio knows this one
    _fill(tmp_path / "copy", "Runtime/Textures/V/Boots_Pack/b.jpg", 30)
    monkeypatch.setattr(dazmeta, "find_daz_content_dirs", lambda *a: [str(tmp_path / "copy")])
    assert [os.path.normcase(r) for r in diskuse.library_roots(idx)] == [os.path.normcase(str(root))]
    own = idx.conn.execute("SELECT SUM(size) FROM assets WHERE json_extract(meta, '$.product')='Boots Pack'").fetchone()[0]
    assert diskuse.measure(idx, sceneindex.never_used(idx))["Boots Pack"] == own + 1030


def test_disk_space_leaves_out_big_textures_another_product_uses(lib, monkeypatch):
    idx, root = lib
    monkeypatch.setattr(diskuse, "BIG_TEXTURES", 1000)
    _fill(root, "Runtime/Textures/V/Boots_Pack/b.jpg", 5000)
    rows = [d for d in sceneindex.never_used(idx) if d["product"] == "Boots Pack"]
    alone = diskuse.measure(idx, rows)["Boots Pack"]
    hat = root / "People/Genesis 9/Clothing/V/Hat Pack/Hat.duf"
    hat.write_text(_duf("wearable", nodes=[_node("Hat")], m="/Runtime/Textures/V/Boots_Pack/b.jpg"))
    idx.conn.execute("DELETE FROM product_sizes")
    assert diskuse.measure(idx, rows)["Boots Pack"] == alone - 5000


def test_disk_space_counts_item_folders_no_readable_file_loads(tmp_path):
    for n in ("a", "b", "c"):
        _fill(tmp_path, "data/V/Set/%s/x.dsf" % n, 10)
    args = [str(tmp_path)], diskuse.Folders()
    own = ["/data/v/set/a", "/data/v/set/b"]
    mine = [(d, {"Set"}) for d in own]
    assert [os.path.basename(f) for f in diskuse._siblings("Set", own, mine, *args)] == ["c"]
    assert diskuse._siblings("Set", own, mine + [("/data/v/set/c", {"Other"})], *args) == []
    assert diskuse._siblings("Set", own[:1], mine[:1], *args) == []            # too little of it is known


def test_never_used_window_shows_and_sorts_disk_space(lib, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QWidget
    from assetloom.ui.workflow import NeverUsedDialog
    app = QApplication.instance() or QApplication([])
    idx, root = lib
    _fill(root, "data/V/Boots/Boots/Boots.dsf", 3 << 20)
    monkeypatch.setattr(config, "DB_PATH", idx.conn.execute("PRAGMA database_list").fetchone()[2])

    class Win(QWidget):
        settings, scene_folders = {}, staticmethod(lambda: [])
    win = Win()
    win.index = idx
    dlg = NeverUsedDialog(win)
    for _ in range(200):
        if not dlg.busy() and dlg.sizes:
            break
        time.sleep(0.02)                   # lets the worker run; QTest.qWait would hold it up
        app.processEvents()
    assert [dlg.tree.topLevelItem(i).text(0) for i in range(3)] == [d["product"] for d in dlg.rows]
    dlg.tree.sortItems(dlg.SIZE, Qt.DescendingOrder)
    assert dlg.tree.topLevelItem(0).text(0) == "Boots Pack" and dlg.tree.topLevelItem(0).text(dlg.SIZE) == "3.0 MB"
    assert "Together about 3.0 MB" in dlg.space.text()
    dlg.tree.topLevelItem(0).setSelected(True)
    assert dlg.space.text() == "1 product selected: about 3.0 MB on disk."
    dlg.close()


def test_ready_made_scene_does_not_use_its_own_product(lib):
    idx, _ = lib
    sceneindex.update(idx)
    idx.conn.execute("UPDATE scenes SET product='Coat Pack'")
    names = [d["product"] for d in sceneindex.never_used(idx)]
    assert "Coat Pack" in names and "Hat Pack" not in names


def test_notes(lib):
    idx, root = lib
    coat = _row(idx, "Coat")
    idx.set_tags(coat.id, "winter")
    idx.set_note(coat.id, "Clips at the elbow")
    for q in ("elbow", "note:clips", "has:note", "winter elbow", "tag:winter"):
        assert [r.name for r in idx.search(q)] == ["Coat Pack"], q
    assert idx.search("note:knee") == [] and idx.get(coat.id).tags == "winter"
    idx.set_tags(coat.id, "cold")                                          # changing tags keeps the note
    assert idx.search("elbow") and not idx.search("tag:winter")
    idx.bulk_tags([coat.id], add=["x"])
    assert idx.search("elbow")
    p = root / "People/Genesis 9/Clothing/V/Coat Pack/Coat.duf"            # and so does a rescan
    os.utime(p, (time.time() + 50,) * 2)
    lid = idx.libraries()[0]["id"]
    idx.replace_library_assets(lid, scan_root(str(root)))
    assert idx.search("elbow") and idx.note(coat.id) == "Clips at the elbow"
    state = backup.snapshot(idx)
    idx.set_note(coat.id, "")
    assert not idx.search("elbow")
    backup.restore(idx, state)
    assert idx.search("elbow")
    idx.set_note(_row(idx, "Hat").id, "later")
    backup.restore(idx, state, replace=True)
    assert idx.note(_row(idx, "Hat").id) == "" and idx.note(coat.id)


def test_used_unused_and_shuffle(lib):
    idx, _ = lib
    hat = _row(idx, "Hat")
    idx.touch(hat.id)
    assert [r.name for r in idx.search("used:1d")] == ["Hat Pack"]
    assert "Hat" not in [r.name for r in idx.search("is:unused")] and len(idx.search("is:unused")) == 5
    a = [r.id for r in idx.search(sort="random", lazy=True)]
    assert a == [r.id for r in idx.search(sort="random")] and len(set(a)) == 6
    orders = set()
    for _ in range(12):
        idx.reshuffle()
        orders.add(tuple(r.id for r in idx.search(sort="random")))
    assert len(orders) > 3


def test_new_downloads(tmp_path):
    import zipfile
    dl, root = tmp_path / "dl", tmp_path / "DAZ"
    dl.mkdir()
    (root / "data").mkdir(parents=True)

    def z(name, files):
        with zipfile.ZipFile(dl / name, "w") as q:
            for n in files:
                q.writestr(n, "x")
        os.utime(dl / name, (time.time() - 100,) * 2)
    z("coat.zip", ["data/V/Coat/c.dsf"])
    z("program.zip", ["setup/readme.txt", "setup/logo.png"])
    z("have.zip", ["data/V/Have/h.dsf"])
    (root / "data/V/Have").mkdir(parents=True)
    (root / "data/V/Have/h.dsf").write_text("x")
    with zipfile.ZipFile(dl / "busy.zip", "w") as q:
        q.writestr("data/V/Busy/b.dsf", "x")                                # written a moment ago
    got = zipinstall.new_downloads(str(dl), [str(root)], other=str(tmp_path / "o"))
    assert [os.path.basename(p.path) for p in got] == ["coat.zip"]
    assert zipinstall.new_downloads(str(dl), [str(root)], since=time.time() + 5) == []


def test_catalog(lib, tmp_path):
    idx, _ = lib
    idx.set_adult([_row(idx, "Hat").id], True)
    idx.conn.execute("UPDATE assets SET meta = json_set(meta, '$.product', 'A </script><b> & \"B\"') WHERE name='Coat Pack'")
    out = catalog.export(idx, str(tmp_path / "cat"))
    js = open(tmp_path / "cat/products.js", encoding="utf-8").read()
    rows = json.loads(js[len("window.PRODUCTS="):-1])
    assert "</script>" not in js and out["products"] == len(rows) == 4 and out["pictures"] == 4
    assert 'A </script><b> & "B"' in [r["n"] for r in rows] and "Hat Pack" not in [r["n"] for r in rows]
    assert str(tmp_path) not in js + open(out["page"], encoding="utf-8").read()      # no paths of this computer
    assert catalog.export(idx, str(tmp_path / "cat"), hide_adult=False)["products"] == 5       # updated in place
    other = tmp_path / "docs"
    other.mkdir()
    (other / "mine.txt").write_text("x")
    with pytest.raises(ValueError):
        catalog.export(idx, str(other))
    assert os.listdir(other) == ["mine.txt"]


def test_damaged_file_does_not_stop_a_scan(tmp_path):
    import gzip
    d = tmp_path / "DAZ/People/Genesis 9/Clothing/V/Coat"
    d.mkdir(parents=True)
    whole = gzip.compress(_duf("wearable").encode())
    (d / "Good.duf").write_bytes(whole)
    (d / "Half.duf").write_bytes(whole[:14])
    (d / "Bad.duf").write_bytes(whole[:12] + b"\xff" * 30)
    assert sorted(a.name for a in scan_root(str(tmp_path / "DAZ"))) == ["Bad", "Coat Half", "Good"]
