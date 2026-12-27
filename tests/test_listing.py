"""The quick rescan (listing.py) must give exactly what a full scan gives."""
import json
import os
import random
import shutil
import sys

from assetloom import scanner
from assetloom.listing import Listing

sys.path.insert(0, os.path.dirname(__file__))
ROOT_DSX = """<?xml version="1.0"?><ContentDBInstall VERSION="1.0"><Products><Product VALUE="%s">
<StoreID VALUE="DAZ 3D"/><ProductToken VALUE="%s"/><Artists><Artist VALUE="Ann"/></Artists>
<Assets><Asset VALUE="%s"><ContentType VALUE="Follower/Wardrobe"/></Asset></Assets></Product></Products></ContentDBInstall>"""


def put(root, rel, text="{}"):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as fh:
        fh.write(text)
    return p


def duf(kind="wearable"):
    return json.dumps({"asset_info": {"type": kind, "contributor": {"author": "Ann"}}})


def library(root):
    for v in ("Ann", "Bob"):
        for prod in ("Cool Dress", "Red Boots"):
            for n in ("One", "Two"):
                put(root, "People/Genesis 9/Clothing/%s/%s/%s.duf" % (v, prod, n), duf())
                put(root, "People/Genesis 9/Clothing/%s/%s/%s.png" % (v, prod, n), "x")
            put(root, "People/Genesis 9/Clothing/%s/%s/Materials/Red.duf" % (v, prod), duf("preset_material"))
    put(root, "Props/Chair/Chair.duf", duf("prop"))
    put(root, "Runtime/Textures/Ann/red.jpg", "x")
    put(root, "data/Ann/Dress/dress.dsf")
    put(root, "Runtime/Support/DAZ_3D_1_Cool.dsx",
        ROOT_DSX % ("Cool Dress HD", "1", "People/Genesis 9/Clothing/Ann/Cool Dress/One.duf"))


def rows(assets):
    return [(a.id, a.type, a.subtype, a.name, a.dir, a.primary, sorted(a.files), a.size, a.mtime, json.dumps(a.meta))
            for a in assets]


def test_quick_scan_equals_a_full_scan_after_any_change(tmp_path):
    root, saved = str(tmp_path / "lib"), str(tmp_path / "l.bin")
    library(root)
    li = Listing(root)
    last = scanner.scan_root(root, listing=li)
    assert rows(last) == rows(scanner.scan_root(root)) and len(last) > 10
    li.save(saved)

    def dress(rel):
        return "People/Genesis 9/Clothing/" + rel

    def rewrite():             # in place: only the watcher can tell
        p = put(root, dress("Bob/Red Boots/Two.duf"), duf("preset_pose") + " " * 50)
        return {os.path.dirname(p)}

    def dsx():                 # a product file that arrives after its content
        p = put(root, "Runtime/Support/DAZ_3D_2_Boots.dsx", ROOT_DSX % ("Boots HD", "2", dress("Bob/Red Boots/One.duf")))
        return {os.path.dirname(p)}

    def connect():             # data/ is skipped until Daz Connect puts products in it
        return {os.path.dirname(put(root, "data/cloud/1_77/People/Genesis 9/Clothing/Hat/Hat.duf", duf()))}
    steps = [
        lambda: put(root, dress("Cat/New Hat/Hat.duf"), duf()) and None,                       # new product
        lambda: put(root, dress("Ann/Cool Dress/Three.duf"), duf()) and None,                  # new file
        lambda: os.remove(os.path.join(root, dress("Ann/Cool Dress/One.png"))),                # picture gone
        lambda: shutil.rmtree(os.path.join(root, dress("Bob/Cool Dress"))),                    # product gone
        lambda: os.rename(os.path.join(root, dress("Ann")), os.path.join(root, dress("Anna"))),    # vendor renamed
        rewrite, dsx, connect]
    for i, step in enumerate(steps):
        named = step() or ()
        li = Listing.load(saved, root)
        quick = scanner.scan_root(root, listing=li, named=named)
        assert quick is not None and rows(quick) == rows(scanner.scan_root(root)), i
        assert rows(quick) != rows(last), i
        assert li.opened < len(li.dirs), (i, li.opened, len(li.dirs))
        li.save(saved)
        last = quick


def test_nothing_new_is_found_without_working_everything_out(tmp_path):
    root, saved = str(tmp_path / "lib"), str(tmp_path / "l.bin")
    library(root)
    li = Listing(root)
    scanner.scan_root(root, listing=li)
    li.save(saved)
    put(root, "data/Ann/Dress/other.dsf")                       # support files are not content
    li = Listing.load(saved, root)
    named = {os.path.join(root, "data", "Ann", "Dress"), os.path.join(root, "Props", "Chair")}
    assert scanner.scan_root(root, listing=li, named=named) is None and li.changed == 0
    # another folder, other settings, a damaged file: no quick scan
    assert Listing.load(saved, str(tmp_path)) is None and Listing.load(saved, root, True) is None
    with open(saved, "r+b") as fh:
        fh.truncate(20)
    assert Listing.load(saved, root) is None and Listing.load(str(tmp_path / "no.bin"), root) is None


def test_watcher_names_the_folders():
    from assetloom.watcher import LibraryWatcher
    w = LibraryWatcher(lambda i: None)
    w.touch(1, "created /l/a/x", {"/l/a"})
    w.touch(1, "moved /l/b/x", {"/l/a", "/l/b"})
    assert w.take_folders(1) == {"/l/a", "/l/b"}
    assert w.take_folders(1) is None                            # not known: look at everything
    w.touch(2, "", {"/l/%d" % i for i in range(w.MAX_FOLDERS + 1)})
    w.touch(2, "", {"/l/a"})
    assert w.take_folders(2) is None


def test_scan_worker_quick_scan(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication([])
    from assetloom import config
    from assetloom.db import Index
    from assetloom.ui import main_window as M
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "library.sqlite"))
    lines = []
    monkeypatch.setattr(M.applog, "log", lines.append)
    root = str(tmp_path / "lib")
    library(root)
    idx = Index(config.DB_PATH)
    idx.add_library(root)
    lib = idx.libraries()[0]

    first = []

    def scan(quick=None):
        del lines[:], first[:]
        w = M.ScanWorker([lib], False, quick)
        w.first_items.connect(first.append)
        w.run()
        return w.diffs[lib["id"]], " | ".join(lines)

    def ids():
        return sorted(r[0] for r in Index(config.DB_PATH).conn.execute("SELECT primary_path FROM assets"))
    n, log = scan({lib["id"]: set()})                 # no listing yet: a full scan
    assert n > 10 and "scanned" in log
    assert scan({lib["id"]: set()})[1].count("nothing new") == 1
    before = ids()
    new = put(root, "Props/Table/Table.duf", duf("prop"))
    n, log = scan({lib["id"]: set()})
    assert n == 1 and "looked at" in log and set(ids()) - set(before) == {new}
    assert first == [1] and "1 new items shown first" in log
    assert scan()[0] == 0                             # the full scan agrees


def test_product_files_are_remembered(tmp_path, monkeypatch):
    from assetloom import dazmeta as DM
    root, other, saved = str(tmp_path / "lib"), str(tmp_path / "lib2"), str(tmp_path / "p.bin")
    library(root)
    library(other)
    real, read = DM.parse_dsx, []
    monkeypatch.setattr(DM, "parse_dsx", lambda p: read.append(p) or real(p))

    def scan(r):
        del read[:]
        cache = DM.DsxCache(saved)
        got = rows(scanner.scan_root(r, dsx_cache=cache))
        cache.save(r)
        n = len(read)
        assert got == rows(scanner.scan_root(r))         # the same as without it
        return n
    assert [scan(root), scan(root), scan(other), scan(root), scan(other)] == [1, 0, 1, 0, 0]
    dsx = os.path.join(root, "Runtime", "Support", "DAZ_3D_1_Cool.dsx")
    put(root, "Runtime/Support/DAZ_3D_1_Cool.jpg", "x")                 # its picture came later
    assert scan(root) == 0
    put(root, "Runtime/Support/DAZ_3D_1_Cool.dsx", ROOT_DSX % ("Renamed Dress", "1", "Props/Chair/Chair.duf"))
    assert scan(root) == 1 and scan(root) == 0
    put(root, "Runtime/Support/DAZ_3D_1_Cool.dsx", "<cut off")
    assert scan(root) == 1 and scan(root) == 1                          # unreadable is not remembered
    os.remove(dsx)
    assert scan(root) == 0
    with open(saved, "wb") as fh:
        fh.write(b"damaged")
    assert scan(other) == 1
